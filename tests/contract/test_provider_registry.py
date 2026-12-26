import unittest
from pathlib import Path

from provider_adapters import OpenAICompatibleAdapter
from provider_http import InvalidResponseError
from provider_registry import ProviderRegistry, build_provider_registry
from provider_types import (
    ModelCatalog,
    ProviderCapability,
    ProviderConfigurationError,
    ProviderConnection,
    RewriteRequest,
    TranscriptionRequest,
    TranslationRequest,
    UnsupportedCapabilityError,
)


from tests.support.provider_registry import (
    FakeResponse,
    FakeHttp,
    compatible_metadata,
    ProviderRegistryFixture,
)

ROOT = Path(__file__).resolve().parents[2]


class ProviderRegistryContractTests(ProviderRegistryFixture, unittest.TestCase):
    def test_keyless_loopback_text_omits_auth_and_public_hosts_require_keys(self):
        http = FakeHttp(
            FakeResponse({"data": [{"id": "local-text"}]}),
            FakeResponse({"choices": [{"message": {"content": "Local result"}}]}),
        )
        registry = build_provider_registry(http)
        connection = ProviderConnection("", "http://127.0.0.1:8765/v1")
        self.assertIn(
            "local-text", registry.discover_models("openai", connection).text_models
        )
        result = registry.rewrite(
            "openai",
            RewriteRequest("Source", "local-text", "en", "Edit", "Source"),
            connection,
        )
        self.assertEqual(result.text, "Local result")
        self.assertTrue(
            all(
                "Authorization" not in call[2].get("headers", {}) for call in http.calls
            )
        )
        for endpoint in ("https://api.openai.com/v1", "http://localhost.example/v1"):
            with (
                self.subTest(endpoint=endpoint),
                self.assertRaises(ProviderConfigurationError),
            ):
                registry.discover_models("openai", ProviderConnection("", endpoint))

    def test_keyless_loopback_real_http_discovery_generation_and_redirect_rejection(
        self,
    ):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from provider_http import ProviderHttpClient, ProviderError
        from provider_adapters import is_keyless_loopback_url

        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append((self.path, self.headers.get("Authorization"), None))
                if self.path.startswith("/redirect/"):
                    self.send_response(302)
                    self.send_header("Location", "/forbidden")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"data": [{"id": "local-text"}]}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, self.headers.get("Authorization"), body))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {"choices": [{"message": {"content": "Local result"}}]}
                    ).encode()
                )

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            registry = build_provider_registry(ProviderHttpClient())
            endpoint = f"http://127.0.0.1:{server.server_port}"
            connection = ProviderConnection("", endpoint + "/v1")
            self.assertEqual(
                registry.discover_models("openai", connection).text_models,
                ("local-text",),
            )
            result = registry.rewrite(
                "openai",
                RewriteRequest("Source", "local-text", "en", "Edit", "Source"),
                connection,
            )
            self.assertEqual(result.text, "Local result")
            self.assertEqual(
                [call[0] for call in calls], ["/v1/models", "/v1/chat/completions"]
            )
            self.assertTrue(all(call[1] is None for call in calls))
            self.assertEqual(calls[1][2]["model"], "local-text")
            with self.assertRaises(ProviderError):
                registry.discover_models(
                    "openai", ProviderConnection("", endpoint + "/redirect")
                )
            self.assertEqual(len(calls), 3)
            for invalid in (
                "http://localhost.example/v1",
                "http://192.168.1.1/v1",
                "http://127.1/v1",
                "file://localhost/v1",
                "http://user@localhost/v1",
            ):
                with self.subTest(endpoint=invalid):
                    self.assertFalse(is_keyless_loopback_url(invalid))
                    with self.assertRaises(ProviderConfigurationError):
                        registry.discover_models(
                            "openai", ProviderConnection("", invalid)
                        )
            self.assertEqual(len(calls), 3)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)

    def test_groq_transcription_uses_only_canonical_vocabulary(self):
        for endpoint in (
            "https://api.groq.com/openai/v1",
            "https://groq-proxy.example/v1",
        ):
            with self.subTest(endpoint=endpoint):
                http = FakeHttp(FakeResponse({"text": "complete transcript"}))
                registry = build_provider_registry(http)
                request = TranscriptionRequest(
                    self.audio_path,
                    "whisper-large-v3-turbo",
                    "pt",
                    "Rewrite as a clear message.",
                    "Custom chat instructions must not guide Whisper decoding.",
                    0.1,
                    dictionary_context="Vocabulary instructions, aliases and pronunciation.",
                    vocabulary_prompt="Clarify, Subaúma",
                )

                result = registry.transcribe(
                    "groq", request, ProviderConnection("fixture", endpoint)
                )

                self.assertEqual(result.text, "complete transcript")
                self.assertEqual(len(http.calls), 1)
                self.assertEqual(
                    http.calls[0][2]["data"],
                    {
                        "model": "whisper-large-v3-turbo",
                        "response_format": "json",
                        "prompt": "Clarify, Subaúma",
                        "language": "pt",
                    },
                )
                self.assertFalse(http.calls[0][2]["safe_to_retry"])

    def test_groq_transcription_omits_empty_vocabulary_instead_of_using_chat_prompt(
        self,
    ):
        for vocabulary in ("", "   "):
            with self.subTest(vocabulary=vocabulary):
                http = FakeHttp(FakeResponse({"text": "short transcript"}))
                registry = build_provider_registry(http)

                registry.transcribe(
                    "groq",
                    TranscriptionRequest(
                        self.audio_path,
                        "whisper-large-v3-turbo",
                        "",
                        "Rewrite this dictation.",
                        "Custom instructions.",
                        0.1,
                        dictionary_context="Vocabulary instructions without canonical terms.",
                        vocabulary_prompt=vocabulary,
                    ),
                    ProviderConnection("fixture", "https://api.groq.com/openai/v1"),
                )

                self.assertNotIn("prompt", http.calls[0][2]["data"])
                self.assertNotIn("language", http.calls[0][2]["data"])

    def test_groq_rejects_overlong_vocabulary_before_sending_audio(self):
        http = FakeHttp()
        registry = build_provider_registry(http)

        with self.assertRaisesRegex(ValueError, "896-character limit"):
            registry.transcribe(
                "groq",
                TranscriptionRequest(
                    self.audio_path,
                    "whisper-large-v3-turbo",
                    "en",
                    "instruction",
                    "prompt",
                    0.0,
                    vocabulary_prompt="x" * 897,
                ),
                ProviderConnection("fixture", "https://api.groq.com/openai/v1"),
            )

        self.assertEqual(http.calls, [])

    def test_cleanup_reasoning_budget_is_sent_only_to_supported_groq_models(self):
        for provider, endpoint, model, expected in (
            ("groq", "https://api.groq.com/openai/v1", "openai/gpt-oss-20b", "low"),
            ("groq", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "low"),
            ("groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile", None),
            ("groq", "https://fixture.example/v1", "openai/gpt-oss-20b", None),
            (
                "groq",
                "https://api.groq.com.fixture.example/v1",
                "openai/gpt-oss-20b",
                None,
            ),
            ("compatible", "https://fixture.example/v1", "openai/gpt-oss-20b", None),
        ):
            with self.subTest(provider=provider, model=model):
                http = FakeHttp(
                    FakeResponse({"choices": [{"message": {"content": "edited"}}]})
                )
                adapter = OpenAICompatibleAdapter(
                    compatible_metadata(provider), http, official_host="api.groq.com"
                )
                result = adapter.rewrite(
                    RewriteRequest(
                        text="source",
                        model=model,
                        language="en",
                        instruction="Clean the text.",
                        source_message="source",
                        reasoning_effort="low",
                    ),
                    ProviderConnection("fixture", endpoint),
                )
                self.assertEqual(result.text, "edited")
                payload = http.calls[0][2]["json"]
                self.assertEqual(payload.get("reasoning_effort"), expected)
                self.assertEqual(
                    payload.get("max_completion_tokens"), 4096 if expected else None
                )
                self.assertEqual(payload["messages"][1]["content"], "source")

    def test_incomplete_text_is_rejected_even_when_content_is_present(self):
        http = FakeHttp(
            FakeResponse(
                {
                    "choices": [
                        {
                            "message": {"content": "only the first point"},
                            "finish_reason": "length",
                        }
                    ]
                }
            )
        )
        adapter = OpenAICompatibleAdapter(compatible_metadata(), http)
        with self.assertRaises(InvalidResponseError):
            adapter.rewrite(
                RewriteRequest("all points", "editor", "en", "Clean.", "all points"),
                ProviderConnection("fixture", "https://fixture.example/v1"),
            )

    def test_default_registry_is_authoritative_for_ids_metadata_and_capabilities(self):
        http = FakeHttp()
        registry = build_provider_registry(http)

        self.assertEqual(
            registry.provider_ids,
            (
                "gemini",
                "openai",
                "groq",
                "local_asr",
                "chatgpt",
                "opencode",
                "apple_clarity",
            ),
        )
        self.assertEqual(registry.describe("openai").display_name, "OpenAI")
        self.assertEqual(registry.describe("groq").audio_model_key, "groq_audio_model")
        self.assertTrue(
            registry.supports("gemini", ProviderCapability.MULTIMODAL_AUDIO)
        )
        self.assertFalse(registry.supports("groq", ProviderCapability.MULTIMODAL_AUDIO))
        self.assertTrue(
            registry.supports("local_asr", ProviderCapability.AUDIO_TRANSCRIPTION)
        )
        self.assertFalse(
            registry.supports("local_asr", ProviderCapability.TEXT_GENERATION)
        )
        for provider_id in registry.provider_ids:
            with self.subTest(provider_id=provider_id):
                adapter = registry.adapter(provider_id)
                if provider_id == "local_asr":
                    self.assertEqual(adapter.metadata.provider_id, provider_id)
                else:
                    self.assertIs(adapter.http, http)

    def test_openai_text_catalog_excludes_models_for_other_tasks(self):
        ids = (
            "gpt-5.4-mini",
            "whisper-1",
            "gpt-4o-transcribe",
            "text-embedding-3-small",
            "gpt-image-1",
            "gpt-4o-realtime-preview",
        )
        registry = build_provider_registry(
            FakeHttp(FakeResponse({"data": [{"id": name} for name in ids]}))
        )
        models = registry.discover_models(
            "openai", ProviderConnection("fixture", "https://api.openai.com/v1")
        )
        self.assertEqual(models.text_models, ("gpt-5.4-mini",))

    def test_gemini_official_endpoint_uses_only_the_google_key_header(self):
        http = FakeHttp(
            FakeResponse({"candidates": [{"content": {"parts": [{"text": "hello"}]}}]})
        )
        registry = build_provider_registry(http)
        url = "https://generativelanguage.googleapis.com/v1beta"
        result = registry.transcribe(
            "gemini",
            TranscriptionRequest(
                audio_path=self.audio_path,
                model="gemini-2.5-flash",
                language="en",
                instruction="Transcribe.",
                prompt="Transcribe.",
                temperature=0.0,
            ),
            ProviderConnection("fixture", url),
        )
        self.assertEqual(result.text, "hello")
        self.assertEqual(
            http.calls[0][1], url + "/models/gemini-2.5-flash:generateContent"
        )
        self.assertEqual(http.calls[0][2]["headers"], {"x-goog-api-key": "fixture"})

    def test_gemini_contract_discovers_canonical_ids_and_uses_custom_proxy_auth(self):
        http = FakeHttp(
            FakeResponse(
                {
                    "models": [
                        {
                            "name": "models/gemini-3-flash",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/embed-1",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                }
            ),
            FakeResponse(
                {
                    "candidates": [{"content": {"parts": [{"text": "hello"}]}}],
                }
            ),
        )
        registry = build_provider_registry(http)
        connection = ProviderConnection("proxy-key", "https://proxy.example")

        catalog = registry.discover_models("gemini", connection)
        result = registry.transcribe(
            "gemini",
            TranscriptionRequest(
                audio_path=self.audio_path,
                model="models/gemini-3-flash",
                language="en",
                instruction="Transcribe faithfully.",
                prompt="Transcribe this audio.",
                temperature=0.0,
            ),
            connection,
        )

        self.assertEqual(
            catalog, ModelCatalog(("gemini-3-flash",), ("gemini-3-flash",))
        )
        self.assertEqual(result.text, "hello")
        self.assertEqual(result.model, "gemini-3-flash")
        self.assertEqual(http.calls[0][1], "https://proxy.example/v1beta/models")
        self.assertEqual(
            http.calls[0][2]["headers"],
            {
                "x-goog-api-key": "proxy-key",
                "Authorization": "Bearer proxy-key",
            },
        )
        self.assertEqual(
            http.calls[1][1],
            "https://proxy.example/v1beta/models/gemini-3-flash:generateContent",
        )
        self.assertEqual(http.calls[0][2]["operation"], "model_discovery")
        self.assertEqual(http.calls[1][2]["operation"], "transcription")
        self.assertFalse(http.calls[1][2]["safe_to_retry"])
        self.assertNotIn("timeout", http.calls[0][2])
        self.assertNotIn("timeout", http.calls[1][2])

    def test_openai_compatible_contract_filters_catalog_and_uses_api_ids(self):
        http = FakeHttp(
            FakeResponse(
                {
                    "data": [
                        {"id": "whisper-compatible", "name": "Pretty Whisper"},
                        {"id": "chat-compatible", "name": "Pretty Chat"},
                        {"id": "text-embedding-compatible"},
                    ]
                }
            ),
            FakeResponse({"text": "raw transcript"}),
            FakeResponse({"choices": [{"message": {"content": "rewritten"}}]}),
        )
        registry = ProviderRegistry()
        registry.register_openai_compatible(
            compatible_metadata(),
            http,
            audio_model_aliases={"Pretty Whisper": "whisper-compatible"},
        )
        connection = ProviderConnection("key", "https://proxy.example/v1")

        catalog = registry.discover_models("compatible", connection)
        transcript = registry.transcribe(
            "compatible",
            TranscriptionRequest(
                self.audio_path,
                "Pretty Whisper",
                "pt",
                "unused",
                "unused",
                0.0,
            ),
            connection,
        )
        rewrite = registry.rewrite(
            "compatible",
            RewriteRequest(
                "raw transcript",
                "chat-compatible",
                "pt",
                "Rewrite.",
                "SOURCE",
                0.1,
            ),
            connection,
        )

        self.assertEqual(catalog.audio_models, ("whisper-compatible",))
        self.assertEqual(catalog.text_models, ("chat-compatible",))
        self.assertEqual(transcript.model, "whisper-compatible")
        self.assertEqual(rewrite.text, "rewritten")
        self.assertEqual(
            http.calls[1][1], "https://proxy.example/v1/audio/transcriptions"
        )
        self.assertEqual(http.calls[1][2]["data"]["model"], "whisper-compatible")
        self.assertEqual(http.calls[2][1], "https://proxy.example/v1/chat/completions")
        self.assertEqual(http.calls[0][2]["operation"], "model_discovery")
        self.assertEqual(http.calls[1][2]["operation"], "transcription")
        self.assertEqual(http.calls[2][2]["operation"], "text_generation")
        self.assertFalse(http.calls[1][2]["safe_to_retry"])
        self.assertFalse(http.calls[2][2]["safe_to_retry"])
        for _method, _url, kwargs in http.calls:
            self.assertNotIn("timeout", kwargs)

    def test_openai_compatible_contract_accepts_models_catalog_key(self):
        http = FakeHttp(
            FakeResponse(
                {
                    "models": [
                        {"id": "whisper-compatible"},
                        {"id": "chat-compatible"},
                    ]
                }
            )
        )
        registry = ProviderRegistry()
        registry.register_openai_compatible(compatible_metadata(), http)

        catalog = registry.discover_models(
            "compatible",
            ProviderConnection("key", "https://proxy.example/v1"),
        )

        self.assertEqual(catalog.audio_models, ("whisper-compatible",))
        self.assertEqual(catalog.text_models, ("chat-compatible",))

    def test_audio_upload_uses_snapshot_without_opening_recording_path(self):
        http = FakeHttp(FakeResponse({"text": "snapshot transcript"}))
        uploaded = []
        original_request = http.request

        def capture_request(method, url, **kwargs):
            uploaded.append(kwargs["files"]["file"][1].read())
            return original_request(method, url, **kwargs)

        http.request = capture_request
        registry = ProviderRegistry()
        registry.register_openai_compatible(compatible_metadata(), http)
        request = TranscriptionRequest(
            self.audio_path,
            "whisper-compatible",
            "en",
            "unused",
            "unused",
            0.0,
            audio_bytes=b"snapshot-bytes",
        )
        self.audio_path.unlink()

        result = registry.transcribe(
            "compatible", request, ProviderConnection("key", "https://proxy.example/v1")
        )

        self.assertEqual(result.text, "snapshot transcript")
        self.assertEqual(uploaded, [b"snapshot-bytes"])

    def test_compatible_provider_routes_without_changes_to_workflow_code(self):
        http = FakeHttp(
            FakeResponse({"text": "transcribed"}),
            FakeResponse({"choices": [{"message": {"content": "translated"}}]}),
        )
        registry = ProviderRegistry()
        registry.register_openai_compatible(compatible_metadata("acme"), http)
        connection = ProviderConnection("key", "https://acme.example")

        transcription = registry.transcribe(
            "acme",
            TranscriptionRequest(
                self.audio_path,
                "whisper-acme",
                "en",
                "unused",
                "unused",
                0.0,
            ),
            connection,
        )
        translation = registry.translate(
            "acme",
            TranslationRequest(
                "Hello",
                "chat-acme",
                "de",
                "Translate to German.",
                "SOURCE",
                0.0,
            ),
            connection,
        )

        self.assertEqual(transcription.text, "transcribed")
        self.assertEqual(translation.text, "translated")
        self.assertEqual(translation.target_language, "de")

    def test_openai_compatible_text_operations_accept_non_empty_strings(self):
        http = FakeHttp(
            FakeResponse(
                {
                    "choices": [{"message": {"content": "  rewritten  "}}],
                }
            ),
            FakeResponse(
                {
                    "choices": [{"message": {"content": "  translated  "}}],
                }
            ),
        )
        registry = ProviderRegistry()
        registry.register_openai_compatible(compatible_metadata(), http)
        connection = ProviderConnection("key", "https://compatible.example/v1")

        rewrite = registry.rewrite(
            "compatible",
            RewriteRequest(
                "Raw",
                "chat-compatible",
                "en",
                "Rewrite.",
                "SOURCE",
                0.1,
            ),
            connection,
        )
        translation = registry.translate(
            "compatible",
            TranslationRequest(
                "Hello",
                "chat-compatible",
                "de",
                "Translate.",
                "SOURCE",
                0.0,
            ),
            connection,
        )

        self.assertEqual(rewrite.text, "rewritten")
        self.assertEqual(translation.text, "translated")

    def test_openai_compatible_text_operations_reject_invalid_content(self):
        requests = (
            (
                "rewrite",
                RewriteRequest(
                    "Raw",
                    "chat-compatible",
                    "en",
                    "Rewrite.",
                    "SOURCE",
                    0.1,
                ),
            ),
            (
                "translate",
                TranslationRequest(
                    "Hello",
                    "chat-compatible",
                    "de",
                    "Translate.",
                    "SOURCE",
                    0.0,
                ),
            ),
        )

        for operation, request in requests:
            for content in (None, [], {}, "   "):
                with self.subTest(operation=operation, content=content):
                    http = FakeHttp(
                        FakeResponse(
                            {
                                "choices": [{"message": {"content": content}}],
                            }
                        )
                    )
                    registry = ProviderRegistry()
                    registry.register_openai_compatible(compatible_metadata(), http)

                    with self.assertRaises(InvalidResponseError) as raised:
                        getattr(registry, operation)(
                            "compatible",
                            request,
                            ProviderConnection("key", "https://compatible.example/v1"),
                        )

                    self.assertEqual(
                        raised.exception.capability,
                        ProviderCapability.TEXT_GENERATION,
                    )

    def test_malformed_success_responses_keep_ids_and_emit_diagnostic_events(self):
        connection = ProviderConnection("key", "https://compatible.example/v1")

        cases = (
            (
                "transcription",
                {"text": "   "},
                lambda registry: registry.transcribe(
                    "compatible",
                    TranscriptionRequest(
                        self.audio_path,
                        "whisper-compatible",
                        "en",
                        "unused",
                        "unused",
                        0.0,
                    ),
                    connection,
                ),
            ),
            (
                "text_generation",
                {"choices": [{"message": {"content": "   "}}]},
                lambda registry: registry.rewrite(
                    "compatible",
                    RewriteRequest(
                        "Raw", "chat-compatible", "en", "Rewrite.", "SOURCE", 0.1
                    ),
                    connection,
                ),
            ),
            (
                "model_discovery",
                {"data": {"not": "a list"}},
                lambda registry: registry.discover_models("compatible", connection),
            ),
        )

        for operation, payload, invoke in cases:
            with self.subTest(operation=operation):
                response = FakeResponse(payload)
                response._clarify_operation_id = f"{operation}-123"
                http = FakeHttp(response)
                registry = ProviderRegistry()
                registry.register_openai_compatible(compatible_metadata(), http)

                with self.assertRaises(InvalidResponseError) as raised:
                    invoke(registry)

                self.assertEqual(raised.exception.operation_id, f"{operation}-123")
                self.assertEqual(len(http.events), 1)
                self.assertEqual(
                    http.events[0],
                    {
                        "event": "provider_http_error",
                        "provider": "compatible",
                        "operation": operation,
                        "operation_id": f"{operation}-123",
                        "status_code": 200,
                        "error_type": "invalid_response",
                    },
                )

    def test_unsupported_capability_is_typed_and_actionable(self):
        registry = ProviderRegistry()
        metadata = compatible_metadata("textonly", {ProviderCapability.TEXT_GENERATION})
        registry.register(OpenAICompatibleAdapter(metadata, FakeHttp()))

        with self.assertRaises(UnsupportedCapabilityError) as raised:
            registry.transcribe(
                "textonly",
                TranscriptionRequest(
                    self.audio_path,
                    "model",
                    "en",
                    "unused",
                    "unused",
                    0.0,
                ),
                ProviderConnection("key", "https://text.example"),
            )

        self.assertEqual(
            raised.exception.capability,
            ProviderCapability.AUDIO_TRANSCRIPTION,
        )
        self.assertIn("does not support audio transcription", str(raised.exception))
        self.assertIn("Choose a provider", str(raised.exception))

    def test_missing_credentials_raise_typed_configuration_error(self):
        registry = build_provider_registry(FakeHttp())

        with self.assertRaises(ProviderConfigurationError) as raised:
            registry.validate(
                "gemini",
                ProviderConnection(
                    "", "https://generativelanguage.googleapis.com/v1beta"
                ),
            )

        self.assertEqual(raised.exception.provider_id, "gemini")
        self.assertIn("API key", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
