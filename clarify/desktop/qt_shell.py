"""Native desktop-shell services for the shared engine.

The module owns process-level shell concerns that do not belong in QML:
single-instance ownership and the Windows global-hotkey bridge.
It has no dependency on a frontend entrypoint, so the QML application can
compose it without importing another UI toolkit.
"""

from __future__ import annotations

import ctypes
import hashlib
import logging
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from ctypes import wintypes
from pathlib import Path
from typing import Any, Protocol

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QEvent,
    QLockFile,
    QObject,
    QTimer,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QGuiApplication, QPlatformSurfaceEvent, QWindow
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from hotkey_config import HotkeyAction, HotkeyDefinition, HotkeySettings
from windows_hotkeys import (
    ESCAPE_HOTKEY_ID,
    HotkeyRegistrationError,
    WindowsInputHook,
    WM_HOTKEY,
    action_for_hotkey_id,
    hotkey_id_for_action,
    hotkey_physical_keys,
    physical_key_down,
    register_escape_hotkey,
    register_global_hotkeys,
    unregister_escape_hotkey,
    unregister_global_hotkeys,
)


DEFAULT_INSTANCE_NAME = "clarify"
ACTIVATION_EVENT_NAME = r"Local\Clarify.ShowExisting.v1"
_WINDOWS_NATIVE_EVENT_TYPES = frozenset(
    {"windows_generic_MSG", "windows_dispatcher_MSG"}
)


class WindowCaptureProtection(QObject):
    """Request capture exclusion for Qt windows before their first frame."""

    def eventFilter(self, watched, event):
        # A window can acquire a new native handle during its lifetime.
        if (
            event.type() == QEvent.Type.PlatformSurface
            and isinstance(watched, QWindow)
            and watched.isTopLevel()
            and event.surfaceEventType() == QPlatformSurfaceEvent.SurfaceCreated
        ):
            try:
                self.protect(int(watched.winId()))
            except Exception:
                logging.getLogger(__name__).exception("Could not protect a Qt window")
        return False

    def protect(self, handle: int) -> None:
        platform = QGuiApplication.platformName()
        if platform == "windows":
            exclude = ctypes.WinDLL(
                "user32", use_last_error=True
            ).SetWindowDisplayAffinity
            exclude.argtypes = (wintypes.HWND, wintypes.DWORD)
            exclude.restype = wintypes.BOOL
            if not exclude(handle, 0x11):  # WDA_EXCLUDEFROMCAPTURE
                raise ctypes.WinError(ctypes.get_last_error())
        elif platform == "cocoa":
            import AppKit
            import objc

            # Qt returns an NSView on macOS. ScreenCaptureKit can ignore this request.
            view = objc.objc_object(c_void_p=handle)
            view.window().setSharingType_(AppKit.NSWindowSharingNone)


class QtShellError(RuntimeError):
    """The native Qt shell could not be started."""


class HotkeyPlatformError(QtShellError):
    """The Windows hotkey backend was started without a Windows API seam."""


class NativeEventTarget(Protocol):
    """Qt application surface that accepts native event filters."""

    def installNativeEventFilter(
        self, filter_object: QAbstractNativeEventFilter
    ) -> None: ...

    def removeNativeEventFilter(
        self, filter_object: QAbstractNativeEventFilter
    ) -> None: ...


class WindowTarget(Protocol):
    """Small window contract used by native shell actions."""

    def installEventFilter(self, filter_object: QObject) -> None: ...

    def removeEventFilter(self, filter_object: QObject) -> None: ...

    def show(self) -> None: ...

    def hide(self) -> None: ...

    def isVisible(self) -> bool: ...

    def raise_(self) -> None: ...

    def requestActivate(self) -> None: ...


class GlobalHotkeyBackend(Protocol):
    """Injectable lifecycle boundary for shell global shortcuts."""

    triggered: Any

    def start(self, window: WindowTarget) -> set[int]: ...

    def reconfigure(
        self,
        settings: HotkeySettings | Mapping[str, Any] | None = None,
        *,
        restore: bool = False,
    ) -> set[int]: ...

    def stop(self) -> None: ...


