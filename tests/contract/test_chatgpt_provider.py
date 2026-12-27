"""ChatGPT plan contracts with synthetic tokens and offline HTTP streams."""

import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
import urllib3

from provider_http import (
    CancellationToken,
    InvalidResponseError,
    InvalidModelError,
    NetworkError,
    ProviderCancelledError,
    ProviderTimeoutError,
    ProviderHttpClient,
    QuotaError,
    _http_error,
)
from provider_registry import build_provider_registry
from provider_types import (
    ProviderCapability,
    ProviderConfigurationError,
    ProviderConnection,
    TranslationRequest,
    TranscriptionResult,
    UnsupportedCapabilityError,
)
from repositories import AppConfig, LocalConfigRepository
from tests.support.secret_store import MemorySecretStore
from workflow_config import (
    WorkflowConfigurationError,
    WorkflowRoute,
    validate_workflow_route,
)
from workflow_provider import WorkflowProviderService
from workflows import RecordingSnapshot


from tests.support.chatgpt_provider import (
    Session,
    Response,
    Http,
    completed,
    item_done,
    ChatGPTProviderFixture,
)


class ChatGPTProviderTests(ChatGPTProviderFixture, unittest.TestCase):
    def test_real_http_policy_bounds_chatgpt_json_before_classification(self):
        for mode, status, method, expected, limit in (
            ("size", 401, "POST", InvalidResponseError, 17),
            ("deadline", 429, "POST", ProviderTimeoutError, 3),
            ("cancel", 503, "POST", ProviderCancelledError, 1),
            ("size", 200, "GET", InvalidResponseError, 17),
            ("cancel", 503, "GET", ProviderCancelledError, 1),
        ):
            with self.subTest(mode=mode, status=status, method=method):
                token, now = CancellationToken(), [0.0]

                def on_byte():
                    if mode == "cancel":
                        token.cancel()
                    if mode == "deadline":
                        now[0] += 1

                response = self.streaming_http_response(
                    b"x" * 40, status=status, on_byte=on_byte
                )
                sender = Mock(return_value=response)
                client = ProviderHttpClient(
                    session=SimpleNamespace(post=sender, get=sender)
                )
                with (
                    patch("provider_http.MAX_CHATGPT_JSON_BYTES", 16, create=True),
                    patch("provider_http.MAX_CHATGPT_JSON_SECONDS", 2, create=True),
                    patch("provider_http.time.monotonic", side_effect=lambda: now[0]),
                    self.assertRaises(expected),
                ):
                    client.request(
                        method,
                        self.connection.base_url,
                        provider="chatgpt",
                        operation="text_generation"
                        if method == "POST"
                        else "model_discovery",
                        stream=method == "POST",
                        cancel_token=token,
                    )
                self.assertLessEqual(response.consumed, limit)
                self.assertTrue(response.closed)
                self.assertEqual(response.close_count, 1)
                self.assertEqual(sender.call_count, 1)

    def test_bounded_http_json_keeps_error_metadata_and_leaves_sse_unread(self):
        body = json.dumps(
            {"error": {"code": "subscription_sharing_invalid_user"}}
        ).encode()
        response = self.streaming_http_response(body)
        client = ProviderHttpClient(
            session=SimpleNamespace(post=Mock(return_value=response))
        )
        with self.assertRaises(Exception) as caught:
            client.request(
                "POST",
                self.connection.base_url,
                provider="chatgpt",
                operation="text_generation",
                stream=True,
            )
        self.assertEqual(caught.exception.code, "chatgpt_identity")
        self.assertEqual(caught.exception.request_id, "synthetic-request")
        self.assertEqual(caught.exception.status_code, 401)
        self.assertEqual(response.consumed, len(body))
        self.assertTrue(response.closed)
        self.assertEqual(response.close_count, 1)

        payload = {"models": [{"slug": "model", "visibility": "list"}]}
        body = json.dumps(payload).encode()
        response = self.streaming_http_response(body, status=200)
        sender = Mock(return_value=response)
        client = ProviderHttpClient(session=SimpleNamespace(get=sender))
        result = client.request(
            "GET",
            self.connection.base_url,
            provider="chatgpt",
            operation="model_discovery",
        )
        self.assertTrue(sender.call_args.kwargs["stream"])
        self.assertEqual(
            client.json(result, provider="chatgpt", operation="model_discovery"),
            payload,
        )
        self.assertEqual(response.consumed, len(body))
        self.assertFalse(response.closed)
        response.close()

        response = self.streaming_http_response(b"data: pending\n\n", status=200)
        client = ProviderHttpClient(
            session=SimpleNamespace(post=Mock(return_value=response))
        )
        self.assertIs(
            client.request(
                "POST",
                self.connection.base_url,
                provider="chatgpt",
                operation="text_generation",
                stream=True,
            ),
            response,
        )
        self.assertEqual(response.consumed, 0)
        self.assertFalse(response.closed)

    def test_previous_account_model_is_rejected_before_inference(self):
        for account_id in ("previous-account", ""):
            with self.subTest(account_id=account_id):
                adapter, http = self.adapter(Response([completed("wrong account")]))
                connection = SimpleNamespace(
                    base_url=self.connection.base_url, api_key="", account_id=account_id
                )
                with self.assertRaises(InvalidModelError):
                    adapter.rewrite(self.rewrite, connection)
                self.assertFalse(http.calls)

    def test_unterminated_stream_checks_limits_during_read(self):
        class DripResponse(Response):
            def __init__(self, on_chunk=None):
                super().__init__()
                self.consumed = 0
                self.on_chunk = on_chunk

            def chunks(self):
                for _ in range(40):
                    self.consumed += 1
                    if self.on_chunk:
                        self.on_chunk()
                    yield b"x"

            def iter_lines(self, **kwargs):
                yield b"".join(self.chunks())

            def iter_content(self, chunk_size):
                yield from self.chunks()

        for mode, expected, limit in (
            ("size", InvalidResponseError, 17),
            ("deadline", ProviderTimeoutError, 2),
            ("cancel", ProviderCancelledError, 1),
        ):
            with self.subTest(mode=mode):
                token = CancellationToken()
                now = [0.0]

                def on_chunk():
                    if mode == "cancel":
                        token.cancel()
                    if mode == "deadline":
                        now[0] += 70.0

                response = DripResponse(on_chunk)
                adapter, _ = self.adapter(response)
                with (
                    patch("chatgpt_provider.MAX_EVENT_BYTES", 16),
                    patch(
                        "chatgpt_provider.time.monotonic", side_effect=lambda: now[0]
                    ),
                    self.assertRaises(expected),
                ):
                    adapter.rewrite(self.rewrite, self.connection, token)
                self.assertLessEqual(response.consumed, limit)
                self.assertTrue(response.closed)

    def test_registered_only_for_text_and_model_discovery(self):
        metadata = build_provider_registry().describe("chatgpt")
        self.assertEqual(metadata.authentication, "oauth")
        self.assertEqual(
            metadata.capabilities,
            frozenset(
                {
                    ProviderCapability.TEXT_GENERATION,
                    ProviderCapability.MODEL_DISCOVERY,
                }
            ),
        )

    def test_catalog_uses_visible_slugs_and_server_order_with_display_names(self):
        adapter, http = self.adapter(
            Response(
                payload={
                    "models": [
                        {
                            "slug": "second-model",
                            "display_name": "Second model",
                            "visibility": "list",
                        },
                        {
                            "slug": "hidden",
                            "display_name": "Hidden",
                            "visibility": "hide",
                        },
                        {
                            "slug": "first-model",
                            "display_name": "First model",
                            "visibility": "list",
                        },
                    ]
                }
            )
        )
        catalog = adapter.discover_models(self.connection)
        self.assertEqual(catalog.text_models, ("second-model", "first-model"))
        self.assertEqual(catalog.audio_models, ())
        self.assertEqual(catalog.display_names["first-model"], "First model")
        method, url, kwargs = http.calls[0]
        self.assertEqual((method, url), ("GET", "https://api.openai.com/v1/models"))
        self.assertEqual(
            kwargs["headers"]["Authorization"], "Bearer synthetic-oauth-token"
        )
        self.assertFalse(kwargs["allow_redirects"])

    def test_rewrite_uses_supported_responses_body_and_completed_output(self):
        response = Response(
            [
                {"type": "response.output_text.delta", "delta": "Edited "},
                {"type": "response.output_text.delta", "delta": "source."},
                completed("Edited source."),
            ]
        )
        adapter, http = self.adapter(response)
        result = adapter.rewrite(self.rewrite, self.connection)
        self.assertEqual(
            (result.text, result.provider_id), ("Edited source.", "chatgpt")
        )
        method, url, kwargs = http.calls[0]
        self.assertEqual((method, url), ("POST", "https://api.openai.com/v1/responses"))
        self.assertEqual(
            kwargs["json"],
            {
                "model": "available-model",
                "instructions": "Keep all facts.",
                "input": [{"role": "user", "content": "source"}],
                "store": False,
                "stream": True,
            },
        )
        self.assertTrue(kwargs["stream"])
        self.assertFalse(kwargs["safe_to_retry"])
        self.assertFalse(kwargs["allow_redirects"])
        self.assertTrue(response.closed)

    def test_stream_reports_each_text_delta_and_returns_the_completed_text(self):
        response = Response(
            [
                {"type": "response.output_text.delta", "delta": "Edited "},
                {"type": "response.output_text.delta", "delta": "source."},
                completed("Edited source."),
            ]
        )
        adapter, _http = self.adapter(response)
        pieces = []
        result = adapter.stream_text(self.rewrite, self.connection, pieces.append)
        self.assertEqual(pieces, ["Edited ", "source."])
        self.assertEqual(result.text, "Edited source.")
        self.assertTrue(response.closed)

    def test_stream_batches_available_bytes_without_waiting_for_the_full_body(self):
        first = b'data: {"type":"response.output_text.delta","delta":"Hi"}\n\n'
        last = b"data: " + json.dumps(completed("Final.")).encode() + b"\n\n"
        limit = len(first) + len(last)
        tail = b"\xff\n"
        end = b"0\r\n\r\n"

        def chunk(data):
            return b"%x\r\n" % len(data) + data + b"\r\n"

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.close_connection = True
                self.send_response(200)
                if mode == "length":
                    self.send_header("Content-Length", str(len(start) + len(rest)))
                else:
                    self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(start)
                if received.wait(2):
                    self.wfile.write(rest)

        # A completed event wins over trailing bytes, but a chunk missing
        # its CRLF must fail before its final newline reaches the parser.
        for mode, start, rest in (
            ("length", first, last + tail),
            (
                "chunked",
                b"%x\r\n" % (limit + len(tail)) + first,
                last + tail + b"\r\n" + end,
            ),
            ("truncated", b"%x\r\n" % limit + first, last),
            ("two_chunks", chunk(first), chunk(last) + end),
            ("unknown_version", chunk(first), chunk(last) + end),
        ):
            received = threading.Event()
            pieces = []

            def on_delta(text):
                pieces.append(text)
                received.set()

            with (
                self.subTest(mode=mode),
                TCPServer(("127.0.0.1", 0), Handler) as server,
                ThreadPoolExecutor(max_workers=1) as pool,
                requests.Session() as client,
                patch("chatgpt_provider.MAX_STREAM_BYTES", limit),
            ):
                client.trust_env = False
                server.timeout = 3
                pool.submit(server.handle_request)
                url = f"http://127.0.0.1:{server.server_address[1]}/"
                response = client.get(
                    url, stream=True, timeout=3, allow_redirects=False
                )
                adapter, _ = self.adapter(response)
                reader = response.raw._fp.fp
                version = (
                    "unknown" if mode == "unknown_version" else urllib3.__version__
                )
                with (
                    patch.object(urllib3, "__version__", version),
                    patch.object(reader, "read", wraps=reader.read) as read,
                    patch.object(reader, "read1", wraps=reader.read1) as read1,
                    patch.object(reader, "peek", wraps=reader.peek) as peek,
                ):
                    if mode == "truncated":
                        with self.assertRaises(NetworkError):
                            adapter.stream_text(self.rewrite, self.connection, on_delta)
                    else:
                        result = adapter.stream_text(
                            self.rewrite, self.connection, on_delta
                        )
                        self.assertEqual(result.text, "Final.")
                self.assertTrue(response.raw.closed)
                self.assertEqual(pieces, ["Hi"])
                if mode == "unknown_version":
                    peek.assert_not_called()
                    read1.assert_not_called()
                else:
                    self.assertLess(read.call_count + read1.call_count, limit // 4)

    def test_catalog_advertises_only_supported_chatgpt_speed_choices(self):
        adapter, _ = self.adapter(
            Response(
                payload={
                    "models": [
                        {
                            "slug": "available-model",
                            "visibility": "list",
                            "service_tiers": [
                                {"id": "ultrafast"},
                                {"id": "priority"},
                                {"id": "ultrafast"},
                                {"id": "slow"},
                                {"id": []},
                                None,
                            ],
                        },
                        {
                            "slug": "no-tiers",
                            "visibility": "list",
                            "service_tiers": "priority",
                        },
                        {
                            "slug": "hidden",
                            "visibility": "hidden",
                            "service_tiers": [{"id": "priority"}],
                        },
                    ]
                }
            )
        )
        self.assertEqual(
            adapter.discover_models(self.connection).service_tiers,
            {
                "available-model": ("priority", "ultrafast"),
            },
        )

    def test_completed_stream_uses_finalized_items_when_terminal_output_is_empty(self):
        for snapshot in (
            {"status": "completed", "output": []},
            {"status": "completed"},
        ):
            with self.subTest(snapshot=snapshot):
                response = Response(
                    [
                        {"type": "response.output_text.delta", "delta": "partial text"},
                        {
                            "type": "response.output_text.done",
                            "text": "Olá. Use 42 unidades.",
                        },
                        item_done("Olá. Use 42 unidades."),
                        {"type": "response.completed", "response": snapshot},
                    ]
                )
                adapter, http = self.adapter(response)
                self.assertEqual(
                    adapter.rewrite(self.rewrite, self.connection).text,
                    "Olá. Use 42 unidades.",
                )
                self.assertTrue(response.closed)
                self.assertEqual(len(http.calls), 1)

    def test_streamed_items_preserve_order_spaces_and_do_not_override_final_snapshot(
        self,
    ):
        events = [item_done("world", 2), item_done("Hello ", 1), item_done("Hello ", 1)]
        for terminal, expected in (
            (
                {
                    "type": "response.completed",
                    "response": {"status": "completed", "output": []},
                },
                "Hello world",
            ),
            (completed("Authoritative final text."), "Authoritative final text."),
        ):
            with self.subTest(expected=expected):
                adapter, _ = self.adapter(Response([*events, terminal]))
                self.assertEqual(
                    adapter.rewrite(self.rewrite, self.connection).text, expected
                )

    def test_finalized_items_require_successful_terminal_completion(self):
        for terminal in (
            None,
            {"type": "response.incomplete"},
            {
                "type": "response.completed",
                "response": {"status": "failed", "output": []},
            },
            {
                "type": "response.completed",
                "response": {"status": "completed", "output": "malformed"},
            },
            {
                "type": "response.completed",
                "response": {
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "refusal", "refusal": "declined"}],
                        }
                    ],
                },
            },
        ):
            with self.subTest(terminal=terminal):
                events = [item_done("must not escape")]
                if terminal is not None:
                    events.append(terminal)
                response = Response(events)
                adapter, _ = self.adapter(response)
                with self.assertRaises(InvalidResponseError):
                    adapter.rewrite(self.rewrite, self.connection)
                self.assertTrue(response.closed)
        adapter, _ = self.adapter(
            Response(
                [
                    item_done("must not escape"),
                    {
                        "type": "response.failed",
                        "response": {
                            "error": {
                                "code": "subscription_sharing_usage_limit_exceeded"
                            }
                        },
                    },
                ]
            )
        )
        with self.assertRaises(QuotaError):
            adapter.rewrite(self.rewrite, self.connection)

    def test_finalized_items_reject_conflicting_or_malformed_completion(self):
        for events in (
            [item_done("one"), item_done("different")],
            [item_done("one", "invalid-index")],
            [
                {
                    **item_done("one"),
                    "item": {**item_done("one")["item"], "status": "incomplete"},
                }
            ],
        ):
            response = Response(
                [
                    *events,
                    {
                        "type": "response.completed",
                        "response": {"status": "completed", "output": []},
                    },
                ]
            )
            adapter, _ = self.adapter(response)
            with self.assertRaises(InvalidResponseError):
                adapter.rewrite(self.rewrite, self.connection)
            self.assertTrue(response.closed)

    def test_finalized_items_revalidate_session_and_cancellation_before_publication(
        self,
    ):
        for change_session in (False, True):
            with self.subTest(change_session=change_session):
                session, token = Session(), CancellationToken()

                def interrupt(event):
                    if event["type"] == "response.completed":
                        if change_session:
                            session.generation += 1
                        else:
                            token.cancel()

                response = Response(
                    [
                        item_done("stale"),
                        {
                            "type": "response.completed",
                            "response": {"status": "completed", "output": []},
                        },
                    ],
                    before_event=interrupt,
                )
                adapter, _ = self.adapter(response, session=session)
                with self.assertRaises(ProviderCancelledError):
                    adapter.rewrite(self.rewrite, self.connection, token)
                self.assertTrue(response.closed)

    def test_translation_preserves_target_and_uses_same_text_boundary(self):
        adapter, _ = self.adapter(Response([completed("Olá.")]))
        result = adapter.translate(
            TranslationRequest(
                "Hello.", "available-model", "pt", "Translate to Portuguese.", "Hello."
            ),
            self.connection,
        )
        self.assertEqual((result.text, result.target_language), ("Olá.", "pt"))

    def test_truncated_incomplete_or_refused_stream_never_returns_partial_text(self):
        for terminal in (None, {"type": "response.incomplete"}, completed("")):
            with self.subTest(terminal=terminal):
                events = [{"type": "response.output_text.delta", "delta": "partial"}]
                if terminal:
                    events.append(terminal)
                response = Response(events)
                adapter, _ = self.adapter(response)
                with self.assertRaises(InvalidResponseError):
                    adapter.rewrite(self.rewrite, self.connection)
                self.assertTrue(response.closed)

    def test_usage_limit_after_first_delta_is_a_terminal_quota_error(self):
        response = Response(
            [
                {"type": "response.output_text.delta", "delta": "partial"},
                {
                    "type": "response.failed",
                    "response": {
                        "error": {
                            "code": "subscription_sharing_usage_limit_exceeded",
                            "message": "private content",
                        }
                    },
                },
            ]
        )
        adapter, http = self.adapter(response)
        with self.assertRaises(QuotaError) as caught:
            adapter.rewrite(self.rewrite, self.connection)
        self.assertEqual(caught.exception.code, "chatgpt_plan_limit")
        self.assertEqual(
            caught.exception.response_code, "subscription_sharing_usage_limit_exceeded"
        )
        self.assertNotIn("private content", str(caught.exception))
        self.assertTrue(response.closed)
        self.assertEqual(len(http.calls), 1)

    def test_http_admission_preserves_machine_code_and_request_id_without_content(self):
        response = Response(
            payload={
                "error": {
                    "code": "subscription_sharing_usage_limit_exceeded",
                    "message": "private source",
                }
            }
        )
        response.status_code = 429
        error = _http_error(response, "chatgpt", "text_generation", "operation-id")
        self.assertIsInstance(error, QuotaError)
        self.assertEqual(error.request_id, "synthetic-request")
        self.assertEqual(
            error.response_code, "subscription_sharing_usage_limit_exceeded"
        )
        self.assertEqual(error.code, "chatgpt_plan_limit")
        self.assertNotIn("private source", str(error))

    def test_freeform_admission_error_is_safe_and_does_not_invent_a_server_code(self):
        response = Response(payload={"detail": "private policy explanation"})
        response.status_code = 403
        error = _http_error(response, "chatgpt", "validation", "operation-id")
        self.assertEqual(error.code, "chatgpt_plan_ineligible")
        self.assertEqual(error.response_code, "")
        self.assertEqual(error.status_code, 403)
        self.assertEqual(error.request_id, "synthetic-request")
        self.assertNotIn("private policy", str(error))

    def test_cancellation_and_account_switch_reject_output_and_close_stream(self):
        for switch in (False, True):
            with self.subTest(switch=switch):
                session, token = Session(), CancellationToken()

                def interrupt(event):
                    if switch:
                        session.generation += 1
                    else:
                        token.cancel()

                response = Response([completed("stale")], before_event=interrupt)
                adapter, _ = self.adapter(response, session=session)
                with self.assertRaises(ProviderCancelledError):
                    adapter.rewrite(self.rewrite, self.connection, token)
                self.assertTrue(response.closed)

    def test_custom_endpoint_cannot_receive_oauth_token(self):
        adapter, http = self.adapter()
        with self.assertRaises(ProviderConfigurationError):
            adapter.rewrite(
                self.rewrite, ProviderConnection("", "https://other.example/v1")
            )
        self.assertEqual(http.calls, [])

    def test_audio_and_custom_workflow_endpoint_are_rejected(self):
        registry = build_provider_registry()
        with self.assertRaises(UnsupportedCapabilityError):
            registry.adapter("chatgpt", ProviderCapability.AUDIO_TRANSCRIPTION)
        with self.assertRaises(WorkflowConfigurationError):
            validate_workflow_route(
                WorkflowRoute("chatgpt", "available-model"), "transcription"
            )
        with self.assertRaises(WorkflowConfigurationError):
            validate_workflow_route(
                WorkflowRoute(
                    "chatgpt",
                    "available-model",
                    custom_endpoint="https://other.example",
                ),
                "rewrite",
            )

    def test_configuration_round_trip_preserves_independent_chatgpt_route_without_tokens(
        self,
    ):
        config = AppConfig.from_mapping(
            {
                "workflows": {
                    "rewrite": {
                        "provider_id": "chatgpt",
                        "model_id": "available-model",
                        "account_id": "synthetic-account",
                    },
                }
            }
        )
        loaded = AppConfig.from_mapping(config.to_mapping())
        self.assertEqual(loaded.workflow("rewrite").provider_id, "chatgpt")
        self.assertEqual(loaded.workflow("rewrite").model_id, "available-model")
        self.assertEqual(loaded.workflow("rewrite").account_id, "synthetic-account")
        self.assertEqual(loaded.selection.transcription_provider, "gemini")
        self.assertEqual(loaded.chatgpt.api_key, "")
        self.assertNotIn("chatgpt_api_key", loaded.to_mapping())
        self.assertEqual(
            replace(loaded, history_enabled=True).workflow("rewrite"),
            loaded.workflow("rewrite"),
        )


