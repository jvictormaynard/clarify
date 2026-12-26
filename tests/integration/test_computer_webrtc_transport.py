"""Transport regressions using the existing fake computer processor."""

import base64
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from tests.support.computer_host import ComputerHostFixture, audio
from connect.webrtc.bridge import ComputerBridge
from connect.webrtc.cloudflare_turn import CloudflareTurn
from connect.webrtc.control import Control, Rejected


class BridgeTests(ComputerHostFixture, unittest.TestCase):
    def test_credentials_replay_audio_and_cancel(self):
        _, session = self.pair()
        bridge = ComputerBridge(self.host)
        auth = "Bearer " + session["session_token"]

        def request(body, token=auth):
            return bridge.request(
                dict(
                    method="POST",
                    path="/v1/computer/text",
                    authorization=token,
                    body=body,
                )
            )

        body = self.text()
        self.assertEqual(request(body, "Bearer invalid")["status"], 401)
        self.assertEqual(request(body)["status"], 200)
        self.assertEqual(request(body)["status"], 200)
        self.assertEqual(len(self.processor.calls), 1)
        op = self.operation()
        self.assertEqual(
            bridge.recognition(auth, "start", op, {"language": "auto"})["status"], 200
        )
        self.assertEqual(
            bridge.recognition(auth, "feed", op, {"sequence": 1, "data": audio()})[
                "status"
            ],
            400,
        )
        self.assertEqual(
            bridge.recognition(auth, "feed", op, {"sequence": 0, "data": audio()})[
                "status"
            ],
            200,
        )
        self.assertEqual(bridge.recognition(auth, "finish", op)["status"], 200)
        self.assertEqual(self.processor.calls[-1][0], base64.b64decode(audio()))
        op = self.operation()
        bridge.recognition(auth, "start", op, {"language": "auto"})
        bridge.recognition(auth, "cancel", op)
        self.assertEqual(bridge.recognition(auth, "finish", op)["status"], 409)
        self.host.revoke_device(session["device_id"])
        self.assertEqual(request(self.text())["status"], 401)
        bridge.close()

    def test_pairing_over_the_peer_needs_the_one_use_qr_token(self):
        # Pairing works away from the computer's network, but the WebRTC
        # ticket alone grants nothing: the QR token is still required once.
        qr = self.pairing()
        bridge = ComputerBridge(self.host)

        def pair(token):
            return bridge.request(
                dict(
                    method="POST",
                    path="/v1/computer/pair",
                    authorization="",
                    body={"pairing_token": token, "device_name": "Remote iPhone"},
                )
            )

        self.assertEqual(pair("x" * 43)["status"], 401)
        qr = self.pairing()
        reply = pair(qr["pairing_token"])
        self.assertEqual(reply["status"], 200)
        self.assertEqual(reply["body"]["computer_id"], qr["computer_id"])
        self.assertEqual(pair(qr["pairing_token"])["status"], 401)
        remote = bridge.request(
            dict(
                method="POST",
                path="/v1/computer/remote",
                authorization="Bearer " + reply["body"]["session_token"],
                body={},
            )
        )
        self.assertEqual(remote["status"], 403)
        bridge.close()


