"""Provider adapters with no dependency on the desktop UI."""

from __future__ import annotations

import base64
from collections.abc import Callable
import io
import ipaddress
import json
import mimetypes
from pathlib import Path
import threading
import time
from typing import Any, Iterator, Mapping
from urllib.parse import urlsplit


from provider_http import (
    InvalidResponseError,
    NetworkError,
    ProviderCancelledError,
    ProviderTimeoutError,
)
from provider_types import (
    HttpClient,
    ModelCatalog,
    ProviderCapability,
    ProviderConfigurationError,
    ProviderConnection,
    ProviderMetadata,
    RewriteRequest,
    RewriteResult,
    TranscriptionRequest,
    TranscriptionResult,
    TranslationRequest,
    TranslationResult,
    UnsupportedCapabilityError,
)


def is_keyless_loopback_url(endpoint: str) -> bool:
    """An explicit local inference endpoint, with no user info or redirects."""
    try:
        url = urlsplit(endpoint)
        return bool(
            url.scheme in {"http", "https"}
            and url.hostname
            and not url.username
            and not url.password
            and not url.query
            and not url.fragment
            and (url.port is None or 0 < url.port < 65536)
            and (
                url.hostname == "localhost"
                or ipaddress.ip_address(url.hostname).is_loopback
            )
        )
    except (ValueError, TypeError):
        return False


def normalize_provider_url(base_url: str, version: str, endpoint: str) -> str:
    """Join a root or already-versioned base URL to a provider endpoint."""
    base = str(base_url or "").strip().rstrip("/")
    if not base:
        return ""
    if base.lower().endswith(f"/{version.lower()}"):
        return f"{base}/{endpoint.lstrip('/')}"
    return f"{base}/{version}/{endpoint.lstrip('/')}"


def audio_mime_type(audio_path: Path) -> str:
    guessed, _ = mimetypes.guess_type(str(audio_path))
    return guessed if guessed and guessed.startswith("audio/") else "audio/wav"


