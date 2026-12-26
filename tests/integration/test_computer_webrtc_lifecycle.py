"""Durable enrollment, host key ownership and private-pipe cancellation."""

import base64
import json
import sqlite3
from pathlib import Path
from queue import SimpleQueue
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from clarify.desktop.computer_webrtc import ComputerWebRTC, WebRTCHost
from cloud_defaults import DEFAULT_CLOUD_URL
from connect.webrtc.control import Control, Rejected
from tests.support.computer_host import ComputerHostFixture


class EnrollmentTests(unittest.TestCase):
    def test_restart_retains_enrollment_but_not_tickets_and_revoke_is_durable(self):
        from cryptography.hazmat.primitives.asymmetric import ec

        n = ec.generate_private_key(ec.SECP256R1()).public_key().public_numbers()

        def encode(value):
            return (
                base64.urlsafe_b64encode(value.to_bytes(32, "big")).decode().rstrip("=")
            )

        public = dict(kty="EC", crv="P-256", x=encode(n.x), y=encode(n.y))
        connections = []
        connect = sqlite3.connect

        def tracked_connect(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connections.append(connection)
            return connection

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("sqlite3.connect", side_effect=tracked_connect),
        ):

            def new():
                return Control(
                    lambda bearer: bearer,
                    turn_secret=b"x" * 32,
                    turn_urls=["turn:127.0.0.1:3478"],
                    database=Path(directory) / "hosts.sqlite3",
                )

            def call(control, action, **fields):
                return control.call(
                    "generated-account", dict(action=action, host="pc", **fields)
                )

            try:
                control = new()
                call(control, "enroll", public_key=public)
                ticket = call(control, "create")["ticket"]
                control = new()
                call(control, "enroll", public_key=public)
                with self.assertRaises(Rejected):
                    call(control, "poll", ticket=ticket)
                self.assertEqual(call(control, "create")["public_key"], public)
                call(control, "revoke")
                with self.assertRaises(Rejected):
                    call(new(), "create")
                for connection in connections:
                    with self.assertRaises(sqlite3.ProgrammingError):
                        connection.execute("SELECT 1")
            finally:
                for connection in connections:
                    connection.close()


class LifecycleTests(ComputerHostFixture, unittest.TestCase):
    def test_key_pairing_and_shutdown_cancel_active_private_pipe_work(self):
        _, session = self.pair()
        account = SimpleNamespace(signed_in=True, context_stamp=lambda: (1,))
        remote = ComputerWebRTC(account)
        remote.signal = lambda *_: {"registered": True}
        owner = WebRTCHost(self.host, remote)
        try:
            with patch(
                "clarify.desktop.computer_webrtc.configuration",
                return_value="https://signal.example/signal",
            ):
                owner.start()
                first = json.loads(self.host.secret_store.get("clarify_computer"))[
                    "webrtc_private_jwk"
                ]
                remote.connected = True
                remote.last_signal = time.monotonic()
                qr = owner.create_pairing()["pairing_url"].split("data=")[1]
                payload = json.loads(
                    base64.urlsafe_b64decode(qr + "=" * (-len(qr) % 4))
                )
                self.assertEqual(payload["webrtc"]["public_key"]["x"], first["x"])
                self.assertNotIn("d", payload["webrtc"]["public_key"])
                remote.stop()
                remote.start(self.host)
                self.assertEqual(first, remote.config["privateJwk"])
            self.processor.block = True
            self.processor.release.clear()
            body = self.text()
            remote.submit(
                dict(
                    requestID=1,
                    kind="dispatch",
                    value=dict(
                        ticket="a" * 43,
                        request=dict(
                            method="POST",
                            path="/v1/computer/text",
                            authorization="Bearer " + session["session_token"],
                            body=body,
                        ),
                    ),
                )
            )
            self.assertTrue(self.processor.entered.wait(2))
            # Cancellation uses a separate worker and can pass blocked inference.
            remote.submit(
                dict(
                    requestID=2,
                    kind="dispatch",
                    value=dict(
                        ticket="a" * 43,
                        request=dict(
                            method="DELETE",
                            path="/v1/computer/operations/" + body["operation_id"],
                            authorization="Bearer " + session["session_token"],
                        ),
                    ),
                )
            )
            replies = {}
            deadline = time.monotonic() + 3
            while 2 not in replies and time.monotonic() < deadline:
                replies.update({x.get("requestID"): x for x in remote.drain()})
                threading.Event().wait(0.01)
            self.assertEqual(replies[2]["result"]["status"], 200)
            remote.stop()
            self.processor.release.set()
            self.assertIsNone(remote.binding())
        finally:
            self.processor.release.set()
            remote.stop()
            remote.workers.shutdown(wait=True)
            remote.controls.shutdown(wait=True)

    def test_a_held_lookup_does_not_block_a_restart_or_renew_the_new_session(self):
        stamp = [1]
        account = SimpleNamespace(
            signed_in=True,
            context_stamp=lambda: stamp[0],
            snapshot_guard=threading.RLock,
            secrets=SimpleNamespace(get=lambda _name: "session"),
        )
        remote = ComputerWebRTC(account)
        held = SimpleQueue()

        class Opener:
            def open(self, request, timeout):
                if json.loads(request.data)["action"] == "pending":
                    release = threading.Event()
                    held.put((threading.current_thread(), release))
                    release.wait(5)
                reply = MagicMock(status=200)
                reply.__enter__.return_value = reply
                reply.read.return_value = b'{"tickets": []}'
                return reply

        def lookup(request_id):
            value = {"action": "pending", "fields": {"wait": True}}
            remote.submit(dict(requestID=request_id, kind="signal", value=value))

        def finish(thread, release):
            remote.last_signal = 0.0
            release.set()
            thread.join(5)
            replies = [x for x in remote.drain() if "requestID" in x]
            return remote.last_signal > 0, [x["requestID"] for x in replies]

        with (
            patch(
                "clarify.desktop.computer_webrtc.configuration",
                return_value="https://signal.example/signal",
            ),
            patch("clarify.desktop.computer_webrtc.build_opener", lambda *_: Opener()),
        ):
            try:
                remote.start(self.host)
                lookup(1)
                old = held.get(timeout=2)
                # The interpreter joins every other kind of thread when it exits.
                self.assertTrue(old[0].daemon)
                lookup(2)
                self.assertIn("error", list(remote.drain())[-1])
                remote.stop()
                remote.start(self.host)
                lookup(3)
                current = held.get(timeout=2)
                self.assertEqual(finish(*old), (False, []))
                self.assertEqual(finish(*current), (True, [3]))
                lookup(4)
                changed = held.get(timeout=2)
                stamp[0] = 2
                self.assertFalse(finish(*changed)[0])
            finally:
                remote.shutdown()


