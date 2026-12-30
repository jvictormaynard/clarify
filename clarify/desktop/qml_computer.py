"""Qt ownership for explicitly enabled personal mobile access.

The host owns TLS, pairing and devices. This adapter owns desktop consent,
one serial lifecycle worker and a short-lived QR image outside Settings state.
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import io
import json
import math
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Callable, Protocol

from PySide6.QtCore import QObject, Property, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface

from clarify.desktop.qt_wakeup import queued_wakeup
from computer_library import ComputerLibraryError


def _windows_physical_interfaces() -> set[int] | None:
    if os.name != "nt":
        return None
    try:
        # Hyper-V adapters can report Ethernet to Qt. Query hardware identity
        # once per QR creation, on the lifecycle worker, with fixed arguments.
        executable = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        result = subprocess.run(
            [
                str(executable),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference='Stop'; Get-NetAdapter -Physical -IncludeHidden | Select-Object -First 128 -ExpandProperty ifIndex",
            ],
            capture_output=True,
            text=True,
            timeout=8,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if len(result.stdout) > 4096:
            return None
        lines = result.stdout.split()
        if len(lines) > 128 or any(not value.isdecimal() for value in lines):
            return None
        return {int(value) for value in lines}
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        return None


def computer_addresses() -> list[str]:
    """Order active physical LAN interfaces before VPN and virtual routes."""
    physical = _windows_physical_interfaces()
    ranked = []
    for interface in QNetworkInterface.allInterfaces():
        flags = interface.flags()
        if (
            not flags & QNetworkInterface.IsUp
            or not flags & QNetworkInterface.IsRunning
            or flags & QNetworkInterface.IsLoopBack
            or interface.type() == QNetworkInterface.Loopback
        ):
            continue
        lan = interface.type() in (QNetworkInterface.Wifi, QNetworkInterface.Ethernet)
        if physical is not None:
            priority = 0 if interface.index() in physical and lan else 2
        else:
            # Qt can distinguish Wi-Fi from Ethernet on supported platforms.
            # Prefer it when hardware discovery cannot exclude virtual Ethernet.
            priority = (
                0 if interface.type() == QNetworkInterface.Wifi else (1 if lan else 2)
            )
        ranked.append((priority, interface))
    return [
        entry.ip().toString()
        for _, interface in sorted(ranked, key=lambda item: item[0])
        for entry in interface.addressEntries()
        if entry.ip().protocol() == QAbstractSocket.IPv4Protocol
    ]


DEFAULT_COMPUTER_NAME = "Clarify Computer"


def clean_computer_name(value) -> str:
    """Return a name the host and the iPhone both accept, or an empty string.

    The host allows 100 characters. The iPhone allows 128 UTF-8 bytes, so a
    name with accents or emoji is cut at the smaller of the two limits.
    """
    if not isinstance(value, str):
        return ""
    text = " ".join(
        "".join(char for char in value if ord(char) >= 32 and ord(char) != 127).split()
    )[:100]
    while len(text.encode("utf-8")) > 128:
        text = text[:-1]
    return text.strip()


def system_computer_name(run=subprocess.run, platform=sys.platform) -> str:
    """The name people already see for this computer in AirDrop or Settings."""
    name = ""
    if platform == "darwin":
        try:
            result = run(
                ["/usr/sbin/scutil", "--get", "ComputerName"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0:
                name = result.stdout
        except (OSError, subprocess.SubprocessError):
            name = ""
    if not clean_computer_name(name):
        # Windows and Linux report the device name as the host name.
        name = socket.gethostname()
        if name.lower().endswith(".local"):
            name = name[: -len(".local")]
    return clean_computer_name(name)


class ComputerHost(Protocol):
    def start(self): ...
    def stop(self): ...
    def create_pairing(self) -> dict: ...
    def snapshot(self) -> dict: ...
    def revoke_device(self, device_id: str): ...


def qr_image(url: str) -> str:
    # SVG needs neither Pillow nor a remote QR service. The runtime dependency
    # is optional for source runs; a missing encoder fails closed in the panel.
    import qrcode
    from qrcode.image.svg import SvgPathImage

    output = io.BytesIO()
    qrcode.make(url, image_factory=SvgPathImage, border=4).save(output)
    return "data:image/svg+xml;base64," + base64.b64encode(output.getvalue()).decode()


def _timestamp(value) -> float:
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (
            parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        ).timestamp()
    return float(value)


class _OwnerJob:
    def __init__(self, function):
        self.function, self.state = function, "pending"
        self.result = self.error = None
        self.done = threading.Event()


class _OwnerCalls(QObject):
    """Run a host request's owner call on the Qt thread with a bounded wait.

    A request that times out before the Qt thread starts its job abandons it,
    so a late write can never follow a reply that reported failure.
    """

    _requested = Signal(object)

    def __init__(self, parent=None, timeout=5.0):
        super().__init__(parent)
        self._timeout = timeout
        self._lock = threading.Lock()
        self._closed = False
        self._jobs: set[_OwnerJob] = set()
        self._requested.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def call(self, function):
        if QThread.currentThread() == self.thread():
            return function()
        job = _OwnerJob(function)
        with self._lock:
            if self._closed:
                raise ComputerLibraryError("library_unavailable")
            self._jobs.add(job)
        self._requested.emit(job)
        if not job.done.wait(self._timeout):
            with self._lock:
                if job.state == "pending":
                    job.state = "abandoned"
                    self._jobs.discard(job)
                    raise ComputerLibraryError("library_busy")
            job.done.wait()
        if job.error is not None:
            raise job.error
        return job.result

    @Slot(object)
    def _run(self, job):
        with self._lock:
            if job.state != "pending":
                return
            job.state = "running"
        try:
            job.result = job.function()
        except Exception as error:
            job.error = error
        finally:
            with self._lock:
                job.state = "done"
                self._jobs.discard(job)
            job.done.set()

    def close(self):
        """Release waiting host threads before shutdown joins them."""
        with self._lock:
            self._closed = True
            jobs, self._jobs = (
                [job for job in self._jobs if job.state == "pending"],
                set(),
            )
            for job in jobs:
                job.state = "abandoned"
                job.error = ComputerLibraryError("library_unavailable")
        for job in jobs:
            job.done.set()


class QmlComputerController(QObject):
    changed = Signal()

    def __init__(
        self,
        state_path: Path,
        host_factory: Callable[[], ComputerHost],
        *,
        blocked: Callable[[], bool] = lambda: False,
        render_qr: Callable[[str], str] = qr_image,
        clock: Callable[[], float] = time.time,
        system_name: Callable[[], str] = system_computer_name,
        parent=None,
    ):
        super().__init__(parent)
        self.path = Path(state_path)
        self._system_name_source = system_name
        self._factory = host_factory
        self._blocked = blocked
        self._account_transition = False
        self._last_blocked = bool(blocked())
        self._authorized = threading.Event()
        if not self._last_blocked:
            self._authorized.set()
        self._render_qr = render_qr
        self._clock = clock
        self._worker = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="ClarifyComputer"
        )
        self._host: ComputerHost | None = None
        self._closed = False
        self._shutdown_succeeded = False
        self._initialized = False
        self._busy = False
        self._pending = 0
        self._refreshing = False
        self._enabled = False
        self._durable = False
        # One small file outside the host state. The host creates its identity
        # database on first start, so a name saved earlier cannot live there.
        self._name_path = self.path.with_name("computer-name.json")
        self._custom_name = ""
        self._system_name = ""
        self._resume_after_account = False
        self._running = False
        self._relay_configured = False
        self._relay_connected = False
        self._internet = ""
        self._devices: list[dict[str, str]] = []
        self._error = ""
        self._image = ""
        self._expires = 0.0
        self._panel_generation = 0
        self._results: SimpleQueue[dict] = SimpleQueue()
        self._results_ready = queued_wakeup(self, self._drain)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self._library_owner = None
        self._owner_calls = _OwnerCalls(self)

    def bind_library(self, owner):
        """Settings owns persisted rows, desktop drafts and account sync."""
        self._library_owner = owner

    def read_library(self, section):
        return self._library_call(lambda owner: owner.read_remote_library(section))

    def write_library(self, section, request):
        return self._library_call(
            lambda owner: owner.write_remote_library(section, request)
        )

    def _library_call(self, action):
        # Host request threads arrive here. Only the Qt thread touches Settings.
        owner = self._library_owner
        if self._closed or owner is None:
            raise ComputerLibraryError("library_unavailable")
        try:
            return self._owner_calls.call(lambda: action(owner))
        except ComputerLibraryError:
            raise
        except Exception:
            raise ComputerLibraryError("library_unavailable") from None

    def _read_durable(self):
        if not self.path.exists():
            return False
        with closing(sqlite3.connect(self.path)) as connection:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='desktop_access_preferences'"
            ).fetchone()
            if not exists:
                return False
            value = connection.execute(
                "SELECT durable FROM desktop_access_preferences WHERE id=1"
            ).fetchone()
            return value is not None and value[0] == 1

    def _write_durable(self, value):
        # Do not create host metadata before its protected identity exists.
        # A stop before the first activation has no persisted consent to revoke.
        if not value and (not self.path.exists() or not self.path.stat().st_size):
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS desktop_access_preferences (id INTEGER PRIMARY KEY CHECK (id=1), durable INTEGER NOT NULL CHECK (durable IN (0,1)))"
            )
            connection.execute(
                "INSERT OR REPLACE INTO desktop_access_preferences VALUES (1, ?)",
                (int(value),),
            )

    def _read_custom_name(self):
        try:
            value = json.loads(self._name_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return clean_computer_name(value.get("name")) if isinstance(value, dict) else ""

    def _write_custom_name(self, value):
        if not value:
            self._name_path.unlink(missing_ok=True)
            return
        self._name_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._name_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"name": value}), encoding="utf-8")
        os.replace(temporary, self._name_path)

    def computer_name(self):
        """The name new pairing codes and status replies carry. Worker thread only."""
        return (
            self._read_custom_name()
            or clean_computer_name(self._system_name_source())
            or DEFAULT_COMPUTER_NAME
        )

    def _names(self):
        return {
            "custom": self._read_custom_name(),
            "system": clean_computer_name(self._system_name_source()),
        }

    def initialize(self):
        """Only the application composition root calls this after primary startup."""
        if self._initialized or self._closed:
            return
        self._initialized = True
        self._timer.start()
        self._submit("restore")

    def snapshot(self):
        self._expire()
        blocked = self._is_blocked()
        return dict(
            enabled=self._enabled,
            running=self._running,
            relayConfigured=self._relay_configured,
            relayConnected=self._relay_connected,
            internet=self._internet,
            durable=self._durable,
            computerName=self._custom_name
            or self._system_name
            or DEFAULT_COMPUTER_NAME,
            customComputerName=self._custom_name,
            systemComputerName=self._system_name or DEFAULT_COMPUTER_NAME,
            busy=self._busy,
            blocked=blocked,
            error=self._error,
            devices=list(self._devices),
            pairingReady=bool(self._image) and not blocked,
            pairingExpiresAt=self._expires if self._image and not blocked else 0,
        )

    @Property(str, notify=changed)
    def pairingImage(self):
        return self.pairing().get("image", "")

    def pairing(self):
        self._expire()
        if self._closed or self._is_blocked() or not self._image:
            return {}
        return {"image": self._image, "expiresAt": self._expires}

    def _clear_pairing(self):
        self._panel_generation += 1
        self._image = ""
        self._expires = 0.0

    def _expire(self):
        if self._image and self._clock() >= self._expires:
            self._clear_pairing()
            self.changed.emit()

    def command(self, action: str, value: str = "") -> bool:
        if type(action) is not str or type(value) is not str:
            raise ValueError("Invalid computer command")
        if action == "close" and not value:
            changed = bool(self._image)
            self._clear_pairing()
            if changed:
                self.changed.emit()
            return True
        if self._closed or action not in {
            "enable",
            "pair",
            "stop",
            "revoke",
            "durable",
            "name",
        }:
            return False
        if action == "durable" and (
            value not in {"true", "false"} or not self._enabled
        ):
            return False
        if action == "revoke" and (not value or len(value) > 128):
            return False
        if action == "name" and (
            len(value) > 200 or clean_computer_name(value) != value.strip()
        ):
            return False
        if action not in {"revoke", "durable", "name"} and value:
            return False
        if self._is_blocked() and action not in {"stop", "revoke"}:
            self._clear_pairing()
            self.changed.emit()
            return False
        if action in {"enable", "pair", "stop"}:
            self._clear_pairing()
        if self._busy and action != "stop":
            return False
        if action == "pair" and not self._running:
            return False
        if action == "stop":
            # An explicit stop also cancels a restart after an account change.
            self._resume_after_account = False
            self._authorized.clear()
        elif action == "enable":
            self._authorized.set()
        self._submit(action, value)
        return True

    def _is_blocked(self):
        return self._account_transition or bool(self._blocked())

    def refresh(self):
        self._expire()
        if self._closed:
            return
        blocked = self._is_blocked()
        if blocked != self._last_blocked:
            self._last_blocked = blocked
            if blocked:
                self._authorized.clear()
                self._clear_pairing()
            self.changed.emit()
        if self._busy or self._refreshing:
            return
        if blocked and self._enabled:
            self.command("stop")
        elif self._enabled:
            self._submit("refresh")

    def prepare_account_change(self):
        """Close personal access before the account worker mutates its owner.

        This pauses access; it does not withdraw consent. Paired phones belong
        to this computer, and internet access needs the new account session, so
        access restarts when the account change finishes.
        """
        self._resume_after_account = self._resume_after_account or self._enabled
        self._account_transition = True
        self._authorized.clear()
        self._clear_pairing()
        self._last_blocked = True
        self.changed.emit()
        # A failed activation can retain a host whose drain is not confirmed.
        # Always put the barrier on its owning worker before changing accounts.
        return self._submit("suspend")

    def finish_account_change(self):
        self._account_transition = False
        resume, self._resume_after_account = self._resume_after_account, False
        if resume and not self._closed and not self._is_blocked():
            self._last_blocked = False
            self._authorized.set()
            self._submit("enable")
            return
        self.refresh()

    def _submit(self, action, value=""):
        if action == "refresh":
            self._refreshing = True
        else:
            self._pending += 1
            self._busy = True
            self._error = ""
        generation = self._panel_generation
        if action != "refresh":
            self.changed.emit()

        def run():
            result = {"action": action, "generation": generation}
            try:
                if action in {"restore", "name"}:
                    if action == "name":
                        self._write_custom_name(clean_computer_name(value))
                    result["names"] = self._names()
                    if action == "name" and self._host is not None:
                        self._host.rename(
                            result["names"]["custom"]
                            or result["names"]["system"]
                            or DEFAULT_COMPUTER_NAME
                        )
                if action == "restore":
                    durable = self._read_durable()
                    result["durable"] = durable
                    if durable and self._authorized.is_set():
                        result["enabled"] = self._start_host()
                elif action == "enable":
                    result["enabled"] = self._start_host()
                elif action == "suspend":
                    if self._host is not None:
                        self._host.stop()
                        self._host = None
                    result.update(enabled=False, status={})
                elif action == "stop":
                    try:
                        self._write_durable(False)
                        result["durable"] = False
                    finally:
                        # Disk failure must not leave personal access listening.
                        if self._host is not None:
                            self._host.stop()
                            self._host = None
                        result.update(enabled=False, status={})
                elif action == "durable":
                    self._write_durable(value == "true")
                    result["durable"] = value == "true"
                elif action == "pair":
                    if self._host is None:
                        raise ValueError("Host is stopped")
                    pairing = self._host.create_pairing()
                    expires = _timestamp(pairing["expires_at"])
                    if (
                        not math.isfinite(expires)
                        or not 0 < expires - self._clock() <= 301
                    ):
                        raise ValueError("Expired pairing")
                    result.update(
                        image=self._render_qr(pairing["pairing_url"]), expires=expires
                    )
                elif action == "revoke":
                    if self._host is not None:
                        self._host.revoke_device(value)
                if self._host is not None:
                    result["status"] = self._host.snapshot()
                    result["status"]["ready"] = bool(
                        getattr(
                            self._host, "ready", result["status"].get("ready", False)
                        )
                    )
                else:
                    result["status"] = {}
            except ImportError:
                result["error"] = (
                    "qr_unavailable" if action == "pair" else "unavailable"
                )
            except Exception:
                # Host exceptions can contain network credentials. Never publish them.
                result["error"] = "failed"
                if self._host is not None:
                    # Keep Stop visible while this controller still owns a host
                    # whose cleanup has not confirmed that access is stopped.
                    result["enabled"] = True
                    try:
                        result["status"] = self._host.snapshot()
                    except Exception:
                        result["status"] = {}
            self._results.put(result)
            self._results_ready()
            return result

        return self._worker.submit(run)

    def _start_host(self):
        if not self._authorized.is_set():
            return False
        if self._host is None:
            self._host = self._factory()
        candidate = self._host
        try:
            if self._authorized.is_set():
                candidate.start()
        except Exception:
            # Keep ownership when stop raises. The account barrier and shutdown
            # must still drain this candidate before shared providers can close.
            candidate.stop()
            self._host = None
            raise
        if not self._authorized.is_set():
            candidate.stop()
            self._host = None
            return False
        return True

    @Slot()
    def _drain(self):
        while True:
            try:
                result = self._results.get_nowait()
            except Empty:
                break
            self._accept(result)

    def _accept(self, result):
        if self._closed:
            return
        if result["action"] == "refresh":
            self._refreshing = False
        else:
            self._pending -= 1
        self._busy = self._pending > 0
        if result["action"] != "refresh" or result.get("error"):
            self._error = result.get("error", "")
        self._enabled = result.get("enabled", self._enabled)
        self._durable = result.get("durable", self._durable)
        if "names" in result:
            self._custom_name = result["names"]["custom"]
            self._system_name = result["names"]["system"]
        if "status" in result:
            status = result["status"]
            self._running = bool(status.get("enabled", False))
            self._relay_configured = bool(status.get("relay_configured", False))
            self._relay_connected = bool(status.get("relay_connected", False))
            self._internet = str(status.get("internet", ""))[:16]
            self._devices = [
                {
                    "id": str(device.get("device_id", device.get("id", ""))),
                    "name": str(device.get("device_name", device.get("name", "")))[
                        :120
                    ],
                }
                for device in status.get("devices", [])
                if isinstance(device, dict) and not device.get("revoked_at")
            ]
        if not self._running and (self._image or "image" in result):
            # A stopped listener can no longer accept this invitation. A model
            # still loading on a running listener does not invalidate the QR.
            self._clear_pairing()
        elif (
            result.get("generation") == self._panel_generation
            and self._running
            and not self._is_blocked()
        ):
            self._image = result.get("image", self._image)
            self._expires = result.get("expires", self._expires)
        self._expire()
        self.changed.emit()
        if (
            self._is_blocked()
            and self._enabled
            and not self._busy
            and result["action"] != "stop"
        ):
            self.command("stop")

    def shutdown(self):
        if self._closed:
            return self._shutdown_succeeded
        self._closed = True
        self._owner_calls.close()
        self._authorized.clear()
        self._timer.stop()
        self._clear_pairing()

        def stop():
            try:
                if self._host is not None:
                    self._host.stop()
                    self._host = None
                return True
            except Exception:
                # Never propagate host exceptions through Qt: they can contain
                # credentials. The caller must keep shared providers alive if
                # mobile work has not confirmed its shutdown.
                return False

        # Drain mobile operations before the composition root closes shared providers.
        future = self._worker.submit(stop)
        self._worker.shutdown(wait=True)
        self._shutdown_succeeded = future.result()
        if hasattr(self, "webrtc"):
            self.webrtc.shutdown()
        if not self._shutdown_succeeded:
            self._error = "failed"
        self._busy = False
        self._drain()
        return self._shutdown_succeeded


def create_computer_controller(runtime, parent=None):
    """Reuse the profile, secrets, dictionary and bounded provider registry."""
    state_path = Path(runtime.repositories.config.path).with_name("computer.sqlite3")

    try:
        from .computer_webrtc import ComputerWebRTC, WebRTCHost
    except ImportError:  # Frozen standalone entrypoint.
        from computer_webrtc import ComputerWebRTC, WebRTCHost

    from computer_live import ComputerLivePeer

    remote = ComputerWebRTC(runtime.account)
    remote.recognition_factory = lambda host, ticket: ComputerLivePeer(host)

    def factory():
        from computer_host import ComputerHost as Host
        from computer_processing import ComputerProcessor
        from shared.computer_connect import relay_configuration

        try:
            from .qml_runtime import QtWorkflowConfig
        except ImportError:  # Frozen standalone entrypoint.
            from qml_runtime import QtWorkflowConfig  # type: ignore[no-redef]

        processor = ComputerProcessor(
            QtWorkflowConfig(runtime.repositories),
            runtime.dictionary_service,
            registry=runtime.provider_registry,
        )
        processor.library_owner = controller
        return WebRTCHost(
            Host(
                processor,
                runtime.repositories.config.secret_store,
                state_path,
                computer_name=controller.computer_name(),
                address_provider=computer_addresses,
                allow_port_fallback=True,
                **relay_configuration(),
            ),
            remote,
        )

    controller = QmlComputerController(
        state_path,
        factory,
        parent=parent,
    )

    controller.webrtc = remote
    return controller