def _model_entries(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    if not isinstance(payload, Mapping):
        return []
    for key in ("models", "data"):
        entries = payload.get(key)
        if isinstance(entries, list) and all(
            isinstance(entry, Mapping) for entry in entries
        ):
            return list(entries)
    return []


def _valid_catalog_payload(payload: Any, keys: str | tuple[str, ...]) -> bool:
    if not isinstance(payload, Mapping):
        return False
    expected_keys = (keys,) if isinstance(keys, str) else keys
    return any(
        key in payload
        and isinstance(payload[key], list)
        and all(isinstance(entry, Mapping) for entry in payload[key])
        for key in expected_keys
    )


def _invalid_response_error(http, response, provider: str, operation: str):
    factory = getattr(http, "invalid_response", None)
    if callable(factory):
        return factory(response, provider=provider, operation=operation)
    return InvalidResponseError(
        provider=provider,
        operation=operation,
        status_code=getattr(response, "status_code", None),
        operation_id=getattr(response, "_clarify_operation_id", None),
    )


MAX_STREAM_BYTES = 4 * 1024 * 1024
MAX_STREAM_EVENT_BYTES = 1024 * 1024
MAX_STREAM_SECONDS = 180.0


def _server_sent_events(response, cancel_token, provider: str, http) -> Iterator[str]:
    """Yield SSE data fields within byte, time and cancellation bounds."""
    started = time.monotonic()
    done = threading.Event()

    def close_on_cancel():
        # A read can wait for the peer. Closing the response ends that wait.
        while not done.is_set():
            if cancel_token.wait(0.1):
                response.close()
                return

    if cancel_token is not None:
        threading.Thread(
            target=close_on_cancel, name="ProviderStreamCancel", daemon=True
        ).start()

    def check():
        if cancel_token is not None and cancel_token.cancelled:
            raise ProviderCancelledError(provider=provider, operation="text_generation")
        if time.monotonic() - started > MAX_STREAM_SECONDS:
            raise ProviderTimeoutError(provider=provider, operation="text_generation")

    def invalid():
        return _invalid_response_error(http, response, provider, "text_generation")

    total, size = 0, 0
    pending = bytearray()
    data: list[bytes] = []
    try:
        try:
            # A one-byte read returns as soon as the peer sends a byte. A larger
            # read can wait for the whole body when the reply is not chunked.
            for chunk in response.iter_content(chunk_size=1):
                check()
                if not isinstance(chunk, bytes):
                    raise invalid()
                total += len(chunk)
                if total > MAX_STREAM_BYTES:
                    raise invalid()
                pending += chunk
                while (end := pending.find(b"\n")) >= 0:
                    line = bytes(pending[:end]).rstrip(b"\r")
                    del pending[: end + 1]
                    if line.startswith(b"data:"):
                        value = line[5:].lstrip(b" ")
                        size += len(value)
                        if size > MAX_STREAM_EVENT_BYTES:
                            raise invalid()
                        data.append(value)
                    elif not line and data:
                        event = b"\n".join(data).decode("utf-8")
                        data, size = [], 0
                        yield event
                        check()
                if len(pending) > MAX_STREAM_EVENT_BYTES:
                    raise invalid()
        except (ProviderCancelledError, ProviderTimeoutError, InvalidResponseError):
            raise
        except UnicodeDecodeError:
            raise invalid() from None
        except Exception as error:
            # Closing the response on Stop makes the read fail. Report Stop.
            check()
            module = type(error).__module__
            if isinstance(error, OSError) or module.startswith(("requests", "urllib3")):
                raise NetworkError(
                    provider=provider, operation="text_generation"
                ) from error
            raise
        check()
        if data:
            yield b"\n".join(data).decode("utf-8")
    finally:
        done.set()


class ProviderAdapter:
    """Common capability checks and catalog contract for concrete adapters."""

    def __init__(self, metadata: ProviderMetadata, http: HttpClient):
        self.metadata = metadata
        self.http = http

    def require(self, capability: ProviderCapability) -> None:
        if not self.metadata.supports(capability):
            raise UnsupportedCapabilityError(
                self.metadata.provider_id,
                f"{self.metadata.display_name} does not support "
                f"{capability.value.replace('_', ' ')}. Choose a provider that does.",
                capability,
            )

    def _require_connection(self, connection: ProviderConnection) -> None:
        if not connection.api_key.strip():
            raise ProviderConfigurationError(
                self.metadata.provider_id,
                f"No {self.metadata.display_name} API key",
            )
        if not connection.base_url.strip():
            raise ProviderConfigurationError(
                self.metadata.provider_id,
                f"No {self.metadata.display_name} base URL",
            )

    def parse_audio_models(self, payload: Mapping[str, Any]) -> tuple[str, ...]:
        raise NotImplementedError

    def parse_text_models(self, payload: Mapping[str, Any]) -> tuple[str, ...]:
        raise NotImplementedError

    def validate(
        self,
        connection: ProviderConnection,
        cancel_token=None,
        *,
        operation: str = "validation",
    ) -> Mapping[str, Any]:
        raise NotImplementedError

    def discover_models(
        self, connection: ProviderConnection, cancel_token=None
    ) -> ModelCatalog:
        payload = self.validate(connection, cancel_token, operation="model_discovery")
        return ModelCatalog(
            self.parse_audio_models(payload),
            self.parse_text_models(payload),
        )

    def fetch_audio_models(
        self, connection: ProviderConnection, cancel_token=None
    ) -> tuple[str, ...]:
        return self.discover_models(connection, cancel_token).audio_models

    def transcribe(
        self,
        request: TranscriptionRequest,
        connection: ProviderConnection,
        cancel_token=None,
    ) -> TranscriptionResult:
        self.require(ProviderCapability.AUDIO_TRANSCRIPTION)
        raise NotImplementedError

    def rewrite(
        self, request: RewriteRequest, connection: ProviderConnection, cancel_token=None
    ) -> RewriteResult:
        self.require(ProviderCapability.TEXT_GENERATION)
        raise NotImplementedError

    def translate(
        self,
        request: TranslationRequest,
        connection: ProviderConnection,
        cancel_token=None,
    ) -> TranslationResult:
        self.require(ProviderCapability.TEXT_GENERATION)
        raise NotImplementedError


class GeminiAdapter(ProviderAdapter):
    """Adapter for Gemini generateContent and model discovery."""

    _VERSION = "v1beta"
    _TEXT_MODEL_EXCLUSIONS = (
        "transcribe",
        "transcription",
        "speech",
        "tts",
        "audio",
        "embedding",
        "embed",
        "moderation",
        "image",
        "realtime",
    )

    def _headers(self, connection: ProviderConnection) -> dict[str, str]:
        headers = {"x-goog-api-key": connection.api_key}
        if "generativelanguage.googleapis.com" not in connection.base_url.lower():
            headers["Authorization"] = f"Bearer {connection.api_key}"
        return headers

    @staticmethod
    def _model_id(entry: Mapping[str, Any]) -> str:
        model_id = str(entry.get("name") or entry.get("id") or "").strip()
        return model_id.removeprefix("models/")

    @staticmethod
    def _supports_generation(entry: Mapping[str, Any]) -> bool:
        methods = entry.get("supportedGenerationMethods")
        return methods is None or (
            isinstance(methods, list) and "generateContent" in methods
        )

    def _parse_models(self, payload: Mapping[str, Any]) -> tuple[str, ...]:
        models = {
            model_id
            for entry in _model_entries(payload)
            if self._supports_generation(entry)
            for model_id in (self._model_id(entry),)
            if model_id and "gemini" in model_id.lower()
        }
        return tuple(sorted(models, key=str.lower))

    def parse_audio_models(self, payload: Mapping[str, Any]) -> tuple[str, ...]:
        return self._parse_models(payload)

    def parse_text_models(self, payload: Mapping[str, Any]) -> tuple[str, ...]:
        return tuple(
            model
            for model in self._parse_models(payload)
            if not any(token in model.lower() for token in self._TEXT_MODEL_EXCLUSIONS)
        )

    def validate(
        self,
        connection: ProviderConnection,
        cancel_token=None,
        *,
        operation: str = "validation",
    ) -> Mapping[str, Any]:
        self.require(ProviderCapability.MODEL_DISCOVERY)
        self._require_connection(connection)
        response = self.http.request(
            "GET",
            normalize_provider_url(connection.base_url, self._VERSION, "models"),
            provider=self.metadata.provider_id,
            operation=operation,
            cancel_token=cancel_token,
            headers=self._headers(connection),
        )
        payload = self.http.json(
            response, provider=self.metadata.provider_id, operation=operation
        )
        if not _valid_catalog_payload(payload, "models"):
            raise _invalid_response_error(
                self.http, response, self.metadata.provider_id, operation
            )
        return payload

    def _generate(
        self,
        model: str,
        connection: ProviderConnection,
        body: Mapping[str, Any],
        capability: ProviderCapability,
        operation: str,
        cancel_token=None,
    ) -> str:
        self.require(capability)
        self._require_connection(connection)
        model_id = str(model or "").removeprefix("models/").strip()
        if not model_id:
            raise ProviderConfigurationError(
                self.metadata.provider_id,
                f"No {self.metadata.display_name} model",
                capability,
            )
        response = self.http.request(
            "POST",
            normalize_provider_url(
                connection.base_url, self._VERSION, f"models/{model_id}:generateContent"
            ),
            provider=self.metadata.provider_id,
            operation=operation,
            cancel_token=cancel_token,
            safe_to_retry=False,
            headers=self._headers(connection),
            json=body,
        )
        payload = self.http.json(
            response, provider=self.metadata.provider_id, operation=operation
        )
        try:
            text = str(payload["candidates"][0]["content"]["parts"][0]["text"]).strip()
        except (KeyError, IndexError, TypeError):
            text = ""
        if not text:
            raise _invalid_response_error(
                self.http, response, self.metadata.provider_id, operation
            )
        return text

    def transcribe(
        self,
        request: TranscriptionRequest,
        connection: ProviderConnection,
        cancel_token=None,
    ) -> TranscriptionResult:
        self.require(ProviderCapability.MULTIMODAL_AUDIO)
        audio_bytes = (
            request.audio_bytes
            if request.audio_bytes is not None
            else request.audio_path.read_bytes()
        )
        audio_b64 = base64.b64encode(audio_bytes).decode()
        body = {
            "contents": [
                {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": audio_mime_type(request.audio_path),
                                "data": audio_b64,
                            }
                        },
                        {"text": request.effective_prompt()},
                    ]
                }
            ],
            "systemInstruction": {"parts": [{"text": request.instruction}]},
            "generationConfig": {"temperature": request.temperature},
        }
        text = self._generate(
            request.model,
            connection,
            body,
            ProviderCapability.AUDIO_TRANSCRIPTION,
            "transcription",
            cancel_token,
        )
        return TranscriptionResult(
            text,
            self.metadata.provider_id,
            request.model.removeprefix("models/"),
        )

    def _generate_text(
        self,
        model: str,
        instruction: str,
        source_message: str,
        temperature: float,
        connection: ProviderConnection,
        cancel_token=None,
    ) -> str:
        body = {
            "contents": [{"parts": [{"text": source_message}]}],
            "systemInstruction": {"parts": [{"text": instruction}]},
            "generationConfig": {"temperature": temperature},
        }
        return self._generate(
            model,
            connection,
            body,
            ProviderCapability.TEXT_GENERATION,
            "text_generation",
            cancel_token,
        )

    def stream_text(
        self,
        request: RewriteRequest,
        connection: ProviderConnection,
        on_delta: Callable[[str], None],
        cancel_token=None,
    ) -> RewriteResult:
        """Generate text with streamGenerateContent and report each piece."""
        self.require(ProviderCapability.TEXT_GENERATION)
        self._require_connection(connection)
        provider = self.metadata.provider_id
        model_id = str(request.model or "").removeprefix("models/").strip()
        if not model_id:
            raise ProviderConfigurationError(
                provider,
                f"No {self.metadata.display_name} model",
                ProviderCapability.TEXT_GENERATION,
            )
        content = [{"text": request.source_message}]
        if request.image_jpeg:
            content.append(
                {
                    "inlineData": {
                        "mimeType": "image/jpeg",
                        "data": base64.b64encode(request.image_jpeg).decode("ascii"),
                    }
                }
            )
        response = self.http.request(
            "POST",
            normalize_provider_url(
                connection.base_url,
                self._VERSION,
                f"models/{model_id}:streamGenerateContent?alt=sse",
            ),
            provider=provider,
            operation="text_generation",
            cancel_token=cancel_token,
            safe_to_retry=False,
            headers={**self._headers(connection), "Accept": "text/event-stream"},
            stream=True,
            allow_redirects=False,
            json={
                "contents": [{"parts": content}],
                "systemInstruction": {"parts": [{"text": request.instruction}]},
                "generationConfig": {"temperature": request.temperature},
            },
        )
        parts: list[str] = []
        try:
            for event in _server_sent_events(
                response, cancel_token, provider, self.http
            ):
                try:
                    payload = json.loads(event)
                    candidate = (payload.get("candidates") or [{}])[0]
                    pieces = (candidate.get("content") or {}).get("parts") or []
                except (ValueError, TypeError, AttributeError, IndexError):
                    raise _invalid_response_error(
                        self.http, response, provider, "text_generation"
                    ) from None
                if (payload.get("promptFeedback") or {}).get("blockReason"):
                    raise _invalid_response_error(
                        self.http, response, provider, "text_generation"
                    )
                for piece in pieces:
                    text = piece.get("text") if isinstance(piece, Mapping) else None
                    if isinstance(text, str) and text:
                        parts.append(text)
                        on_delta(text)
        finally:
            response.close()
        text = "".join(parts).strip()
        if not text:
            raise _invalid_response_error(
                self.http, response, provider, "text_generation"
            )
        return RewriteResult(text, provider, model_id)

    def rewrite(
        self, request: RewriteRequest, connection: ProviderConnection, cancel_token=None
    ) -> RewriteResult:
        text = self._generate_text(
            request.model,
            request.instruction,
            request.source_message,
            request.temperature,
            connection,
            cancel_token,
        )
        return RewriteResult(
            text,
            self.metadata.provider_id,
            request.model.removeprefix("models/"),
        )

    def translate(
        self,
        request: TranslationRequest,
        connection: ProviderConnection,
        cancel_token=None,
    ) -> TranslationResult:
        text = self._generate_text(
            request.model,
            request.instruction,
            request.source_message,
            request.temperature,
            connection,
            cancel_token,
        )
        return TranslationResult(
            text,
            self.metadata.provider_id,
            request.model.removeprefix("models/"),
            request.target_language,
        )