class ConfigurationTests(unittest.TestCase):
    def test_internet_access_uses_the_iphone_signal_url_by_default(self):
        from clarify.desktop import computer_webrtc

        account = SimpleNamespace(snapshot=lambda: {"endpoint": DEFAULT_CLOUD_URL})
        app = json.loads(
            (Path(__file__).resolve().parents[2] / "mobile" / "app.json").read_text()
        )
        plist = app["expo"]["ios"]["infoPlist"]
        # Both apps must reach the same signaling service to find each other.
        self.assertEqual(
            computer_webrtc.DEFAULT_SIGNAL_URL, plist["ClarifyWebRTCSignalURL"]
        )
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(
                computer_webrtc.configuration(account),
                computer_webrtc.DEFAULT_SIGNAL_URL,
            )
        with patch.dict("os.environ", {"CLARIFY_WEBRTC_SIGNAL_URL": ""}):
            self.assertIsNone(computer_webrtc.configuration(account))
        with patch.dict(
            "os.environ", {"CLARIFY_WEBRTC_SIGNAL_URL": "http://signal.example/signal"}
        ):
            with self.assertRaises(ValueError):
                computer_webrtc.configuration(account)


class InternetStatusTests(ComputerHostFixture, unittest.TestCase):
    def test_private_account_uses_lan_until_its_own_signal_route_is_configured(self):
        origin = "https://accounts.example"
        account = SimpleNamespace(
            signed_in=True,
            snapshot=lambda: {"endpoint": origin},
            context_stamp=lambda: (1,),
            snapshot_guard=threading.RLock,
            secrets=Mock(),
        )
        account.secrets.get.return_value = "test-session"
        remote = ComputerWebRTC(account)
        self.addCleanup(remote.shutdown)
        owner = WebRTCHost(self.host, remote)
        with (
            patch.dict("os.environ", {}, clear=True) as env,
            patch("clarify.desktop.computer_webrtc.build_opener") as opener,
        ):
            request = opener.return_value.open
            response = request.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b"{}"
            for url in (None, "https://other.example/signal", ""):
                if url is not None:
                    env["CLARIFY_WEBRTC_SIGNAL_URL"] = url
                owner.start()
                try:
                    self.assertTrue(owner.snapshot()["enabled"])
                    self.assertEqual(owner.snapshot()["internet"], "disabled")
                    account.secrets.get.assert_not_called()
                    request.assert_not_called()
                finally:
                    owner.stop()
            env["CLARIFY_WEBRTC_SIGNAL_URL"] = origin + "/signal"
            owner.start()
            try:
                request.assert_called_once()
                sent = request.call_args.args[0]
                self.assertEqual(sent.full_url, origin + "/signal")
                self.assertEqual(
                    sent.get_header("Authorization"), "Bearer test-session"
                )
                account.context_stamp = lambda: (2,)
                with self.assertRaises(ValueError):
                    remote.signal("poll", {})
                request.assert_called_once()
            finally:
                owner.stop()

    def test_status_names_one_connection_state(self):
        account = SimpleNamespace(signed_in=False, context_stamp=lambda: (1,))
        remote = ComputerWebRTC(account)
        remote.signal = lambda *_: {"registered": True}
        owner = WebRTCHost(self.host, remote)
        url = "https://signal.example/signal"
        with patch("clarify.desktop.computer_webrtc.configuration", return_value=url):
            self.assertEqual(remote.status(), "sign_in")
            self.assertEqual(owner.snapshot()["internet"], "sign_in")
            account.signed_in = True
            self.assertEqual(remote.status(), "connecting")
            owner.start()
            try:
                remote.connected = True
                remote.last_signal = time.monotonic()
                self.assertEqual(owner.snapshot()["internet"], "ready")
                # A phone paired before internet access receives the key on
                # its pinned status check, without a new QR code.
                _, session = self.pair()
                status = self.request(
                    "GET", "/v1/computer/status", token=session["session_token"]
                )[1]
                self.assertEqual(status["webrtc"]["signal_url"], url)
                self.assertNotIn("d", status["webrtc"]["public_key"])
                remote.last_signal = time.monotonic() - 60
                self.assertEqual(remote.status(), "connecting")
            finally:
                owner.stop()
            # A failed remote start keeps the local network route.
            remote.start = lambda host: (_ for _ in ()).throw(RuntimeError("down"))
            owner.start()
            try:
                self.assertEqual(owner.snapshot()["internet"], "failed")
                self.assertTrue(owner.snapshot()["enabled"])
            finally:
                owner.stop()
        with patch("clarify.desktop.computer_webrtc.configuration", return_value=None):
            self.assertEqual(remote.status(), "disabled")
