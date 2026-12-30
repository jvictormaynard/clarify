"""Typed configuration and local persistence boundaries.

The desktop application deliberately keeps its JSON files small and human
readable.  This module owns the file format, migrations, and atomic writes so
callers do not need to know where user data lives or how it is encoded.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from abc import ABC, abstractmethod
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

from shared.dictation_policy import DictationCleanupLevel, cleanup_level
from shared.writing_style_policy import WritingStyle, writing_style

from provider_registry import PROVIDER_IDS, PROVIDER_REGISTRY
from provider_types import ProviderCapability, ProviderError
from hotkey_config import HotkeySettings
from meeting_prompts import DEFAULT_PROMPTS, MeetingPrompt, config_prompts
from microphone_controls import (
    MicrophoneSettings,
    RecordingControls,
)
from secret_store import (
    SecretStore,
    SecretStoreError,
    SecretStoreUnavailableError,
    create_secret_store,
)
from apple_clarity_provider import PROVIDER_ID as APPLE_CLARITY_PROVIDER_ID
from workflow_config import (
    DEFAULT_WORKFLOW_PROMPTS,
    WORKFLOW_SCOPES,
    WorkflowConfig,
    WorkflowConfigurationError,
    WorkflowRoute,
    WorkflowScope,
    normalize_workflow_scope,
    validate_workflow_config,
    validate_workflow_route,
)
from voice_translation import VoiceTranslationConfig
from text_actions import TextActionSettings

__all__ = [
    "AppConfig",
    "ApplicationRepositories",
    "ConfigRepository",
    "LocalConfigRepository",
    "LocalUsageStatsRepository",
    "ProviderConfig",
    "ProviderSelection",
    "StartupSettings",
    "UIPreferences",
    "WorkflowConfig",
    "WorkflowConfigurationError",
    "WorkflowRoute",
    "WorkflowScope",
    "environment_defaults",
    "migrate_config_payload",
    "normalize_workflow_scope",
    "validate_workflow_config",
    "validate_workflow_route",
    "MicrophoneSettings",
    "RecordingControls",
]


CONFIG_SCHEMA_VERSION = 7
STATS_SCHEMA_VERSION = 1
# Consent for the old relay does not cover Railway's HTTP logs.
DIRECT_METRICS_CONSENT = "direct_usage_metrics_enabled"
SUPPORTED_PROVIDERS = PROVIDER_IDS
PROVIDER_SECRET_KEYS = {
    "gemini": "gemini_api_key",
    "openai": "openai_api_key",
    "groq": "groq_api_key",
}
SUPPORTED_UI_MODES = ("prompt",)
SUPPORTED_INTERFACE_LANGUAGES = ("en", "pt", "es", "de", "ru")
SUPPORTED_LANGUAGES = ("auto", *SUPPORTED_INTERFACE_LANGUAGES)


def environment_defaults(
    environment: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Return startup defaults for the typed configuration boundary.

    The precedence is persisted configuration, then environment variables,
    then built-in defaults.  Environment values therefore remain useful for
    first-run/headless startup while an existing user's explicit settings are
    not silently replaced on every launch.
    """

    env = os.environ if environment is None else environment
    return {
        "transcription_provider": "gemini",
        "gemini_api_key": env.get("GEMINI_API_KEY", env.get("API_KEY", "")),
        "gemini_base_url": env.get(
            "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
        ),
        "gemini_model": env.get("GEMINI_MODEL", "gemini-2.5-flash"),
        "openai_api_key": env.get("OPENAI_API_KEY", ""),
        "openai_base_url": env.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        "openai_audio_model": env.get("OPENAI_AUDIO_MODEL", "whisper-1"),
        "openai_text_model": env.get("OPENAI_TEXT_MODEL", "gpt-4o-mini"),
        "groq_api_key": env.get("GROQ_API_KEY", ""),
        "groq_base_url": env.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        "groq_audio_model": env.get("GROQ_AUDIO_MODEL", "whisper-large-v3-turbo"),
        "groq_text_model": env.get("GROQ_TEXT_MODEL", "llama-3.3-70b-versatile"),
        "chatgpt_audio_model": "",
        "chatgpt_text_model": "",
        "local_asr_model": env.get("LOCAL_ASR_MODEL", "ggml-small"),
        "local_asr_cloud_refinement": False,
        "refinement_provider": env.get("REFINEMENT_PROVIDER", ""),
        "refinement_model": env.get("REFINEMENT_MODEL", ""),
        "ui_mode": "prompt",
        "ui_language": "auto",
        # Transcript history is deliberately opt-in.  Keeping these values in
        # the typed repository means the UI can apply one atomic preference
        # change without teaching the history file about configuration.
        "history_enabled": False,
        DIRECT_METRICS_CONSENT: False,
        "experimental_audio_history": False,
        "automatic_updates": False,
        "history_retention_days": 30,
        "autostart": False,
        "voice_translation": VoiceTranslationConfig().to_mapping(),
        # The nested value is intentionally present in the defaults mapping so
        # first-run and legacy flat files both receive the same typed bindings.
        # HotkeySettings.from_mapping() repairs malformed entries one by one.
        "hotkeys": HotkeySettings.defaults().to_mapping(),
        "microphone": MicrophoneSettings.defaults().to_mapping(),
        "recording_controls": RecordingControls.defaults().to_mapping(),
    }


@dataclass(frozen=True)
class ProviderConfig:
    """Settings for one provider, including its endpoint and model IDs."""

    api_key: str = ""
    base_url: str = ""
    audio_model: str = ""
    text_model: str = ""