class _WindowsSingleInstanceActivationApi:
    """Small Win32 named-event boundary shared by primary and secondary runs."""

    _kernel32: ctypes.CDLL
    WAIT_OBJECT_0 = 0
    WAIT_TIMEOUT = 0x102
    POLL_TIMEOUT_MS = 250

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise HotkeyPlatformError("Windows activation requires kernel32")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.argtypes = [
            wintypes.LPVOID,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.SetEvent.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        self._kernel32 = kernel32

    def create_event(self, name: str) -> Any:
        return self._kernel32.CreateEventW(None, False, False, name)

    def set_event(self, handle: Any) -> bool:
        return bool(self._kernel32.SetEvent(handle))

    def wait_for_event(self, handle: Any) -> int:
        return int(self._kernel32.WaitForSingleObject(handle, self.POLL_TIMEOUT_MS))

    def close(self, handle: Any) -> None:
        if handle:
            self._kernel32.CloseHandle(handle)


class QtSingleInstanceGuard:
    """Own one native Qt lock for the lifetime of a desktop process."""

    def __init__(
        self,
        name: str = DEFAULT_INSTANCE_NAME,
        *,
        lock_path: str | Path | None = None,
        lock_factory: Callable[[str], Any] = QLockFile,
        stale_lock_time_ms: int = 30_000,
        activation_api: Any | None = None,
    ) -> None:
        normalized_name = str(name).strip()
        if not normalized_name:
            raise ValueError("The instance name cannot be empty")

        if lock_path is None:
            filename = "".join(
                character if character.isalnum() or character in "-_" else "_"
                for character in normalized_name
            )
            lock_path = Path(tempfile.gettempdir()) / f"{filename}.lock"

        self.name = normalized_name
        self.path = Path(lock_path)
        self._lock = lock_factory(str(self.path))
        self._lock.setStaleLockTime(int(stale_lock_time_ms))
        self._acquired = False
        self._activation_api = activation_api
        self._activation_event: Any | None = None
        self._activation_listener_thread: threading.Thread | None = None
        self._activation_listening = False
        self._local_server: QLocalServer | None = None
        self._local_name = None
        if sys.platform == "darwin" and activation_api is None:
            profile_id = hashlib.sha256(str(self.path.resolve()).encode()).hexdigest()[
                :16
            ]
            self._local_name = str(
                Path(tempfile.gettempdir()) / f"clarify-{profile_id}"
            )

    @property
    def is_primary(self) -> bool:
        """Whether this process currently owns the instance lock."""

        return self._acquired

    def acquire(self) -> bool:
        """Try to become the only process for this shell."""

        if self._acquired:
            return True
        if self._activation_api is None and sys.platform == "win32":
            self._activation_api = _WindowsSingleInstanceActivationApi()
        activation_api = self._activation_api
        activation_event = None
        if activation_api is not None:
            activation_event = activation_api.create_event(ACTIVATION_EVENT_NAME)
            if not activation_event:
                raise QtShellError(
                    "could not create the single-instance activation event"
                )

        try:
            acquired = bool(self._lock.tryLock(0))
        except BaseException:
            if activation_api is not None:
                activation_api.close(activation_event)
            raise

        if not acquired:
            if activation_api is not None:
                try:
                    activation_api.set_event(activation_event)
                finally:
                    activation_api.close(activation_event)
            if self._local_name is not None:
                socket = QLocalSocket()
                socket.connectToServer(self._local_name)
                socket.waitForConnected(200)
                socket.disconnectFromServer()
            return False

        if self._local_name is not None:
            server = QLocalServer()
            server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
            # The per-profile lock is already held. Remove a stale socket
            # that may remain after an unclean exit.
            QLocalServer.removeServer(self._local_name)
            if server.listen(self._local_name):
                self._local_server = server
        self._activation_event = activation_event
        self._acquired = True
        return True

    def release(self) -> None:
        """Release the lock owned by this process."""

        if not self._acquired:
            return
        self.stop_activation_listener()
        if self._local_server is not None:
            self._local_server.close()
            self._local_server = None
        try:
            if self._activation_api is not None and self._activation_event is not None:
                self._activation_api.close(self._activation_event)
                self._activation_event = None
        finally:
            self._lock.unlock()
            self._acquired = False

    def start_activation_listener(self, callback: Callable[[], None]) -> None:
        """Notify a primary Qt shell when a later launch signals its event."""

        server = self._local_server
        if server is not None:

            def activate_local_peer() -> None:
                while server.hasPendingConnections():
                    connection = server.nextPendingConnection()
                    connection.disconnectFromServer()
                    connection.deleteLater()
                    callback()

            server.newConnection.connect(activate_local_peer)
            activate_local_peer()
            return

        api = self._activation_api
        if (
            api is None
            or not self._acquired
            or self._activation_event is None
            or not callable(callback)
            or self._activation_listener_thread is not None
        ):
            return

        handle = self._activation_event
        self._activation_listening = True

        def wait_loop() -> None:
            while self._activation_listening and self._activation_event == handle:
                result = api.wait_for_event(handle)
                if result == api.WAIT_TIMEOUT:
                    continue
                if result != api.WAIT_OBJECT_0:
                    return
                if self._activation_listening:
                    callback()

        worker = threading.Thread(
            target=wait_loop,
            name="ClarifySingleInstanceActivation",
            daemon=True,
        )
        self._activation_listener_thread = worker
        worker.start()

    def stop_activation_listener(self) -> None:
        """Stop dispatching activation callbacks for this primary process."""

        self._activation_listening = False
        worker = self._activation_listener_thread
        if worker is None:
            return
        if worker is threading.current_thread():
            self._activation_listener_thread = None
            return

        # The auto-reset activation event can have listeners in other TEMP
        # namespaces. Its signal cannot reliably wake this worker and can
        # activate another process. The bounded native wait observes shutdown.
        worker.join()
        self._activation_listener_thread = None

    def __enter__(self) -> "QtSingleInstanceGuard":
        if not self.acquire():
            raise QtShellError(f"Another {self.name} instance is already running")
        return self

    def __exit__(self, _exception_type, _exception, _traceback) -> None:
        self.release()


class WindowsHotkeyEventFilter(QAbstractNativeEventFilter):
    """Decode WM_HOTKEY messages and forward their canonical action names."""

    _DUPLICATE_WINDOW_SECONDS = 0.02

    def __init__(
        self,
        on_hotkey_id: Callable[[int], None],
        *,
        message_decoder: Callable[[Any, Any], int | None] | None = None,
        action_for_id: Callable[[int], str | None] = action_for_hotkey_id,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        self._on_hotkey_id = on_hotkey_id
        self._message_decoder = message_decoder or decode_windows_hotkey_message
        self._action_for_id = action_for_id
        self._monotonic = monotonic
        self._last_hotkey_id: int | None = None
        self._last_hotkey_at = 0.0

    def nativeEventFilter(self, event_type: Any, message: Any) -> tuple[bool, int]:
        """Observe a native event without consuming it from Qt."""

        hotkey_id = self._message_decoder(event_type, message)
        if hotkey_id is not None and self._action_for_id(int(hotkey_id)) is not None:
            hotkey_id = int(hotkey_id)
            now = self._monotonic()
            duplicate = (
                hotkey_id == self._last_hotkey_id
                and now - self._last_hotkey_at < self._DUPLICATE_WINDOW_SECONDS
            )
            self._last_hotkey_id = hotkey_id
            self._last_hotkey_at = now
            if not duplicate:
                self._on_hotkey_id(hotkey_id)
        return False, 0


class WindowsGlobalHotkeyBackend(QObject):
    """Native RegisterHotKey adapter with injectable OS and Qt seams."""

    triggered = Signal(str)
    availabilityChanged = Signal(list)
    recordingShortcutReset = Signal()
    _inputEvent = Signal(object, int, str)

    def __init__(
        self,
        event_target: NativeEventTarget,
        *,
        settings: HotkeySettings | Mapping[str, Any] | None = None,
        user32: Any | None = None,
        register_hotkeys: Callable[..., set[int]] = register_global_hotkeys,
        unregister_hotkeys: Callable[..., None] = unregister_global_hotkeys,
        register_escape: Callable[..., bool] = register_escape_hotkey,
        unregister_escape: Callable[..., None] = unregister_escape_hotkey,
        event_filter_factory: Callable[
            ..., WindowsHotkeyEventFilter
        ] = WindowsHotkeyEventFilter,
        message_decoder: Callable[[Any, Any], int | None] | None = None,
        action_for_id: Callable[[int], str | None] = action_for_hotkey_id,
        input_hook_factory=WindowsInputHook,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._event_target = event_target
        self._settings = HotkeySettings.from_mapping(settings)
        self._user32 = user32
        self._register_hotkeys = register_hotkeys
        self._unregister_hotkeys = unregister_hotkeys
        self._register_escape = register_escape
        self._unregister_escape = unregister_escape
        self._event_filter_factory = event_filter_factory
        self._message_decoder = message_decoder
        self._action_for_id = action_for_id
        self._input_hook_factory = input_hook_factory
        self._input_hook = None
        self._inputEvent.connect(
            self._handle_input_event, Qt.ConnectionType.QueuedConnection
        )
        self._hook_timer = QTimer(self)
        self._hook_timer.setInterval(8)
        self._hook_timer.timeout.connect(self._poll_input_hook)
        self._event_filter: QAbstractNativeEventFilter | None = None
        self._registered: set[int] = set()
        self._hwnd: int | None = None
        self._recording_active = False
        self._escape_registered = False
        self._active_window: WindowTarget | None = None
        self._capture_window: WindowTarget | None = None
        self._held_keys: tuple[int, ...] = ()
        self._release_timer = QTimer(self)
        self._release_timer.setInterval(8)
        self._release_timer.timeout.connect(self._check_hold_release)

    @property
    def is_running(self) -> bool:
        return self._event_filter is not None

    @property
    def registered_ids(self) -> frozenset[int]:
        registered = set(self._registered)
        if self._input_hook is not None:
            registered.update(self._input_hook.ids)
        if self._escape_registered:
            registered.add(ESCAPE_HOTKEY_ID)
        return frozenset(registered)

    def set_recording_active(self, active: bool) -> None:
        """Keep the global Escape binding aligned with recording state."""

        self._recording_active = bool(active)
        if self.is_running:
            self._set_escape_hotkey(self._recording_active)

    def start(self, window: WindowTarget) -> set[int]:
        """Register configured shortcuts against the QML window handle."""

        if self.is_running:
            return set(self.registered_ids)

        hwnd = self._window_handle(window)
        user32 = self._user32 if self._user32 is not None else _load_user32()
        registered: set[int] = set()
        event_filter: QAbstractNativeEventFilter | None = None
        event_filter_installed = False
        try:
            registered = self._register_hotkeys(
                user32, hwnd, self._settings, strict=False
            )
            event_filter = self._event_filter_factory(
                self._handle_hotkey_id,
                message_decoder=self._message_decoder,
                action_for_id=self._action_for_id,
            )
            self._event_target.installNativeEventFilter(event_filter)
            event_filter_installed = True
            self._hwnd = hwnd
            self._registered = registered
            self._event_filter = event_filter
            self._input_hook = self._start_input_hook(user32, self._settings)
            if self._input_hook and self._input_hook.needs_poll:
                self._hook_timer.start()
            self._set_escape_hotkey(self._recording_active)
        except BaseException:
            self._stop_input_hook()
            try:
                self._set_escape_hotkey(False)
            finally:
                try:
                    if event_filter_installed and event_filter is not None:
                        self._event_target.removeNativeEventFilter(event_filter)
                finally:
                    self._unregister_hotkeys(user32, hwnd, registered)
                    self._registered.clear()
                    self._hwnd = None
                    self._event_filter = None
            raise

        self._active_window = window
        return self._report_availability()

    @staticmethod
    def _missing(
        settings: HotkeySettings, active: set[int]
    ) -> dict[str, HotkeyDefinition]:
        return {
            action.value: shortcut
            for action, shortcut in settings.hotkeys.items()
            if hotkey_id_for_action(action) not in active
        }

    def _report_availability(self) -> set[int]:
        active = set(self.registered_ids)
        missing = self._missing(self._settings, active)
        self.availabilityChanged.emit([key.display for key in missing.values()])
        return active

    def set_capture_active(self, active: bool) -> None:
        """Release OS input ownership while Settings captures a new shortcut."""
        if active:
            if self._capture_window is None and self.is_running:
                window = self._active_window
                self.stop()
                self._capture_window = window
        else:
            window, self._capture_window = self._capture_window, None
            if window is not None:
                self.start(window)

    def reconfigure(
        self,
        settings: HotkeySettings | Mapping[str, Any] | None = None,
        *,
        restore: bool = False,
    ) -> set[int]:
        """Reject new conflicts without making users fix unrelated old ones."""
        self.recordingShortcutReset.emit()
        self._release_hold()
        selected = HotkeySettings.from_mapping(settings)
        if not self.is_running:
            self._settings = selected
            return set()

        user32 = self._user32 if self._user32 is not None else _load_user32()
        previous = self._missing(self._settings, set(self.registered_ids))
        next_hook = self._start_input_hook(user32, selected)
        self._unregister_hotkeys(user32, self._hwnd, self._registered)
        self._registered = set()
        try:
            registered = self._register_hotkeys(
                user32, self._hwnd, selected, strict=False
            )
            active = registered | next_hook.ids if next_hook else registered
            missing = self._missing(selected, active)
            failed = [
                action for action, key in missing.items() if previous.get(action) != key
            ]
            # On rollback the saved bindings are authoritative, even if busy.
            if failed and not restore:
                self._unregister_hotkeys(user32, self._hwnd, registered)
                raise HotkeyRegistrationError(failed, registered=registered)
        except BaseException:
            if next_hook:
                next_hook.stop()
            self._registered = self._register_hotkeys(
                user32, self._hwnd, self._settings, strict=False
            )
            self._report_availability()
            raise

        self._settings = selected
        self._registered = registered
        self._stop_input_hook()
        self._input_hook = next_hook
        if next_hook and next_hook.needs_poll:
            self._hook_timer.start()
        return self._report_availability()

    def stop(self) -> None:
        """Remove the native filter and unregister every active shortcut."""

        self._active_window = None
        self._capture_window = None
        self.recordingShortcutReset.emit()
        self._release_hold()
        self._stop_input_hook()
        event_filter = self._event_filter
        if event_filter is None:
            return

        user32 = self._user32 if self._user32 is not None else _load_user32()
        try:
            self._event_target.removeNativeEventFilter(event_filter)
        finally:
            try:
                self._set_escape_hotkey(False)
            finally:
                self._unregister_hotkeys(user32, self._hwnd, self._registered)
                self._registered.clear()
                self._recording_active = False
                self._hwnd = None
                self._event_filter = None

    def _start_input_hook(self, user32, settings):
        hook: WindowsInputHook = self._input_hook_factory(
            user32,
            settings,
            lambda identifier, phase: self._inputEvent.emit(hook, identifier, phase),
        )
        try:
            hook.start()
        except HotkeyRegistrationError:
            hook.stop()
            return None
        except BaseException:
            hook.stop()
            raise
        return hook

    def _stop_input_hook(self):
        self._hook_timer.stop()
        hook, self._input_hook = self._input_hook, None
        if hook is not None:
            hook.stop()

    def _poll_input_hook(self):
        if self._input_hook is not None:
            self._input_hook.poll()

    @Slot(object, int, str)
    def _handle_input_event(self, hook, identifier, phase):
        if hook is not self._input_hook or identifier not in self.registered_ids:
            return
        if identifier == 0x5101:
            if phase == "press":
                self._begin_hold(
                    hotkey_physical_keys(
                        self._settings.definition(HotkeyAction.RECORDING)
                    ),
                    poll_release=False,
                )
            elif phase == "release":
                self._release_hold()
            elif phase in {"tap", "modifier_down", "modifier_cancel"}:
                self.triggered.emit(f"recording_shortcut_{phase}")
            elif phase == "escape":
                self.triggered.emit("escape")
        elif phase in {"tap", "press"}:
            self._handle_hotkey_id(identifier)

    def _set_escape_hotkey(self, enabled: bool) -> None:
        if self._hwnd is None:
            return
        user32 = self._user32 if self._user32 is not None else _load_user32()
        if enabled:
            if self._escape_registered:
                return
            self._escape_registered = bool(self._register_escape(user32, self._hwnd))
            return
        if not self._escape_registered:
            return
        try:
            self._unregister_escape(user32, self._hwnd)
        finally:
            self._escape_registered = False

    def _handle_hotkey_id(self, hotkey_id: int) -> None:
        if int(hotkey_id) not in self.registered_ids:
            return
        action = self._action_for_id(int(hotkey_id))
        if action == "recording_hotkey":
            self._begin_hold(
                hotkey_physical_keys(self._settings.definition(HotkeyAction.RECORDING))
            )
            return
        if action is not None:
            self.triggered.emit(action)

    def _begin_hold(self, keys, *, poll_release=True):
        if self._held_keys:
            return
        self._held_keys = tuple(keys)
        self._poll_hold_release = poll_release
        self._hold_escape_sent = False
        self._release_timer.start()
        self.triggered.emit("recording_hold_press")
        self._check_hold_release()

    def _release_hold(self):
        self._release_timer.stop()
        if self._held_keys:
            self._held_keys = ()
            self.triggered.emit("recording_hold_release")

    def _check_hold_release(self):
        if not self._held_keys:
            return
        user32 = self._user32 if self._user32 is not None else _load_user32()
        try:
            # RegisterHotKey's plain ESC does not match Alt/Ctrl+ESC while
            # the recording shortcut is held. Cancel before handling release.
            if not self._hold_escape_sent and physical_key_down(user32, 0x1B):
                self._hold_escape_sent = True
                self.triggered.emit("escape")
            if not self._poll_hold_release:
                return
            down = all(
                (physical_key_down(user32, 0x5B) or physical_key_down(user32, 0x5C))
                if key == 0x5B
                else physical_key_down(user32, key)
                for key in self._held_keys
            )
        except (AttributeError, OSError):
            down = False
        if not down:
            self._release_hold()

    @staticmethod
    def _window_handle(window: WindowTarget) -> int:
        handle = window.winId()  # type: ignore[attr-defined]
        if not handle:
            raise QtShellError("The QML window has no native handle")
        return int(handle)


class QtShell(QObject):
    """Compose native file-window, instance and hotkey ownership."""

    started = Signal()
    stopped = Signal()
    activationRequested = Signal()
    hotkeyTriggered = Signal(str)

    def __init__(
        self,
        window: WindowTarget,
        *,
        instance_guard: QtSingleInstanceGuard | None = None,
        hotkeys: GlobalHotkeyBackend | None = None,
        visibility_hotkey_allowed: Callable[[], bool] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._window = window
        self._instance_guard = instance_guard or QtSingleInstanceGuard()
        self._hotkeys = hotkeys
        self._visibility_hotkey_allowed = visibility_hotkey_allowed
        self._started = False
        self._hotkeys_connected = False
        self._hotkeys_started = False
        self.activationRequested.connect(self.activate_existing_window)
        self._connect_hotkey_restart()

    @property
    def is_running(self) -> bool:
        return self._started

    def start(self) -> bool:
        """Acquire the single-instance guard and native hotkey resources."""

        if self._started:
            return True
        if not self._instance_guard.acquire():
            return False

        hotkeys_start_attempted = False
        try:
            self._instance_guard.start_activation_listener(self._request_activation)
            if self._hotkeys is not None:
                if not self._hotkeys_connected:
                    self._hotkeys.triggered.connect(self._handle_hotkey)
                    self._hotkeys_connected = True
                hotkeys_start_attempted = True
                self._hotkeys.start(self._window)
                self._hotkeys_started = True
        except BaseException:
            try:
                if self._hotkeys is not None and hotkeys_start_attempted:
                    self._hotkeys.stop()
            finally:
                self._hotkeys_started = False
                self._started = False
            raise

        self._started = True
        self.started.emit()
        return True

    def stop(self) -> None:
        """Release hotkeys and the single-instance lock."""

        if not self._started and not self._instance_guard.is_primary:
            return

        self._started = False
        try:
            if self._hotkeys is not None and self._hotkeys_started:
                self._hotkeys.stop()
        finally:
            self._hotkeys_started = False
            self._instance_guard.release()
            self.stopped.emit()

    @Slot()
    def activate_existing_window(self) -> None:
        self.show_window()

    @Slot()
    def show_window(self) -> None:
        self._set_presentation_visible(True)
        self._window.show()
        self._window.raise_()
        self._window.requestActivate()

    @Slot()
    def hide_window(self) -> None:
        if not self._set_presentation_visible(False):
            self._window.hide()

    def _set_presentation_visible(self, visible: bool) -> bool:
        """Set the native file-window visibility through its QML property."""

        setter = getattr(self._window, "setProperty", None)
        if not callable(setter):
            return False
        try:
            setter("presentationVisible", bool(visible))
        except Exception:
            return False
        return True

    @Slot()
    def toggle_window(self) -> None:
        if self._window.isVisible():
            self.hide_window()
        else:
            self.show_window()

    def _handle_hotkey(self, action: str) -> None:
        normalized = str(action)
        visibility_allowed = self._visibility_hotkey_allowed
        if normalized == HotkeyAction.VISIBILITY.value:
            if visibility_allowed is not None and not visibility_allowed():
                return
            self.toggle_window()
        self.hotkeyTriggered.emit(normalized)

    def _request_activation(self) -> None:
        """Queue a primary-window activation on Qt's GUI thread."""

        self.activationRequested.emit()

    def _connect_hotkey_restart(self) -> None:
        if self._hotkeys is None:
            return
        restarted = getattr(self._hotkeys, "restarted", None)
        connect = getattr(restarted, "connect", None)
        if callable(connect):
            connect(self._handle_hotkeys_restarted)

    def _handle_hotkeys_restarted(self) -> None:
        """Restore shell resources after a failed startup is corrected."""

        if self._started or not self._instance_guard.is_primary:
            return

        self._hotkeys_started = True
        self._started = True
        self.started.emit()


class _NativeMessage(ctypes.Structure):
    """Prefix-compatible Windows MSG structure for native event decoding."""

    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint32),
        ("w_param", ctypes.c_size_t),
        ("l_param", ctypes.c_ssize_t),
        ("time", ctypes.c_uint32),
        ("point_x", ctypes.c_int32),
        ("point_y", ctypes.c_int32),
        ("private", ctypes.c_uint32),
    ]


def decode_windows_hotkey_message(event_type: Any, message: Any) -> int | None:
    """Decode a Qt Windows native message into a RegisterHotKey ID."""

    if _event_type_name(event_type) not in _WINDOWS_NATIVE_EVENT_TYPES:
        return None
    if sys.platform != "win32":
        return None
    try:
        native_message = _NativeMessage.from_address(int(message))
    except (TypeError, ValueError, OSError):
        return None
    if int(native_message.message) != WM_HOTKEY:
        return None
    return int(native_message.w_param)


def _event_type_name(event_type: Any) -> str:
    if isinstance(event_type, bytes):
        return event_type.decode(errors="replace")
    try:
        return bytes(event_type).decode(errors="replace")
    except (TypeError, ValueError):
        return str(event_type)


def _load_user32() -> Any:
    if sys.platform != "win32":
        raise HotkeyPlatformError(
            "WindowsGlobalHotkeyBackend requires a Windows user32 seam"
        )
    return ctypes.windll.user32


__all__ = [
    "ACTIVATION_EVENT_NAME",
    "DEFAULT_INSTANCE_NAME",
    "GlobalHotkeyBackend",
    "HotkeyPlatformError",
    "NativeEventTarget",
    "QtShell",
    "QtShellError",
    "QtSingleInstanceGuard",
    "WindowsGlobalHotkeyBackend",
    "WindowsHotkeyEventFilter",
    "WindowTarget",
    "decode_windows_hotkey_message",
]