class ChatGPTWorkflowIntegrationTests(unittest.TestCase):
    def test_pending_model_selection_persists_and_cannot_start_inference(self):
        with TemporaryDirectory() as directory:
            repository = LocalConfigRepository(
                Path(directory) / "config.json",
                environment={},
                secret_store=MemorySecretStore(),
            )
            config = repository.load()
            config = replace(
                config,
                workflows=config.workflows.with_route(
                    "rewrite",
                    WorkflowRoute("chatgpt", ""),
                ),
            )
            repository.apply(config)
            loaded = repository.load()
            self.assertEqual(loaded.workflow("rewrite").model_id, "")
            http = Http()
            service = WorkflowProviderService(
                SimpleNamespace(current=lambda: loaded, workflow=loaded.workflow),
                SimpleNamespace(),
                registry=build_provider_registry(http, chatgpt_session=Session()),
            )
            with self.assertRaisesRegex(RuntimeError, "No model configured"):
                service.rewrite("Keep this text.")
            self.assertEqual(http.calls, [])

    def test_profile_registry_reuses_existing_adapters_without_replacing_global_session(
        self,
    ):
        session_a, session_b = Session(), Session()
        registry = build_provider_registry(Http(), chatgpt_session=session_a)
        scoped = registry.with_chatgpt_session(session_b)
        self.assertIs(scoped.adapter("chatgpt").session, session_b)
        self.assertIs(registry.adapter("chatgpt").session, session_a)
        self.assertIs(scoped.adapter("local_asr"), registry.adapter("local_asr"))
        self.assertIs(scoped.adapter("openai"), registry.adapter("openai"))

    def test_local_transcript_refines_with_plan_and_preserves_original(self):
        raw = "Olá, use 42 unidades."
        config = AppConfig.from_mapping(
            {
                "local_asr_cloud_refinement": True,
                "workflows": {
                    "transcription": {
                        "provider_id": "local_asr",
                        "model_id": "ggml-small",
                    },
                    "local_asr_refinement": {
                        "provider_id": "chatgpt",
                        "model_id": "available-model",
                        "account_id": "synthetic-account",
                        "service_tier": "ultrafast",
                        "enabled": True,
                    },
                },
            }
        )
        settings = SimpleNamespace(current=lambda: config, workflow=config.workflow)
        dictionary = SimpleNamespace(
            expand_spoken_trigger=lambda text: None,
            expand=lambda text: text,
            refinement_context=lambda: "",
            apply_context=lambda request: request,
        )
        response = Response([completed("Olá. Use 42 unidades.")])
        http = Http(response)
        registry = build_provider_registry(http, chatgpt_session=Session())
        service = WorkflowProviderService(settings, dictionary, registry=registry)
        audio = RecordingSnapshot(
            Path("not-read.wav"),
            b"synthetic-audio",
            CancellationToken(),
            pretranscribed=TranscriptionResult(raw, "local_asr", "ggml-small"),
        )
        with patch("provider_registry.PROVIDER_HTTP.logger", Mock()):
            result = service.transcribe(audio, "prompt", "pt")
        self.assertEqual(result.text, "Olá. Use 42 unidades.")
        self.assertEqual(result.raw_text, raw)
        self.assertEqual(result.refinement_provider_id, "chatgpt")
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(http.calls[0][1], "https://api.openai.com/v1/responses")
        self.assertNotIn("audio", http.calls[0][2]["json"])
        self.assertEqual(http.calls[0][2]["json"]["service_tier"], "ultrafast")


if __name__ == "__main__":
    unittest.main()