@dataclass(frozen=True)
class ProviderSelection:
    """The models selected for transcription and text refinement."""

    transcription_provider: str = "gemini"
    refinement_provider: str = "openai"
    refinement_model: str = "gpt-4o-mini"


@dataclass(frozen=True)
class UIPreferences:
    mode: str = "prompt"
    language: str = "en"

    def __post_init__(self):
        # Keep the old wire value while removing the user-facing mode choice.
        object.__setattr__(self, "mode", "prompt")


@dataclass(frozen=True)
class StartupSettings:
    """Settings that affect launch behavior.

    Windows registry state remains managed by the platform adapter; this
    field is available to callers that need a typed launch preference.
    """

    autostart: bool = False


@dataclass(frozen=True)
class AppConfig:
    """Versioned, typed representation of the persisted application config."""

    schema_version: int = CONFIG_SCHEMA_VERSION
    selection: ProviderSelection = field(default_factory=ProviderSelection)
    gemini: ProviderConfig = field(default_factory=ProviderConfig)
    openai: ProviderConfig = field(default_factory=ProviderConfig)
    groq: ProviderConfig = field(default_factory=ProviderConfig)
    local_asr: ProviderConfig = field(default_factory=ProviderConfig)
    opencode: ProviderConfig = field(default_factory=ProviderConfig)
    apple_clarity: ProviderConfig = field(default_factory=ProviderConfig)
    chatgpt: ProviderConfig = field(
        default_factory=lambda: ProviderConfig(base_url="https://api.openai.com/v1")
    )
    ui: UIPreferences = field(default_factory=UIPreferences)
    startup: StartupSettings = field(default_factory=StartupSettings)
    local_asr_cloud_refinement: bool = False
    dictation_cleanup_level: DictationCleanupLevel | None = None
    dictation_writing_style: WritingStyle | None = None
    local_asr_device: str = "auto"
    local_asr_streaming: bool = False
    recognition_language: str = "auto"
    interface_language: str = "auto"
    history_enabled: bool = False
    usage_metrics_enabled: bool = False
    experimental_audio_history: bool = False
    automatic_updates: bool = False
    onboarding_completed: bool = False
    onboarding_practice_pending: bool = False
    history_retention_days: int | None = 30
    hotkeys: HotkeySettings = field(default_factory=HotkeySettings.defaults)
    workflows: WorkflowConfig = field(default_factory=WorkflowConfig)
    text_actions: TextActionSettings | None = None
    meeting_prompts: tuple[MeetingPrompt, ...] = DEFAULT_PROMPTS
    voice_translation: VoiceTranslationConfig = field(
        default_factory=VoiceTranslationConfig
    )
    microphone: MicrophoneSettings = field(default_factory=MicrophoneSettings.defaults)
    recording_controls: RecordingControls = field(
        default_factory=RecordingControls.defaults
    )

    @classmethod
    def from_mapping(
        cls,
        values: Mapping[str, Any] | None,
        defaults: Mapping[str, Any] | None = None,
    ) -> "AppConfig":
        """Build a safe config from flat or workflow-scoped JSON.

        Explicit values on a nested workflow route override flat defaults.
        """

        source: dict[str, Any] = {}
        if defaults:
            source.update(defaults)
        if isinstance(values, Mapping):
            source.update({key: value for key, value in values.items()})

        def string(key: str, fallback: str = "") -> str:
            value = source.get(key, fallback)
            return value if isinstance(value, str) else fallback

        def choice(key: str, choices: tuple[str, ...], fallback: str) -> str:
            value = string(key, fallback).strip().lower()
            return value if value in choices else fallback

        provider = choice("transcription_provider", SUPPORTED_PROVIDERS, "gemini")
        requested_refinement_provider = string("refinement_provider").strip().lower()
        refinement_provider = choice(
            "refinement_provider", SUPPORTED_PROVIDERS, "openai"
        )
        refinement_fallback = (
            not requested_refinement_provider
            or requested_refinement_provider not in SUPPORTED_PROVIDERS
            or not PROVIDER_REGISTRY.supports(
                refinement_provider, ProviderCapability.TEXT_GENERATION
            )
        )
        if refinement_fallback:
            refinement_provider = (
                provider
                if (
                    PROVIDER_REGISTRY.supports(
                        provider, ProviderCapability.TEXT_GENERATION
                    )
                    and not PROVIDER_REGISTRY.supports(
                        provider, ProviderCapability.MULTIMODAL_AUDIO
                    )
                )
                else "openai"
            )

        provider_defaults = {
            metadata.provider_id: {
                "base_url": metadata.default_base_url,
                "audio_model": metadata.default_audio_model,
                "text_model": metadata.default_text_model,
            }
            for metadata in PROVIDER_REGISTRY.metadata
        }

        def provider_config(name: str) -> ProviderConfig:
            metadata = PROVIDER_REGISTRY.describe(name)
            defaults_for_provider = provider_defaults[name]
            if name in {"chatgpt", "opencode", "apple_clarity"}:
                return ProviderConfig(
                    base_url=metadata.default_base_url,
                    text_model=string(metadata.text_model_key),
                )
            audio_model = string(
                metadata.audio_model_key, defaults_for_provider["audio_model"]
            )
            audio_model = PROVIDER_REGISTRY.canonical_audio_model(name, audio_model)
            return ProviderConfig(
                api_key=string(f"{name}_api_key"),
                base_url=string(f"{name}_base_url", defaults_for_provider["base_url"]),
                audio_model=audio_model,
                # Gemini historically stores its shared multimodal model only
                # in ``gemini_model``; do not synthesize a new text-model field
                # in the typed legacy adapter.
                text_model=(
                    ""
                    if name == "gemini"
                    else string(
                        metadata.text_model_key, defaults_for_provider["text_model"]
                    )
                ),
            )

        # A model saved for an invalid/transcription-only provider is not
        # meaningful for the text-capable fallback and must not survive the
        # normalization step.
        refinement_model = "" if refinement_fallback else string("refinement_model")
        if not refinement_model:
            metadata = PROVIDER_REGISTRY.describe(refinement_provider)
            refinement_model = (
                string(metadata.text_model_key) or metadata.default_text_model
            )

        mode = "prompt"
        language = choice("ui_language", SUPPORTED_LANGUAGES, "en")
        autostart = source.get("autostart", False)
        if not isinstance(autostart, bool):
            autostart = False
        local_asr_cloud_refinement = source.get("local_asr_cloud_refinement", False)
        if not isinstance(local_asr_cloud_refinement, bool):
            local_asr_cloud_refinement = False
        history_enabled = source.get("history_enabled", False)
        if not isinstance(history_enabled, bool):
            history_enabled = False
        history_retention_days = source.get("history_retention_days", 30)
        if history_retention_days is not None:
            if (
                isinstance(history_retention_days, bool)
                or not isinstance(history_retention_days, int)
                or history_retention_days < 0
            ):
                history_retention_days = 30

        if isinstance(values, Mapping) and values:
            if "hotkeys" in values and values.get("hotkeys") is not None:
                hotkey_payload = values.get("hotkeys")
            else:
                # A persisted pre-voice config has no nested binding object.
                # Read only its legacy flat fields so environment defaults do
                # not silently introduce Alt+V during an upgrade.
                hotkey_payload = {
                    key: values[key]
                    for key in (
                        "recording_hotkey",
                        "rewrite_hotkey",
                        "translation_hotkey",
                        "toggle_visibility",
                        "recording_activation_mode",
                    )
                    if key in values
                }
        else:
            # No payload means a first run: the defaults intentionally include
            # the new voice-translation binding.
            hotkey_payload = source
        hotkeys = HotkeySettings.from_mapping(hotkey_payload)
        # A short-lived pre-release spelling used the activation mode at the
        # top level. Keep accepting it while writing the versioned nested
        # representation below.
        if "recording_activation_mode" in source:
            try:
                hotkeys = HotkeySettings(
                    hotkeys.hotkeys, source["recording_activation_mode"]
                )
            except ValueError:
                pass
        voice_values = source.get("voice_translation")
        try:
            voice_translation = VoiceTranslationConfig.from_mapping(
                voice_values if isinstance(voice_values, Mapping) else None
            )
        except ValueError:
            # Keep startup resilient to a hand-edited future/invalid section;
            # the dedicated settings/apply boundary reports invalid routes
            # before a provider request is attempted.
            voice_translation = VoiceTranslationConfig()

        supplied_values = values if isinstance(values, Mapping) else {}
        if "microphone" in supplied_values:
            microphone_values = supplied_values["microphone"]
        elif "microphone_settings" in supplied_values:
            microphone_values = supplied_values["microphone_settings"]
        elif (
            "selected_microphone_id" in supplied_values
            or "microphone_id" in supplied_values
        ):
            # Accept the short-lived flat spelling used by the initial
            # microphone foundation while writing only the typed nested form.
            # Inspect the supplied payload before merging defaults: the
            # default nested mapping must not mask a persisted legacy ID.
            microphone_values = {
                "selected_id": supplied_values.get(
                    "selected_microphone_id", supplied_values.get("microphone_id")
                ),
            }
        else:
            microphone_values = source.get(
                "microphone", source.get("microphone_settings")
            )
            if microphone_values is None:
                microphone_values = {
                    "selected_id": source.get(
                        "selected_microphone_id", source.get("microphone_id")
                    ),
                }
        try:
            microphone = MicrophoneSettings.from_mapping(microphone_values)
        except (TypeError, ValueError):
            microphone = MicrophoneSettings.defaults()

        if "recording_controls" in supplied_values:
            recording_values = supplied_values["recording_controls"]
        elif "recording" in supplied_values:
            # The legacy alias must be selected from the supplied payload
            # before built-in nested defaults are allowed to mask it.
            recording_values = supplied_values["recording"]
        else:
            recording_values = source.get("recording_controls", source.get("recording"))
        try:
            recording_controls = RecordingControls.from_mapping(recording_values)
        except (TypeError, ValueError):
            recording_controls = RecordingControls.defaults()
        route_defaults = WorkflowConfig(
            transcription=WorkflowRoute(
                provider_id=provider,
                model_id=PROVIDER_REGISTRY.canonical_audio_model(
                    provider,
                    provider_config(provider).audio_model,
                ),
                prompt=DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.TRANSCRIPTION.value],
            ),
            refinement=WorkflowRoute(
                provider_id=refinement_provider,
                model_id=refinement_model,
                prompt=DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.REFINEMENT.value],
            ),
            rewrite=WorkflowRoute(
                provider_id=refinement_provider,
                model_id=refinement_model,
                prompt=DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.REWRITE.value],
            ),
            translation=WorkflowRoute(
                provider_id=refinement_provider,
                model_id=refinement_model,
                prompt=DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.TRANSLATION.value],
            ),
            local_asr_refinement=WorkflowRoute(
                provider_id=refinement_provider,
                model_id=refinement_model,
                prompt=DEFAULT_WORKFLOW_PROMPTS[
                    WorkflowScope.LOCAL_ASR_REFINEMENT.value
                ],
                enabled=local_asr_cloud_refinement,
            ),
        )
        workflow_values = source.get("workflows")
        workflows = WorkflowConfig.from_mapping(
            workflow_values if isinstance(workflow_values, Mapping) else None,
            defaults=route_defaults,
        )
        # Canonicalize persisted audio aliases while leaving unsupported
        # combinations for the explicit apply/test validation boundary.
        try:
            transcription = workflows.transcription
            workflows = workflows.with_route(
                WorkflowScope.TRANSCRIPTION,
                replace(
                    transcription,
                    model_id=PROVIDER_REGISTRY.canonical_audio_model(
                        transcription.provider_id, transcription.model_id
                    ),
                ),
            )
        except (ProviderError, ValueError):
            pass

        workflow_mapping: dict[str, Any] = {}
        if isinstance(workflow_values, Mapping):
            # Mirror WorkflowConfig.from_mapping() here so compatibility
            # fields are derived from the same effective route regardless of
            # whether callers used canonical scopes or a documented alias.
            canonical_values: dict[str, Any] = {}
            alias_values: dict[str, Any] = {}
            for raw_scope, route in workflow_values.items():
                normalized = normalize_workflow_scope(raw_scope)
                if normalized not in WORKFLOW_SCOPES:
                    continue
                raw_value = (
                    (
                        raw_scope.value
                        if isinstance(raw_scope, WorkflowScope)
                        else str(raw_scope or "")
                    )
                    .strip()
                    .lower()
                )
                if raw_value == normalized:
                    canonical_values[normalized] = route
                else:
                    alias_values[normalized] = route
            workflow_mapping.update(alias_values)
            workflow_mapping.update(canonical_values)
        effective_transcription_provider = (
            workflows.transcription.provider_id
            if "transcription" in workflow_mapping
            else provider
        )
        effective_refinement_provider = (
            workflows.refinement.provider_id
            if "refinement" in workflow_mapping
            else refinement_provider
        )
        effective_refinement_model = (
            workflows.refinement.model_id
            if "refinement" in workflow_mapping
            else refinement_model
        )
        if workflows.local_asr_refinement.provider_id == APPLE_CLARITY_PROVIDER_ID:
            local_asr_cloud_refinement = False
        elif "local_asr_refinement" in workflow_mapping and isinstance(
            workflows.local_asr_refinement.enabled, bool
        ):
            local_asr_cloud_refinement = workflows.local_asr_refinement.enabled

        provider_configs = {
            name: provider_config(name) for name in PROVIDER_REGISTRY.provider_ids
        }
        if "transcription" in workflow_mapping:
            route = workflows.transcription
            selected_config = provider_configs.get(route.provider_id)
            route_model = str(route.model_id or "").strip()
            if selected_config is not None and route_model:
                # Keep flat and nested selectors in sync on the next save.
                provider_configs[route.provider_id] = replace(
                    selected_config, audio_model=route_model
                )

        return cls(
            schema_version=CONFIG_SCHEMA_VERSION,
            selection=ProviderSelection(
                effective_transcription_provider,
                effective_refinement_provider,
                effective_refinement_model,
            ),
            gemini=provider_configs["gemini"],
            openai=provider_configs["openai"],
            groq=provider_configs["groq"],
            local_asr=provider_configs["local_asr"],
            chatgpt=provider_configs["chatgpt"],
            opencode=provider_configs["opencode"],
            apple_clarity=provider_configs["apple_clarity"],
            ui=UIPreferences(mode, language),
            startup=StartupSettings(autostart),
            local_asr_cloud_refinement=local_asr_cloud_refinement,
            dictation_cleanup_level=_config_cleanup_level(
                source.get("dictation_cleanup_level")
            ),
            dictation_writing_style=_config_writing_style(source),
            local_asr_device=__import__("local_asr_catalog").normalize_device(
                source.get("local_asr_device")
            ),
            local_asr_streaming=source.get("local_asr_streaming") is True,
            interface_language=choice(
                "interface_language", ("auto", *SUPPORTED_INTERFACE_LANGUAGES), "auto"
            ),
            recognition_language=choice(
                "recognition_language", SUPPORTED_LANGUAGES, "auto"
            ),
            history_enabled=history_enabled,
            usage_metrics_enabled=source.get(DIRECT_METRICS_CONSENT) is True,
            experimental_audio_history=source.get("experimental_audio_history") is True,
            automatic_updates=source.get("automatic_updates") is True,
            onboarding_completed=source.get("onboarding_completed", bool(values))
            is True,
            onboarding_practice_pending=source.get("onboarding_practice_pending")
            is True,
            history_retention_days=history_retention_days,
            hotkeys=hotkeys,
            workflows=workflows,
            text_actions=_config_text_actions(source, workflows, hotkeys),
            meeting_prompts=config_prompts(source),
            voice_translation=voice_translation,
            microphone=microphone,
            recording_controls=recording_controls,
        )

    def to_mapping(self) -> dict[str, Any]:
        """Serialize nested workflow routes plus legacy compatibility fields."""

        return {
            "schema_version": CONFIG_SCHEMA_VERSION,
            "transcription_provider": self.selection.transcription_provider,
            "gemini_api_key": self.gemini.api_key,
            "gemini_base_url": self.gemini.base_url,
            "gemini_model": self.gemini.audio_model,
            "openai_api_key": self.openai.api_key,
            "openai_base_url": self.openai.base_url,
            "openai_audio_model": self.openai.audio_model,
            "openai_text_model": self.openai.text_model,
            "groq_api_key": self.groq.api_key,
            "groq_base_url": self.groq.base_url,
            "groq_audio_model": self.groq.audio_model,
            "groq_text_model": self.groq.text_model,
            "chatgpt_text_model": self.chatgpt.text_model,
            "opencode_text_model": self.opencode.text_model,
            "local_asr_model": self.local_asr.audio_model,
            "local_asr_cloud_refinement": self.local_asr_cloud_refinement,
            "dictation_cleanup_level": self.dictation_cleanup_level,
            "dictation_writing_style": self.dictation_writing_style.value
            if self.dictation_writing_style is not None
            else None,
            "local_asr_device": self.local_asr_device,
            "local_asr_streaming": self.local_asr_streaming,
            "recognition_language": self.recognition_language,
            "interface_language": self.interface_language,
            "refinement_provider": self.selection.refinement_provider,
            "refinement_model": self.selection.refinement_model,
            "ui_mode": self.ui.mode,
            "ui_language": self.ui.language,
            "autostart": self.startup.autostart,
            "history_enabled": self.history_enabled,
            DIRECT_METRICS_CONSENT: self.usage_metrics_enabled,
            "experimental_audio_history": self.experimental_audio_history,
            "automatic_updates": self.automatic_updates,
            "onboarding_completed": self.onboarding_completed,
            "onboarding_practice_pending": self.onboarding_practice_pending,
            "history_retention_days": self.history_retention_days,
            "hotkeys": self.hotkeys.to_mapping(),
            "workflows": self.workflows.to_mapping(),
            "text_actions": self.text_actions.to_mapping()
            if self.text_actions is not None
            else TextActionSettings.migrate(self.workflows, self.hotkeys).to_mapping(),
            "meeting_prompts": [prompt.to_mapping() for prompt in self.meeting_prompts],
            "voice_translation": self.voice_translation.to_mapping(),
            "microphone": self.microphone.to_mapping(),
            "recording_controls": self.recording_controls.to_mapping(),
        }

    def workflow(self, scope: WorkflowScope | str) -> WorkflowRoute:
        return self.workflows.route(scope)


