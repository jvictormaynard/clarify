"""Personal-host WebRTC owner. Account sessions authorize signaling only."""

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from queue import Empty, SimpleQueue
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from cloud_defaults import DEFAULT_CLOUD_URL
from connect.webrtc.account import NoRedirect
from connect.webrtc.bridge import ComputerBridge


# The production signaling service. The iPhone app uses the same URL
# (ClarifyWebRTCSignalURL in mobile/app.json); a contract test keeps them equal.
DEFAULT_SIGNAL_URL = "https://clarify-signaling-production.up.railway.app/signal"

# An idle computer can wait 8 seconds for one signaling reply. These limits, in
# seconds, must be longer, or a healthy idle computer would look offline.
BINDING_FRESHNESS = 12
STATUS_FRESHNESS = 15


def configuration(account):
    # The official deployment has a dedicated signaling service. Private
    # deployments can opt in by serving /signal on their account origin.
    origin = account.snapshot()["endpoint"] if account is not None else ""
    default = DEFAULT_SIGNAL_URL if origin == DEFAULT_CLOUD_URL else ""
    url = os.environ.get("CLARIFY_WEBRTC_SIGNAL_URL", default)
    if not url:
        return None
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path != "/signal"
    ):
        raise ValueError("Invalid WebRTC configuration")
    if url == default or url == origin + "/signal":
        return url
    return None