class ControlTests(unittest.TestCase):
    def test_cloudflare_grant_is_scoped_and_reused_by_both_peers(self):
        control = Control(
            lambda token: token, turn_issuer=CloudflareTurn("key", "token")
        )
        control.hosts["a", "pc"] = {}

        def call(action, token="a", **fields):
            return control.call(token, dict(action=action, host="pc", **fields))

        ticket = call("create")["ticket"]
        stun = {"urls": ["stun:stun.cloudflare.com:3478"]}
        turn = {
            "urls": [
                "turn:turn.cloudflare.com:3478?transport=udp",
                "turns:turn.cloudflare.com:443?transport=tcp",
            ],
            "username": "username",
            "credential": "credential",
        }
        with patch("connect.webrtc.cloudflare_turn.build_opener") as build:
            opener = build.return_value
            reply = opener.open.return_value.__enter__.return_value
            reply.status = 201
            provider_turn = {
                **turn,
                "urls": [*turn["urls"], "turn:turn.cloudflare.com:443?transport=udp"],
            }
            reply.read.return_value = json.dumps(
                {"iceServers": [stun, provider_turn]}
            ).encode()
            with self.assertRaises(Rejected):
                call("turn", token="b", ticket=ticket)
            opener.open.assert_not_called()
            grant = call("turn", ticket=ticket)
            self.assertEqual(grant["iceServers"], [stun, turn])
            self.assertEqual(call("turn", ticket=ticket), grant)
            opener.open.assert_called_once()
            request = opener.open.call_args.args[0]
            self.assertEqual(request.get_header("Authorization"), "Bearer token")
            self.assertEqual(request.get_header("User-agent"), "Clarify-Signaling/1.0")
            self.assertEqual(json.loads(request.data), {"ttl": 900})
            second_ticket = call("create")["ticket"]

            def revoke_during_issuance(*_args, **_kwargs):
                call("revoke")
                return reply

            opener.open.return_value.__enter__.side_effect = revoke_during_issuance
            with self.assertRaisesRegex(Rejected, "invalid_ticket"):
                call("turn", ticket=second_ticket)
            with self.assertRaises(Rejected):
                call("turn", ticket=ticket)

    def test_account_host_binding_expiry_and_revocation(self):
        now = [1000]

        def account(token):
            if token not in ("a", "b"):
                raise Rejected("unauthorized")
            return token

        c = Control(
            account,
            turn_secret=b"x" * 32,
            turn_urls=["turn:127.0.0.1:3478"],
            clock=lambda: now[0],
        )

        def call(action, token="a", **fields):
            return c.call(token, dict(action=action, host="pc", **fields))

        from cryptography.hazmat.primitives.asymmetric import ec

        numbers = ec.generate_private_key(ec.SECP256R1()).public_key().public_numbers()
        key = {
            "kty": "EC",
            "crv": "P-256",
            **{
                name: base64.urlsafe_b64encode(
                    getattr(numbers, name).to_bytes(32, "big")
                )
                .decode()
                .rstrip("=")
                for name in ("x", "y")
            },
        }
        call("enroll", public_key=key)
        ticket = call("create")["ticket"]
        with self.assertRaises(Rejected):
            call("poll", token="b", ticket=ticket)
        with self.assertRaises(Rejected):
            call("poll", token="bad", ticket=ticket)
        self.assertEqual(call("turn", ticket=ticket)["expires"], 1900)
        call("offer", ticket=ticket, payload={"sdp": "offer"})
        with self.assertRaises(Rejected):
            call("offer", ticket=ticket, payload={})
        now[0] = 1121
        with self.assertRaises(Rejected):
            call("poll", ticket=ticket)
        ticket = call("create")["ticket"]
        call("offer", ticket=ticket, payload={"sdp": "offer"})
        call("answer", ticket=ticket, payload={"sdp": "answer"})
        # An authenticated session outlives the short setup ticket, including
        # a five-minute recording. Idle or revoked sessions still expire.
        for _ in range(11):
            now[0] += 60
            self.assertEqual(call("poll", ticket=ticket)["expires"], now[0] + 90)
        now[0] += 91
        with self.assertRaises(Rejected):
            call("poll", ticket=ticket)
        ticket = call("create")["ticket"]
        call("revoke")
        with self.assertRaises(Rejected):
            call("turn", ticket=ticket)

    def test_waiting_peers_receive_an_offer_and_answer_without_a_poll_delay(self):
        c = Control(
            lambda token: token,
            turn_secret=b"x" * 32,
            turn_urls=["turn:127.0.0.1:3478"],
        )
        c.hosts["a", "pc"] = {}

        def call(action, **fields):
            return c.call("a", dict(action=action, host="pc", **fields))

        opened = call("create", turn=True)
        ticket = opened["ticket"]
        self.assertEqual(
            opened["iceServers"], call("turn", ticket=ticket)["iceServers"]
        )
        self.assertNotIn("iceServers", call("create"))
        with (
            patch("connect.webrtc.control.LONG_POLL", 30),
            ThreadPoolExecutor(2) as pool,
        ):
            lookup = pool.submit(call, "pending", wait=True)
            answer = pool.submit(call, "poll", ticket=ticket, wait=True)
            call("offer", ticket=ticket, payload={"sdp": "offer"})
            self.assertEqual(lookup.result(5), {"tickets": [ticket]})
            self.assertFalse(answer.done())
            call("answer", ticket=ticket, payload={"sdp": "answer"})
            self.assertEqual(answer.result(5)["answer"], {"sdp": "answer"})
            # A wait must not outlive the authority that it started with.
            for end in ("close", "revoke"):
                ticket = call("create")["ticket"]
                waiting = pool.submit(call, "poll", ticket=ticket, wait=True)
                call(end, ticket=ticket)
                with self.assertRaises(Rejected):
                    waiting.result(5)

    def test_an_idle_hold_is_bounded_and_includes_the_account_validation(self):
        now, validation = [0.0], [3.0]

        def account(token):
            now[0] += validation[0]
            return token

        c = Control(account, turn_secret=b"x" * 32, turn_urls=[])
        c.hosts["a", "pc"] = {}

        def held(**fields):
            with (
                patch("connect.webrtc.control.time.monotonic", lambda: now[0]),
                patch.object(c.changed, "wait_for") as wait_for,
            ):
                c.call("a", dict(action="pending", host="pc", wait=True, **fields))
            return wait_for.call_args.args[1]

        self.assertEqual([held(hold=8), held(hold=10**400)], [5, 5])
        invalid = [True, "8", None, float("nan"), float("inf"), float("-inf")]
        self.assertEqual([held(hold=value) for value in invalid], [2] * 6)
        self.assertEqual([held(), held(hold=-1)], [2, 2])
        validation[0] = 7.0
        self.assertEqual(held(hold=8), 2)