def _version(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _config_text_actions(source, workflows, hotkeys):
    try:
        return TextActionSettings.from_mapping(
            source.get("text_actions"), workflows, hotkeys
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        if _version(source.get("schema_version")) <= CONFIG_SCHEMA_VERSION:
            raise
        # Newer files can use an unknown action representation. Existing routes
        # remain readable; require_writable/save still reject this file.
        return TextActionSettings.migrate(workflows, hotkeys)


def _migrate_legacy_to_v1(payload: dict[str, Any]) -> dict[str, Any]:
    migrated = dict(payload)
    migrated["schema_version"] = 1
    return migrated


def _migrate_v1_to_v2(payload: dict[str, Any]) -> dict[str, Any]:
    """Split the shared legacy refinement route into workflow scopes."""
    migrated = dict(payload)
    existing = migrated.get("workflows")
    workflows: dict[str, Any] = {}
    if isinstance(existing, Mapping):
        # Canonical scope names must win over aliases when both are present;
        # otherwise a generated canonical default below can hide an authored
        # route such as ``dictation`` or ``text_refinement``.
        canonical_values: dict[str, Any] = {}
        alias_values: dict[str, Any] = {}
        for raw_scope, route in existing.items():
            normalized = normalize_workflow_scope(raw_scope)
            if normalized not in WORKFLOW_SCOPES:
                workflows[str(raw_scope)] = route
                continue
            raw_value = (
                (
                    raw_scope.value
                    if isinstance(raw_scope, WorkflowScope)
                    else str(raw_scope or "")
                )
                .strip()
                .lower()
            )
            if raw_value == normalized:
                canonical_values[normalized] = route
            else:
                alias_values[normalized] = route
        workflows.update(alias_values)
        workflows.update(canonical_values)

    def string(key: str, fallback: str = "") -> str:
        value = migrated.get(key, fallback)
        return value.strip() if isinstance(value, str) else fallback

    transcription_provider = string("transcription_provider", "gemini").lower()
    if transcription_provider not in SUPPORTED_PROVIDERS:
        transcription_provider = "gemini"
    requested_refinement_provider = string("refinement_provider").lower()
    refinement_provider = requested_refinement_provider
    refinement_fallback = False
    if refinement_provider not in SUPPORTED_PROVIDERS:
        refinement_fallback = True
        refinement_provider = (
            transcription_provider
            if transcription_provider in ("openai", "groq")
            else "openai"
        )
    if not PROVIDER_REGISTRY.supports(
        refinement_provider, ProviderCapability.TEXT_GENERATION
    ):
        refinement_fallback = True
        refinement_provider = (
            transcription_provider
            if (
                PROVIDER_REGISTRY.supports(
                    transcription_provider, ProviderCapability.TEXT_GENERATION
                )
                and not PROVIDER_REGISTRY.supports(
                    transcription_provider, ProviderCapability.MULTIMODAL_AUDIO
                )
            )
            else "openai"
        )
    defaults = {
        "gemini": ("gemini-2.5-flash", "gemini-2.5-flash"),
        "openai": ("whisper-1", "gpt-4o-mini"),
        "groq": ("whisper-large-v3-turbo", "llama-3.3-70b-versatile"),
        "local_asr": ("ggml-small", ""),
    }
    transcription_model = string(
        "gemini_model"
        if transcription_provider == "gemini"
        else f"{transcription_provider}_audio_model",
        defaults.get(transcription_provider, ("", ""))[0],
    )
    if transcription_provider == "gemini":
        transcription_model = transcription_model or defaults["gemini"][0]
    refinement_model = (
        ""
        if refinement_fallback
        else string(
            "refinement_model",
            string(
                f"{refinement_provider}_text_model",
                defaults.get(refinement_provider, ("", ""))[1],
            ),
        )
    )
    local_enabled = migrated.get("local_asr_cloud_refinement", False)
    local_enabled = local_enabled if isinstance(local_enabled, bool) else False

    defaults_for_scope = {
        WorkflowScope.TRANSCRIPTION.value: {
            "provider_id": transcription_provider,
            "model_id": transcription_model,
            "prompt": DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.TRANSCRIPTION.value],
            "custom_endpoint": "",
            "enabled": True,
            "independent": False,
        },
        WorkflowScope.REFINEMENT.value: {
            "provider_id": refinement_provider,
            "model_id": refinement_model,
            "prompt": DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.REFINEMENT.value],
            "custom_endpoint": "",
            "enabled": True,
            "independent": False,
        },
        WorkflowScope.REWRITE.value: {
            "provider_id": refinement_provider,
            "model_id": refinement_model,
            "prompt": DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.REWRITE.value],
            "custom_endpoint": "",
            "enabled": True,
            "independent": False,
        },
        WorkflowScope.TRANSLATION.value: {
            "provider_id": refinement_provider,
            "model_id": refinement_model,
            "prompt": DEFAULT_WORKFLOW_PROMPTS[WorkflowScope.TRANSLATION.value],
            "custom_endpoint": "",
            "enabled": True,
            "independent": False,
        },
        WorkflowScope.LOCAL_ASR_REFINEMENT.value: {
            "provider_id": refinement_provider,
            "model_id": refinement_model,
            "prompt": DEFAULT_WORKFLOW_PROMPTS[
                WorkflowScope.LOCAL_ASR_REFINEMENT.value
            ],
            "custom_endpoint": "",
            "enabled": local_enabled,
            "independent": False,
        },
    }
    for scope, default in defaults_for_scope.items():
        if not str(default.get("model_id", "")).strip():
            try:
                metadata = PROVIDER_REGISTRY.describe(default["provider_id"])
                default["model_id"] = (
                    metadata.default_audio_model
                    if scope == WorkflowScope.TRANSCRIPTION.value
                    else metadata.default_text_model
                )
            except (ProviderError, KeyError, ValueError):
                pass
        if not isinstance(workflows.get(scope), Mapping):
            workflows[scope] = default
        else:
            # Do not overwrite a partially authored future route.  Missing
            # fields receive deterministic defaults and the migration remains
            # idempotent when called again.
            route = dict(workflows[scope])
            # Rewrite/translation entries may be authored scoped routes from
            # before the provenance marker existed.  Primary routes and the
            # local refinement route historically inherit the flat selectors
            # unless the scoped settings controller records an explicit edit.
            if scope in (WorkflowScope.REWRITE.value, WorkflowScope.TRANSLATION.value):
                route.setdefault("independent", True)
            # A v1 route may override the shared legacy provider while
            # omitting its model.  Canonicalize route aliases before filling
            # missing fields, then derive that model from the route provider;
            # otherwise a Groq route could inherit OpenAI's text model and
            # fail only when the workflow is first used.
            for canonical, aliases in (
                ("provider_id", ("provider",)),
                ("model_id", ("model",)),
                ("custom_endpoint", ("endpoint", "base_url")),
            ):
                if canonical not in route:
                    for alias in aliases:
                        if alias in route:
                            route[canonical] = route[alias]
                            break
            route_provider = route.get("provider_id", default["provider_id"])
            if not isinstance(route_provider, str) or not route_provider.strip():
                route_provider = default["provider_id"]
            route_provider = route_provider.strip().lower()
            route_model = str(route.get("model_id", "") or "").strip()
            if not route_model:
                try:
                    metadata = PROVIDER_REGISTRY.describe(route_provider)
                    route["model_id"] = (
                        metadata.default_audio_model
                        if scope == WorkflowScope.TRANSCRIPTION.value
                        else metadata.default_text_model
                    )
                except (ProviderError, KeyError, ValueError):
                    # Preserve the legacy fallback for unknown providers; the
                    # normal validation boundary will report that bad route.
                    pass
            for key, value in default.items():
                route.setdefault(key, value)
            workflows[scope] = route
    migrated["workflows"] = workflows
    migrated["schema_version"] = 2
    return migrated