class ComputerWebRTC:
    def __init__(self, account):
        self.account = account
        self.lock = threading.RLock()
        self.events = SimpleQueue()
        self.on_event = None
        self.workers = ThreadPoolExecutor(8, thread_name_prefix="ComputerRTC")
        self.controls = ThreadPoolExecutor(2, thread_name_prefix="ComputerRTCCancel")
        # Epochs with a lookup that waits for a phone, at most one for each. The
        # lookup has its own daemon thread: it must not use a worker that an
        # active request needs, and a restart or quit must not wait for it.
        self.lookups = set()
        self.slots = threading.BoundedSemaphore(32)
        self.control_slots = threading.BoundedSemaphore(8)
        self.retired = set()
        self.last_signal = 0.0
        self.host = None
        self.bridges = {}
        self.config = None
        self.connected = False
        self.epoch = 0
        self.recognition_factory = None
        self.failed = False

    def _post(self, message):
        self.events.put(message)
        notify = self.on_event
        if notify is not None:
            notify()

    def status(self):
        """One word for Settings: how a phone reaches this computer off the LAN.

        ready: signaling is live, so a signed-in phone connects from anywhere.
        sign_in: no account session, so only the local network works.
        connecting, failed, disabled: internet access is not available yet.
        """
        try:
            url = configuration(self.account)
        except ValueError:
            url = None
        if not url:
            return "disabled"
        if self.account is None or not self.account.signed_in:
            return "sign_in"
        with self.lock:
            if self.failed:
                return "failed"
            if (
                self.config
                and self.connected
                and time.monotonic() - self.last_signal <= STATUS_FRESHNESS
            ):
                return "ready"
            return "connecting"

    def start(self, host):
        if self.account is None:
            return
        stamp = self.account.context_stamp()
        url = configuration(self.account)
        if not url or not self.account.signed_in:
            return
        with self.lock:
            identity = json.loads(host.secret_store.get("clarify_computer"))
            jwk = identity.get("webrtc_private_jwk")
            if jwk is None:
                from cryptography.hazmat.primitives.asymmetric import ec

                key = ec.generate_private_key(ec.SECP256R1()).private_numbers()

                def encode(n):
                    return (
                        base64.urlsafe_b64encode(n.to_bytes(32, "big"))
                        .decode()
                        .rstrip("=")
                    )

                jwk = dict(
                    kty="EC",
                    crv="P-256",
                    x=encode(key.public_numbers.x),
                    y=encode(key.public_numbers.y),
                    d=encode(key.private_value),
                    ext=True,
                )
                identity["webrtc_private_jwk"] = jwk
                encoded = json.dumps(identity)
                host.secret_store.set("clarify_computer", encoded)
                if host.secret_store.get("clarify_computer") != encoded:
                    raise ValueError("Host key was not persisted")
            self.host = host
            self.config = dict(host=identity["computer_id"], privateJwk=jwk)
            self.url = url
            self.stamp = stamp
            self.signal(
                "enroll", {"public_key": {k: jwk[k] for k in ("kty", "crv", "x", "y")}}
            )
            self._post({"event": "computer-webrtc-config", "config": self.config})

    def signal(self, action, fields):
        if action not in {"enroll", "pending", "poll", "turn", "answer", "close"}:
            raise ValueError("Invalid signaling action")
        with self.lock, self.account.snapshot_guard():
            if (
                not self.config
                or not self.account.signed_in
                or self.account.context_stamp() != self.stamp
            ):
                raise ValueError("Account changed")
            epoch, stamp = self.epoch, self.stamp
            token = self.account.secrets.get("clarify_account")
            url, host = self.url, self.config["host"]
        request = Request(
            url,
            data=json.dumps({**fields, "action": action, "host": host}).encode(),
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
        )
        with build_opener(NoRedirect()).open(request, timeout=10) as response:
            raw = response.read(131073)
            if response.status != 200 or len(raw) > 131072:
                raise ValueError("Signaling rejected")
            with self.lock:
                # A late reply does not show that the current session is live.
                if epoch == self.epoch and self.account.context_stamp() == stamp:
                    self.last_signal = time.monotonic()
            return json.loads(raw)

    def binding(self):
        with self.lock:
            if (
                not self.config
                or not self.connected
                or time.monotonic() - self.last_signal > BINDING_FRESHNESS
                or not self.account.signed_in
                or self.account.context_stamp() != self.stamp
            ):
                return None
            return {
                "signal_url": self.url,
                "public_key": {
                    k: self.config["privateJwk"][k] for k in ("kty", "crv", "x", "y")
                },
            }

    def submit(self, message):
        request_id = message.get("requestID")
        if type(request_id) is not int:
            return
        epoch = self.epoch
        kind, value = message.get("kind"), message.get("value")
        request = value.get("request") if isinstance(value, dict) else None
        if kind == "dispatch" and not isinstance(request, dict):
            self._post(
                {
                    "event": "computer-webrtc-reply",
                    "requestID": request_id,
                    "error": "Invalid request",
                }
            )
            return
        cancel = kind == "close-peer" or (
            kind == "dispatch"
            and isinstance(value, dict)
            and (
                request.get("method") == "DELETE"
                or request.get("recognition") == "cancel"
            )
        )
        lookup = (
            kind == "signal"
            and isinstance(value, dict)
            and value.get("action") == "pending"
        )

        slots = self.control_slots if cancel else self.slots
        if (lookup and epoch in self.lookups) or not slots.acquire(False):
            self._post(
                {
                    "event": "computer-webrtc-reply",
                    "requestID": request_id,
                    "error": "Computer connection capacity",
                }
            )
            return

        def run():
            try:
                with self.lock:
                    if epoch != self.epoch or self.host is None:
                        raise ValueError("Host stopped")
                    host = self.host
                if kind == "signal":
                    result = self.signal(value["action"], value.get("fields", {}))
                elif kind == "dispatch":
                    ticket = value["ticket"]
                    if not isinstance(ticket, str) or len(ticket) != 43:
                        raise ValueError("Invalid peer")
                    with self.lock:
                        if ticket in self.retired or len(self.retired) >= 4096:
                            raise ValueError("Peer closed")
                        if ticket not in self.bridges:
                            if len(self.bridges) >= 8:
                                raise ValueError("Peer capacity")
                            recognition = (
                                self.recognition_factory(host, ticket)
                                if self.recognition_factory
                                else None
                            )
                            self.bridges[ticket] = ComputerBridge(
                                host, recognition_handler=recognition
                            )
                        bridge = self.bridges[ticket]
                    result = bridge.request(value["request"])
                elif kind == "close-peer":
                    with self.lock:
                        self.retired.add(value)
                        bridge = self.bridges.pop(value, None)
                    if bridge:
                        bridge.close()
                    result = None
                else:
                    raise ValueError("Invalid private command")
                reply = {"result": result}
            except Exception:
                reply = {"error": "Computer connection unavailable"}
            finally:
                if lookup:
                    self.lookups.discard(epoch)
                slots.release()
            if epoch == self.epoch:
                self._post(
                    {"event": "computer-webrtc-reply", "requestID": request_id, **reply}
                )

        if lookup:
            self.lookups.add(epoch)
            threading.Thread(target=run, name="ComputerRTCLookup", daemon=True).start()
        else:
            (self.controls if cancel else self.workers).submit(run)

    def stop(self):
        with self.lock:
            self.epoch += 1
            self.retired.clear()
            bridges, self.bridges = self.bridges, {}
            self.host = self.config = None
            self.connected = False
            self._post({"event": "computer-webrtc-config", "config": None})
        for bridge in bridges.values():
            bridge.close()

    def shutdown(self):
        self.stop()
        self.workers.shutdown(wait=True)
        self.controls.shutdown(wait=True)

    def drain(self):
        while True:
            try:
                yield self.events.get_nowait()
            except Empty:
                return


class WebRTCHost:
    """Preserve LAN ownership; add a remote peer only after explicit opt-in."""

    def __init__(self, host, remote):
        self.host, self.remote = host, remote
        host.webrtc_binding = remote.binding

    def __getattr__(self, name):
        return getattr(self.host, name)

    def start(self):
        self.host.start()
        self.remote.failed = False
        try:
            self.remote.start(self.host)
        except Exception:
            # A remote setup failure cannot disable the existing LAN route.
            self.remote.stop()
            self.remote.failed = True

    def snapshot(self):
        status = self.host.snapshot()
        status["internet"] = self.remote.status() if status.get("enabled") else ""
        return status

    def stop(self):
        self.remote.stop()
        self.host.stop()

    def create_pairing(self):
        result = self.host.create_pairing()
        binding = self.remote.binding()
        if binding:
            prefix = "clarify://computer?data="
            encoded = result["pairing_url"][len(prefix) :]
            payload = json.loads(
                base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
            )
            payload["webrtc"] = binding
            result["pairing_url"] = prefix + base64.urlsafe_b64encode(
                json.dumps(payload).encode()
            ).decode().rstrip("=")
        return result