class OpenAICompatibleAdapter(ProviderAdapter):
    """Adapter shared by OpenAI, Groq, and future compatible providers."""

    def _require_connection(self, connection: ProviderConnection) -> None:
        if self.metadata.provider_id == "openai" and is_keyless_loopback_url(
            connection.base_url
        ):
            return
        super()._require_connection(connection)

    @staticmethod
    def _request_headers(connection: ProviderConnection) -> dict[str, str]:
        return (
            {"Authorization": f"Bearer {connection.api_key}"}
            if connection.api_key
            else {}
        )

    _VERSION = "v1"
    _TEXT_MODEL_EXCLUSIONS = (
        "whisper",
        "transcribe",
        "transcription",
        "speech",
        "tts",
        "audio",
        "embedding",
        "embed",
        "moderation",
        "dall-e",
        "image",
        "realtime",
    )

    def __init__(
        self,
        metadata: ProviderMetadata,
        http: HttpClient,
        official_host: str = "",
        official_audio_models: tuple[str, ...] = (),
        audio_model_aliases: Mapping[str, str] | None = None,
    ):
        super().__init__(metadata, http)
        self.official_host = official_host.lower()
        self.official_audio_models = official_audio_models
        self.audio_model_aliases = {
            str(label).casefold(): model_id
            for label, model_id in (audio_model_aliases or {}).items()
        }

    @staticmethod
    def _model_id(entry: Mapping[str, Any]) -> str:
        return (
            str(entry.get("id") or entry.get("name") or "")
            .strip()
            .removeprefix("models/")
        )

    def parse_audio_models(self, payload: Mapping[str, Any]) -> tuple[str, ...]:
        models = {
            model_id
            for entry in _model_entries(payload)
            for model_id in (self._model_id(entry),)
            if model_id
            and any(token in model_id.lower() for token in ("whisper", "transcribe"))
        }
        return tuple(sorted(models, key=str.lower))

    def parse_text_models(self, payload: Mapping[str, Any]) -> tuple[str, ...]:
        models = {
            model_id
            for entry in _model_entries(payload)
            for model_id in (self._model_id(entry),)
            if model_id
            and not any(
                token in model_id.lower() for token in self._TEXT_MODEL_EXCLUSIONS
            )
        }
        return tuple(sorted(models, key=str.lower))

    def canonical_audio_model(self, model: str) -> str:
        value = str(model or "").strip()
        return self.audio_model_aliases.get(value.casefold(), value)

    def _is_official(self, base_url: str) -> bool:
        return bool(self.official_host and self.official_host in base_url.lower())

    def validate(
        self,
        connection: ProviderConnection,
        cancel_token=None,
        *,
        operation: str = "validation",
    ) -> Mapping[str, Any]:
        self.require(ProviderCapability.MODEL_DISCOVERY)
        self._require_connection(connection)
        response = self.http.request(
            "GET",
            normalize_provider_url(connection.base_url, self._VERSION, "models"),
            provider=self.metadata.provider_id,
            operation=operation,
            cancel_token=cancel_token,
            headers=self._request_headers(connection),
            allow_redirects=False,
        )
        payload = self.http.json(
            response, provider=self.metadata.provider_id, operation=operation
        )
        if not _valid_catalog_payload(payload, ("models", "data")):
            raise _invalid_response_error(
                self.http, response, self.metadata.provider_id, operation
            )
        return payload

    def discover_models(
        self, connection: ProviderConnection, cancel_token=None
    ) -> ModelCatalog:
        catalog = super().discover_models(connection, cancel_token)
        audio_models = catalog.audio_models
        if not audio_models and self._is_official(connection.base_url):
            audio_models = self.official_audio_models
        return ModelCatalog(audio_models, catalog.text_models)

    def fetch_audio_models(
        self, connection: ProviderConnection, cancel_token=None
    ) -> tuple[str, ...]:
        self.require(ProviderCapability.MODEL_DISCOVERY)
        if self._is_official(connection.base_url):
            return self.official_audio_models
        self._require_connection(connection)
        return super().fetch_audio_models(connection, cancel_token)

    def transcribe(
        self,
        request: TranscriptionRequest,
        connection: ProviderConnection,
        cancel_token=None,
    ) -> TranscriptionResult:
        self.require(ProviderCapability.AUDIO_TRANSCRIPTION)
        self._require_connection(connection)
        model = self.canonical_audio_model(request.model)
        if not model:
            raise ProviderConfigurationError(
                self.metadata.provider_id,
                f"No {self.metadata.display_name} audio model",
                ProviderCapability.AUDIO_TRANSCRIPTION,
            )
        # Snapshot bytes before entering the long request.  Requests' read
        # timeout is not a total wall-clock deadline, but the provider worker
        # no longer holds the recording path after this point.
        audio_bytes = (
            request.audio_bytes
            if request.audio_bytes is not None
            else request.audio_path.read_bytes()
        )
        audio_file = io.BytesIO(audio_bytes)
        try:
            transcription_data = {
                "model": model,
                "response_format": "json",
            }
            if self.metadata.provider_id == "groq":
                # Whisper uses this as previous speech, not chat instructions.
                # The dictionary service bounds canonical terms as whole entries.
                vocabulary = str(request.vocabulary_prompt or "").strip()
                if len(vocabulary) > 896:
                    raise ValueError(
                        "Groq vocabulary prompt exceeds the 896-character limit"
                    )
                if vocabulary:
                    transcription_data["prompt"] = vocabulary
            else:
                transcription_data["prompt"] = request.effective_prompt()
            # Whisper detects the language when the optional hint is omitted;
            # sending ``language=auto`` is rejected by OpenAI-compatible APIs.
            if str(request.language or "").strip():
                transcription_data["language"] = request.language
            response = self.http.request(
                "POST",
                normalize_provider_url(
                    connection.base_url, self._VERSION, "audio/transcriptions"
                ),
                provider=self.metadata.provider_id,
                operation="transcription",
                cancel_token=cancel_token,
                safe_to_retry=False,
                headers=self._request_headers(connection),
                allow_redirects=False,
                files={
                    "file": (
                        request.audio_path.name,
                        audio_file,
                        audio_mime_type(request.audio_path),
                    )
                },
                data=transcription_data,
            )
        finally:
            audio_file.close()
        payload = self.http.json(
            response, provider=self.metadata.provider_id, operation="transcription"
        )
        text = (
            str(payload.get("text", "")).strip() if isinstance(payload, Mapping) else ""
        )
        if not text:
            raise _invalid_response_error(
                self.http, response, self.metadata.provider_id, "transcription"
            )
        return TranscriptionResult(text, self.metadata.provider_id, model)

    def _generate_text(
        self,
        model: str,
        instruction: str,
        source_message: str,
        temperature: float,
        connection: ProviderConnection,
        cancel_token=None,
        *,
        reasoning_effort: str | None = None,
    ) -> str:
        self.require(ProviderCapability.TEXT_GENERATION)
        self._require_connection(connection)
        model_id = str(model or "").strip()
        if not model_id:
            raise ProviderConfigurationError(
                self.metadata.provider_id,
                f"No {self.metadata.display_name} text model",
                ProviderCapability.TEXT_GENERATION,
            )
        body = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": source_message},
            ],
            "temperature": temperature,
        }
        if (
            self.metadata.provider_id == "groq"
            and urlsplit(connection.base_url).hostname == "api.groq.com"
            and model_id in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}
            and reasoning_effort in {"low", "medium", "high"}
        ):
            body["reasoning_effort"] = reasoning_effort
            # Leave room for the complete source plus the model's reasoning.
            # This is a ceiling, not a request to produce additional text.
            body["max_completion_tokens"] = max(
                4096, min(16384, len(source_message) + 1024)
            )
        response = self.http.request(
            "POST",
            normalize_provider_url(
                connection.base_url, self._VERSION, "chat/completions"
            ),
            provider=self.metadata.provider_id,
            operation="text_generation",
            cancel_token=cancel_token,
            safe_to_retry=False,
            headers=self._request_headers(connection),
            allow_redirects=False,
            json=body,
        )
        payload = self.http.json(
            response, provider=self.metadata.provider_id, operation="text_generation"
        )
        if (
            isinstance(payload, Mapping)
            and isinstance(payload.get("choices"), list)
            and payload["choices"]
            and isinstance(payload["choices"][0], Mapping)
            and payload["choices"][0].get("finish_reason") == "length"
        ):
            raise _invalid_response_error(
                self.http, response, self.metadata.provider_id, "text_generation"
            )
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            content = None
        text = content.strip() if isinstance(content, str) else ""
        if not text:
            raise _invalid_response_error(
                self.http, response, self.metadata.provider_id, "text_generation"
            )
        return text

    def stream_text(
        self,
        request: RewriteRequest,
        connection: ProviderConnection,
        on_delta: Callable[[str], None],
        cancel_token=None,
    ) -> RewriteResult:
        """Generate text and report each piece as the provider sends it."""
        self.require(ProviderCapability.TEXT_GENERATION)
        self._require_connection(connection)
        model_id = str(request.model or "").strip()
        if not model_id:
            raise ProviderConfigurationError(
                self.metadata.provider_id,
                f"No {self.metadata.display_name} text model",
                ProviderCapability.TEXT_GENERATION,
            )
        provider = self.metadata.provider_id
        content = request.source_message
        if request.image_jpeg:
            encoded = base64.b64encode(request.image_jpeg).decode("ascii")
            content = [
                {"type": "text", "text": request.source_message},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                },
            ]
        response = self.http.request(
            "POST",
            normalize_provider_url(
                connection.base_url, self._VERSION, "chat/completions"
            ),
            provider=provider,
            operation="text_generation",
            cancel_token=cancel_token,
            safe_to_retry=False,
            headers={
                **self._request_headers(connection),
                "Accept": "text/event-stream",
            },
            allow_redirects=False,
            stream=True,
            json={
                "model": model_id,
                "messages": [
                    {"role": "system", "content": request.instruction},
                    {"role": "user", "content": content},
                ],
                "temperature": request.temperature,
                "stream": True,
            },
        )
        parts: list[str] = []
        try:
            for event in _server_sent_events(
                response, cancel_token, provider, self.http
            ):
                if event == "[DONE]":
                    break
                try:
                    payload = json.loads(event)
                    choice = payload["choices"][0] if payload.get("choices") else {}
                except (ValueError, TypeError, KeyError, AttributeError):
                    raise _invalid_response_error(
                        self.http, response, provider, "text_generation"
                    ) from None
                if not isinstance(choice, Mapping):
                    raise _invalid_response_error(
                        self.http, response, provider, "text_generation"
                    )
                delta = choice.get("delta")
                content = delta.get("content") if isinstance(delta, Mapping) else None
                if isinstance(content, str) and content:
                    parts.append(content)
                    on_delta(content)
                if choice.get("finish_reason") == "length":
                    raise _invalid_response_error(
                        self.http, response, provider, "text_generation"
                    )
        finally:
            response.close()
        text = "".join(parts).strip()
        if not text:
            raise _invalid_response_error(
                self.http, response, provider, "text_generation"
            )
        return RewriteResult(text, provider, model_id)

    def rewrite(
        self, request: RewriteRequest, connection: ProviderConnection, cancel_token=None
    ) -> RewriteResult:
        text = self._generate_text(
            request.model,
            request.instruction,
            request.source_message,
            request.temperature,
            connection,
            cancel_token,
            reasoning_effort=request.reasoning_effort,
        )
        return RewriteResult(text, self.metadata.provider_id, request.model)

    def translate(
        self,
        request: TranslationRequest,
        connection: ProviderConnection,
        cancel_token=None,
    ) -> TranslationResult:
        text = self._generate_text(
            request.model,
            request.instruction,
            request.source_message,
            request.temperature,
            connection,
            cancel_token,
        )
        return TranslationResult(
            text,
            self.metadata.provider_id,
            request.model,
            request.target_language,
        )