def _config_cleanup_level(value):
    try:
        return cleanup_level(value)
    except ValueError:
        return None


def _migrate_v2_to_v3(payload: dict[str, Any]) -> dict[str, Any]:
    # v2 readers already refuse writes to a future schema. Keep that downgrade
    # protection instead of allowing them to silently erase the new preference.
    return {**payload, "schema_version": 3}


def _config_writing_style(source):
    value = source.get("dictation_writing_style")
    if "dictation_writing_style" not in source:
        legacy = source.get("application_writing_styles")
        value = legacy.get("default_style") if isinstance(legacy, Mapping) else None
    try:
        return writing_style(value)
    except ValueError:
        return None


def _migrate_v3_to_v4(payload: dict[str, Any]) -> dict[str, Any]:
    return {**payload, "schema_version": 4}


def _migrate_v4_to_v5(payload: dict[str, Any]) -> dict[str, Any]:
    # AppConfig materializes missing actions only after effective routes and
    # environment defaults have been resolved. Older readers must refuse saves.
    return {**payload, "schema_version": 5}


def _migrate_v5_to_v6(payload: dict[str, Any]) -> dict[str, Any]:
    # Older readers must not erase the general writing-style preference.
    return {**payload, "schema_version": 6}


def _migrate_v6_to_v7(payload: dict[str, Any]) -> dict[str, Any]:
    # Keep the general tone while retiring executable-specific rules. The new
    # schema makes older readers refuse writes rather than erase this choice.
    migrated = dict(payload)
    legacy = migrated.pop("application_writing_styles", None)
    if "dictation_writing_style" not in migrated:
        migrated["dictation_writing_style"] = (
            legacy.get("default_style") if isinstance(legacy, Mapping) else None
        )
    return {**migrated, "schema_version": 7}