class InjectedAdapterTests(unittest.TestCase):
    def test_live_frames_cancel_and_final_are_not_reinferred(self):
        import threading
        from types import SimpleNamespace
        from unittest.mock import Mock
        from connect.webrtc.live import LiveRecognition

        engine = Mock()
        session = engine.open_live_session.return_value
        session.finish.return_value = SimpleNamespace(text="Final.", final=True)
        event = threading.Event()
        adapter = LiveRecognition(
            engine, "pt-BR", admitted=True, cancel_event=event, on_partial=Mock()
        )
        adapter.feed(0, b"\0\0" * 1280)
        with self.assertRaises(ValueError):
            adapter.feed(2, b"\0\0")
        first = adapter.finish()
        self.assertIs(first, adapter.finish())
        session.finish.assert_called_once_with(timeout=30, cancel_event=event)
        adapter.cancel()
        with self.assertRaises(ValueError):
            adapter.finish()
        session.cancel.assert_called_once()

    def test_account_validation_uses_existing_read_only_endpoint(self):
        import json
        from unittest.mock import patch, MagicMock
        from uuid import uuid4
        from connect.webrtc.account import AccountValidator

        identity = str(uuid4())
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = json.dumps({"id": identity}).encode()
        with patch("connect.webrtc.account.build_opener") as opener:
            opener.return_value.open.return_value = response
            validator = AccountValidator("https://account.example")
            self.assertEqual(
                validator("Bearer test-session"), "https://account.example/" + identity
            )
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://account.example/v1/account")
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(request.get_header("X-session-token"), "test-session")
            with self.assertRaises(Rejected):
                validator("Bearer invalid\nheader")
            allowed = AccountValidator("https://account.example", [identity])
            self.assertEqual(
                allowed("Bearer test-session"), "https://account.example/" + identity
            )
            other = AccountValidator("https://account.example", [str(uuid4())])
            with self.assertRaisesRegex(Rejected, "unauthorized"):
                other("Bearer test-session")
            response.status = 401
            with self.assertRaises(Rejected):
                validator("Bearer expired")
        with self.assertRaises(ValueError):
            AccountValidator("http://account.example")


if __name__ == "__main__":
    unittest.main()