CONFIG_MIGRATIONS = {
    0: _migrate_legacy_to_v1,
    1: _migrate_v1_to_v2,
    2: _migrate_v2_to_v3,
    3: _migrate_v3_to_v4,
    4: _migrate_v4_to_v5,
    5: _migrate_v5_to_v6,
    6: _migrate_v6_to_v7,
}


def migrate_config_payload(payload: Any) -> dict[str, Any]:
    """Apply ordered config migrations; repeated application is a no-op."""

    if not isinstance(payload, Mapping):
        return {"schema_version": CONFIG_SCHEMA_VERSION}
    migrated = dict(payload)
    version = _version(migrated.get("schema_version"))
    # Future files are read in a compatibility mode: known fields are still
    # available, while unknown fields are never trusted or executed.
    if version > CONFIG_SCHEMA_VERSION:
        return migrated
    while version < CONFIG_SCHEMA_VERSION:
        migration = CONFIG_MIGRATIONS.get(version)
        if migration is None:
            break
        migrated = migration(migrated)
        next_version = _version(migrated.get("schema_version"))
        if next_version <= version:
            break
        version = next_version
    migrated["ui_mode"] = "prompt"
    migrated["schema_version"] = min(version, CONFIG_SCHEMA_VERSION)
    return migrated


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def _read_json_mapping(path: Path) -> dict[str, Any] | None:
    """Read a JSON object for a pre-write schema check, if one exists."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return dict(payload) if isinstance(payload, Mapping) else None


class ConfigRepository(ABC):
    """Application-facing configuration persistence interface."""

    def snapshot_guard(self):
        """Pin a compound read/write; lock-free repositories need no guard."""
        return nullcontext()

    @abstractmethod
    def load(self) -> AppConfig:
        raise NotImplementedError

    @abstractmethod
    def save(self, config: AppConfig) -> None:
        raise NotImplementedError

    @abstractmethod
    def apply(self, config: AppConfig) -> AppConfig:
        """Validate and atomically persist a complete application config."""
        raise NotImplementedError


class UsageStatsRepository(ABC):
    """Application-facing anonymous usage persistence interface."""

    @abstractmethod
    def load_events(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def append(self, event: Mapping[str, Any]) -> None:
        raise NotImplementedError


class UnsupportedSchemaVersionError(OSError):
    """Raised when saving would downgrade a file from a newer schema."""


def _ensure_supported_schema(
    path: Path,
    supported_version: int,
    legacy_version_key: str | None = None,
) -> int | None:
    """Inspect the current file immediately before a replacement write."""
    payload = _read_json_mapping(path)
    if payload is None:
        return None
    versions = [_version(payload.get("schema_version"))]
    if legacy_version_key:
        versions.append(_version(payload.get(legacy_version_key)))
    version = max(versions)
    if version > supported_version:
        raise UnsupportedSchemaVersionError(
            f"Cannot save schema version {version} with supported version "
            f"{supported_version}"
        )
    return version


class LocalConfigRepository(ConfigRepository):
    """JSON settings plus a provider-keyed credential-store boundary."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        defaults: Mapping[str, Any] | None = None,
        environment: Mapping[str, str] | None = None,
        secret_store: SecretStore | None = None,
    ) -> None:
        self.path = Path(path)
        self.environment = os.environ if environment is None else environment
        self.defaults = dict(defaults or environment_defaults(self.environment))
        secret_stem = (
            "secrets"
            if self.path.name == "config.json"
            else f"{self.path.stem}.secrets"
        )
        self.secret_store = secret_store or create_secret_store(
            self.path.parent, filename_stem=secret_stem
        )
        self._lock = threading.RLock()

    def snapshot_guard(self):
        """Serialize compound configuration operations with load and apply."""
        return self._lock

    def require_writable(self):
        """Reject a newer file before native or remote settings effects."""
        with self._lock:
            _ensure_supported_schema(self.path, CONFIG_SCHEMA_VERSION)

    def _environment_secret(self, provider: str) -> str | None:
        names = (
            ("GEMINI_API_KEY", "API_KEY")
            if provider == "gemini"
            else (f"{provider.upper()}_API_KEY",)
        )
        for name in names:
            value = self.environment.get(name)
            if isinstance(value, str) and value:
                return value
        return None

    def _restore_secrets(self, previous: Mapping[str, str | None]) -> None:
        for provider, value in previous.items():
            try:
                if value:
                    self.secret_store.set(provider, value)
                else:
                    self.secret_store.delete(provider)
            except Exception:
                # The original write error remains the actionable result. A
                # later load still preserves any untouched plaintext legacy key.
                pass

    def _load_runtime_mapping(
        self,
        raw: Mapping[str, Any],
        migrated: Mapping[str, Any],
    ) -> dict[str, Any]:
        runtime = dict(migrated)
        removable: set[str] = set()
        future_schema = _version(migrated.get("schema_version")) > CONFIG_SCHEMA_VERSION

        for provider, key in PROVIDER_SECRET_KEYS.items():
            legacy = raw.get(key)
            legacy = legacy if isinstance(legacy, str) and legacy else None
            stored = None
            store_available = True
            try:
                stored = self.secret_store.get(provider)
            except SecretStoreError:
                store_available = False
            except Exception:
                # Third-party or injected backends must not be able to expose
                # a raw exception (which may contain credential material).
                store_available = False

            if legacy and store_available and not future_schema:
                try:
                    if stored is None:
                        self.secret_store.set(provider, legacy)
                        stored = self.secret_store.get(provider)
                        if stored != legacy:
                            stored = None
                    if stored == legacy:
                        removable.add(key)
                except (SecretStoreError, ValueError):
                    stored = None
                except Exception:
                    # Preserve the plaintext source when an injected backend
                    # fails outside the SecretStore error hierarchy.
                    stored = None

            runtime[key] = self._environment_secret(provider) or stored or legacy or ""

        mode_migration = (
            not future_schema and bool(raw) and raw.get("ui_mode") != "prompt"
        )
        if removable or mode_migration:
            sanitized = dict(migrated)
            for key in removable:
                sanitized.pop(key, None)
            try:
                _ensure_supported_schema(self.path, CONFIG_SCHEMA_VERSION)
                _atomic_write_json(self.path, sanitized)
            except OSError:
                # Migration remains recoverable: the plaintext source is still
                # present and the verified secure copy can be retried next load.
                pass
        return runtime

    def load(self) -> AppConfig:
        with self._lock:
            new_profile = not self.path.exists()
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                raw = {}
            migrated = migrate_config_payload(raw)
            raw_mapping = raw if isinstance(raw, Mapping) else {}
            runtime = self._load_runtime_mapping(raw_mapping, migrated)
            if not new_profile:
                runtime.setdefault("ui_language", "en")
            if not raw_mapping:
                # ``_load_runtime_mapping`` adds environment/secret fields to
                # a first-run payload, which would otherwise look like an old
                # config to the migration boundary above.  Keep the explicit
                # fresh-install defaults marker in that case.
                runtime["hotkeys"] = self.defaults.get("hotkeys")
                runtime["onboarding_completed"] = False
            if new_profile:
                runtime["dictation_cleanup_level"] = self.defaults.get(
                    "dictation_cleanup_level", "clarity"
                )
                runtime["dictation_writing_style"] = self.defaults.get(
                    "dictation_writing_style", "natural"
                )
            return AppConfig.from_mapping(runtime, self.defaults)

    def save(self, config: AppConfig) -> None:
        """Validate all routes before writing credentials or configuration."""
        with self._lock:
            _ensure_supported_schema(self.path, CONFIG_SCHEMA_VERSION)
            if config.schema_version > CONFIG_SCHEMA_VERSION:
                raise UnsupportedSchemaVersionError(
                    f"Cannot save schema version {config.schema_version} "
                    f"with supported version {CONFIG_SCHEMA_VERSION}"
                )
            model = replace(
                config, workflows=validate_workflow_config(config.workflows)
            )
            current_payload = migrate_config_payload(
                _read_json_mapping(self.path) or {}
            )
            values = model.to_mapping()
            changes: dict[str, str] = {}
            for provider, key in PROVIDER_SECRET_KEYS.items():
                value = str(values.pop(key, ""))
                environment_value = self._environment_secret(provider)
                if environment_value and value == environment_value:
                    # Never copy a runtime override into storage. Retain a
                    # masked on-disk key if migration has not succeeded yet.
                    legacy = current_payload.get(key)
                    if isinstance(legacy, str) and legacy:
                        values[key] = legacy
                    continue
                changes[provider] = value

            previous: dict[str, str | None] = {}
            try:
                for provider in changes:
                    previous[provider] = self.secret_store.get(provider)
                for provider, value in changes.items():
                    if value:
                        self.secret_store.set(provider, value)
                        if self.secret_store.get(provider) != value:
                            raise SecretStoreError(
                                "The credential store failed its verification"
                            )
                    else:
                        self.secret_store.delete(provider)
                        if self.secret_store.get(provider) is not None:
                            raise SecretStoreError(
                                "The credential store failed its verification"
                            )

                _atomic_write_json(self.path, values)
            except SecretStoreError:
                self._restore_secrets(previous)
                raise
            except (OSError, ValueError):
                self._restore_secrets(previous)
                raise
            except Exception:
                self._restore_secrets(previous)
                raise SecretStoreUnavailableError(
                    "The credential store could not be updated"
                ) from None

    def apply(self, config: AppConfig) -> AppConfig:
        """Return the effective profile, including environment overrides."""
        with self._lock:
            self.save(config)
            return self.load()


class LocalUsageStatsRepository(UsageStatsRepository):
    """Atomic JSON-backed repository for anonymous usage events."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    def load_events(self) -> list[dict[str, Any]]:
        with self._lock:
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                return []
            if not isinstance(payload, Mapping):
                return []
            events = payload.get("events", [])
            if not isinstance(events, list):
                return []
            return [copy.deepcopy(event) for event in events if isinstance(event, dict)]

    def append(self, event: Mapping[str, Any]) -> None:
        if not isinstance(event, Mapping):
            return
        with self._lock:
            _ensure_supported_schema(
                self.path, STATS_SCHEMA_VERSION, legacy_version_key="version"
            )
            events = self.load_events()
            events.append(copy.deepcopy(dict(event)))
            _atomic_write_json(
                self.path,
                {
                    "schema_version": STATS_SCHEMA_VERSION,
                    "version": STATS_SCHEMA_VERSION,
                    "events": events,
                },
            )


# Descriptive alias for callers that prefer the storage implementation name.
JsonConfigRepository = LocalConfigRepository


@dataclass(frozen=True)
class ApplicationRepositories:
    config: ConfigRepository
    usage_stats: UsageStatsRepository
    # Optional per-profile transcript location.  ConfigRepository is an
    # intentionally small interface and does not require a filesystem path;
    # callers using a pathless adapter must provide this explicitly before the
    # desktop can construct its opt-in HistoryStore.
    history_path: Path | None = None
