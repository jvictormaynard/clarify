"""Typed Qt Quick settings controller for the Clarify frontend.

The controller keeps an :class:`repositories.AppConfig` draft and exposes
only typed scalar properties and workflow-route mappings to QML.  Persistence
is delegated to ``ApplicationRepositories.config.apply`` so route validation
and atomic storage remain owned by the existing repository boundary.  Windows
autostart is handled by a small, local Run-key boundary.
"""

from __future__ import annotations

import math
import os
import platform
import subprocess
import sys
import threading
import time
import uuid
import weakref
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol, cast

from PySide6.QtCore import Property, QObject, Qt, QTimer, Signal, Slot
from clarify_account import AccountService
from account_history import AccountHistory
from history_store import HistoryStore
from recording_recovery import RecordingRecovery
from clarify.desktop.history_view import HistoryView
from clarify.desktop.qt_wakeup import queued_wakeup
from cloud_defaults import DEFAULT_CLOUD_URL
import computer_library
from computer_library import ComputerLibraryError
from dictionary_snippets import (
    DictionaryEntry,
    DictionarySnippets,
    Snippet,
    MAX_SNIPPETS,
    account_snippet_entries,
    DictionarySnippetService,
    LocalDictionarySnippetsRepository,
)
from history_corrections import (
    CorrectionError,
    CorrectionIdentity,
    CorrectionSource,
    HistoryDictionaryCorrectionService,
)

from hotkey_config import (
    HotkeyAction,
    HotkeyDefinition,
    HotkeySettings,
    HotkeySettingsController,
    HotkeyValidationError,
)
from apple_clarity_provider import PROVIDER_ID as APPLE_CLARITY_PROVIDER_ID
from apple_clarity_provider import supported_platform as supports_apple_clarity
from local_asr import PROVIDER_ID as LOCAL_ASR_PROVIDER_ID
from local_asr_product import (
    LocalASRProductController,
    LocalASRProductState,
    format_requirement_bytes,
)
from microphone_controls import (
    MicrophoneInventory,
    MicrophoneSelection,
    MicrophoneSelectionState,
    MicrophoneSettings,
    RecordingControls,
    SoundDeviceMicrophoneInventory,
)
from provider_http import CancellationToken
from provider_registry import PROVIDER_REGISTRY
from provider_types import (
    ModelCatalog,
    ProviderCapability,
    ProviderConnection,
    ProviderError,
)
from repositories import (
    AppConfig,
    ApplicationRepositories,
    ConfigRepository,
    SUPPORTED_INTERFACE_LANGUAGES,
    SUPPORTED_LANGUAGES,
    SUPPORTED_UI_MODES,
)
from workflow_config import (
    APPLE_CLARITY_SCOPES,
    WORKFLOW_CAPABILITIES,
    WORKFLOW_SCOPES,
    WorkflowRoute,
    WorkflowScope,
)
from text_action_service import TextActionService, TextActionMutation
from text_actions import settings_for, native_bindings, validate_input
from meeting_prompts import MeetingPromptError, check_conflicts, parse_prompts


AUTOSTART_REGISTRY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "Clarify"
_EXPECTED_LIBRARY_ENTRIES_UNSET = object()


def _chatgpt_error_message(error):
    """Translate bounded auth codes; never expose exception text or credentials."""
    groups = (
        ({"cancelled"}, "A conexão com o ChatGPT foi cancelada."),
        ({"timeout"}, "O tempo para conectar ao ChatGPT terminou. Tente novamente."),
        (
            {"browser_failed"},
            "Não foi possível abrir o navegador. Verifique o navegador padrão e tente novamente.",
        ),
        (
            {"access_denied"},
            "A conexão com o ChatGPT não foi autorizada. Conecte novamente para permitir o acesso.",
        ),
        (
            {"plan_disabled"},
            "Permita que o Clarify use seu plano ChatGPT e conecte novamente.",
        ),
        (
            {"network"},
            "Não foi possível conectar ao ChatGPT. Verifique sua conexão e tente novamente.",
        ),
        (
            {"storage_unavailable", "storage_invalid"},
            "Não foi possível acessar as credenciais do ChatGPT. Verifique o armazenamento seguro deste computador e tente novamente.",
        ),
        (
            {"revocation_failed"},
            "Você saiu do ChatGPT neste computador. A revogação remota não foi confirmada. Desconecte o Clarify nas configurações do ChatGPT.",
        ),
        ({"unknown_account"}, "Selecione uma conta ChatGPT salva."),
        (
            {
                "stale_session",
                "sign_in_required",
                "refresh_failed",
                "authorization_failed",
                "registration_mismatch",
                "identity_invalid",
                "callback_invalid",
                "invalid_response",
            },
            "Não foi possível validar a conexão com o ChatGPT. Conecte novamente.",
        ),
    )
    try:
        from chatgpt_auth import ChatGPTPlanError

        if isinstance(error, ChatGPTPlanError):
            for codes, message in groups:
                if error.code in codes:
                    return message
    except ImportError:
        pass
    return "Não foi possível concluir a operação com o ChatGPT."


_HOTKEY_ACTION_LABELS = {
    HotkeyAction.RECORDING: "Record / stop",
    HotkeyAction.REWRITE: "Rewrite selected text",
    HotkeyAction.TRANSLATION: "Translate selected text",
    HotkeyAction.VOICE_TRANSLATION: "Translate voice",
    HotkeyAction.VISIBILITY: "Show / hide window",
}
_HOTKEY_ACTION_ORDER = tuple(_HOTKEY_ACTION_LABELS)


def _hotkey_action(value: object) -> HotkeyAction:
    """Parse the canonical action IDs exposed to QML."""

    if isinstance(value, HotkeyAction):
        return value
    try:
        return HotkeyAction(str(value or "").strip())
    except ValueError as error:
        raise HotkeyValidationError(
            f"Unknown hotkey action: {value!r}", code="unknown_action"
        ) from error


def _qt_enum_value(value: object) -> int:
    """Read either a Qt enum or the integer QML sends through a slot."""

    raw_value = getattr(value, "value", value)
    return int(raw_value)


def _qml_hotkey_definition(
    key_code: object, modifier_flags: object
) -> HotkeyDefinition:
    """Convert a Qt Quick key event into the shared typed hotkey value."""

    key = _qt_enum_value(key_code)
    special_keys = {
        _qt_enum_value(Qt.Key.Key_Control): "CTRL",
        _qt_enum_value(Qt.Key.Key_Alt): "ALT",
        _qt_enum_value(Qt.Key.Key_Shift): "SHIFT",
        _qt_enum_value(Qt.Key.Key_Meta): "WIN",
        _qt_enum_value(Qt.Key.Key_Space): "SPACE",
        _qt_enum_value(Qt.Key.Key_Tab): "TAB",
        _qt_enum_value(Qt.Key.Key_Enter): "ENTER",
        _qt_enum_value(Qt.Key.Key_Return): "ENTER",
        _qt_enum_value(Qt.Key.Key_Escape): "ESCAPE",
        _qt_enum_value(Qt.Key.Key_Up): "UP",
        _qt_enum_value(Qt.Key.Key_Down): "DOWN",
        _qt_enum_value(Qt.Key.Key_Left): "LEFT",
        _qt_enum_value(Qt.Key.Key_Right): "RIGHT",
    }
    if key in special_keys:
        key_name = special_keys[key]
    elif ord("A") <= key <= ord("Z"):
        key_name = chr(key)
    elif ord("0") <= key <= ord("9"):
        key_name = chr(key)
    else:
        first_function_key = _qt_enum_value(Qt.Key.Key_F1)
        last_function_key = _qt_enum_value(Qt.Key.Key_F24)
        if first_function_key <= key <= last_function_key:
            key_name = f"F{key - first_function_key + 1}"
        else:
            raise HotkeyValidationError(
                "Unsupported hotkey key; choose a letter, number, function key, "
                "or navigation key",
                code="unsupported_key",
            )

    return HotkeyDefinition(
        _qml_hotkey_modifiers(modifier_flags) - {key_name.lower()}, key_name
    )


def _qml_hotkey_modifiers(modifier_flags: object) -> set[str]:
    modifiers_value = _qt_enum_value(modifier_flags)
    modifiers = []
    for name, modifier in (
        ("ctrl", Qt.KeyboardModifier.ControlModifier),
        ("alt", Qt.KeyboardModifier.AltModifier),
        ("shift", Qt.KeyboardModifier.ShiftModifier),
        ("win", Qt.KeyboardModifier.MetaModifier),
    ):
        if modifiers_value & _qt_enum_value(modifier):
            modifiers.append(name)
    return set(modifiers)


def _is_windows() -> bool:
    return sys.platform == "win32"


def _registry_module(registry: Any | None = None) -> Any:
    if registry is not None:
        return registry
    import winreg

    return winreg


def _source_qml_entrypoint() -> Path:
    """Return the source-mode QML entrypoint as an absolute path."""

    return Path(__file__).resolve().parent / "qml_app.py"


def _autostart_command(executable: str | None = None) -> str:
    executable = str(executable or sys.executable)
    arguments = [executable]
    if not getattr(sys, "frozen", False):
        arguments.append(str(_source_qml_entrypoint()))
    arguments.append("--hidden")
    return subprocess.list2cmdline(arguments)


def _set_autostart(enabled: bool, registry: Any | None = None) -> None:
    """Create or remove the current user's QML startup entry."""

    if not _is_windows():
        return
    registry = _registry_module(registry)
    with registry.CreateKey(
        registry.HKEY_CURRENT_USER,
        AUTOSTART_REGISTRY_PATH,
    ) as key:
        if enabled:
            registry.SetValueEx(
                key,
                AUTOSTART_VALUE_NAME,
                0,
                registry.REG_SZ,
                _autostart_command(),
            )
        else:
            try:
                registry.DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass


def _autostart_registry_state(
    registry: Any | None = None,
) -> tuple[bool, Any | None, Any | None]:
    """Capture the current Run value, including its Registry type."""

    if not _is_windows():
        return False, None, None
    registry = _registry_module(registry)
    try:
        with registry.OpenKey(
            registry.HKEY_CURRENT_USER,
            AUTOSTART_REGISTRY_PATH,
        ) as key:
            value, kind = registry.QueryValueEx(key, AUTOSTART_VALUE_NAME)
        return True, value, kind
    except OSError:
        return False, None, None


def repair_source_autostart(registry=None) -> None:
    """Replace only the old launch command for this Python and checkout."""
    if not _is_windows() or getattr(sys, "frozen", False):
        return
    old_script = _source_qml_entrypoint().parents[2] / "app.py"
    previous = subprocess.list2cmdline([sys.executable, str(old_script), "--hidden"])
    registry = _registry_module(registry)
    exists, command, kind = _autostart_registry_state(registry)
    if exists and kind == registry.REG_SZ and command == previous:
        try:
            _set_autostart(True, registry)
        except OSError:
            pass


def _restore_autostart_registry_state(
    state: tuple[bool, Any | None, Any | None],
    registry: Any | None = None,
) -> None:
    """Restore a captured Run value without changing its Registry type."""

    if not _is_windows():
        return
    registry = _registry_module(registry)
    exists, value, kind = state
    with registry.CreateKey(
        registry.HKEY_CURRENT_USER,
        AUTOSTART_REGISTRY_PATH,
    ) as key:
        if exists:
            registry.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, kind, value)
        else:
            try:
                registry.DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass


def _apply_config_with_autostart_transaction(
    config: AppConfig,
    repositories: ApplicationRepositories,
    registry: Any | None = None,
) -> AppConfig:
    """Persist QML settings and the Windows Run entry as one operation."""

    if not _is_windows():
        return repositories.config.apply(config)

    previous_registry_state = _autostart_registry_state(registry)
    try:
        _set_autostart(config.startup.autostart, registry)
        return repositories.config.apply(config)
    except Exception:
        try:
            _restore_autostart_registry_state(previous_registry_state, registry)
        except OSError:
            pass
        raise


def _default_local_asr_product() -> LocalASRProductController:
    """Build the Settings-owned lifecycle around the shared local adapter."""

    adapter = PROVIDER_REGISTRY.adapter(LOCAL_ASR_PROVIDER_ID)
    backend = getattr(adapter, "backend", None)
    installer = getattr(backend, "installer", None)
    if hasattr(adapter, "engines"):
        from local_asr_catalog import LIVE_MODEL, ModelInstaller, apple_silicon

        model = LIVE_MODEL if apple_silicon() else "ggml-small"
        installer = ModelInstaller(model, adapter.engines)
    return LocalASRProductController(installer=installer, backend=backend)


def _format_local_requirements(requirements: dict[str, Any]) -> str:
    """Return a compact, user-facing summary without exposing file paths."""

    download = format_requirement_bytes(requirements.get("download_bytes", 0))
    disk = format_requirement_bytes(requirements.get("disk_bytes", 0))
    memory = format_requirement_bytes(requirements.get("memory_bytes", 0))
    platform = str(requirements.get("platform", "Windows x64"))
    compute = str(requirements.get("compute", "")).strip()
    runtime = str(requirements.get("runtime", "")).strip()
    details = " · ".join(value for value in (compute, runtime) if value)
    suffix = f" · {details}" if details else ""
    return f"{platform} · {download} download · {disk} disk · {memory} RAM{suffix}"


def _local_requirement_lines(values):
    return [
        f"{format_requirement_bytes(values.get('download_bytes', 0))} maximum download",
        f"{format_requirement_bytes(values.get('disk_bytes', 0))} free disk",
        f"{format_requirement_bytes(values.get('memory_bytes', 0))} RAM",
        str(values.get("platform", "Windows x64")),
        str(values.get("compute", "")),
        str(values.get("runtime", "")),
    ]


def _default_microphone_inventory_source() -> Any | None:
    """Build the optional PortAudio inventory without making it a hard import."""

    try:
        import sounddevice
    except (ImportError, OSError):
        return None
    return SoundDeviceMicrophoneInventory(sounddevice)


def _read_microphone_inventory(backend, source, *, refresh):
    """Read hardware on the discovery worker, without retaining its Qt owner."""

    backend_snapshot = (
        getattr(backend, "refresh_microphone_inventory", None) if refresh else None
    )
    if not callable(backend_snapshot):
        backend_snapshot = getattr(backend, "microphone_inventory", None)
    if callable(backend_snapshot):
        inventory = backend_snapshot()
    else:
        if source is None:
            source = _default_microphone_inventory_source()
        inventory = (
            source.snapshot()
            if source is not None
            else MicrophoneInventory.unavailable("portaudio_unavailable")
        )
    if not isinstance(inventory, MicrophoneInventory):
        raise TypeError("microphone inventory source returned an invalid snapshot")
    return inventory, source


class _SettingsMailbox:
    """Keep the latest publication per kind without retaining the controller."""

    def __init__(self, notify):
        self._lock = threading.Lock()
        self._notify = notify
        self._closed = False
        self._pending: dict[str, tuple[int, Any]] = {}

    def post(self, kind: str, generation: int, payload: Any) -> None:
        with self._lock:
            if self._closed:
                return
            previous = self._pending.get(kind)
            if previous is not None and generation < previous[0]:
                return
            self._pending[kind] = (generation, payload)
        self._notify()

    def take(self) -> dict[str, tuple[int, Any]]:
        with self._lock:
            pending, self._pending = self._pending, {}
            return pending

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._pending.clear()


def _merge_library_draft(before, draft, persisted, key):
    """Keep pending row/field edits and adopt untouched synchronized values.

    The domain validates uniqueness and the combined size. Unlike account sync's
    whole-row conflict policy, a text draft must also adopt newer saved flags.
    Keep draft order so an explicit Save can return its row identities in order.
    """
    if draft == before:
        return persisted
    if persisted == before:
        return draft
    baseline = {getattr(item, key).casefold(): item for item in before}
    current = {getattr(item, key).casefold(): item for item in persisted}
    edited = {getattr(item, key).casefold() for item in draft}
    merged = []
    for item in draft:
        identity = getattr(item, key).casefold()
        original, latest = baseline.get(identity), current.get(identity)
        if item == original:
            if latest is not None:
                merged.append(latest)
        elif original is not None and latest is not None:
            previous = original.to_mapping()
            merged.append(
                type(item).from_mapping(
                    {
                        field: latest.to_mapping()[field]
                        if value == previous[field]
                        else value
                        for field, value in item.to_mapping().items()
                    }
                )
            )
        else:
            merged.append(item)
    # An omitted baseline row is a pending deletion, not a remote addition.
    merged.extend(
        item
        for identity, item in current.items()
        if identity not in baseline and identity not in edited
    )
    return tuple(merged)


class HotkeyApplier(Protocol):
    def __call__(
        self, settings: HotkeySettings, /, *, restore: bool = False
    ) -> Any: ...


class QmlSettingsController(QObject):
    _playbackStopRequested = Signal()
    textActionsChanged = Signal()
    textActionPreviewChanged = Signal()
    chatgptStateChanged = Signal()
    personalSetupStateChanged = Signal()
    accountStateChanged = Signal()
    _accountFinished = Signal(object)
    _libraryPreferenceSynced = Signal(str, str)
    """Expose the typed application configuration to Qt Quick.

    The object owns an editable draft.  ``load`` replaces that draft
    from the configured repository, while ``save`` delegates the complete
    ``AppConfig`` to the repository's atomic ``apply`` operation. Discrete
    ``savePreference`` commands persist only their explicit fields. No legacy
    window or frontend is involved; Windows startup is handled by the local
    Run-key transaction only when settings are saved.
    """

    configChanged = Signal()
    practiceStateChanged = Signal()
    updatesChanged = Signal()
    computerStateChanged = Signal()
    routeChanged = Signal()
    selectedScopeChanged = Signal()
    dirtyChanged = Signal()
    errorChanged = Signal()
    loaded = Signal()
    saved = Signal()
    providerStateChanged = Signal()
    modelCatalogChanged = Signal()
    _modelDiscoveryFinished = Signal(int, object, object)
    microphoneChanged = Signal()
    microphoneTestChanged = Signal()
    microphoneLevelChanged = Signal()
    hotkeyChanged = Signal()
    dictationPermissionsChanged = Signal()
    recordingSetupChanged = Signal()
    _providerValidationFinished = Signal(str, int, bool, object)
    _localBenchmarkPublished = Signal(object)
    _microphoneTestFinished = Signal(int, bool, object)
    _microphoneLevelPublished = Signal(int, float)

    def __init__(
        self,
        repositories: ApplicationRepositories,
        parent: QObject | None = None,
        *,
        registry: Any | None = None,
        local_product: LocalASRProductController | None = None,
        microphone_backend: Any | None = None,
        microphone_inventory_source: Any | None = None,
        hotkey_applier: HotkeyApplier | None = None,
        hotkey_capture_changed: Callable[[bool], bool | None] | None = None,
        dictionary_service: DictionarySnippetService | None = None,
        account_service=None,
        account_can_change=None,
        hotkey_can_change: Callable[[], bool] | None = None,
        processing_allowed: Callable[[], bool] = lambda: True,
        chatgpt_session=None,
        text_action_service=None,
        text_action_provider=None,
        text_action_runner=None,
        recording_reprocessor=None,
    ) -> None:
        super().__init__(parent)
        self._background_mailbox = _SettingsMailbox(
            queued_wakeup(self, self._drain_background_publications)
        )
        self._updates = None
        self._practice = None
        self._practice_unsubscribe = None
        self._recording_setup = lambda: None
        self._open_recording_setup = lambda _page: None
        self._computer = None
        self.repositories = repositories
        self._default_hotkeys = HotkeySettings.from_mapping(
            getattr(repositories.config, "defaults", {}).get("hotkeys")
        )
        self._recording_reprocessor = recording_reprocessor
        self._playback_lock = threading.Lock()
        self._playback_lease = None
        self._playback_stop_request = ""
        self._playback_waiter = None
        self._playbackStopRequested.connect(
            self._publishPlaybackStop, Qt.ConnectionType.QueuedConnection
        )
        self._recording_recovery = RecordingRecovery(
            Path(repositories.config.path).parent
        )
        self._account = account_service or AccountService(
            Path(repositories.config.path).parent,
            default_endpoint=os.environ.get("CLARIFY_CLOUD_URL", DEFAULT_CLOUD_URL),
        )
        self._account_can_change = account_can_change or (lambda: True)
        self._hotkey_can_change = hotkey_can_change or self._account_can_change
        self._processing_allowed = processing_allowed
        self._history = getattr(self._account, "history", None)
        if self._history is None and isinstance(self._account, AccountService):
            self._history = AccountHistory(
                self._account,
                HistoryStore(Path(repositories.config.path).parent / "history.json"),
            )
            self._account.history = self._history
        self._history_view = (
            HistoryView(self._history, self._recording_recovery)
            if self._history is not None
            else None
        )
        self._account_busy = False
        self._account_error = ""
        self._account_shutdown = False
        self._account_social = False
        self._account_cancel = threading.Event()
        self._social_provider_scope = None
        self._social_provider_generation = 0
        self._social_providers = None
        self._chatgpt_session = chatgpt_session
        self._chatgpt_snapshot = {
            "connected": False,
            "planEnabled": False,
            "email": "",
            "accountId": "",
            "accounts": [],
            "generation": 0,
            "planNoticeSeen": False,
        }
        self._chatgpt_busy = False
        self._chatgpt_error = ""
        self._chatgpt_generation = 0
        self._chatgpt_initialized = False
        self._chatgpt_access = None
        self._chatgpt_account_reserved = False
        self._chatgpt_cancel = threading.Event()
        self._personal_setup = {
            "language": repositories.config.load().recognition_language,
            "recommendation": {
                "providerId": "local_asr",
                "modelId": "ggml-base",
                "label": "Whisper Base",
                "reason": "Check this device before installing.",
                "executionDevice": "cpu",
                "downloadBytes": 0,
                "installed": False,
            },
            "busy": False,
            "error": "",
        }
        self._personal_setup_generation = 0
        self._personal_setup_cancel = CancellationToken()
        self._opencode_models = ()
        self._opencode_model_labels = {}

        self._library_sync_pending = False
        self._library_sync_expected_identity = None
        self._library_sync_context = None
        self._library_sync_timer = QTimer(self)
        self._library_sync_timer.setSingleShot(True)
        self._library_sync_timer.setInterval(1000)
        self._library_sync_timer.timeout.connect(self._retry_library_preference_sync)
        self._accountFinished.connect(
            self._finish_account, Qt.ConnectionType.QueuedConnection
        )
        self._libraryPreferenceSynced.connect(
            self._finish_library_preference_sync, Qt.ConnectionType.QueuedConnection
        )
        from dictation_metrics import metrics_for

        self._config_repository: ConfigRepository = repositories.config
        self._usage_metrics = metrics_for(Path(repositories.config.path))
        self._install_metric: str | None = None
        self._dictionary_service = dictionary_service or DictionarySnippetService(
            LocalDictionarySnippetsRepository(
                Path(repositories.config.path).parent / "dictionary.json"
            )
        )
        self._dictionary_draft = self._dictionary_service.state
        self._history_correction_guard = getattr(
            self._account, "_lock", threading.RLock()
        )
        # A strong callback cycle can let worker GC destroy this QObject.
        history_owner = weakref.ref(self)

        def read_history_part(context, token, offset, field):
            owner = history_owner()
            if owner is None:
                raise CorrectionError("context_changed")
            return owner.getHistoryTextPart(context, token, offset, field)

        def history_identity():
            owner = history_owner()
            if owner is None:
                raise CorrectionError("context_changed")
            return owner._history_correction_identity()

        self._history_corrections = HistoryDictionaryCorrectionService(
            self._dictionary_service,
            read_part=read_history_part,
            identity=history_identity,
            guard=lambda lock=self._history_correction_guard: lock,
        )
        self._history_correction_sync = QTimer(self)
        self._history_correction_sync.setSingleShot(True)
        self._history_correction_sync.timeout.connect(
            self._finish_history_correction_window
        )
        self._history_correction_sync_context = None
        self._dictionary_baseline = self._dictionary_draft
        self._snippet_draft_context = self.snippetContext
        self._autostart_registry = registry
        self._local_product = local_product or _default_local_asr_product()
        self._local_state: LocalASRProductState = self._local_product.state
        self._local_profile = (
            "ggml-small"
            if local_product
            else getattr(self._local_product.installer, "model", "ggml-small")
        )
        self._local_device = "cpu"
        self._local_exact_pack = False
        self._local_generation = 0
        self._local_benchmark_busy = False
        self._local_speed = {}
        self._local_benchmark_detail = ""
        self._local_benchmark_token = None
        self._supported_speech_models = None
        self._local_devices = [
            {"id": "auto", "label": "Automatic"},
            {"id": "cpu", "label": "CPU"},
        ]
        self._hotkey_applier = hotkey_applier
        self._hotkey_reapply_required = False
        self._hotkey_capture_changed = hotkey_capture_changed
        self._microphone_backend = microphone_backend
        self._microphone_inventory_source = microphone_inventory_source or getattr(
            microphone_backend, "microphone_inventory_source", None
        )
        self._microphone_inventory = MicrophoneInventory.unavailable("not_refreshed")
        self._microphone_inventory_busy = False
        self._microphone_inventory_generation = 0
        self._microphone_inventory_shutdown = False
        self._microphone_inventory_error_before = ""
        self._microphone_inventory_thread: threading.Thread | None = None
        self._microphone_test_generation = 0
        self._microphone_test_busy = False
        self._microphone_test_level = 0.0
        self._microphone_test_cancel = threading.Event()
        self._microphone_test_thread: threading.Thread | None = None
        self._microphone_test_status = ""
        self._provider_activity: dict[str, dict[str, Any]] = {}
        self._provider_tokens: dict[str, CancellationToken] = {}
        self._provider_generations: dict[str, int] = {}
        self._model_catalogs: dict[tuple[str, str, str], Any] = {}
        self._model_generation = 0
        self._model_token: CancellationToken | None = None
        self._model_loading_key = None
        self._model_error_key = None
        self._apple_clarity_available: bool | None = None
        self._selected_scope = WorkflowScope.TRANSCRIPTION.value
        self._config = self._config_repository.load()
        self._text_actions = text_action_service or TextActionService(
            self._config_repository, self._account
        )
        self._text_actions.apply_bindings = hotkey_applier
        self._text_action_provider = text_action_provider
        self._text_action_runner = text_action_runner
        self._text_action_preview = {"busy": False, "text": "", "error": ""}
        self._text_action_preview_generation = 0
        self._text_action_preview_token = None
        self._text_action_preview_context = ""
        self._text_action_refresh_generation = 0
        self._text_action_refresh_token = None
        self._text_action_refreshing = False
        self._text_action_refresh_error = ""
        self._text_action_mutation = {
            "generation": 0,
            "busy": False,
            "status": "idle",
            "error": "",
            "errorCode": "",
            "restoreRequired": False,
        }
        self._text_action_mutation_job = None
        self._text_profile_model_generation = 0
        self._text_profile_model_token = None
        self._text_profile_model_request = None
        self._text_profile_model_state = {
            "generation": 0,
            "requestId": "",
            "requestKey": "",
            "busy": False,
            "status": "idle",
            "models": [],
            "error": "",
        }
        self._text_action_capture_context = ""
        configured_provider = (
            str(self._config.selection.transcription_provider or "gemini")
            .strip()
            .lower()
        )
        self._selected_provider_id = (
            configured_provider
            if configured_provider in PROVIDER_REGISTRY.provider_ids
            else PROVIDER_REGISTRY.provider_ids[0]
        )
        self._hotkey_settings_controller = HotkeySettingsController(
            self._config.hotkeys,
        )
        self._hotkey_capture_action = ""
        self._native_hotkey_capture: dict[str, Any] = {}
        self._native_hotkey_serial = 0
        self._dictation_microphone_pending = False
        self._input_monitoring_status = ""
        self._input_monitoring_apply_pending = False
        self._read_input_monitoring_permission()
        self._unavailable_hotkeys: list[str] = []
        self._provider_api_key_draft = ""
        self._provider_base_url_draft = self._config_provider_base_url(
            self._selected_provider_id
        )
        self._dirty = False
        self._last_error = ""
        self._providerValidationFinished.connect(
            self._finish_provider_validation,
            Qt.ConnectionType.QueuedConnection,
        )
        self._microphoneTestFinished.connect(
            self._finish_microphone_test,
            Qt.ConnectionType.QueuedConnection,
        )
        self._microphoneLevelPublished.connect(
            self._apply_microphone_level, Qt.ConnectionType.QueuedConnection
        )
        self._local_state_listener = self._local_state_callback(0)
        self._local_product.subscribe(self._local_state_listener)
        self._localBenchmarkPublished.connect(
            self._finish_local_benchmark, Qt.ConnectionType.QueuedConnection
        )
        mailbox = self._background_mailbox

        def inventory():
            from local_asr_catalog import devices

            values = devices()
            mailbox.post("local_devices", 0, values)

        self._local_inventory_thread = threading.Thread(
            target=inventory, daemon=True, name="LocalASRDevices"
        )
        self._local_inventory_thread.start()
        self._modelDiscoveryFinished.connect(
            self._finish_model_discovery, Qt.ConnectionType.QueuedConnection
        )
        # Forward signals without retaining a Python bound emit callback.
        self.routeChanged.connect(self.modelCatalogChanged)
        self.providerStateChanged.connect(self.modelCatalogChanged)
        for signal in (
            self.configChanged,
            self.microphoneChanged,
            self.microphoneTestChanged,
            self.hotkeyChanged,
            self.accountStateChanged,
            self.chatgptStateChanged,
            self.personalSetupStateChanged,
            self.modelCatalogChanged,
            self.providerStateChanged,
            self.dirtyChanged,
            self.routeChanged,
        ):
            signal.connect(self.practiceStateChanged)
        if local_product is None:
            from local_asr_catalog import MODELS

            model = self._config.local_asr.audio_model
            if model in MODELS:
                self._browse_local(model, self._config.local_asr_device)
            else:
                self._local_product.refresh_async()
        else:
            self._local_product.refresh_async()
        self.refreshMicrophoneInventory()
        if self._text_actions.account_owned():
            self.refreshTextActions()

    @Slot()
    def _drain_background_publications(self):
        for kind, (generation, payload) in self._background_mailbox.take().items():
            if self._account_shutdown:
                return
            if kind == "microphone_inventory":
                self._finish_microphone_inventory(generation, payload)
            elif kind == "local_state":
                self._apply_local_state((generation, payload))
            elif kind == "local_devices":
                self._apply_local_devices(payload)
            elif kind == "personal_setup":
                self._finish_personal_setup(generation, payload)
            elif kind == "chatgpt":
                self._finish_chatgpt_command(generation, payload)
            elif kind == "social_providers":
                if generation == self._social_provider_generation:
                    self._social_providers = payload
                    self.accountStateChanged.emit()
            elif kind == "text_action_preview":
                context, result, error = payload
                if generation == self._text_action_preview_generation:
                    try:
                        valid = context == self._text_actions.context()
                    except Exception:
                        valid = False
                    self._text_action_preview = {
                        "generation": generation,
                        "busy": False,
                        "text": result if valid else "",
                        "error": error
                        if valid
                        else "A conta mudou. Atualize as ações.",
                    }
                    self.textActionPreviewChanged.emit()
            elif kind == "text_action_refresh":
                if generation == self._text_action_refresh_generation:
                    result, error = payload
                    if error is None:
                        try:
                            self._text_actions.publish_refresh(result)
                        except Exception as problem:
                            error = problem
                    self._set_error(error)
                    self._text_action_refreshing = False
                    self._text_action_refresh_error = self.lastError if error else ""
                    if error is None:
                        self._text_action_mutation["restoreRequired"] = False
                    self.textActionsChanged.emit()
            elif kind == "text_action_commit":
                if payload is self._text_action_mutation_job:
                    self._text_actions.commit_mutation(payload)
                    if not payload.committed and payload.accepted is not None:
                        self._text_action_mutation["status"] = "restoring"
                        self.textActionsChanged.emit()
            elif kind == "text_action_finish":
                if payload is self._text_action_mutation_job:
                    self._finish_text_action_write(payload)
            elif kind == "text_profile_models":
                request, catalog = payload
                if (
                    generation == self._text_profile_model_generation
                    and self._profile_model_request_current(request)
                ):
                    self._text_profile_model_token = None
                    if catalog is not None:
                        self._model_catalogs[request.cache_key] = catalog
                    self._publish_profile_models(catalog)

    def text_action_snapshot(self):
        try:
            return self._text_actions.projection()
        except Exception:
            return {
                "textActions": [],
                "textActionProfiles": [],
                "textActionContext": "",
                "textActionsRevision": "",
                "afterDictationActionPaused": False,
                "afterDictationTextActionId": "",
                "afterDictationTextActionLanguage": "auto",
                "textActionDictationContext": self._text_actions.dictation_context(
                    self._config
                ),
            }

    @Property("QVariantList", notify=textActionsChanged)
    def textActions(self):
        return self.text_action_snapshot()["textActions"]

    @Property("QVariantList", notify=textActionsChanged)
    def textActionProfiles(self):
        return self.text_action_snapshot()["textActionProfiles"]

    @Property("QVariantList", constant=True)
    def textActionProviders(self):
        return [
            {
                "id": metadata.provider_id,
                "label": metadata.display_name,
                "defaultModel": metadata.default_text_model,
                "supportsCustomEndpoint": metadata.supports(
                    ProviderCapability.CUSTOM_BASE_URL
                ),
            }
            for metadata in PROVIDER_REGISTRY.metadata
            if metadata.provider_id != APPLE_CLARITY_PROVIDER_ID
            and metadata.supports(ProviderCapability.TEXT_GENERATION)
        ]

    @Property(str, notify=textActionsChanged)
    def textActionContext(self):
        return self.text_action_snapshot()["textActionContext"]

    @Property(str, notify=textActionsChanged)
    def textActionsRevision(self):
        return self.text_action_snapshot()["textActionsRevision"]

    @Property(bool, notify=configChanged)
    def afterDictationActionPaused(self):
        return self.text_action_snapshot()["afterDictationActionPaused"]

    @Property(str, notify=textActionsChanged)
    def afterDictationTextActionId(self):
        return self.text_action_snapshot()["afterDictationTextActionId"]

    @Property(str, notify=textActionsChanged)
    def afterDictationTextActionLanguage(self):
        return self.text_action_snapshot()["afterDictationTextActionLanguage"]

    @Property(str, notify=textActionsChanged)
    def textActionDictationContext(self):
        return self.text_action_snapshot()["textActionDictationContext"]

    @Property("QVariantMap", notify=textActionPreviewChanged)
    def textActionPreview(self):
        if self._text_action_preview_context:
            try:
                if self._text_action_preview_context != self._text_actions.context():
                    return {"busy": False, "text": "", "error": ""}
            except Exception:
                return {"busy": False, "text": "", "error": ""}
        return dict(self._text_action_preview)

    @Property(bool, notify=textActionsChanged)
    def textActionHotkeyCaptureActive(self):
        return bool(self._text_action_capture_context)

    @Property("QVariantMap", notify=textActionsChanged)
    def textActionMutation(self):
        return dict(self._text_action_mutation)

    @Property(bool, notify=textActionsChanged)
    def textActionsBusy(self):
        return self._text_action_refreshing or self._text_action_mutation["busy"]

    @Property(str, notify=textActionsChanged)
    def textActionsError(self):
        return self._text_action_refresh_error

    @Property("QVariantMap", notify=textActionsChanged)
    def textActionRefresh(self):
        return {
            "generation": self._text_action_refresh_generation,
            "busy": self._text_action_refreshing,
            "status": "pending"
            if self._text_action_refreshing
            else "failed"
            if self._text_action_refresh_error
            else "succeeded"
            if self._text_action_refresh_generation
            else "idle",
            "error": self._text_action_refresh_error,
        }

    def _adopt_text_action_write(self, before):
        current = self._config_repository.load()
        routes = self._config.workflows
        selected_before = self._config.workflow(self._selected_scope)
        for scope in WORKFLOW_SCOPES:
            if self._config.workflow(scope) == before.workflow(scope):
                routes = routes.with_route(scope, current.workflow(scope))
        self._config = self._text_actions.sync_legacy_routes(
            replace(
                self._config,
                workflows=routes,
                text_actions=current.text_actions,
                dictation_cleanup_level=current.dictation_cleanup_level,
            ),
            current,
        )
        if selected_before != self._config.workflow(self._selected_scope):
            self.routeChanged.emit()
        self._set_error(None)
        self.configChanged.emit()
        self.saved.emit()

    def _finish_text_action_write(self, mutation):
        try:
            self._text_actions.finish_mutation(mutation)
            self._text_action_mutation.update(
                busy=False,
                status="succeeded",
                error="",
                errorCode="",
                restoreRequired=False,
            )
            self._adopt_text_action_write(mutation.before)
        except Exception as error:
            self._set_error(error)
            self._text_action_mutation.update(
                busy=False,
                status="failed",
                error=self.lastError,
                errorCode="context_expired"
                if mutation.context != self.textActionContext
                else (
                    "restore_failed"
                    if mutation.incomplete
                    else getattr(error, "code", "") or "text_action_write_failed"
                ),
                restoreRequired=mutation.incomplete,
            )
        self._text_action_mutation_job = None
        self.textActionsChanged.emit()

    def _text_action_write(self, command, *args, defer_remote=False):
        try:
            if (
                self._account_shutdown
                or self._text_action_mutation["busy"]
                or self._hotkey_capture_action
                or not self._account_can_change()
            ):
                raise ValueError("Finalize a operação antes de continuar.")
            if not self.endTextActionHotkeyCapture():
                return False
            before = self._config_repository.load()
            result = command(*args, **({"defer_remote": True} if defer_remote else {}))
            generation = self._text_action_mutation["generation"] + 1
            self._text_action_mutation = {
                "generation": generation,
                "busy": isinstance(result, TextActionMutation),
                "status": "pending"
                if isinstance(result, TextActionMutation)
                else "succeeded",
                "error": "",
                "errorCode": "",
                "restoreRequired": False,
            }
            if isinstance(result, TextActionMutation):
                self._text_action_mutation_job = result
                service, mailbox, mutation = (
                    self._text_actions,
                    self._background_mailbox,
                    result,
                )

                def write():
                    service.send_mutation(mutation)
                    mailbox.post("text_action_commit", generation, mutation)
                    mutation.decision.wait()
                    if (
                        mutation.abandoned.is_set()
                        and not mutation.committed
                        and mutation.error is None
                    ):
                        mutation.error = ValueError("A alteração foi cancelada.")
                    service.compensate_mutation(mutation)
                    if mutation.abandoned.is_set():
                        try:
                            service.finish_mutation(mutation, apply_bindings=False)
                        except Exception:
                            pass
                    else:
                        mailbox.post("text_action_finish", generation, mutation)

                threading.Thread(
                    target=write, daemon=True, name="TextActionMutation"
                ).start()
            else:
                self._adopt_text_action_write(before)
            self.textActionsChanged.emit()
            return True
        except Exception as error:
            self._set_error(error)
            self.textActionsChanged.emit()
            return False

    def _apply_config_hotkeys(self, config, *, restore=False):
        if self._hotkey_applier is None:
            return
        try:
            bindings = self._text_actions.bindings_for(config)
        except Exception:
            if not self._text_actions.account_owned():
                raise
            bindings = native_bindings(config, ())
        self._hotkey_applier(bindings, restore=restore)

    @Slot("QVariantMap", str, str, result=bool)
    def saveTextAction(self, action, context, expectedRevision):
        return self._text_action_write(
            self._text_actions.save,
            action,
            context,
            expectedRevision,
            defer_remote=True,
        )

    @Slot(str, str, str, result=bool)
    def deleteTextAction(self, actionId, context, expectedRevision):
        return self._text_action_write(
            self._text_actions.delete,
            actionId,
            context,
            expectedRevision,
            defer_remote=True,
        )

    @Slot(str, str, str, result=bool)
    def duplicateTextAction(self, actionId, context, expectedRevision):
        return self._text_action_write(
            self._text_actions.duplicate,
            actionId,
            context,
            expectedRevision,
            defer_remote=True,
        )

    @Slot("QVariantMap", str, str, result=bool)
    @Slot("QVariantMap", str, str, str, result=bool)
    def saveTextActionProfile(
        self, profile, context, expectedRevision, catalogRequestKey=""
    ):
        if type(profile) is dict and profile.get("providerId") == "chatgpt":
            try:
                if self._text_actions.chatgpt_session is None:
                    self._text_actions.chatgpt_session = self._get_chatgpt_session()
            except Exception as error:
                self._set_error(error)
                return False
        model_catalog = None
        if catalogRequestKey:
            state = self.textActionProfileModels
            if (
                state.get("requestKey") != catalogRequestKey
                or state["status"] != "ready"
                or state.get("profileId") != profile.get("id")
                or state.get("providerId") != profile.get("providerId")
                or state.get("customEndpoint") != profile.get("customEndpoint")
            ):
                self._set_error(
                    ValueError("O catálogo mudou. Atualize os modelos do perfil.")
                )
                return False
            model_catalog = (
                catalogRequestKey,
                {m["id"]: m.get("serviceTiers", ()) for m in state["models"]},
            )

        def save_profile(*args):
            return self._text_actions.save_profile(*args, model_catalog=model_catalog)

        return self._text_action_write(save_profile, profile, context, expectedRevision)

    def _profile_model_request_current(self, request):
        try:
            current = self._text_actions.profile_model_request(
                request.profile_id,
                request.provider_id,
                request.endpoint,
                request.context,
                request.revision,
            )
            return current == request and not self._account_shutdown
        except Exception:
            return False

    @Property("QVariantMap", notify=textActionsChanged)
    def textActionProfileModels(self):
        state = self._text_profile_model_state
        if (
            self._text_profile_model_request is not None
            and not self._profile_model_request_current(
                self._text_profile_model_request
            )
        ):
            if self._text_profile_model_token is not None:
                self._text_profile_model_token.cancel()
            return {
                **state,
                "busy": False,
                "status": "stale",
                "models": [],
                "error": "O catálogo mudou. Atualize os modelos do perfil.",
            }
        return {**state, "models": list(state["models"])}

    def _publish_profile_models(self, catalog):
        models = (
            []
            if catalog is None
            else [
                self._text_model_option(catalog, model)
                for model in dict.fromkeys(catalog.text_models)
            ]
        )
        self._text_profile_model_state.update(
            busy=False,
            models=models,
            status=("ready" if models else "empty") if catalog is not None else "error",
            error=""
            if catalog is not None
            else "Não foi possível consultar os modelos. Tente novamente.",
        )
        self.textActionsChanged.emit()

    def _load_profile_models(
        self,
        profileId,
        providerId,
        customEndpoint,
        context,
        expectedRevision,
        requestId,
        *,
        refresh,
    ):
        try:
            if self._account_shutdown or not self._processing_allowed():
                return False
            if not requestId or len(requestId) > 128:
                raise ValueError("Invalid catalog request")
            if providerId == "chatgpt" and self._text_actions.chatgpt_session is None:
                self._text_actions.chatgpt_session = self._get_chatgpt_session()
            request = self._text_actions.profile_model_request(
                profileId, providerId, customEndpoint, context, expectedRevision
            )
            self.cancelTextActionProfileModels()
            generation = self._text_profile_model_generation
            self._text_profile_model_request = request
            self._text_profile_model_state = {
                "generation": generation,
                "requestId": requestId,
                "requestKey": request.request_key,
                "profileId": profileId,
                "providerId": providerId,
                "customEndpoint": request.endpoint,
                "context": context,
                "revision": expectedRevision,
                "busy": False,
                "status": request.status,
                "models": [],
                "error": "",
            }
            if request.status != "idle":
                self.textActionsChanged.emit()
                return True
            catalog = self._model_catalogs.get(request.cache_key)
            if not refresh and catalog is not None:
                self._publish_profile_models(catalog)
                return True
            if request.draft_endpoint and not refresh:
                self._text_profile_model_state["status"] = "refresh_required"
                self.textActionsChanged.emit()
                return True
            token = self._text_profile_model_token = CancellationToken()
            self._text_profile_model_state.update(busy=True, status="loading")
            registry = (
                PROVIDER_REGISTRY.with_chatgpt_session(self._get_chatgpt_session())
                if providerId == "chatgpt"
                else PROVIDER_REGISTRY
            )
            mailbox = self._background_mailbox

            def discover():
                try:
                    catalog = registry.discover_models(
                        request.provider_id, request.connection, token
                    )
                    token.raise_if_cancelled()
                except Exception:
                    catalog = None
                mailbox.post("text_profile_models", generation, (request, catalog))

            threading.Thread(
                target=discover, daemon=True, name="TextProfileModels"
            ).start()
            self.textActionsChanged.emit()
            return True
        except Exception:
            self._set_error(
                ValueError(
                    "O catálogo mudou ou está indisponível. Atualize os modelos do perfil."
                )
            )
            return False

    @Slot(str, str, str, str, str, str, result=bool)
    def loadTextActionProfileModels(
        self,
        profileId,
        providerId,
        customEndpoint,
        context,
        expectedRevision,
        requestId,
    ):
        return self._load_profile_models(
            profileId,
            providerId,
            customEndpoint,
            context,
            expectedRevision,
            requestId,
            refresh=False,
        )

    @Slot(str, str, str, str, str, str, result=bool)
    def refreshTextActionProfileModels(
        self,
        profileId,
        providerId,
        customEndpoint,
        context,
        expectedRevision,
        requestId,
    ):
        return self._load_profile_models(
            profileId,
            providerId,
            customEndpoint,
            context,
            expectedRevision,
            requestId,
            refresh=True,
        )

    @Slot(result=bool)
    def cancelTextActionProfileModels(self):
        if self._text_profile_model_token is not None:
            self._text_profile_model_token.cancel()
        self._text_profile_model_generation += 1
        self._text_profile_model_token = None
        self._text_profile_model_request = None
        self._text_profile_model_state = {
            "generation": self._text_profile_model_generation,
            "requestId": "",
            "requestKey": "",
            "busy": False,
            "status": "cancelled",
            "models": [],
            "error": "",
        }
        self.textActionsChanged.emit()
        return True

    @Slot(str, str, str, str, result=bool)
    def setAfterDictationTextAction(
        self, actionId, language, context, expectedRevision
    ):
        return self._text_action_write(
            self._text_actions.set_after, actionId, language, context, expectedRevision
        )

    @Slot(str, str, str, str, str, result=bool)
    def setDictationPostProcessing(
        self, mode, actionId, language, context, expectedRevision
    ):
        return self._text_action_write(
            self._text_actions.set_after_mode,
            mode,
            actionId,
            language,
            context,
            expectedRevision,
        )

    @Slot(result=bool)
    def refreshTextActions(self):
        if self._account_shutdown or self._text_action_mutation["busy"]:
            return False
        self.cancelTextActionPreview()
        if self._text_action_refresh_token is not None:
            self._text_action_refresh_token.cancel()
        token = self._text_action_refresh_token = CancellationToken()
        self._text_action_refresh_generation += 1
        generation = self._text_action_refresh_generation
        self._text_action_refreshing = True
        self._text_action_refresh_error = ""
        self.textActionsChanged.emit()
        mailbox, service = self._background_mailbox, self._text_actions

        def refresh():
            result, error = None, None
            try:
                # Native binding effects belong to the Qt thread, after refresh.
                result = service.fetch_refresh(cancel=token)
            except Exception as problem:
                error = problem
            mailbox.post("text_action_refresh", generation, (result, error))

        threading.Thread(target=refresh, daemon=True, name="TextActionsRefresh").start()
        return True

    @Slot(str, str, str, "qlonglong", result=bool)
    @Slot(str, str, str, "qlonglong", str, result=bool)
    def previewTextAction(
        self, actionId, sampleText, context, actionRevision, language="auto"
    ):
        try:
            if self._text_action_provider is None or not self._processing_allowed():
                raise ValueError("O processamento está indisponível.")
            validate_input(sampleText)
            if context != self._text_actions.context():
                raise ValueError("A conta mudou. Atualize as ações.")
            snapshot = self._text_action_provider.snapshot_text_action(actionId)
            if (
                type(actionRevision) is not int
                or snapshot.action.revision != actionRevision
            ):
                raise ValueError("A ação mudou. Salve e tente novamente.")
            validate_input(sampleText, language)
            target_language = self.repositories.config.load().ui.language
            self.cancelTextActionPreview()
            token = self._text_action_preview_token = CancellationToken()
            generation = self._text_action_preview_generation
            self._text_action_preview_context = context
            self._text_action_preview = {
                "generation": generation,
                "busy": True,
                "text": "",
                "error": "",
            }
            self.textActionPreviewChanged.emit()
            provider, mailbox = self._text_action_provider, self._background_mailbox

            def preview():
                result, error = "", ""
                try:
                    result = provider.transform_text_action(
                        snapshot,
                        sampleText,
                        target_language,
                        output_language=target_language,
                        cancel=token,
                    ).text
                except Exception:
                    error = "Não foi possível testar a ação. Tente novamente."
                mailbox.post(
                    "text_action_preview", generation, (context, result, error)
                )

            threading.Thread(
                target=preview, daemon=True, name="TextActionPreview"
            ).start()
            return True
        except Exception as error:
            self._set_error(error)
            return False

    @Slot(str, int, result=bool)
    def copyTextActionPreview(self, context, generation):
        try:
            preview = self.textActionPreview
            if (
                self._account_shutdown
                or not context
                or context != self._text_action_preview_context
                or context != self._text_actions.context()
                or type(generation) is not int
                or generation != self._text_action_preview_generation
                or preview.get("generation") != generation
                or preview.get("busy")
                or preview.get("error")
                or not preview.get("text")
            ):
                raise ValueError("A ação mudou. Salve e tente novamente.")
            self._write_history_clipboard(preview["text"])
            return True
        except Exception:
            self._set_error("Não foi possível copiar. Tente novamente.")
            return False

    @Slot(result=bool)
    def cancelTextActionPreview(self):
        if self._text_action_preview_token is not None:
            self._text_action_preview_token.cancel()
        self._text_action_preview_generation += 1
        self._text_action_preview_context = ""
        self._text_action_preview = {
            "generation": self._text_action_preview_generation,
            "busy": False,
            "text": "",
            "error": "",
        }
        self.textActionPreviewChanged.emit()
        return True

    @Slot(str, result=bool)
    def beginTextActionHotkeyCapture(self, context):
        try:
            if (
                context != self._text_actions.context()
                or self._text_action_mutation["busy"]
                or not self._account_can_change()
            ):
                raise ValueError("A conta mudou ou há uma operação em andamento.")
            if self._hotkey_capture_action:
                raise ValueError("Finalize a captura de atalho atual.")
            if not self._text_action_capture_context and self._hotkey_capture_changed:
                self._change_hotkey_capture(True)
            self._text_action_capture_context = context
            self.textActionsChanged.emit()
            return True
        except Exception as error:
            self._set_error(error)
            return False

    @Slot(result=bool)
    def endTextActionHotkeyCapture(self):
        try:
            if self._text_action_capture_context and self._hotkey_capture_changed:
                self._change_hotkey_capture(False)
            self._text_action_capture_context = ""
            self.textActionsChanged.emit()
            return True
        except Exception as error:
            self._set_error(error)
            return False

    @Slot(result=bool)
    def cancelTextActionHotkeyCapture(self):
        return self.endTextActionHotkeyCapture()

    @Slot(str, result=bool)
    def runTextAction(self, actionId):
        return bool(self._text_action_runner and self._text_action_runner(actionId))

    def _get_chatgpt_session(self):
        if self._chatgpt_session is None:
            from chatgpt_auth import get_chatgpt_session

            self._chatgpt_session = get_chatgpt_session(
                Path(self.repositories.config.path).parent
            )
        return self._chatgpt_session

    def _read_chatgpt_snapshot(self):
        if self._account_shutdown or self._chatgpt_busy:
            return
        if (
            self._chatgpt_session is None
            and "chatgpt" not in PROVIDER_REGISTRY.provider_ids
        ):
            return
        try:
            raw = self._get_chatgpt_session().snapshot()
            # Explicit projection: credentials and future auth fields cannot enter RPC.
            snapshot = {
                "connected": raw.get("connected") is True,
                "planEnabled": raw.get("planEnabled") is True,
                "email": str(raw.get("email") or ""),
                "accountId": str(raw.get("accountId") or ""),
                "accounts": [
                    {"id": str(a["id"]), "label": str(a["label"])}
                    for a in raw.get("accounts", [])
                ],
                "generation": int(raw.get("generation", 0)),
                "planNoticeSeen": raw.get("planNoticeSeen") is True,
            }
            access = tuple(
                snapshot[key] for key in ("accountId", "connected", "planEnabled")
            )
        except Exception:
            # A failed read blocks use but does not prove that access changed.
            access = self._chatgpt_access
            self._chatgpt_error = "Não foi possível ler a conexão com o ChatGPT."
            snapshot = {
                **self._chatgpt_snapshot,
                "connected": False,
                "planEnabled": False,
                "email": "",
                "accountId": "",
                "accounts": [],
            }
        previous = self._chatgpt_snapshot
        self._chatgpt_snapshot = snapshot
        access_changed = self._chatgpt_access not in (None, access)
        self._chatgpt_access = access
        identity = ("accountId", "generation", "connected", "planEnabled")
        if self._chatgpt_initialized and (
            access_changed or any(previous[key] != snapshot[key] for key in identity)
        ):
            # A token refresh can change the generation for the same account.
            self._invalidate_chatgpt_models(clear_preferences=access_changed)
        self._chatgpt_initialized = True
        if previous != snapshot:
            self.chatgptStateChanged.emit()
            self.providerStateChanged.emit()
            self.personalSetupStateChanged.emit()

    @Property("QVariantMap", notify=chatgptStateChanged)
    def chatgptState(self):
        self._read_chatgpt_snapshot()
        return {
            **self._chatgpt_snapshot,
            "busy": self._chatgpt_busy,
            "error": self._chatgpt_error,
        }

    def _chatgpt_ready(self):
        state = self.chatgptState
        return state["connected"] and state["planEnabled"] and not state["busy"]

    @Property("QVariantMap", notify=modelCatalogChanged)
    def chatgptTextCatalog(self):
        """Share only the verified catalog for the current OAuth registration."""
        state = self.chatgptState
        if not state["connected"] or not state["planEnabled"] or state["busy"]:
            return {}
        key = ("chatgpt", state["accountId"], str(state["generation"]))
        catalog = self._model_catalogs.get(key)
        if catalog is None:
            return {}
        return {
            "accountId": state["accountId"],
            "generation": state["generation"],
            "models": [
                self._text_model_option(catalog, model)
                for model in dict.fromkeys(catalog.text_models)
            ],
        }

    @staticmethod
    def _text_model_option(catalog, model):
        option = {"id": model, "label": catalog.display_names.get(model, model)}
        tiers = getattr(catalog, "service_tiers", {}).get(model)
        if tiers:
            option["serviceTiers"] = list(tiers)
        return option

    def _chatgpt_model_account(self, model, service_tier=""):
        if not model:
            return ""
        catalog = self.chatgptTextCatalog
        state = self.chatgptState
        option = next(
            (item for item in catalog.get("models", []) if item["id"] == model), None
        )
        if (
            not catalog.get("accountId")
            or catalog.get("accountId") != state["accountId"]
            or catalog.get("generation") != state["generation"]
            or state["busy"]
            or not state["connected"]
            or not state["planEnabled"]
            or option is None
        ):
            raise ValueError("Selecione um modelo disponível nesta conta ChatGPT.")
        if service_tier and service_tier not in option.get("serviceTiers", ()):
            raise ValueError("Choose a speed available for this ChatGPT model.")
        return catalog["accountId"]

    @Slot(str, str, result=bool)
    def chatgptCommand(self, action, value=""):
        actions = {
            "sign_in",
            "add_account",
            "select_account",
            "sign_out",
            "cancel",
            "manage_usage",
            "dismiss_notice",
        }
        if action not in actions or (action != "select_account" and value):
            self._set_error(ValueError("Invalid ChatGPT action"))
            return False
        if action == "cancel":
            self.cancelChatGPT()
            return True
        if self._account_shutdown or self._chatgpt_busy:
            return False
        identity_change = action in {
            "sign_in",
            "add_account",
            "select_account",
            "sign_out",
        }
        if identity_change and (
            self._account_busy
            or not self._account_can_change()
            or self.microphoneTestBusy
            or self._model_token is not None
            or self._provider_tokens
            or self.localAsrBusy
            or self.localBenchmarkBusy
        ):
            self._set_error(
                ValueError("Finalize a operação antes de alterar a conta ChatGPT.")
            )
            return False
        if action == "select_account" and value not in {
            a["id"] for a in self.chatgptState["accounts"]
        }:
            self._set_error(ValueError("Selecione uma conta ChatGPT salva."))
            return False
        try:
            session = None if action == "manage_usage" else self._get_chatgpt_session()
        except Exception:
            self._set_error(ValueError("Não foi possível ler a conexão com o ChatGPT."))
            return False
        if identity_change:
            if not self._account.begin_change():
                self._set_error(
                    ValueError("Finalize a operação antes de alterar a conta ChatGPT.")
                )
                return False
            self._chatgpt_account_reserved = True
        self._chatgpt_generation += 1
        generation = self._chatgpt_generation
        cancel = self._chatgpt_cancel = threading.Event()
        self._chatgpt_busy = True
        self._chatgpt_error = ""
        self._set_error(None)
        self.chatgptStateChanged.emit()
        mailbox = self._background_mailbox

        def work():
            import webbrowser

            error_message = ""
            try:
                if action == "manage_usage":
                    if not cancel.is_set():
                        webbrowser.open("https://chatgpt.com/settings/usage")
                elif action in {"sign_in", "add_account"}:
                    session.sign_in(
                        open_browser=webbrowser.open,
                        cancel=cancel,
                        new_account=action == "add_account",
                    )
                elif action == "select_account":
                    session.select_account(value)
                elif action == "sign_out":
                    session.sign_out()
                elif action == "dismiss_notice":
                    session.acknowledge_plan_notice()
            except Exception as error:
                error_message = _chatgpt_error_message(error)
            mailbox.post("chatgpt", generation, (cancel.is_set(), error_message))

        try:
            threading.Thread(
                target=work, name="ClarifyChatGPTSettings", daemon=True
            ).start()
        except RuntimeError:
            self._chatgpt_busy = False
            self._release_chatgpt_change()
            self._set_error(
                ValueError("Não foi possível concluir a operação com o ChatGPT.")
            )
            return False
        return True

    def _release_chatgpt_change(self):
        if self._chatgpt_account_reserved:
            self._chatgpt_account_reserved = False
            self._account.end_change()

    @Slot()
    def cancelChatGPT(self):
        # Keep busy until the worker exits, so repeated cancel/connect stays bounded.
        self._chatgpt_cancel.set()
        if self._model_loading_key and self._model_loading_key[0] == "chatgpt":
            self._model_generation += 1
            if self._model_token:
                self._model_token.cancel()
            self._model_token = None
            self._model_loading_key = None
        token = self._provider_tokens.pop("chatgpt", None)
        if token:
            token.cancel()
            self._provider_generations["chatgpt"] += 1
            self._provider_activity.pop("chatgpt", None)

    def _finish_chatgpt_command(self, generation, payload):
        if self._account_shutdown or generation != self._chatgpt_generation:
            return
        cancelled, error = payload
        self._release_chatgpt_change()
        self._chatgpt_busy = False
        self._chatgpt_error = (
            "A conexão com o ChatGPT foi cancelada." if cancelled else error
        )
        previous_generation = self._chatgpt_snapshot["generation"]
        self._read_chatgpt_snapshot()
        self.chatgptStateChanged.emit()
        self.providerStateChanged.emit()
        if (
            not cancelled
            and not error
            and previous_generation != self._chatgpt_snapshot["generation"]
            and self._chatgpt_ready()
            and not self._provider_tokens
        ):
            if self.selectedProviderId == "chatgpt":
                self.validateProvider()
            elif self.routeProviderId == "chatgpt":
                self.loadRouteModels()

    def _invalidate_chatgpt_models(self, *, clear_preferences=False):
        if self._model_loading_key and self._model_loading_key[0] == "chatgpt":
            self._model_generation += 1
            if self._model_token:
                self._model_token.cancel()
            self._model_token = None
            self._model_loading_key = None
        self._model_catalogs = {
            k: v for k, v in self._model_catalogs.items() if k[0] != "chatgpt"
        }
        self._model_error_key = None
        token = self._provider_tokens.pop("chatgpt", None)
        if token:
            token.cancel()
        self._provider_generations["chatgpt"] = (
            self._provider_generations.get("chatgpt", 0) + 1
        )
        self._provider_activity.pop("chatgpt", None)
        if clear_preferences:
            self._clear_chatgpt_model_preferences()
        self.routeChanged.emit()
        self.modelCatalogChanged.emit()

    def _clear_chatgpt_model_preferences(self):
        def clear_models(config):
            # Legacy route controls may reset, but saved text profiles retain
            # their original account binding until their provider is changed.
            settings = settings_for(config)
            profiles = tuple(
                replace(p, route=p.resolved(config), source_scope="")
                if p.source_scope and p.resolved(config).provider_id == "chatgpt"
                else p
                for p in settings.profiles
            )
            routes = config.workflows
            for scope in WORKFLOW_SCOPES:
                route = config.workflow(scope)
                if route.provider_id == "chatgpt":
                    routes = routes.with_route(
                        scope,
                        replace(
                            route,
                            model_id="",
                            custom_endpoint="",
                            account_id="",
                            service_tier="",
                        ),
                    )
            fields = {
                "workflows": routes,
                "text_actions": replace(settings, profiles=profiles),
            }
            if config.voice_translation.route.provider_id == "chatgpt":
                fields["voice_translation"] = replace(
                    config.voice_translation,
                    route=replace(
                        config.voice_translation.route,
                        model_id="",
                        account_id="",
                        service_tier="",
                    ),
                )
            if hasattr(config, "chatgpt"):
                fields["chatgpt"] = replace(config.chatgpt, text_model="")
            if config.selection.refinement_provider == "chatgpt":
                fields["selection"] = replace(config.selection, refinement_model="")
            return replace(config, **fields)

        self._config = clear_models(self._config)
        try:
            persisted = self._config_repository.load()
            cleared = clear_models(persisted)
            if cleared != persisted:
                self._config_repository.apply(cleared)
        except Exception:
            self._chatgpt_error = (
                "Não foi possível limpar os modelos da conta anterior."
            )

    @Property("QStringList", constant=True)
    def modes(self) -> list[str]:
        return list(SUPPORTED_UI_MODES)

    @Property("QStringList", constant=True)
    def languages(self) -> list[str]:
        return list(SUPPORTED_LANGUAGES)

    @Property("QStringList", constant=True)
    def providerIds(self) -> list[str]:
        return [
            provider_id
            for provider_id in PROVIDER_REGISTRY.provider_ids
            if provider_id != APPLE_CLARITY_PROVIDER_ID
        ]

    @Property("QVariantList", notify=hotkeyChanged)
    def hotkeyActions(self) -> list[dict[str, Any]]:
        """Return the complete, ordered hotkey catalog for the QML form."""

        return [self._hotkey_mapping(action) for action in _HOTKEY_ACTION_ORDER]

    @Property("QVariantMap", notify=hotkeyChanged)
    def hotkeyDefinitions(self) -> dict[str, dict[str, Any]]:
        """Expose canonical definitions without moving validation into QML."""

        return {
            action.value: self._hotkey_mapping(action)
            for action in _HOTKEY_ACTION_ORDER
        }

    @Property("QStringList", notify=hotkeyChanged)
    def hotkeyUnavailable(self) -> list[str]:
        return list(self._unavailable_hotkeys)

    def setUnavailableHotkeys(self, labels: list[str]) -> None:
        self._unavailable_hotkeys = list(labels)
        self.hotkeyChanged.emit()

    @Property(str, notify=hotkeyChanged)
    def hotkeyCaptureAction(self) -> str:
        return self._hotkey_capture_action

    @Property("QVariantMap", notify=hotkeyChanged)
    def nativeHotkeyCapture(self) -> dict[str, Any]:
        return self._native_hotkey_capture

    @Property("QVariantMap", notify=dictationPermissionsChanged)
    def dictationPermissions(self) -> dict[str, str]:
        if sys.platform != "darwin":
            return {}
        if __package__:
            from .macos_clipboard import accessibility_allowed
            from .macos_microphone_permission import microphone_permission_status
        else:
            from macos_clipboard import accessibility_allowed
            from macos_microphone_permission import microphone_permission_status

        microphone = microphone_permission_status()
        return {
            "accessibility": "allowed" if accessibility_allowed() else "settings",
            "microphone": "pending"
            if microphone == "request" and self._dictation_microphone_pending
            else microphone,
        }

    @Slot(str, result=bool)
    def dictationPermissionCommand(self, action: str) -> bool:
        if sys.platform != "darwin" or action not in {
            "check",
            "accessibility",
            "microphone",
        }:
            return False
        self.dictationPermissionsChanged.emit()
        if action == "check":
            return self.inputMonitoringCommand("check")
        status = self.dictationPermissions[action]
        if status in {"allowed", "pending"}:
            return True
        if not self._preserve_practice_before_permission_request():
            return False
        if status == "request":
            if __package__:
                from .macos_microphone_permission import request_microphone_permission
            else:
                from macos_microphone_permission import request_microphone_permission

            self._dictation_microphone_pending = True
            try:
                request_microphone_permission(self._dictation_microphone_finished)
            except Exception as error:
                self._dictation_microphone_pending = False
                self._set_error(error)
                return False
            self.dictationPermissionsChanged.emit()
            return True
        pane = {
            "accessibility": "Privacy_Accessibility",
            "microphone": "Privacy_Microphone",
        }[action]
        return self._open_privacy_settings(pane)

    def _dictation_microphone_finished(self, _allowed: bool) -> None:
        self._dictation_microphone_pending = False
        self.dictationPermissionsChanged.emit()

    def _open_privacy_settings(self, pane: str) -> bool:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        for extension in (
            "com.apple.settings.PrivacySecurity.extension",
            "com.apple.preference.security",
        ):
            if QDesktopServices.openUrl(
                QUrl(f"x-apple.systempreferences:{extension}?{pane}")
            ):
                return True
        self._set_error(ValueError("Não foi possível abrir os Ajustes do Sistema."))
        return False

    @Property(str, notify=hotkeyChanged)
    def inputMonitoringStatus(self) -> str:
        return self._input_monitoring_status

    def _read_input_monitoring_permission(self, *, request=False):
        if sys.platform != "darwin":
            return
        if __package__:
            from .macos_keyboard import keyboard_access_allowed
        else:
            from macos_keyboard import keyboard_access_allowed

        previous = self._input_monitoring_status
        if keyboard_access_allowed(request=request):
            self._input_monitoring_status = "allowed"
        elif request or previous == "settings":
            self._input_monitoring_status = "settings"
        else:
            self._input_monitoring_status = "request"

    @Slot(str, result=bool)
    def inputMonitoringCommand(self, action: str) -> bool:
        if sys.platform != "darwin" or action not in {"check", "request", "open"}:
            return False
        previous = self._input_monitoring_status
        if action != "check" and previous != "allowed":
            if not self._preserve_practice_before_permission_request():
                return False
        self.refresh_input_monitoring(
            request=action == "request" and previous == "request",
            retry_unavailable=action == "check",
        )
        # Accessibility can report access while the event tap still needs Input
        # Monitoring. An explicit request from that state still opens the pane.
        if action == "open" and (
            self._input_monitoring_status != "allowed" or previous == "allowed"
        ):
            return self._open_privacy_settings("Privacy_ListenEvent")
        return True

    def refresh_input_monitoring(self, *, request=False, retry_unavailable=False):
        previous = self._input_monitoring_status
        self._read_input_monitoring_permission(request=request)
        if previous != self._input_monitoring_status:
            self._input_monitoring_apply_pending = (
                self._input_monitoring_status == "allowed"
            )
            self.hotkeyChanged.emit()
        if self._input_monitoring_status != "allowed":
            return
        retry = retry_unavailable and (
            self._unavailable_hotkeys
            or (
                (self._hotkey_capture_action or self._text_action_capture_context)
                and not self._native_hotkey_capture
            )
        )
        if not (self._input_monitoring_apply_pending or retry):
            return
        if self._hotkey_capture_action or self._text_action_capture_context:
            self._change_hotkey_capture(True)
        elif self._hotkey_can_change():
            self._apply_config_hotkeys(self._config_repository.load())
        else:
            return
        self._input_monitoring_apply_pending = False

    def _change_hotkey_capture(self, active: bool) -> None:
        if active:
            self._read_input_monitoring_permission()
        native = self._hotkey_capture_changed and self._hotkey_capture_changed(active)
        self._native_hotkey_capture = {"active": True} if active and native else {}
        self.hotkeyChanged.emit()

    def setNativeHotkeyCapture(self, shortcut: HotkeyDefinition) -> None:
        if not self._native_hotkey_capture or not (
            self._hotkey_capture_action or self._text_action_capture_context
        ):
            return
        self._native_hotkey_serial += 1
        self._native_hotkey_capture = {
            "active": True,
            "serial": self._native_hotkey_serial,
            "shortcut": shortcut.to_mapping(),
        }
        self.hotkeyChanged.emit()

    @Property("QVariantMap", notify=providerStateChanged)
    def providerStates(self) -> dict[str, dict[str, Any]]:
        return {
            provider_id: self._provider_state(provider_id)
            for provider_id in self.providerIds
        }

    @Property(str, notify=providerStateChanged)
    def selectedProviderId(self) -> str:
        return self._selected_provider_id

    @Property(str, notify=providerStateChanged)
    def providerDisplayName(self) -> str:
        return PROVIDER_REGISTRY.describe(self._selected_provider_id).display_name

    @Property(str, notify=providerStateChanged)
    def providerApiKey(self) -> str:
        """Return only the editable key draft, never the stored secret."""

        return self._provider_api_key_draft

    @providerApiKey.setter
    def providerApiKey(self, value: str) -> None:
        self.setProviderApiKey(value)

    @Property(bool, notify=providerStateChanged)
    def providerDirty(self) -> bool:
        return bool(self._provider_api_key_draft) or (
            self._provider_base_url_draft
            != self._config_provider_base_url(self._selected_provider_id)
        )

    @Property(str, notify=providerStateChanged)
    def providerBaseUrl(self) -> str:
        return self._provider_base_url_draft

    @providerBaseUrl.setter
    def providerBaseUrl(self, value: str) -> None:
        self.setProviderBaseUrl(value)

    @Property(bool, notify=providerStateChanged)
    def providerHasApiKey(self) -> bool:
        return bool(self._provider_state(self._selected_provider_id)["hasApiKey"])

    @Property(bool, notify=providerStateChanged)
    def providerSupportsCustomEndpoint(self) -> bool:
        return PROVIDER_REGISTRY.supports(
            self._selected_provider_id,
            ProviderCapability.CUSTOM_BASE_URL,
        )

    @Property(str, notify=providerStateChanged)
    def providerStatus(self) -> str:
        return str(self._provider_state(self._selected_provider_id)["status"])

    @Property(str, notify=providerStateChanged)
    def providerError(self) -> str:
        return str(self._provider_state(self._selected_provider_id).get("error", ""))

    @Property(bool, notify=providerStateChanged)
    def providerBusy(self) -> bool:
        return bool(self._provider_state(self._selected_provider_id).get("busy"))

    @Property(str, notify=providerStateChanged)
    def localAsrStatus(self) -> str:
        return self._local_state.status

    @Property(str, notify=providerStateChanged)
    def localAsrDetail(self) -> str:
        return self._local_state.detail

    @Property(float, notify=providerStateChanged)
    def localAsrProgress(self) -> float:
        return self._local_state.fraction

    @Property(bool, notify=providerStateChanged)
    def localAsrBusy(self) -> bool:
        # Terminal state can arrive before the worker's finally block clears busy.
        return self._local_state.status in {"checking", "installing", "removing"}

    @Property(str, notify=configChanged)
    def mode(self) -> str:
        return self._config.ui.mode

    @mode.setter
    def mode(self, value: str) -> None:
        self.setMode(value)

    @Property(str, notify=configChanged)
    def language(self) -> str:
        return self._config.ui.language

    @language.setter
    def language(self, value: str) -> None:
        self.setLanguage(value)

    @Property(bool, notify=configChanged)
    def autostart(self) -> bool:
        return self._config.startup.autostart

    @autostart.setter
    def autostart(self, value: bool) -> None:
        self.setAutostart(value)

    @Property(bool, notify=configChanged)
    def historyEnabled(self) -> bool:
        return self._config.history_enabled

    @historyEnabled.setter
    def historyEnabled(self, value: bool) -> None:
        self.setHistoryEnabled(value)

    @Property(bool, notify=configChanged)
    def usageMetricsEnabled(self) -> bool:
        return self._config.usage_metrics_enabled

    def bindUpdates(self, updates) -> None:
        """Bind the composition-owned updater; draft edits have no side effects."""
        self._updates = updates
        updates.changed.connect(self.updatesChanged)
        self.updatesChanged.emit()

    @Property(bool, notify=configChanged)
    def automaticUpdates(self) -> bool:
        return self._config.automatic_updates

    @Property(str, constant=True)
    def applicationVersion(self) -> str:
        from version import __version__

        return __version__

    @Slot(result=str)
    def getDiagnostics(self) -> str:
        """Generate a requested local report without exposing profile files."""
        from tempfile import TemporaryDirectory
        from provider_http import export_diagnostics

        with TemporaryDirectory(prefix="clarify-diagnostics-") as directory:
            report = export_diagnostics(
                Path(directory) / "diagnostics.json",
                log_directory=Path(self.repositories.config.path).parent / "logs",
                application_version=self.applicationVersion,
            )
            return report.read_text(encoding="utf-8")

    @Property(bool, notify=updatesChanged)
    def updateAvailable(self) -> bool:
        return self._updates is not None and self._updates.available

    @Property(bool, notify=updatesChanged)
    def updateBusy(self) -> bool:
        return self._updates is not None and self._updates.busy

    @Property(bool, notify=updatesChanged)
    def updateInstalling(self) -> bool:
        return self._updates is not None and self._updates.installing

    @Property(bool, notify=updatesChanged)
    def updateSupported(self) -> bool:
        return self._updates is not None and self._updates.supported

    @Property(str, notify=updatesChanged)
    def updateVersion(self) -> str:
        return self._updates.version if self._updates is not None else ""

    @Property(str, notify=updatesChanged)
    def updateStatus(self) -> str:
        return (
            self._updates.status
            if self._updates is not None
            else "A atualização requer a versão portátil para Windows."
        )

    @Property(int, notify=updatesChanged)
    def updateProgress(self) -> int:
        return self._updates.progress if self._updates is not None else 0

    @Slot(bool, result=bool)
    def setAutomaticUpdates(self, value: bool) -> bool:
        if not isinstance(value, bool):
            self._set_error(ValueError("A opção de atualização deve ser um booleano."))
            return False
        return self._update_config(replace(self._config, automatic_updates=value))

    @Slot(result=bool)
    def checkForUpdates(self) -> bool:
        return self._updates is not None and self._updates.check()

    @Slot(result=bool)
    def installUpdate(self) -> bool:
        return self._updates is not None and self._updates.install()

    @Property("QVariantList", notify=configChanged)
    def meetingPrompts(self) -> list[dict[str, Any]]:
        """Saved meeting prompts; a default prompt has an empty name."""
        return [
            {
                **prompt.to_mapping(),
                "shortcutLabel": prompt.shortcut.display if prompt.shortcut else "",
            }
            for prompt in self._config.meeting_prompts
        ]

    @Property("QVariant", notify=configChanged)
    def historyRetentionDays(self) -> int | None:
        return self._config.history_retention_days

    @historyRetentionDays.setter
    def historyRetentionDays(self, value: object) -> None:
        self.setHistoryRetentionDays(value)

    @Property("QVariant", notify=microphoneChanged)
    def selectedMicrophoneId(self) -> str | None:
        """Return the draft's stable microphone identity, if one is set."""

        return self._config.microphone.selected_id

    @Property("QVariantList", notify=microphoneChanged)
    def microphoneDevices(self) -> list[dict[str, Any]]:
        """Return a QML-friendly default option plus safe input endpoints."""

        options: list[dict[str, Any]] = [
            {
                "id": "",
                "label": "System default",
                "name": "System default",
                "hostApi": "",
                "isDefault": True,
            }
        ]
        for device in self._microphone_selectable_devices():
            label = device.name
            if device.host_api:
                label = f"{label} · {device.host_api}"
            if any(option["label"] == label for option in options):
                label = f"{label} · {device.stable_id[-6:]}"
            options.append(
                {
                    "id": device.stable_id,
                    "label": label,
                    "name": device.name,
                    "hostApi": device.host_api,
                    "isDefault": bool(device.is_default),
                }
            )
        return options

    @Property("QVariantMap", notify=microphoneChanged)
    def microphoneInventory(self) -> dict[str, Any]:
        return self._microphone_inventory.to_mapping()

    @Property(str, notify=microphoneChanged)
    def microphoneSelectionState(self) -> str:
        return self._microphone_selection().state.value

    @Property(str, notify=microphoneChanged)
    def microphoneStatus(self) -> str:
        return self._microphone_status()[0]

    @Property(str, notify=microphoneChanged)
    def microphoneStatusKind(self) -> str:
        return self._microphone_status()[1]

    @Property(str, notify=microphoneTestChanged)
    def microphoneTestStatus(self) -> str:
        return self._microphone_test_status

    @Property(bool, notify=microphoneTestChanged)
    def microphoneTestBusy(self) -> bool:
        return self._microphone_test_busy

    @Property(bool, notify=microphoneChanged)
    def microphoneInventoryBusy(self) -> bool:
        return self._microphone_inventory_busy

    @Property(float, notify=microphoneLevelChanged)
    def microphoneTestLevel(self) -> float:
        return self._microphone_test_level

    @Property("QVariantMap", notify=microphoneChanged)
    def recordingControls(self) -> dict[str, Any]:
        """Expose the typed boundary settings without recreating their rules."""

        return self._config.recording_controls.to_mapping()

    @Property(str, notify=configChanged)
    def dictationCleanupLevel(self) -> str:
        level = self._config.dictation_cleanup_level
        return level.value if level is not None else ""

    @Property(str, notify=configChanged)
    def dictationWritingStyle(self):
        style = self._config.dictation_writing_style
        return style.value if style is not None else ""

    @Property(bool, notify=configChanged)
    def writingStyleRefinementAllowed(self):
        from shared.dictation_policy import DictationCleanupPolicy

        permitted = self.dictationCleanupRefinementAllowed
        route = self._config.workflow("transcription")
        if (
            self._config.dictation_cleanup_level is None
            and route.provider_id in PROVIDER_REGISTRY.provider_ids
            and PROVIDER_REGISTRY.supports(
                route.provider_id, ProviderCapability.MULTIMODAL_AUDIO
            )
            and not any(
                item.enabled for item in self._dictionary_service.state.snippets
            )
        ):
            permitted = route.enabled and bool(route.model_id)
        return DictationCleanupPolicy(
            self._config.dictation_cleanup_level
        ).allows_refinement(permitted)

    def _dictation_review_route(self) -> tuple[str, WorkflowRoute]:
        local = (
            self._config.workflow("transcription").provider_id == LOCAL_ASR_PROVIDER_ID
        )
        scope = "local_asr_refinement" if local else "refinement"
        return scope, self._config.workflow(scope)

    @Property(bool, notify=configChanged)
    def dictationCleanupRefinementAllowed(self) -> bool:
        scope, route = self._dictation_review_route()
        return route.enabled and (
            scope != "local_asr_refinement"
            or route.provider_id == APPLE_CLARITY_PROVIDER_ID
            or self._config.local_asr_cloud_refinement
        )

    @property
    def dictationReviewStatus(self) -> str:
        """Describe the active review setup without probing a provider."""
        if not self.dictationCleanupRefinementAllowed:
            return "disabled"
        if self._account.managed:
            return "ready"
        _, route = self._dictation_review_route()
        if not route.model_id:
            return "missing_model"
        if route.provider_id == APPLE_CLARITY_PROVIDER_ID:
            return "unavailable" if self._apple_clarity_available is False else "ready"
        if not self._text_actions.profile_available(route, self._config):
            return "not_configured"
        return "ready"

    @Property(bool, notify=configChanged)
    def localAsrCloudRefinement(self) -> bool:
        return self._config.local_asr_cloud_refinement

    @localAsrCloudRefinement.setter
    def localAsrCloudRefinement(self, value: bool) -> None:
        self.setLocalAsrCloudRefinement(value)

    @Property("QVariantMap", notify=configChanged)
    def modelOverview(self):
        # Reading the overview must not change the selected workflow or load
        # service catalogs. Keep prompts, endpoints and secrets out of it.
        overview = {}
        for scope in (
            "transcription",
            "refinement",
            "local_asr_refinement",
            "meeting_assistant",
        ):
            route = self._config.workflow(scope)
            service = (
                self._provider_state(route.provider_id)
                if route.provider_id
                in {"openai", "groq", "gemini", "chatgpt", "opencode"}
                else None
            )
            overview[scope] = {
                "needsConnection": bool(service and not service["configured"]),
                "provider": self.providerName(route.provider_id),
                "providerId": route.provider_id,
                "model": route.model_id,
                "enabled": route.enabled,
            }
        return overview

    @Property(str, notify=selectedScopeChanged)
    def selectedScope(self) -> str:
        return self._selected_scope

    @selectedScope.setter
    def selectedScope(self, value: str) -> None:
        self.selectWorkflow(value)

    @Property(str, notify=routeChanged)
    def routeProviderId(self) -> str:
        return self._selected_route().provider_id

    @routeProviderId.setter
    def routeProviderId(self, value: str) -> None:
        self.setRouteProviderId(value)

    @Property(str, notify=routeChanged)
    def routeModelId(self) -> str:
        if self.routeProviderId == "chatgpt" and (
            self._selected_route().account_id != self.chatgptState["accountId"]
            or self._selected_route().model_id
            not in {option["id"] for option in self.routeModelOptions}
        ):
            return ""
        return self._selected_route().model_id

    @routeModelId.setter
    def routeModelId(self, value: str) -> None:
        self.setRouteModelId(value)

    @Property(str, notify=routeChanged)
    def routeServiceTier(self) -> str:
        return self._selected_route().service_tier

    @Property(str, notify=routeChanged)
    def routePrompt(self) -> str:
        return self._selected_route().prompt

    @routePrompt.setter
    def routePrompt(self, value: str) -> None:
        self.setRoutePrompt(value)

    @Property(str, notify=routeChanged)
    def routeCustomEndpoint(self) -> str:
        return self._selected_route().custom_endpoint

    @routeCustomEndpoint.setter
    def routeCustomEndpoint(self, value: str) -> None:
        self.setRouteCustomEndpoint(value)

    @Property(bool, notify=routeChanged)
    def routeEnabled(self) -> bool:
        return self._selected_route().enabled

    @routeEnabled.setter
    def routeEnabled(self, value: bool) -> None:
        self.setRouteEnabled(value)

    @Property("QVariantMap", notify=configChanged)
    def routes(self) -> dict[str, dict[str, Any]]:
        """Return all typed routes in a QML-friendly, non-secret mapping."""

        return {
            scope: self._route_mapping(self._config.workflow(scope), scope)
            for scope in WORKFLOW_SCOPES
        }

    @Property(bool, notify=dirtyChanged)
    def dirty(self) -> bool:
        return self._dirty or self._dictionary_draft != self._dictionary_service.state

    @Property("QVariantList", notify=dirtyChanged)
    def dictionaryEntries(self):
        return [entry.to_mapping() for entry in self._dictionary_draft.dictionary]

    def library_snapshot(self):
        """Pair web rows with their owner even before queued account completion."""
        with self._dictionary_service.transaction():
            context = self.snippetContext
            current = context == self._snippet_draft_context
            return {
                "dictionaryContext": context,
                "snippetContext": context,
                "dictionaryEntries": self.dictionaryEntries if current else [],
                "snippets": self.snippets if current else [],
            }

    def _require_library_context(self, context):
        """Call only under the service's account-before-library guard."""
        if (
            not isinstance(context, str)
            or context != self.snippetContext
            or context != self._snippet_draft_context
            or (self._account_busy and self._library_sync_context is None)
        ):
            raise ValueError("A conta mudou. Descarte as alterações e tente novamente.")

    @Slot(str, result=bool)
    def refreshLibrary(self, context):
        """Reload durable rows and reuse draft-preserving account synchronization."""
        try:
            with self._dictionary_service.transaction(expected_context=context):
                self._require_library_context(context)
                self._reconcile_library_draft(self._dictionary_service.reload())
                identity = (
                    self._history_correction_identity() if self._account.scope else None
                )
        except Exception as error:
            self._set_error(error)
            return False
        self._set_error(None)
        self.dirtyChanged.emit()
        if identity is not None:
            self._sync_library_preferences(expected_identity=identity)
        return True

    def _reconcile_library_draft(self, persisted=None):
        """Rebase actual pending edits on storage without writing either copy."""
        persisted = (
            persisted if persisted is not None else self._dictionary_service.state
        )
        self._dictionary_draft = self._reconciled_library_draft(persisted)
        self._dictionary_baseline = persisted

    def _reconciled_library_draft(self, persisted):
        """Validate a merged draft without changing it before persistence."""
        before = self._dictionary_baseline
        draft = self._dictionary_draft
        return replace(
            draft,
            dictionary=_merge_library_draft(
                before.dictionary, draft.dictionary, persisted.dictionary, "term"
            ),
            snippets=_merge_library_draft(
                before.snippets, draft.snippets, persisted.snippets, "trigger"
            ),
        )

    def _require_expected_library_entries(self, library, expected):
        """Compare the captured persisted rows under the staging owner guard."""
        if expected is _EXPECTED_LIBRARY_ENTRIES_UNSET:
            return
        try:
            if type(expected) is not list or len(expected) > MAX_SNIPPETS:
                raise ValueError()
            entry_type = DictionaryEntry if library == "dictionary" else Snippet
            entries = tuple(entry_type.from_mapping(item) for item in expected)
            DictionarySnippets(**{library: entries})
            if [item.to_mapping() for item in entries] != expected:
                raise ValueError()
        except (TypeError, ValueError) as error:
            raise ValueError("Invalid settings value") from error
        persisted = self._dictionary_service.reload()
        if entries != getattr(persisted, library):
            raise ValueError("A biblioteca mudou. Atualize e tente novamente.")

    @Slot("QVariantList", result=bool)
    @Slot("QVariantList", str, result=bool)
    @Slot("QVariantList", str, "QVariantList", result=bool)
    def setDictionaryEntries(
        self, entries, context=None, expectedEntries=_EXPECTED_LIBRARY_ENTRIES_UNSET
    ) -> bool:
        context = self._snippet_draft_context if context is None else context
        try:
            with self._dictionary_service.transaction(expected_context=context):
                self._require_library_context(context)
                self._require_expected_library_entries("dictionary", expectedEntries)
                try:
                    if not isinstance(entries, list) or len(entries) > 512:
                        raise ValueError("Use até 512 termos no dicionário.")
                    self._dictionary_draft = DictionarySnippets(
                        dictionary=tuple(
                            DictionaryEntry.from_mapping(entry) for entry in entries
                        ),
                        snippets=self._dictionary_draft.snippets,
                    )
                except (TypeError, ValueError) as error:
                    raise ValueError(
                        "Verifique os termos: use até 256 caracteres, sem duplicatas ou quebras de linha."
                    ) from error
        except Exception as error:
            self._set_error(error)
            return False
        self._set_error(None)
        self.dirtyChanged.emit()
        return True

    @Property(str, notify=accountStateChanged)
    def snippetContext(self):
        if isinstance(self._account, AccountService):
            return self._account.snippet_context()
        scope = getattr(self._account, "scope", None)
        if not isinstance(scope, str) or not scope:
            return "local"
        import hashlib

        identity = self._account.snapshot()
        return hashlib.sha256(
            (str(identity.get("endpoint", "")) + "\n" + scope).encode("utf-8")
        ).hexdigest()

    @Property(str, notify=accountStateChanged)
    def dictionaryContext(self):
        return self.snippetContext

    @Property("QVariantList", notify=dirtyChanged)
    def snippets(self):
        return [snippet.to_mapping() for snippet in self._dictionary_draft.snippets]

    @Slot("QVariantList", str, result=bool)
    @Slot("QVariantList", str, "QVariantList", result=bool)
    def setSnippets(
        self, snippets, context, expectedEntries=_EXPECTED_LIBRARY_ENTRIES_UNSET
    ) -> bool:
        try:
            with self._dictionary_service.transaction(expected_context=context):
                self._require_library_context(context)
                self._require_expected_library_entries("snippets", expectedEntries)
                try:
                    if not isinstance(snippets, list) or len(snippets) > MAX_SNIPPETS:
                        raise ValueError("Use até 512 snippets.")
                    draft = DictionarySnippets(
                        dictionary=self._dictionary_draft.dictionary,
                        snippets=tuple(Snippet.from_mapping(item) for item in snippets),
                    )
                    if any(not item.replacement.strip() for item in draft.snippets):
                        raise ValueError("Snippet text must not be empty")
                except (TypeError, ValueError) as error:
                    raise ValueError(
                        "Verifique os snippets: frases únicas de até 256 caracteres, "
                        "sem quebras de linha, e textos de até 4096 caracteres."
                    ) from error
                if self._account.scope:
                    account_snippet_entries(draft.snippets)
                self._dictionary_draft = draft
        except Exception as error:
            self._set_error(error)
            return False
        self._set_error(None)
        self.dirtyChanged.emit()
        return True

    @Slot(str, "QVariantMap", str, bool, str, result=bool)
    def saveLibraryPreference(self, library, identity, field, value, context) -> bool:
        """Change one persisted flag under its owner guard; never save draft text."""
        if (
            type(library) is not str
            or type(identity) is not dict
            or type(field) is not str
            or type(value) is not bool
            or type(context) is not str
            or library not in {"dictionary", "snippets"}
            or field
            not in (
                {"enabled"}
                if library == "dictionary"
                else {"enabled", "case_sensitive"}
            )
        ):
            self._set_error(ValueError("Invalid settings value"))
            return False
        try:
            entry = (
                DictionaryEntry.from_mapping(identity)
                if library == "dictionary"
                else Snippet.from_mapping(identity)
            )
            if entry.to_mapping() != identity:
                raise ValueError()
        except (TypeError, ValueError):
            self._set_error(ValueError("Invalid settings value"))
            return False
        try:
            with self._dictionary_service.transaction(expected_context=context):
                self._require_library_context(context)
                persisted = self._dictionary_service.reload()
                entries = (
                    persisted.dictionary
                    if library == "dictionary"
                    else persisted.snippets
                )
                matches = [
                    index
                    for index, item in enumerate(entries)
                    if item.to_mapping() == identity
                ]
                if len(matches) != 1:
                    raise ValueError("A entrada mudou. Atualize e tente novamente.")
                index = matches[0]
                updated = (
                    *entries[:index],
                    replace(entries[index], **{field: value}),
                    *entries[index + 1 :],
                )
                candidate = replace(persisted, **{library: updated})
                self._reconcile_library_draft(persisted)
                self._dictionary_service.replace(candidate, expected_context=context)

                # Persistence requires the full identity. The draft merge key
                # only locates the row whose saved flag changed.
                key = "term" if library == "dictionary" else "trigger"
                draft_entries = tuple(
                    replace(item, **{field: value})
                    if getattr(item, key).casefold() == identity[key].casefold()
                    else item
                    for item in getattr(self._dictionary_draft, library)
                )
                self._dictionary_draft = replace(
                    self._dictionary_draft, **{library: draft_entries}
                )
                self._dictionary_baseline = candidate
        except Exception as error:
            self._set_error(error)
            return False

        self._set_error(None)
        self.dirtyChanged.emit()
        self.saved.emit()
        self._sync_library_preferences()
        return True

    def _retry_library_preference_sync(self):
        if self._library_sync_pending:
            self._sync_library_preferences(
                expected_identity=self._library_sync_expected_identity
            )

    def _sync_library_preferences(self, *, expected_identity=None):
        """Use account sync without its draft-replacing sign-in completion path."""
        if not self._account.scope or self._account_shutdown:
            self._library_sync_pending = False
            self._library_sync_expected_identity = None
            self._library_sync_timer.stop()
            return
        # The processing guard can acquire workflow locks. Consult it
        # before reserving the account, never while holding its lock.
        blocked = self._account_busy or not self._account_can_change()
        if not blocked:
            with self._history_correction_guard:
                if expected_identity is not None:
                    try:
                        current_identity = self._history_correction_identity()
                    except CorrectionError:
                        current_identity = None
                    if current_identity != expected_identity:
                        self._library_sync_pending = False
                        self._library_sync_expected_identity = None
                        self._library_sync_timer.stop()
                        return
                blocked = not self._account.begin_change()
        if blocked:
            self._library_sync_pending = True
            self._library_sync_expected_identity = expected_identity
            self._library_sync_timer.start()
            return
        self._library_sync_pending = False
        self._library_sync_expected_identity = None
        self._library_sync_timer.stop()
        context = self._snippet_draft_context
        try:
            with self._dictionary_service.transaction(expected_context=context):
                self._require_library_context(context)
                self._reconcile_library_draft()
                self._library_sync_context = context
        except Exception as error:
            self._account.end_change()
            self._set_error(error)
            return
        self._account_busy, self._account_error = True, ""
        self.accountStateChanged.emit()

        def perform():
            error = ""
            try:
                self._account.sync_library(self._dictionary_service)
            except Exception as problem:
                from clarify_account import AccountError

                error = (
                    str(problem)
                    if isinstance(problem, AccountError)
                    else "Não foi possível sincronizar a biblioteca."
                )
            if not self._account_shutdown:
                self._libraryPreferenceSynced.emit(context, error)

        threading.Thread(
            target=perform, name="ClarifyLibraryPreference", daemon=True
        ).start()

    @Slot(str, str)
    def _finish_library_preference_sync(self, context, error):
        if self._account_shutdown or context != self._library_sync_context:
            return
        try:
            with self._dictionary_service.transaction(expected_context=context):
                self._require_library_context(context)
                # A failed sync can still have imported dictionary rows before
                # its snippets request failed. Reconcile that durable result too.
                self._reconcile_library_draft()
        except Exception:
            error = error or "A biblioteca mudou. Atualize e tente novamente."
        finally:
            self._library_sync_context = None
            self._account_busy, self._account_error = False, error
            self._account.end_change()
        self.accountStateChanged.emit()
        self.dirtyChanged.emit()
        if self._library_sync_pending:
            self._retry_library_preference_sync()

    def _remote_library_context(self):
        """Call under the account-before-library guard; map draft owner state."""
        if self._account_shutdown:
            raise ComputerLibraryError("library_unavailable")
        if self._account_busy and self._library_sync_context is None:
            raise ComputerLibraryError("library_busy")
        context = self.snippetContext
        if context != self._snippet_draft_context:
            raise ComputerLibraryError("library_busy")
        return context

    def read_remote_library(self, section):
        """Persisted rows for a paired device. Qt thread only; never drafts."""
        try:
            with self._dictionary_service.transaction():
                context = self._remote_library_context()
                # Same draft-preserving reload as refreshLibrary.
                persisted = self._dictionary_service.reload()
                self._reconcile_library_draft(persisted)
        except ComputerLibraryError:
            raise
        except ValueError:
            raise ComputerLibraryError("library_draft_conflict") from None
        except Exception:
            raise ComputerLibraryError("library_unavailable") from None
        self.dirtyChanged.emit()
        if section is None:
            return computer_library.summary(persisted, context)
        return computer_library.section(persisted, section, context)

    def write_remote_library(self, section, request):
        """Replace one persisted section for a paired device. Qt thread only.

        Like saveLibraryPreference, this never saves draft text or other
        settings. Unsaved desktop edits are rebased on the new rows.
        """
        try:
            with self._dictionary_service.transaction():
                context = self._remote_library_context()
                persisted = self._dictionary_service.reload()
                candidate = computer_library.candidate(
                    persisted,
                    section,
                    context,
                    request,
                    account_scope=bool(self._account.scope),
                )
                try:
                    self._reconcile_library_draft(persisted)
                    rebased = self._reconciled_library_draft(candidate)
                except ValueError:
                    raise ComputerLibraryError("library_draft_conflict") from None
                stored = self._dictionary_service.replace(
                    candidate, expected_context=context
                )
                self._dictionary_draft = rebased
                self._dictionary_baseline = stored
        except ComputerLibraryError:
            raise
        except Exception:
            raise ComputerLibraryError("library_unavailable") from None
        self.dirtyChanged.emit()
        self._sync_library_preferences()
        return computer_library.section(stored, section, context)

    @Property(str, notify=errorChanged)
    def lastError(self) -> str:
        return self._last_error

    @Slot(str, result=bool)
    def selectWorkflow(self, scope: str) -> bool:
        try:
            normalized = self._canonical_scope(scope)
        except ValueError as error:
            self._set_error(error)
            return False
        self._set_error(None)
        if normalized == self._selected_scope:
            return True
        self._selected_scope = normalized
        self.selectedScopeChanged.emit()
        self.routeChanged.emit()
        return True

    @Slot(str, result=bool)
    def setMode(self, value: str) -> bool:
        try:
            self._choice(value, (*SUPPORTED_UI_MODES, "transcription"), "mode")
            normalized = "prompt"
        except ValueError as error:
            self._set_error(error)
            return False
        return self._update_config(
            replace(self._config, ui=replace(self._config.ui, mode=normalized))
        )

    @Slot(str, result=bool)
    def setLanguage(self, value: str) -> bool:
        try:
            normalized = self._choice(value, SUPPORTED_LANGUAGES, "language")
        except ValueError as error:
            self._set_error(error)
            return False
        return self._update_config(
            replace(
                self._config,
                ui=replace(self._config.ui, language=normalized),
            )
        )

    @Slot(bool, result=bool)
    def setAutostart(self, value: bool) -> bool:
        return self._update_config(
            replace(
                self._config,
                startup=replace(self._config.startup, autostart=bool(value)),
            )
        )

    @Slot(bool, result=bool)
    def setHistoryEnabled(self, value: bool) -> bool:
        return self._update_config(replace(self._config, history_enabled=bool(value)))

    @Slot(bool, result=bool)
    def setUsageMetricsEnabled(self, value: bool) -> bool:
        return self._update_config(
            replace(self._config, usage_metrics_enabled=value is True)
        )

    @Slot("QVariant", result=bool)
    def setHistoryRetentionDays(self, value: object) -> bool:
        try:
            if value is not None:
                if isinstance(value, bool):
                    raise ValueError("history retention must be an integer")
                if isinstance(value, float) and not value.is_integer():
                    raise ValueError("history retention must be an integer")
                value = int(value)
                if value < 0:
                    raise ValueError("history retention cannot be negative")
            retention = cast(int | None, value)
        except (TypeError, ValueError) as error:
            self._set_error(error)
            return False
        return self._update_config(
            replace(self._config, history_retention_days=retention)
        )

    @Slot(str, result=bool)
    def beginHotkeyCapture(self, action: str) -> bool:
        """Put one QML row into capture mode without changing the draft."""

        if (
            self._text_action_capture_context
            or self._text_action_mutation["busy"]
            or not self._hotkey_can_change()
        ):
            self._set_error(ValueError("Finalize a operação antes de continuar."))
            return False
        try:
            parsed = _hotkey_action(action)
        except HotkeyValidationError as error:
            self._set_error(error)
            return False
        self._set_error(None)
        next_action = parsed.value
        if next_action != self._hotkey_capture_action:
            if not self._hotkey_capture_action and self._hotkey_capture_changed:
                try:
                    self._change_hotkey_capture(True)
                except Exception as error:
                    self._set_error(error)
                    return False
            self._hotkey_capture_action = next_action
            self.hotkeyChanged.emit()
        return True

    @Slot(result=bool)
    def cancelHotkeyCapture(self) -> bool:
        """Leave capture mode without changing the current draft."""

        if not self.endTextActionHotkeyCapture():
            return False
        if self._hotkey_capture_action:
            if self._hotkey_capture_changed:
                try:
                    self._change_hotkey_capture(False)
                except Exception as error:
                    self._set_error(error)
                    return False
            self._hotkey_capture_action = ""
            self.hotkeyChanged.emit()
        return True

    @Slot(str, object, result=bool)
    def setHotkey(self, action: str, definition: object) -> bool:
        """Validate and stage one canonical hotkey definition."""

        try:
            parsed = _hotkey_action(action)
            settings = self._hotkey_settings_controller.capture(parsed, definition)
        except (HotkeyValidationError, TypeError, ValueError) as error:
            self._set_error(error)
            return False
        updated = self._update_config(replace(self._config, hotkeys=settings))
        if updated:
            return self.cancelHotkeyCapture()
        return updated

    @Slot(str, int, int, result=bool)
    def captureHotkey(
        self,
        action: str,
        key_code: int,
        modifier_flags: int,
    ) -> bool:
        """Capture a Qt Quick key event through the typed hotkey boundary."""

        try:
            definition = _qml_hotkey_definition(key_code, modifier_flags)
        except (TypeError, ValueError, HotkeyValidationError) as error:
            self._set_error(error)
            return False
        return self.setHotkey(action, definition)

    @Slot(str, int, int, result=bool)
    def captureMouseHotkey(self, action: str, button: int, modifier_flags: int) -> bool:
        keys = {
            _qt_enum_value(Qt.MouseButton.BackButton): "XBUTTON1",
            _qt_enum_value(Qt.MouseButton.ForwardButton): "XBUTTON2",
        }
        if button not in keys:
            return False
        return self.setHotkey(
            action,
            HotkeyDefinition(_qml_hotkey_modifiers(modifier_flags), keys[button]),
        )

    @Slot(str, result=bool)
    def resetHotkey(self, action: str) -> bool:
        """Restore one action to its shared default definition."""

        try:
            parsed = _hotkey_action(action)
            settings = self._hotkey_settings_controller.capture(
                parsed, self._default_hotkeys.definition(parsed)
            )
        except (HotkeyValidationError, TypeError, ValueError) as error:
            self._set_error(error)
            return False
        self.cancelHotkeyCapture()
        return self._update_config(replace(self._config, hotkeys=settings))

    @Slot(result=bool)
    def resetAllHotkeys(self) -> bool:
        """Restore every shortcut binding."""

        settings = self._hotkey_settings_controller.replace(self._default_hotkeys)
        self.cancelHotkeyCapture()
        return self._update_config(replace(self._config, hotkeys=settings))

    @Slot("QVariant", result=bool)
    def setMicrophone(self, value: object) -> bool:
        """Update only the stable microphone preference in the draft."""

        if value is not None and not isinstance(value, str):
            self._set_error(ValueError("microphone ID must be text"))
            return False
        selected_id = str(value or "").strip() or None
        if selected_id and not self._microphone_supports_explicit_selection():
            self._set_error(
                ValueError(
                    "Explicit microphone selection is unavailable with SoX PulseAudio"
                )
            )
            return False
        try:
            microphone = MicrophoneSettings(selected_id)
        except (TypeError, ValueError) as error:
            self._set_error(error)
            return False
        return self._update_config(replace(self._config, microphone=microphone))

    @Slot("QVariant", result=bool)
    def selectMicrophone(self, value: object) -> bool:
        """QML-friendly alias for the explicit selection action."""

        return self.setMicrophone(value)

    @Property(str, notify=microphoneChanged)
    def quickMicrophoneId(self) -> str:
        return self._config_repository.load().microphone.selected_id or ""

    @Slot(str, result=bool)
    def selectQuickMicrophone(self, value: str) -> bool:
        """Apply only this preference; preserve unrelated settings drafts."""
        if value not in {option["id"] for option in self.microphoneDevices}:
            self._set_error(ValueError("Microphone unavailable"))
            return False
        microphone = MicrophoneSettings(value or None)
        if not self._persist_ui_preference(
            lambda config: replace(config, microphone=microphone)
        ):
            return False
        self.stopMicrophoneTest()
        self._config = replace(self._config, microphone=microphone)
        self.configChanged.emit()
        self.microphoneChanged.emit()
        return True

    @Slot("QVariantMap", result=bool)
    def setRecordingControls(self, value: object) -> bool:
        """Validate boundary settings through the shared typed policy."""

        try:
            controls = RecordingControls.from_mapping(value)
        except (TypeError, ValueError) as error:
            self._set_error(error)
            return False
        return self._update_config(replace(self._config, recording_controls=controls))

    @Slot(bool, result=bool)
    def setRecordingVadEnabled(self, value: bool) -> bool:
        """Stage the switch without replacing numeric recording drafts."""
        if type(value) is not bool:
            self._set_error(ValueError("Invalid settings value"))
            return False
        controls = self._config.recording_controls
        return self._update_config(
            replace(
                self._config,
                recording_controls=replace(
                    controls, vad=replace(controls.vad, enabled=value)
                ),
            )
        )

    @Slot(result=bool)
    def refreshMicrophoneInventory(self) -> bool:
        """Share one background query and keep the last completed inventory."""

        if self._microphone_inventory_shutdown:
            return False
        if self._microphone_inventory_busy:
            return True
        self.stopMicrophoneTest()
        self._microphone_inventory_generation += 1
        generation = self._microphone_inventory_generation
        self._microphone_inventory_busy = True
        self._microphone_inventory_error_before = self._last_error
        self.microphoneChanged.emit()
        mailbox = self._background_mailbox
        backend = self._microphone_backend
        source = self._microphone_inventory_source

        def discover():
            try:
                inventory, discovered_source = _read_microphone_inventory(
                    backend, source, refresh=generation > 1
                )
                error = None
            except Exception as failure:
                inventory = MicrophoneInventory.unavailable("enumeration_failed")
                discovered_source = source
                error = str(failure).strip() or type(failure).__name__
            mailbox.post(
                "microphone_inventory",
                generation,
                (inventory, discovered_source, error),
            )

        self._microphone_inventory_thread = threading.Thread(
            target=discover, name="ClarifyMicrophoneInventory", daemon=True
        )
        self._microphone_inventory_thread.start()
        return True

    @Slot(int, object)
    def _finish_microphone_inventory(self, generation, payload):
        if (
            self._microphone_inventory_shutdown
            or generation != self._microphone_inventory_generation
        ):
            return
        inventory, source, error = payload
        self._microphone_inventory_busy = False
        self._microphone_inventory_thread = None
        self._microphone_inventory = inventory
        self._microphone_inventory_source = source
        if self._last_error == self._microphone_inventory_error_before:
            self._set_error(ValueError(error) if error else None)
        self.microphoneChanged.emit()

    @Slot(result=bool)
    def refreshMicrophones(self) -> bool:
        """Short alias retained for a concise QML action name."""

        return self.refreshMicrophoneInventory()

    @Slot(result=bool)
    def testMicrophone(self) -> bool:
        """Stream local input levels for up to 30 seconds off the GUI thread."""

        if not self._processing_allowed() or (
            self._microphone_test_busy
            or self._microphone_inventory_busy
            or (self._practice is not None and self._practice.busy)
        ):
            return False
        selection = self._microphone_selection_for_test()
        if selection is None or not selection.can_record:
            self._microphone_test_status = "No safe microphone to test."
            self.microphoneTestChanged.emit()
            return False

        backend_test = getattr(self._microphone_backend, "test_microphone", None)
        if not callable(backend_test):
            self._microphone_test_status = "Input test unavailable without PortAudio."
            self.microphoneTestChanged.emit()
            return False

        self._microphone_test_generation += 1
        generation = self._microphone_test_generation
        cancel_event = threading.Event()
        self._microphone_test_cancel = cancel_event
        self._microphone_test_busy = True
        self._microphone_test_level = 0.0
        self.microphoneLevelChanged.emit()
        self._microphone_test_status = "Speak into this microphone · stops after 30 seconds. Audio is not saved or sent."
        self.microphoneTestChanged.emit()
        inventory = self._microphone_inventory

        def run() -> None:
            try:
                peak = float(
                    backend_test(
                        selection,
                        inventory,
                        on_level=lambda level: self._microphoneLevelPublished.emit(
                            generation, level
                        ),
                        cancel_event=cancel_event,
                        duration=30.0,
                    )
                )
            except Exception as error:
                self._microphoneTestFinished.emit(
                    generation,
                    False,
                    str(error).strip() or type(error).__name__,
                )
                return
            self._microphoneTestFinished.emit(generation, True, peak)

        self._microphone_test_thread = threading.Thread(
            target=run,
            name="ClarifyQmlMicrophoneTest",
            daemon=True,
        )
        self._microphone_test_thread.start()
        return True

    @Slot()
    def stopMicrophoneTest(self) -> None:
        if not self._microphone_test_busy or self._microphone_test_cancel.is_set():
            return
        self._microphone_test_cancel.set()
        self._microphone_test_level = 0.0
        self._microphone_test_status = "Stopping microphone test…"
        self.microphoneLevelChanged.emit()
        self.microphoneTestChanged.emit()

    @Slot(int, float)
    def _apply_microphone_level(self, generation: int, level: float) -> None:
        if (
            generation != self._microphone_test_generation
            or not self._microphone_test_busy
            or self._microphone_test_cancel.is_set()
        ):
            return
        self._microphone_test_level = (
            min(1.0, max(0.0, level)) if math.isfinite(level) else 0.0
        )
        self.microphoneLevelChanged.emit()

    @Slot(str, str, str, str, str, bool, result=bool)
    def setRoute(
        self,
        scope: str,
        provider_id: str,
        model_id: str,
        prompt: str,
        custom_endpoint: str,
        enabled: bool,
    ) -> bool:
        """Replace one route draft using QML form values."""

        try:
            normalized = self._canonical_scope(scope)
        except ValueError as error:
            self._set_error(error)
            return False
        current = self._config.workflow(normalized)
        route = replace(
            current,
            provider_id=str(provider_id or "").strip().lower(),
            model_id=str(model_id or "").strip(),
            prompt=str(prompt or "").strip(),
            custom_endpoint=str(custom_endpoint or "").strip(),
            enabled=bool(enabled),
            independent=True,
        )
        return self._update_config(
            replace(
                self._config,
                workflows=self._config.workflows.with_route(normalized, route),
            )
        )

    @Slot(str, result=bool)
    def setRouteProviderId(self, value: str) -> bool:
        provider_id = str(value or "").strip().lower()
        if provider_id == self.routeProviderId:
            return True
        if provider_id not in self.providersForScope(self._selected_scope):
            self._set_error(ValueError("This provider does not support this task"))
            return False
        metadata = PROVIDER_REGISTRY.describe(provider_id)
        audio = (
            WORKFLOW_CAPABILITIES[self._selected_scope]
            == ProviderCapability.AUDIO_TRANSCRIPTION
        )
        return self._update_selected_route(
            lambda route: replace(
                route,
                provider_id=provider_id,
                custom_endpoint="",
                account_id="",
                service_tier="",
                model_id=metadata.default_audio_model
                if audio
                else metadata.default_text_model,
                enabled=route.enabled
                and not (
                    self._selected_scope == WorkflowScope.LOCAL_ASR_REFINEMENT.value
                    and APPLE_CLARITY_PROVIDER_ID in {route.provider_id, provider_id}
                ),
            )
        )

    def _model_connection_key(self) -> tuple[str, str, str]:
        provider = self.routeProviderId
        if provider == "chatgpt":
            state = self.chatgptState
            return (provider, state["accountId"], str(state["generation"]))
        if provider == LOCAL_ASR_PROVIDER_ID:
            return (provider, self._config.local_asr_device, "")
        if provider in {"opencode", APPLE_CLARITY_PROVIDER_ID}:
            return (provider, "", "")
        config = self._provider_config(provider)
        return (
            provider,
            self.routeCustomEndpoint or self._config_provider_base_url(provider),
            config.api_key.strip(),
        )

    def _can_discover_models(self, key: tuple[str, str, str]) -> bool:
        provider, endpoint, api_key = key
        if provider == "chatgpt":
            return self._chatgpt_ready()
        return (
            provider in {LOCAL_ASR_PROVIDER_ID, "opencode", APPLE_CLARITY_PROVIDER_ID}
            or bool(api_key)
            or (provider == "openai" and self._personal_local_endpoint(endpoint))
        )

    @Property(str, notify=modelCatalogChanged)
    def routeModelStatus(self) -> str:
        key = self._model_connection_key()
        if not self._can_discover_models(key):
            return "not_configured"
        if key == self._model_loading_key:
            return "loading"
        if key == self._model_error_key:
            return "error"
        if key in self._model_catalogs:
            return "ready" if self.routeModelOptions else "empty"
        return "idle"

    @Property("QVariantList", notify=modelCatalogChanged)
    def routeModelOptions(self) -> list[dict[str, Any]]:
        key = self._model_connection_key()
        if key[0] == "chatgpt":
            return self.chatgptTextCatalog.get("models", [])
        catalog = self._model_catalogs.get(key)
        if catalog is None:
            return []
        audio = (
            WORKFLOW_CAPABILITIES[self._selected_scope]
            == ProviderCapability.AUDIO_TRANSCRIPTION
        )
        models = catalog.audio_models if audio else catalog.text_models
        names = getattr(catalog, "display_names", {})
        if key[0] == LOCAL_ASR_PROVIDER_ID:
            from local_asr_catalog import PROFILES

            names = {model: profile.label for model, profile in PROFILES.items()}
        return [
            {"id": model, "label": names.get(model, model)}
            for model in sorted(set(models))
        ]

    @Slot(result=bool)
    def loadRouteModels(self) -> bool:
        if self.routeModelStatus != "idle":
            return False
        return self.refreshRouteModels()

    @Slot(result=bool)
    def refreshRouteModels(self) -> bool:
        """Discover models without saving credentials or changing the route."""
        if not self._processing_allowed():
            return False
        key = self._model_connection_key()
        if key == self._model_loading_key or not self._can_discover_models(key):
            return False
        if self._model_token is not None:
            self._model_token.cancel()
        self._model_generation += 1
        generation = self._model_generation
        token = CancellationToken()
        self._model_token = token
        self._model_loading_key = key
        self._model_error_key = None
        self.modelCatalogChanged.emit()

        discovery_registry = (
            PROVIDER_REGISTRY.with_chatgpt_session(self._get_chatgpt_session())
            if key[0] == "chatgpt"
            else PROVIDER_REGISTRY
        )

        def discover() -> None:
            try:
                if key[0] == LOCAL_ASR_PROVIDER_ID:
                    from local_asr_catalog import installed_models

                    catalog = ModelCatalog(audio_models=installed_models(key[1], token))
                else:
                    catalog = discovery_registry.discover_models(
                        key[0],
                        ProviderConnection("", "https://api.openai.com/v1")
                        if key[0] == "chatgpt"
                        else ProviderConnection(key[2], key[1]),
                        token,
                    )
            except Exception:
                # Provider errors can contain URLs or credentials. Do not expose them.
                catalog = None
            self._modelDiscoveryFinished.emit(generation, key, catalog)

        threading.Thread(
            target=discover, name="ClarifyModelDiscovery", daemon=True
        ).start()
        return True

    @Slot(int, object, object)
    def _finish_model_discovery(
        self, generation: int, key: object, catalog: object
    ) -> None:
        # A session can change outside Settings while its worker is in flight.
        self._read_chatgpt_snapshot()
        if generation != self._model_generation:
            return
        self._model_loading_key = None
        self._model_token = None
        if key[0] == APPLE_CLARITY_PROVIDER_ID:
            self._apple_clarity_available = catalog is not None and bool(
                catalog.text_models
            )
        if catalog is None:
            self._model_error_key = key
        else:
            self._model_catalogs[key] = catalog
            if key[0] == "chatgpt":
                self.personalSetupStateChanged.emit()
        self.modelCatalogChanged.emit()

    @Property(str, notify=providerStateChanged)
    def localAsrStep(self) -> str:
        state = self._local_state
        labels = {
            "checking": "Checking installed files",
            "preparing": "Preparing download",
            "download:runtime": "1 of 5 · Downloading engine",
            "verify:runtime": "2 of 5 · Verifying engine",
            "extract:runtime": "3 of 5 · Installing engine",
            "download:model": "4 of 5 · Downloading speech model",
            "verify:model": "5 of 5 · Verifying model",
            "complete": "Ready to use",
        }
        label = labels.get(state.stage, "Preparing local model")
        if state.stage.startswith("download:") and state.total > 0:
            label += f" · {format_requirement_bytes(state.current)} / {format_requirement_bytes(state.total)}"
        return label

    @Property(bool, notify=providerStateChanged)
    def localAsrCanInstall(self) -> bool:
        checker = getattr(self._local_product.installer, "platform_supported", None)
        try:
            return bool(checker()) if callable(checker) else True
        except Exception:
            return False

    @Property("QVariantList", notify=providerStateChanged)
    def localAsrRequirementsList(self) -> list[str]:
        return _local_requirement_lines(self._local_state.requirements or {})

    @Property(bool, notify=providerStateChanged)
    def localBenchmarkBusy(self):
        return self._local_benchmark_busy

    @Property(str, notify=providerStateChanged)
    def localBenchmarkDetail(self):
        return self._local_benchmark_detail

    @Slot()
    def cancelLocalMeasurement(self):
        if self._local_benchmark_token is not None:
            self._local_benchmark_token.cancel()

    @Property("QVariantMap", notify=providerStateChanged)
    def localSpeed(self):
        return self._local_speed

    @Slot(result=bool)
    def measureLocalDevice(self):
        return self.localSupportsGpu and self._measure_speech(calibrate_devices=True)

    @Slot(result=bool)
    def compareLocalModels(self):
        return self._measure_speech(compare=True)

    def _measure_speech(self, *, compare=False, calibrate_devices=False):
        if (
            self._account_shutdown
            or not self._processing_allowed()
            or self.localAsrStatus != "installed"
            or self._local_benchmark_busy
        ):
            return False
        from local_asr import default_manifest_path
        from local_asr_catalog import calibrate, check_speech_speed, speed_result

        token = self._local_benchmark_token = CancellationToken()
        self._local_benchmark_busy = True
        self._local_benchmark_detail = ""
        self._local_speed = {}
        generation = self._local_generation
        model, device = self._local_profile, self._local_device
        language = (
            self._personal_setup["language"]
            if self._local_exact_pack
            else self._config.recognition_language
        )
        languages = (
            set(SUPPORTED_INTERFACE_LANGUAGES) if language == "auto" else {language}
        )
        pool = PROVIDER_REGISTRY.adapter(LOCAL_ASR_PROVIDER_ID).engines

        def measure():
            result = {}
            try:
                if calibrate_devices:
                    audio = (
                        default_manifest_path().parent / "assets" / "asr-benchmark.wav"
                    )
                    calibration = calibrate(pool, model, audio, token)
                    result = speed_result(
                        model, calibration["median_ms"][calibration["selected"]]
                    )
                else:
                    result = check_speech_speed(
                        pool, model, device, languages, token, compare=compare
                    )
            except Exception:
                # A failed performance check must not invalidate a verified install.
                result = {"error": True}
            try:
                self._localBenchmarkPublished.emit((generation, token, result))
            except RuntimeError:
                pass

        threading.Thread(target=measure, daemon=True, name="LocalASRBenchmark").start()
        self.providerStateChanged.emit()
        return True

    @Slot(object)
    def _finish_local_benchmark(self, payload):
        generation, token, result = payload
        if self._account_shutdown or token is not self._local_benchmark_token:
            return
        self._local_benchmark_busy = False
        self._local_benchmark_token = None
        if generation == self._local_generation and not token.cancelled:
            self._local_speed = result
            if result.get("error"):
                self._local_benchmark_detail = "Speed check unavailable"
        self.providerStateChanged.emit()

    @Property("QStringList", constant=True)
    def localProfiles(self):
        from local_asr_catalog import PROFILES

        return [profile.label for profile in PROFILES.values()]

    @Property("QStringList", notify=providerStateChanged)
    def localModelIds(self):
        from local_asr_catalog import MODELS

        return list(MODELS)

    @Property("QStringList", constant=True)
    def supportedSpeechModels(self):
        # Only the OS and architecture determine pack support. Never scan model
        # files or query hardware on the renderer polling path.
        from local_asr_catalog import MODELS, model_supported

        if self._supported_speech_models is None:
            self._supported_speech_models = [
                model for model in MODELS if model_supported(model)
            ]
        return self._supported_speech_models

    @Property(int, notify=providerStateChanged)
    def localProfileIndex(self):
        from local_asr_catalog import MODELS

        return MODELS.index(self._local_profile)

    @Property(str, notify=providerStateChanged)
    def localModelDescription(self):
        from local_asr_catalog import PROFILES

        return PROFILES[self._local_profile].description

    @Property(bool, notify=providerStateChanged)
    def localSupportsGpu(self):
        from local_asr_catalog import CPU_ONLY_MODELS

        return self._local_profile not in CPU_ONLY_MODELS

    def _available_local_devices(self):
        return [
            item
            for item in self._local_devices
            if self.localSupportsGpu or item["id"] == "cpu"
        ]

    @Property("QStringList", notify=providerStateChanged)
    def localDevices(self):
        return [item["label"] for item in self._available_local_devices()]

    @Property(int, notify=providerStateChanged)
    def localDeviceIndex(self):
        return next(
            (
                i
                for i, item in enumerate(self._available_local_devices())
                if item["id"] == self._local_device
            ),
            1,
        )

    @Property(bool, notify=configChanged)
    def localStreaming(self):
        return self._config.local_asr_streaming

    @Slot(bool, result=bool)
    def setLocalStreaming(self, enabled):
        return self._update_config(
            replace(self._config, local_asr_streaming=bool(enabled))
        )

    @Slot(object)
    def _apply_local_devices(self, values):
        if self._account_shutdown:
            return
        self._local_devices = values
        self.providerStateChanged.emit()

    @Slot(int, result=bool)
    def selectLocalProfile(self, index):
        from local_asr_catalog import MODELS

        if (
            self.localAsrBusy
            or self._local_benchmark_busy
            or not 0 <= index < len(MODELS)
        ):
            return False
        return self._browse_local(MODELS[index], self._local_device)

    @Slot(int, result=bool)
    def selectLocalDevice(self, index):
        devices = self._available_local_devices()
        if (
            self.localAsrBusy
            or self._local_benchmark_busy
            or not 0 <= index < len(devices)
        ):
            return False
        return self._browse_local(self._local_profile, devices[index]["id"])

    def browse_saved_transcription_model(self) -> None:
        if self.localAsrBusy or self.localBenchmarkBusy:
            return
        config = self.repositories.config.load()
        route = config.workflow("transcription")
        if route.provider_id == LOCAL_ASR_PROVIDER_ID:
            self._browse_local(route.model_id, config.local_asr_device)

    def _browse_local(self, model, device, *, exact_pack=False):
        if not self._processing_allowed():
            return False
        try:
            from local_asr_catalog import ModelInstaller, installer_for, model_device

            device = model_device(model, device)
            adapter = PROVIDER_REGISTRY.adapter(LOCAL_ASR_PROVIDER_ID)
            backend = adapter.select_backend(model, device if exact_pack else "cpu")
            installer = (
                installer_for(model, device)
                if exact_pack
                else ModelInstaller(model, adapter.engines, self._local_devices, device)
            )
            product = LocalASRProductController(
                installer=installer,
                backend=backend,
            )
        except Exception as error:
            self._set_error(error)
            return False
        self._local_generation += 1
        generation = self._local_generation
        self._local_profile, self._local_device = model, device
        self._local_speed = {}
        self._local_benchmark_detail = ""
        self._local_exact_pack = exact_pack
        self._unsubscribe_local_state()
        self._local_product.cancel()
        self._local_product = product
        self._install_metric = None
        self._local_state = product.state
        self._local_state_listener = self._local_state_callback(generation)
        product.subscribe(self._local_state_listener)
        product.refresh_async()
        self.providerStateChanged.emit()
        return True

    @Slot(result=bool)
    def useLocalAsr(self) -> bool:
        if self.localBenchmarkBusy or self.localAsrStatus != "installed":
            return False
        self.selectWorkflow(WorkflowScope.TRANSCRIPTION.value)
        self.setRouteProviderId(LOCAL_ASR_PROVIDER_ID)
        self.setRouteModelId(self._local_profile)
        self._update_config(replace(self._config, local_asr_device=self._local_device))
        return self.setRouteEnabled(True)

    @Slot(str, result=bool)
    def setRouteModelId(self, value: str) -> bool:
        model = str(value or "").strip()
        try:
            account_id = (
                self._chatgpt_model_account(model)
                if self.routeProviderId == "chatgpt"
                else ""
            )
        except ValueError as error:
            self._set_error(error)
            return False
        return self._update_selected_route(
            lambda route: replace(
                route,
                model_id=model,
                account_id=account_id if route.provider_id == "chatgpt" else "",
                service_tier=route.service_tier if model == route.model_id else "",
            )
        )

    @Slot(str, result=bool)
    def setRoutePrompt(self, value: str) -> bool:
        return self._update_selected_route(
            lambda route: replace(route, prompt=str(value or "").strip())
        )

    @Slot(str, result=bool)
    def setRouteCustomEndpoint(self, value: str) -> bool:
        if value and self.routeProviderId in {"chatgpt", APPLE_CLARITY_PROVIDER_ID}:
            return False
        return self._update_selected_route(
            lambda route: replace(route, custom_endpoint=str(value or "").strip())
        )

    @Slot(bool, result=bool)
    def setRouteEnabled(self, value: bool) -> bool:
        return self._update_selected_route(
            lambda route: replace(route, enabled=bool(value))
        )

    @Slot(str, result="QVariantMap")
    def routeFor(self, scope: str) -> dict[str, Any]:
        try:
            normalized = self._canonical_scope(scope)
        except ValueError as error:
            self._set_error(error)
            return {}
        self._set_error(None)
        return self._route_mapping(self._config.workflow(normalized), normalized)

    @Slot(str, result="QStringList")
    def providersForScope(self, scope: str) -> list[str]:
        try:
            normalized = self._canonical_scope(scope)
        except ValueError as error:
            self._set_error(error)
            return []
        self._set_error(None)
        capability = WORKFLOW_CAPABILITIES[normalized]
        return [
            metadata.provider_id
            for metadata in PROVIDER_REGISTRY.metadata
            if metadata.supports(capability)
            and (
                metadata.provider_id != APPLE_CLARITY_PROVIDER_ID
                or normalized in APPLE_CLARITY_SCOPES
                and (
                    supports_apple_clarity()
                    or self._config.workflow(normalized).provider_id
                    == APPLE_CLARITY_PROVIDER_ID
                )
            )
        ]

    @Slot(str, result=bool)
    def selectProvider(self, provider_id: str) -> bool:
        normalized = str(provider_id or "").strip().lower()
        if normalized not in self.providerIds:
            self._set_error(ValueError(f"Unknown provider: {normalized or '<empty>'}"))
            return False
        if normalized == self._selected_provider_id:
            return True
        self._selected_provider_id = normalized
        self._provider_api_key_draft = ""
        self._provider_base_url_draft = self._config_provider_base_url(normalized)
        self._set_error(None)
        self.providerStateChanged.emit()
        return True

    @Slot(str, result=bool)
    def setProviderApiKey(self, value: str) -> bool:
        if self.selectedProviderId in {"chatgpt", "opencode"}:
            return False
        self._provider_api_key_draft = str(value or "")
        self._set_error(None)
        self.providerStateChanged.emit()
        return True

    @Slot(str, result=bool)
    def setProviderBaseUrl(self, value: str) -> bool:
        if self.selectedProviderId in {"chatgpt", "opencode"}:
            return False
        self._provider_base_url_draft = str(value or "").strip()
        self._set_error(None)
        self.providerStateChanged.emit()
        return True

    @Slot(result=bool)
    def validateProvider(self) -> bool:
        """Validate and persist the selected cloud provider without blocking QML."""
        if not self._processing_allowed():
            return False

        provider_id = self._selected_provider_id
        if provider_id == LOCAL_ASR_PROVIDER_ID:
            self._set_error(
                ValueError("Local Whisper is configured with the install action")
            )
            return False
        if self.providerBusy or self._chatgpt_busy:
            return False

        provider_config = self._provider_config(provider_id)
        api_key = (
            ""
            if provider_id in {"chatgpt", "opencode"}
            else self._provider_api_key_draft.strip() or provider_config.api_key.strip()
        )
        if provider_id == "chatgpt" and not self._chatgpt_ready():
            self._set_error(ValueError("Conecte o ChatGPT e permita o uso do plano."))
            return False
        if (
            not api_key
            and provider_id not in {"chatgpt", "opencode"}
            and not (
                provider_id == "openai"
                and self._personal_local_endpoint(
                    self._provider_base_url_draft.strip() or provider_config.base_url
                )
            )
        ):
            self._set_error(
                ValueError("Enter an API key before validating the provider")
            )
            return False
        metadata = PROVIDER_REGISTRY.describe(provider_id)
        base_url = self._provider_base_url_draft.strip() or metadata.default_base_url
        if not metadata.supports(ProviderCapability.CUSTOM_BASE_URL):
            base_url = metadata.default_base_url
        token = CancellationToken()
        generation = self._provider_generations.get(provider_id, 0) + 1
        self._provider_generations[provider_id] = generation
        previous = self._provider_tokens.get(provider_id)
        if previous is not None:
            previous.cancel()
        self._provider_tokens[provider_id] = token
        self._provider_activity[provider_id] = {
            "status": "validating",
            "error": "",
            "models": [],
            "textModels": [],
            "busy": True,
        }
        self._set_error(None)
        self.providerStateChanged.emit()

        discovery_registry = (
            PROVIDER_REGISTRY.with_chatgpt_session(self._get_chatgpt_session())
            if provider_id == "chatgpt"
            else PROVIDER_REGISTRY
        )

        def validate() -> None:
            try:
                connection = ProviderConnection(api_key, base_url)
                if provider_id == "opencode":
                    adapter = discovery_registry.adapter(provider_id)
                    adapter.install(token)
                    catalog = adapter.validate(connection, token)
                else:
                    catalog = discovery_registry.discover_models(
                        provider_id, connection, token
                    )
            except Exception as error:
                self._providerValidationFinished.emit(
                    provider_id,
                    generation,
                    False,
                    {
                        "error": "Não foi possível carregar os modelos ChatGPT."
                        if provider_id == "chatgpt"
                        else str(error).strip() or type(error).__name__
                    },
                )
                return
            self._providerValidationFinished.emit(
                provider_id,
                generation,
                True,
                {
                    "api_key": api_key,
                    "base_url": base_url,
                    "models": list(catalog.audio_models),
                    "text_models": list(catalog.text_models),
                    "catalog": catalog
                    if provider_id in {"chatgpt", "opencode"}
                    else None,
                },
            )

        threading.Thread(
            target=validate,
            name=f"ClarifyProviderValidation-{provider_id}",
            daemon=True,
        ).start()
        return True

    @Slot(result=bool)
    def clearProvider(self) -> bool:
        """Remove the selected cloud credential from the secure store."""
        if self.selectedProviderId in {"chatgpt", "opencode"}:
            return False

        provider_id = self._selected_provider_id
        if provider_id == LOCAL_ASR_PROVIDER_ID:
            return False
        generation = self._provider_generations.get(provider_id, 0) + 1
        self._provider_generations[provider_id] = generation
        pending = self._provider_tokens.pop(provider_id, None)
        if pending is not None:
            pending.cancel()
        try:
            persisted = self._config_repository.load()
            persisted_provider = getattr(persisted, provider_id)
            self._persist_provider_credentials(
                provider_id,
                "",
                persisted_provider.base_url,
                persisted_config=persisted,
            )
        except Exception as error:
            message = str(error).strip() or type(error).__name__
            self._provider_activity[provider_id] = {
                "status": "error",
                "error": message,
                "models": [],
                "textModels": [],
                "busy": False,
            }
            self._set_error(error)
            self.providerStateChanged.emit()
            return False
        self._provider_activity[provider_id] = {
            "status": "not_configured",
            "error": "",
            "models": [],
            "textModels": [],
            "busy": False,
        }
        self._provider_api_key_draft = ""
        self._set_error(None)
        self.configChanged.emit()
        self.providerStateChanged.emit()
        self.personalSetupStateChanged.emit()
        return True

    @Slot(result=bool)
    def installLocalAsr(self) -> bool:
        if (
            not self._processing_allowed()
            or self.localAsrBusy
            or self._local_benchmark_busy
        ):
            return False
        if not self._local_exact_pack:
            self._local_device = "auto"
        try:
            self._local_product.install_async()
        except Exception as error:
            self._set_error(error)
            self.providerStateChanged.emit()
            return False
        self._set_error(None)
        self.providerStateChanged.emit()
        return True

    @Slot(result=bool)
    def removeLocalAsr(self) -> bool:
        if self._local_benchmark_busy or not self._processing_allowed():
            return False
        try:
            self._local_product.remove_async()
        except Exception as error:
            self._set_error(error)
            self.providerStateChanged.emit()
            return False
        self._set_error(None)
        self.providerStateChanged.emit()
        return True

    @Slot(result=bool)
    def cancelLocalAsr(self) -> bool:
        self._local_product.cancel()
        return True

    @Slot(result=bool)
    def refreshLocalAsr(self) -> bool:
        if self._local_benchmark_busy or not self._processing_allowed():
            return False
        return bool(self._local_product.refresh_async())

    @Slot()
    def shutdown(self) -> None:
        self.cancelTextActionProfileModels()
        if self._text_action_refresh_token is not None:
            self._text_action_refresh_token.cancel()
        if self._text_action_mutation_job is not None:
            self._text_action_mutation_job.abandoned.set()
            self._text_action_mutation_job.decision.set()
        self.cancelTextActionPreview()
        self.endTextActionHotkeyCapture()
        if self._practice is not None:
            self._practice.command("close")
        if self._practice_unsubscribe is not None:
            self._practice_unsubscribe()
            self._practice_unsubscribe = None
        self.cancelChatGPT()
        self._release_chatgpt_change()
        self._chatgpt_generation += 1
        self._account_shutdown = True
        self._history_correction_sync.stop()
        self._history_corrections.clear()
        self._personal_setup_cancel.cancel()
        self._background_mailbox.close()
        self._microphone_inventory_shutdown = True
        self._microphone_inventory_generation += 1
        self._microphone_inventory_busy = False
        self._account_cancel.set()
        self._library_sync_timer.stop()
        self._unsubscribe_local_state()
        self._local_generation += 1
        if self._local_benchmark_token is not None:
            self._local_benchmark_token.cancel()
        self._model_generation += 1
        if self._model_token is not None:
            self._model_token.cancel()
        for token in tuple(self._provider_tokens.values()):
            token.cancel()
        self._provider_tokens.clear()
        self.stopMicrophoneTest()
        if self._microphone_test_thread is not None:
            self._microphone_test_thread.join(timeout=1.0)
        self._microphone_test_generation += 1
        self._microphone_test_busy = False
        self._local_product.shutdown()

    def _unsubscribe_local_state(self) -> None:
        unsubscribe = getattr(self._local_product, "unsubscribe", None)
        if callable(unsubscribe):
            unsubscribe(self._local_state_listener)

    def _local_state_callback(self, generation):
        mailbox = self._background_mailbox

        def publish(state):
            mailbox.post("local_state", generation, state)

        return publish

    @Slot(result=bool)
    def load(self) -> bool:
        self.stopMicrophoneTest()
        if not self.cancelHotkeyCapture():
            return False
        try:
            loaded_config = self._config_repository.load()
            with self._dictionary_service.transaction():
                self._dictionary_draft = self._dictionary_service.reload()
                self._dictionary_baseline = self._dictionary_draft
                self._snippet_draft_context = self.snippetContext
        except Exception as error:  # Repository errors belong in the QML state.
            self._set_error(error)
            return False
        self._replace_loaded_config(loaded_config)
        self._set_error(None)
        self.loaded.emit()
        return True

    @Property(str, notify=configChanged)
    def uiLanguage(self):
        from shared.localization import device_language

        return (
            device_language()
            if self._config.interface_language == "auto"
            else self._config.interface_language
        )

    @Property("QVariantMap", notify=accountStateChanged)
    def accountState(self):
        providers_ready = (
            self._social_providers is not None
            and self._social_provider_scope == self._account.context_stamp()
        )
        return {
            **self._account.snapshot(),
            "busy": self._account_busy,
            "socialPending": self._account_busy and self._account_social,
            "socialProvidersReady": providers_ready,
            "socialProviders": self._social_providers if providers_ready else [],
            "error": self._account_error,
        }

    def _load_social_providers(self):
        account = self._account
        discover = getattr(account, "discover_social_providers", None)
        if not callable(discover) or account.signed_in:
            return True
        scope = account.context_stamp()
        if scope == self._social_provider_scope and self._social_providers is None:
            return True
        self._social_provider_scope = scope
        self._social_providers = None
        self._social_provider_generation += 1
        generation = self._social_provider_generation
        mailbox = self._background_mailbox

        def perform():
            mailbox.post("social_providers", generation, discover())

        threading.Thread(
            target=perform, name="ClarifySocialProviders", daemon=True
        ).start()
        self.accountStateChanged.emit()
        return True

    def bindComputer(self, controller):
        self._computer = controller
        bind_library = getattr(controller, "bind_library", None)
        if callable(bind_library):
            bind_library(self)
        controller.changed.connect(self.computerStateChanged)
        self.accountStateChanged.connect(controller.refresh)
        self.computerStateChanged.emit()

    @Property("QVariantMap", notify=computerStateChanged)
    def computerState(self):
        if self._computer is not None:
            return self._computer.snapshot()
        return {
            "enabled": False,
            "running": False,
            "durable": False,
            "busy": False,
            "blocked": True,
            "error": "unavailable",
            "devices": [],
            "pairingReady": False,
            "pairingExpiresAt": 0,
        }

    @Slot(str, str, result=bool)
    def computerCommand(self, action, value=""):
        if self._computer is None or not self._computer.command(action, value):
            self._set_error(ValueError("Não foi possível alterar o acesso do celular."))
            return False
        self._set_error(None)
        return True

    def getComputerPairing(self):
        return self._computer.pairing() if self._computer is not None else {}

    @Slot()
    def closeComputerPairing(self):
        if self._computer is not None:
            self._computer.command("close")

    @Property("QVariantMap", notify=accountStateChanged)
    def historyState(self):
        return (
            self._history_view.snapshot()
            if self._history_view is not None
            else {"context": "", "revision": ""}
        )

    @Slot()
    def _publishPlaybackStop(self):
        self.accountStateChanged.emit()

    @Property(str, notify=accountStateChanged)
    def audioPlaybackStopRequest(self):
        with self._playback_lock:
            return self._playback_stop_request

    def beginRecordingPlayback(self, token):
        self._recording_recovery.path(token)
        if not self._processing_allowed():
            raise ValueError("Recording is busy")
        with self._playback_lock:
            if self._playback_lease is not None:
                raise ValueError("Playback is busy")
            self._playback_lease = uuid.uuid4().hex
            return self._playback_lease

    def endRecordingPlayback(self, lease):
        with self._playback_lock:
            if lease != self._playback_lease:
                return False
            self._playback_lease = None
            self._playback_stop_request = ""
            if self._playback_waiter is not None:
                self._playback_waiter.set()
        self.accountStateChanged.emit()
        return True

    @Slot()
    def releaseRecordingPlayback(self):
        # A dead frontend cannot keep producing sound or retain an audio lease.
        with self._playback_lock:
            lease = self._playback_lease
        if lease is not None:
            self.endRecordingPlayback(lease)

    def stopPlaybackBeforeRecording(self, cancel_event):
        with self._playback_lock:
            if self._playback_lease is None:
                return
            self._playback_stop_request = self._playback_lease
            waiter = threading.Event()
            self._playback_waiter = waiter
        self._playbackStopRequested.emit()
        deadline = time.monotonic() + 3
        try:
            while not waiter.wait(0.05):
                if cancel_event.is_set():
                    raise RuntimeError("Recording cancelled")
                if time.monotonic() >= deadline:
                    raise RuntimeError("Audio playback did not stop")
        finally:
            with self._playback_lock:
                if self._playback_waiter is waiter:
                    self._playback_waiter = None

    @Property(str, notify=accountStateChanged)
    def recordingRevision(self):
        return self._recording_recovery.revision()

    def recordingRecoveryAudio(self, token, offset):
        return self._recording_recovery.audio_chunk(token, offset)

    def recordingRecovery(self, action, token=""):
        if action == "list":
            entries = (
                self._history_view.unlinked_recordings()
                if self._history_view is not None
                else self._recording_recovery.entries()
            )
            return {"entries": entries}
        if action == "undo":
            self._recording_recovery.update(token, use_original=True)
            self.accountStateChanged.emit()
            return {"updated": True}
        if action == "delete":
            self._recording_recovery.delete(token)
            return self.recordingRecovery("list")
        if action == "reprocess":
            if not self._processing_allowed() or self._recording_reprocessor is None:
                raise ValueError("Processing unavailable")
            path = self._recording_recovery.path(token)
            if not self._recording_reprocessor(path):
                raise ValueError("Processing unavailable")
            return {"started": True}
        raise ValueError("Invalid recovery action")

    def getHistoryPage(self, context, cursor, query=""):
        if self._history_view is None and context == "" and cursor == "":
            return {
                "context": "",
                "revision": "",
                "entries": [],
                "cursor": "",
                "hasMore": False,
            }
        if self._history_view is None:
            raise ValueError("Invalid history context")
        return self._history_view.page(context, cursor, query)

    def getHistoryTextPart(self, context, token, offset, field):
        if self._history_view is None:
            raise ValueError("Invalid history context")
        return self._history_view.text_part(context, token, offset, field)

    def _history_correction_identity(self):
        if (
            self._account_shutdown
            or getattr(self._account, "_ending_session", False)
            or (self._account.managed and not self._account.signed_in)
        ):
            raise CorrectionError("context_changed")
        return CorrectionIdentity(
            self.snippetContext,
            getattr(self._account, "_generation", 0),
            "account" if self._account.scope else "local",
        )

    def _finish_history_correction_window(self):
        context = self._history_correction_sync_context
        self._history_correction_sync_context = None
        if not self._account_shutdown:
            try:
                if context == self._history_correction_identity():
                    self._sync_library_preferences(expected_identity=context)
            except CorrectionError:
                pass
        # The scoped library file is durable even after sign-out or quit.
        # Existing library reconciliation will sync it on the next login.

    def historyCorrection(self, action, payload):
        """Explicit correction RPC. Tokens never contain transcript text."""
        messages = {
            "invalid_term": "Use um termo de até 256 caracteres, sem quebras de linha.",
            "no_change": "Informe uma grafia diferente para o termo correto.",
            "heard_not_found": "O termo ouvido não foi encontrado no original.",
            "history_changed": "O histórico mudou. Atualize e tente novamente.",
            "owner_mismatch": "O registro e o dicionário devem pertencer à mesma conta ou ao modo local.",
            "context_changed": "A conta mudou. Abra a correção novamente.",
            "library_changed": "O dicionário mudou. Revise a correção novamente.",
            "library_unavailable": "Não foi possível ler o dicionário. A correção não foi salva.",
            "library_full": "O dicionário atingiu o limite de 512 termos.",
            "source_too_large": "Este original excede o limite de leitura para correção.",
            "expired": "Esta correção expirou. Revise os termos novamente.",
            "persistence_failed": "Não foi possível salvar a correção. Tente novamente.",
            "draft_conflict": "Salve ou descarte as alterações pendentes do dicionário antes desta correção.",
        }
        try:
            if type(action) is not str or type(payload) is not dict:
                raise CorrectionError("invalid_term")
            if action == "preview":
                if set(payload) != {
                    "context",
                    "revision",
                    "id",
                    "libraryContext",
                    "heard",
                    "corrected",
                } or any(type(value) is not str for value in payload.values()):
                    raise CorrectionError("invalid_term")
                with self._history_correction_guard:
                    self._require_library_context(payload["libraryContext"])
                    preview = self._history_corrections.preview(
                        CorrectionSource(
                            payload["context"], payload["revision"], payload["id"]
                        ),
                        payload["libraryContext"],
                        payload["heard"],
                        payload["corrected"],
                    )
                return {
                    "status": "already_exists" if preview.already_exists else "preview",
                    "token": preview.token,
                    "heard": preview.heard,
                    "entry": preview.entry.to_mapping(),
                }
            if (
                set(payload) != {"token"}
                or type(payload["token"]) is not str
                or len(payload["token"]) > 128
            ):
                raise CorrectionError("expired")
            token = payload["token"]
            if action == "cancel":
                self._history_corrections.cancel(token)
                return {"status": "cancelled"}
            if action == "status":
                return {"canUndo": self._history_corrections.can_undo(token)}
            if action not in {"confirm", "undo"}:
                raise CorrectionError("expired")
            sync_identity = None
            with self._history_correction_guard:
                self._require_library_context(self.snippetContext)

                def validate(candidate):
                    try:
                        self._reconciled_library_draft(candidate)
                    except ValueError:
                        raise CorrectionError("draft_conflict") from None

                result = getattr(self._history_corrections, action)(
                    token, validate=validate
                )
                changed = result.status in {"saved", "saved_without_undo", "undone"}
                if changed:
                    self._reconcile_library_draft(self._dictionary_service.state)
                    if action == "undo":
                        self._history_correction_sync.stop()
                        self._history_correction_sync_context = None
                        sync_identity = self._history_correction_identity()
                    elif self._account.scope:
                        # One bounded window. Polling never restarts it.
                        identity = self._history_correction_identity()
                        if (
                            not self._history_correction_sync.isActive()
                            or self._history_correction_sync_context != identity
                        ):
                            self._history_correction_sync.stop()
                            self._history_correction_sync_context = identity
                            self._history_correction_sync.start(5000)
                response = {
                    "status": result.status,
                    "receipt": result.receipt,
                    "canUndo": bool(result.receipt)
                    and self._history_corrections.can_undo(result.receipt),
                }
            if changed:
                self.dirtyChanged.emit()
                self.saved.emit()
            if sync_identity is not None:
                self._sync_library_preferences(expected_identity=sync_identity)
            return response
        except Exception as error:
            code = (
                error.code if isinstance(error, CorrectionError) else "context_changed"
            )
            return {"error": messages.get(code, messages["persistence_failed"])}

    @staticmethod
    def _write_history_clipboard(text):
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if not isinstance(app, QGuiApplication) or app.clipboard() is None:
            raise OSError("Clipboard unavailable")
        clipboard = app.clipboard()
        clipboard.setText(text)
        if clipboard.text() != text:
            raise OSError("Clipboard write failed")

    def exportHistory(self, context, revision, format, destination):
        target = Path(destination)
        if (
            self._history is None
            or format not in {"txt", "md", "json"}
            or not target.is_absolute()
            or target.suffix.lower() != "." + format
            or target.parent.resolve().is_relative_to(
                Path(self.repositories.config.path).parent.resolve()
            )
        ):
            raise ValueError("Invalid history export")
        # A save dialog can stay open through an account switch or a new dictation.
        with self._history.read_guard():
            saved = self.repositories.config.load()
            if (
                self._account_busy
                or self._account.signed_in
                or self._account.managed
                or not saved.history_enabled
                or not self.historyEnabled
                or self.historyState != {"context": context, "revision": revision}
            ):
                raise ValueError("Invalid history context")
            # The recorder owns the live store's opt-in and retention settings.
            HistoryStore(
                self._history.local.path,
                enabled=True,
                retention_days=saved.history_retention_days,
            ).export(target, format=format)
        return True

    def copyHistoryText(self, context, token, field, revision):
        if self._history_view is None:
            raise ValueError("Invalid history context")
        return self._history_view.copy_text(
            context, token, field, revision, self._write_history_clipboard
        )

    @Slot(str, str, result=bool)
    def deleteHistoryEntry(self, token, context):
        try:
            if self._history is not None:
                self._history_view.delete(context, token)
                threading.Thread(
                    target=lambda: self._history.sync_safely(force=True),
                    name="ClarifyHistory",
                    daemon=True,
                ).start()
            self.accountStateChanged.emit()
            return True
        except (OSError, ValueError) as error:
            self._set_error(error)
            return False

    @Slot(str, result=bool)
    def clearHistory(self, context):
        try:
            if self._history is not None:
                self._history_view.clear(context)
                threading.Thread(
                    target=lambda: self._history.sync_safely(force=True),
                    name="ClarifyHistory",
                    daemon=True,
                ).start()
            self.accountStateChanged.emit()
            return True
        except (OSError, ValueError) as error:
            self._set_error(error)
            return False

    @Property(bool, notify=configChanged)
    def onboardingRequired(self):
        return not self._config.onboarding_completed

    @property
    def onboardingPracticePending(self):
        return (
            self._config.onboarding_completed
            and self._config.onboarding_practice_pending
        )

    def _set_onboarding_practice_pending(self, pending: bool) -> bool:
        if self._config.onboarding_practice_pending == pending:
            return True
        if not self._persist_ui_preference(
            lambda config: replace(config, onboarding_practice_pending=pending)
        ):
            return False
        self._config = replace(self._config, onboarding_practice_pending=pending)
        return True

    def _preserve_practice_before_permission_request(self) -> bool:
        if (
            self._config.onboarding_completed
            and self._practice is not None
            and self._practice.open
        ):
            return self._set_onboarding_practice_pending(True)
        return True

    def bindPractice(self, controller):
        if self._practice_unsubscribe is not None:
            self._practice_unsubscribe()
        self._practice = controller
        self._practice_unsubscribe = controller.subscribe(
            self.practiceStateChanged.emit
        )
        self.practiceStateChanged.emit()

    def bindRecordingSetup(self, problem, open_page):
        """Read the dictation blocker that the pill uses, so both agree."""
        self._recording_setup = problem
        self._open_recording_setup = open_page
        self.recordingSetupChanged.emit()

    @Slot(result=bool)
    def openRecordingSetup(self) -> bool:
        """Open the page that fixes the current blocker, as the pill does."""
        problem = self._recording_setup()
        if not problem or not problem[1]:
            return False
        self._open_recording_setup(problem[1])
        return True

    @Property("QVariantMap", notify=recordingSetupChanged)
    def recordingSetup(self):
        problem = self._recording_setup()
        if not problem:
            return {}
        message, page = problem
        return {"message": message, "page": page}

    @Property("QVariantMap", notify=practiceStateChanged)
    def practiceState(self):
        return (
            self._practice.snapshot() if self._practice is not None else {"open": False}
        )

    @Slot(str, result=bool)
    def practiceCommand(self, action):
        if self._practice is None:
            return False
        if action == "done":
            if not self._set_onboarding_practice_pending(False):
                return False
            action = "close"
        return self._practice.command(action)

    def _requires_cloud_speech_setup(self):
        return sys.platform == "darwin" and not self.localAsrCanInstall

    @Property("QVariantMap", notify=personalSetupStateChanged)
    def personalSetupState(self):
        rewrite = self._config.workflow(WorkflowScope.REWRITE.value)
        state = self._personal_setup
        recommendation = dict(state["recommendation"])
        if (
            self._local_exact_pack
            and recommendation["modelId"] == self._local_profile
            and recommendation["executionDevice"] == self._local_device
        ):
            recommendation["installed"] = self._local_state.status == "installed"
        chatgpt = self.chatgptState
        options = [
            {
                "id": "none",
                "label": "Keep the transcript",
                "available": True,
                "connected": True,
                "modelId": "",
                "modelLabel": "",
                "access": "local",
            },
            {
                "id": "chatgpt",
                "label": "ChatGPT subscription",
                "available": True,
                "connected": bool(chatgpt["connected"] and chatgpt["planEnabled"]),
                "models": self.chatgptTextCatalog.get("models", []),
                "modelId": self._config.chatgpt.text_model,
                "modelLabel": self._config.chatgpt.text_model,
                "access": "subscription",
            },
            {
                "id": "opencode",
                "label": "OpenCode free models",
                "available": True,
                "runtimeInstalled": PROVIDER_REGISTRY.adapter("opencode").available(),
                "models": [
                    {
                        "id": model,
                        "label": self._opencode_model_labels.get(model, model),
                    }
                    for model in self._opencode_models
                ],
                "connected": bool(self._opencode_models),
                "rewriteModelId": rewrite.model_id
                if rewrite.enabled and rewrite.provider_id == "opencode"
                else "",
                "modelId": self._config.opencode.text_model,
                "modelLabel": self._opencode_model_labels.get(
                    self._config.opencode.text_model, self._config.opencode.text_model
                ),
                "access": "free_limited",
            },
        ]
        for provider in ("openai", "groq", "gemini"):
            config = getattr(self._config, provider)
            options.append(
                {
                    "id": provider,
                    "label": PROVIDER_REGISTRY.describe(provider).display_name,
                    "models": [
                        {"id": model, "label": model}
                        for model in self._provider_activity.get(provider, {}).get(
                            "textModels", []
                        )
                    ],
                    "available": True,
                    "connected": bool(config.api_key)
                    or (
                        provider == "openai"
                        and self._personal_local_endpoint(config.base_url)
                    ),
                    "modelId": config.text_model or config.audio_model,
                    "modelLabel": config.text_model or config.audio_model,
                    "access": "personal_key",
                }
            )
        return {
            **state,
            "recommendation": recommendation,
            "cloudSpeechSetup": self._requires_cloud_speech_setup(),
            "textOptions": options,
            "busy": state["busy"]
            or self.localAsrBusy
            or bool(self._local_product.busy)
            or self._chatgpt_busy,
            "error": state["error"]
            or (
                self._local_state.detail
                if self._local_state.status in {"error", "invalid"}
                else ""
            ),
        }

    @staticmethod
    def _personal_local_endpoint(endpoint):
        from provider_adapters import is_keyless_loopback_url

        return is_keyless_loopback_url(endpoint)

    @Slot(str, result=bool)
    @Slot(str, str, result=bool)
    def personalSetupCommand(self, action, value=""):
        import json
        from local_asr import LocalASRError
        from local_asr_catalog import (
            BATCH_LANGUAGES,
            SPEECH_PRIORITIES,
            MODELS,
            installer_for,
            recommend_model,
        )

        if self._account_shutdown:
            return False
        if action == "cuda_license":
            import webbrowser

            return webbrowser.open("https://docs.nvidia.com/cuda/eula/index.html")
        if action == "interface_language":
            try:
                payload = json.loads(value)
                if (
                    not isinstance(payload, dict)
                    or set(payload) != {"interfaceLanguage"}
                    or payload["interfaceLanguage"] not in SUPPORTED_INTERFACE_LANGUAGES
                ):
                    raise ValueError("Select a supported interface language.")
                if self.dirty or self.providerDirty or self.personalSetupState["busy"]:
                    raise ValueError("Finish the current operation before setup.")
                config = self._config_repository.load()
                persisted = self._config_repository.apply(
                    replace(config, interface_language=payload["interfaceLanguage"])
                )
                self._replace_loaded_config(persisted)
                self._personal_setup["error"] = ""
                self.personalSetupStateChanged.emit()
                return True
            except Exception as error:
                self._personal_setup["error"] = str(error)
                self.personalSetupStateChanged.emit()
                return False
        if action == "cancel":
            self._personal_setup_cancel.cancel()
            self._personal_setup_generation += 1
            self._personal_setup["busy"] = False
            self.cancelLocalAsr()
            self.cancelLocalMeasurement()
            self.personalSetupStateChanged.emit()
            return True
        if self.personalSetupState["busy"] or self.localBenchmarkBusy:
            return False
        if action == "connect_opencode" and self._provider_state("opencode")["busy"]:
            return False
        if action == "reset_text_choice":
            if self.providerBusy:
                return False
            self._provider_api_key_draft = ""
            self._provider_base_url_draft = self._config_provider_base_url(
                self._selected_provider_id
            )
            activity = self._provider_activity.get(self._selected_provider_id)
            if activity is not None:
                activity.pop("error", None)
            self._personal_setup["error"] = ""
            self._set_error(None)
            self.providerStateChanged.emit()
            self.personalSetupStateChanged.emit()
            return True
        try:
            payload = json.loads(value) if value else {}
            if (
                not isinstance(payload, dict)
                or set(payload)
                - {
                    "language",
                    "speechModelId",
                    "textProvider",
                    "textModelId",
                    "priority",
                    "textServiceTier",
                }
                or any(type(v) is not str for v in payload.values())
            ):
                raise ValueError("Invalid personal setup options.")
            priority = payload.get("priority", "balanced")
            if priority not in SPEECH_PRIORITIES:
                raise ValueError("Invalid speech priority.")
            language = payload.get("language", self._personal_setup["language"])
            if language not in SUPPORTED_LANGUAGES:
                raise ValueError("Select a supported language.")
            config_before = self._config_repository.load()
            if action not in {
                "recommend",
                "prepare_speech",
                "configure",
                "connect_opencode",
                "complete",
            }:
                raise ValueError("Unknown personal setup command.")
            if action in {"prepare_speech", "configure", "complete"}:
                recommendation = self._personal_setup["recommendation"]
                model = payload.get("speechModelId", recommendation["modelId"])
                if model not in MODELS:
                    raise ValueError("Select a supported speech model.")
                if (
                    model in BATCH_LANGUAGES
                    and language != "auto"
                    and language not in BATCH_LANGUAGES[model]
                ):
                    raise ValueError(
                        "The selected batch model does not support this language"
                    )
                device = (
                    recommendation["executionDevice"]
                    if model == recommendation["modelId"]
                    and language == recommendation.get("recognitionLanguage")
                    else "cpu"
                )
                if action == "prepare_speech":
                    if self._local_benchmark_busy:
                        return False
                    ready = self._browse_local(model, device, exact_pack=True)
                    if ready and self._personal_setup["error"]:
                        self._personal_setup["error"] = ""
                        self.personalSetupStateChanged.emit()
                    return ready
            if action in {"configure", "complete"}:
                text_account = ""
                if (
                    not self._processing_allowed()
                    or not self._account_can_change()
                    or self.dirty
                    or self.providerDirty
                ):
                    raise ValueError("Finish the current operation before setup.")
                provider = payload.get("textProvider", "none")
                text_model = payload.get("textModelId", "")
                if provider not in {
                    "none",
                    "chatgpt",
                    "opencode",
                    "openai",
                    "groq",
                    "gemini",
                }:
                    raise ValueError("Select a personal text service.")
                if provider != "none" and not text_model:
                    raise ValueError("Select a text model.")
                if provider == "chatgpt":
                    text_account = self._chatgpt_model_account(
                        text_model, payload.get("textServiceTier", "")
                    )
                if provider == "opencode" and text_model not in self._opencode_models:
                    raise ValueError(
                        "Connect OpenCode and select an available free model."
                    )
                if (
                    provider in {"openai", "groq", "gemini"}
                    and not getattr(self._config, provider).api_key
                    and not (
                        provider == "openai"
                        and self._personal_local_endpoint(self._config.openai.base_url)
                    )
                ):
                    raise ValueError("Connect the personal provider first.")
                if action == "configure":
                    self._personal_setup["language"] = language
                    if not self._browse_local(model, device, exact_pack=True):
                        raise ValueError("Cannot prepare this speech model.")
                    setup_product = self._local_product
                    setup_local_generation = self._local_generation
        except Exception as error:
            self._personal_setup["error"] = str(error)
            self.personalSetupStateChanged.emit()
            return False
        self._personal_setup_generation += 1
        generation = self._personal_setup_generation
        token = self._personal_setup_cancel = CancellationToken()
        self._personal_setup.update(language=language, busy=True, error="")
        mailbox = self._background_mailbox
        self.personalSetupStateChanged.emit()

        def run():
            result, error = None, ""
            try:
                if action == "configure":
                    # Browsing starts read-only verification. Wait for it before
                    # installation, without blocking Qt or racing its worker.
                    deadline = time.monotonic() + 30
                    while setup_product.busy:
                        token.raise_if_cancelled()
                        if time.monotonic() > deadline:
                            raise ValueError(
                                "Speech model verification timed out. Retry setup."
                            )
                        time.sleep(0.025)
                    result = (setup_product, setup_local_generation)
                elif action == "connect_opencode":
                    adapter = PROVIDER_REGISTRY.adapter("opencode")
                    adapter.install(token)
                    result = adapter.validate(ProviderConnection("", ""), token)
                elif action == "complete":
                    token.raise_if_cancelled()
                    if (
                        installer_for(model, device)
                        .status(cancel_check=lambda: token.cancelled)
                        .get("state")
                        != "installed"
                    ):
                        raise ValueError(
                            "Install and verify the speech model before continuing."
                        )
                    if device.startswith("cuda:"):
                        adapter = PROVIDER_REGISTRY.adapter(LOCAL_ASR_PROVIDER_ID)
                        try:
                            adapter.select_backend(model, device).start(
                                cancel_event=token
                            )
                        except (LocalASRError, OSError) as error:
                            token.raise_if_cancelled()
                            raise ValueError("setup_cuda_unavailable") from error
                    result = (
                        payload,
                        model,
                        device,
                        provider,
                        text_model,
                        text_account,
                        config_before,
                    )
                else:
                    result = recommend_model(
                        language,
                        SUPPORTED_INTERFACE_LANGUAGES,
                        token,
                        priority,
                    )
                    result["requirementsList"] = _local_requirement_lines(
                        result.pop("requirements")
                    )
                    result["recognitionLanguage"] = language
                token.raise_if_cancelled()
            except Exception as failure:
                error = (
                    str(failure)
                    if isinstance(failure, (ValueError, ProviderError))
                    else "Personal setup failed. Check the selected service and try again."
                )
            mailbox.post("personal_setup", generation, (action, result, error))

        threading.Thread(target=run, name="ClarifyPersonalSetup", daemon=True).start()
        return True

    def _finish_personal_setup(self, generation, payload):
        if generation != self._personal_setup_generation:
            return
        action, result, error = payload
        self._personal_setup.update(busy=False, error=error)
        if not error:
            try:
                if action == "configure":
                    product, local_generation = result
                    if (
                        product is not self._local_product
                        or local_generation != self._local_generation
                    ):
                        raise ValueError("Speech model selection changed. Retry setup.")
                    if not self._processing_allowed():
                        raise ValueError("Finish the current operation before setup.")
                    product.install_async()
                    self.providerStateChanged.emit()
                elif action == "recommend":
                    previous = self._personal_setup["recommendation"]
                    if (result.get("priority"), result.get("recognitionLanguage")) != (
                        previous.get("priority"),
                        previous.get("recognitionLanguage"),
                    ):
                        # A timing remains valid. A suggestion depends on the requested goal.
                        self._local_speed = {
                            k: v
                            for k, v in self._local_speed.items()
                            if k
                            not in {"count", "alternative", "gainPercent", "incomplete"}
                        }
                        self.providerStateChanged.emit()
                    self._personal_setup["recommendation"] = result
                elif action == "connect_opencode":
                    self._remember_open_code_catalog(result)
                    self._provider_activity["opencode"] = {
                        "textModels": list(result.text_models),
                        "status": "active",
                    }
                    self.providerStateChanged.emit()
                elif action == "complete":
                    (
                        options,
                        model,
                        device,
                        provider,
                        text_model,
                        text_account,
                        before,
                    ) = result
                    config = self._config_repository.load()
                    if (
                        config != before
                        or self.dirty
                        or self.providerDirty
                        or not self._processing_allowed()
                        or not self._account_can_change()
                    ):
                        raise ValueError("Settings changed. Try setup again.")
                    service_tier = (
                        options.get("textServiceTier", "")
                        if provider == "chatgpt"
                        else ""
                    )
                    if (
                        provider == "chatgpt"
                        and text_account
                        != self._chatgpt_model_account(text_model, service_tier)
                    ):
                        raise ValueError("Settings changed. Try setup again.")
                    routes = config.workflows.with_route(
                        "transcription",
                        replace(
                            config.workflow("transcription"),
                            provider_id="local_asr",
                            model_id=model,
                            enabled=True,
                            independent=True,
                            custom_endpoint="",
                            account_id="",
                        ),
                    )
                    for scope in (
                        "refinement",
                        "local_asr_refinement",
                        "rewrite",
                        "translation",
                    ):
                        old = config.workflow(scope)
                        routes = routes.with_route(
                            scope,
                            replace(
                                old,
                                enabled=provider != "none",
                                **(
                                    {
                                        "provider_id": provider,
                                        "model_id": text_model,
                                        "independent": True,
                                        "custom_endpoint": getattr(
                                            config, provider
                                        ).base_url
                                        if provider == "openai"
                                        and self._personal_local_endpoint(
                                            config.openai.base_url
                                        )
                                        else "",
                                        "account_id": text_account,
                                        "service_tier": service_tier,
                                    }
                                    if provider != "none"
                                    else {}
                                ),
                            ),
                        )
                    updates = {
                        "workflows": routes,
                        "recognition_language": options.get("language", "auto"),
                        "local_asr": replace(config.local_asr, audio_model=model),
                        "local_asr_device": device,
                        "local_asr_cloud_refinement": provider != "none",
                        "onboarding_completed": True,
                        "onboarding_practice_pending": sys.platform == "darwin",
                    }
                    if provider != "none":
                        updates[provider] = replace(
                            getattr(config, provider), text_model=text_model
                        )
                    updated = replace(config, **updates)
                    updated = self._text_actions.sync_legacy_routes(updated, config)
                    if provider == "none":
                        updated = self._text_actions.without_after_action(updated)
                    persisted = self._config_repository.apply(updated)
                    self._replace_loaded_config(persisted)
                    if self._local_exact_pack:
                        self._browse_local(model, device)
                    self.saved.emit()
            except Exception as failure:
                self._personal_setup["error"] = str(failure)
        self.personalSetupStateChanged.emit()

    @Slot(str, str, result=bool)
    def completeOnboarding(self, mode, key=""):
        """Commit the first-run choice through the existing config transaction."""
        if (
            self._account_busy
            or self._chatgpt_busy
            or not self._account_can_change()
            or self.dirty
            or self.providerDirty
        ):
            self._set_error(ValueError("Finalize a operação antes de continuar."))
            return False
        try:
            config = self._config_repository.load()
            if config.onboarding_completed:
                return True
            if mode == "account":
                account = self._account.snapshot()
                if not account.get("signedIn"):
                    raise ValueError("Entre na conta novamente.")
            elif mode in {"cloud-settings", "cloud-practice"}:
                if not self._requires_cloud_speech_setup():
                    raise ValueError("Escolha uma opção para continuar.")
            elif mode in {"byok", "local"}:
                if mode == "byok":
                    key = str(key).strip()
                    if not key.startswith("gsk_") or any(c.isspace() for c in key):
                        raise ValueError("Informe uma chave válida do Groq.")
                    config = replace(config, groq=replace(config.groq, api_key=key))
                provider = "groq" if mode == "byok" else "local_asr"
                provider_config = getattr(config, provider)
                routes = config.workflows.with_route(
                    "transcription",
                    replace(
                        config.workflow("transcription"),
                        provider_id=provider,
                        model_id=provider_config.audio_model,
                        custom_endpoint="",
                        independent=True,
                    ),
                )
                if mode == "byok":
                    for scope in ("refinement", "rewrite", "translation"):
                        routes = routes.with_route(
                            scope,
                            replace(
                                config.workflow(scope),
                                provider_id="groq",
                                model_id=config.groq.text_model,
                                custom_endpoint="",
                                independent=True,
                            ),
                        )
                config = replace(
                    config, workflows=routes, local_asr_cloud_refinement=False
                )
            elif mode != "meetings":
                raise ValueError("Escolha uma opção para continuar.")
            persisted = self._config_repository.apply(
                replace(
                    config,
                    onboarding_completed=True,
                    onboarding_practice_pending=sys.platform == "darwin"
                    and mode not in {"meetings", "cloud-settings"},
                )
            )
        except Exception as error:
            self._set_error(error)
            return False
        self._replace_loaded_config(persisted)
        if mode == "byok":
            self.selectProvider("groq")
        self._set_error(None)
        self.saved.emit()
        if self._practice is not None and mode not in {
            "meetings",
            "cloud-settings",
            "cloud-practice",
        }:
            self._practice.command("open")
        return True

    @Slot(str, str, result=bool)
    def accountCommand(self, action, value="", *, expected_identity=None):
        if self._account_shutdown:
            return False
        if action == "load-social-providers":
            return self._load_social_providers()
        if action == "cancel-social":
            if self._account_busy and self._account_social:
                self._account_cancel.set()
                return True
            return False
        if action == "auto" and (
            self._account_busy
            or not self._account_can_change()
            or self.dirty
            or self.providerDirty
            or not self._account.signed_in
        ):
            return False
        if self._account_busy or self._chatgpt_busy or not self._account_can_change():
            self._set_error(ValueError("Finalize o ditado antes de alterar a conta."))
            return False
        if self.dirty or self.providerDirty:
            self._set_error(
                ValueError("Salve ou descarte as alterações antes de alterar a conta.")
            )
            return False
        if action not in {
            "auto",
            "configure",
            "login",
            "signup",
            "confirm",
            "social",
            "refresh",
            "sync",
            "sync-local",
            "sync-remote",
            "logout",
            "delete",
        }:
            return False
        with self._history_correction_guard:
            if expected_identity is not None:
                try:
                    current_identity = self._history_correction_identity()
                except CorrectionError:
                    current_identity = None
                if current_identity != expected_identity:
                    return False
            if not self._account.begin_change():
                return False
            account_generation = getattr(self._account, "_generation", 0)
        # Host workers can read account state while draining. Do not hold
        # the account/history guard when scheduling or waiting for that drain.
        computer_barrier = (
            self._computer.prepare_account_change()
            if self._computer is not None
            and action
            in {"configure", "login", "signup", "confirm", "social", "logout", "delete"}
            else None
        )
        self._account_busy, self._account_error = True, ""
        self._account_social = action == "social"
        self._account_cancel.clear()
        self.accountStateChanged.emit()

        def perform():
            error = ""
            try:
                if computer_barrier is not None and computer_barrier.result().get(
                    "error"
                ):
                    raise ValueError("Não foi possível alterar o acesso do celular.")
                if self._account_shutdown:
                    return
                # The drain can outlive the session that reserved this change.
                # Recheck its owner, then release the guard before account I/O.
                with self._history_correction_guard:
                    if getattr(
                        self._account, "_generation", 0
                    ) != account_generation or (
                        expected_identity is not None
                        and self._history_correction_identity() != expected_identity
                    ):
                        raise CorrectionError("context_changed")
                if action == "social" and self._account_cancel.is_set():
                    raise ValueError("A operação da conta foi cancelada.")
                if action == "configure":
                    self._account.configure(value)
                elif action == "social":
                    self._account.authenticate_social(
                        value, cancel=self._account_cancel
                    )
                    if self._account.signed_in:
                        self._dictionary_service.reload()
                        self._account.refresh_if_due(
                            self._dictionary_service, force=True
                        )
                elif action in {"login", "signup", "confirm"}:
                    self._account.authenticate(action, value)
                    if action == "confirm":
                        self._dictionary_service.reload()
                        self._account.refresh_if_due(
                            self._dictionary_service, force=True
                        )
                elif action == "auto":
                    self._account.refresh_if_due(self._dictionary_service)
                elif action == "refresh":
                    self._account.refresh()
                elif action in {"sync", "sync-local", "sync-remote"}:
                    self._account.sync_library(
                        self._dictionary_service,
                        prefer=action.removeprefix("sync-")
                        if action != "sync"
                        else None,
                    )
                elif action in {"logout", "delete"}:
                    self._account.logout(delete=action == "delete")
                    self._dictionary_service.reload()
            except Exception as problem:
                from clarify_account import AccountError

                error = (
                    str(problem)
                    if isinstance(problem, AccountError)
                    else "Não foi possível concluir a operação da conta."
                )
            if not self._account_shutdown:
                self._accountFinished.emit(error)

        threading.Thread(target=perform, name="ClarifyAccount", daemon=True).start()
        return True

    @Slot(object)
    def _finish_account(self, error):
        if self._account_shutdown:
            return
        if self._computer is not None:
            self._computer.finish_account_change()
        self._account_social = False
        self._account_error = error
        try:
            with self._dictionary_service.transaction():
                self._dictionary_draft = self._dictionary_service.reload()
                self._dictionary_baseline = self._dictionary_draft
                self._snippet_draft_context = self.snippetContext
        finally:
            self._account_busy = False
            self._account.end_change()
        self.accountStateChanged.emit()
        self.endTextActionHotkeyCapture()
        try:
            self._apply_config_hotkeys(self._config_repository.load())
        except Exception as problem:
            self._set_error(problem)
        self.refreshTextActions()
        self.textActionsChanged.emit()
        self.loaded.emit()

    @Slot(result=bool)
    @Slot(str, result=bool)
    def save(self, context=None) -> bool:
        context = self._snippet_draft_context if context is None else context
        if not self.cancelHotkeyCapture():
            return False
        try:
            with self._dictionary_service.transaction(expected_context=context):
                self._require_library_context(context)
                self._reconcile_library_draft()
                sync_identity = (
                    self._history_correction_identity()
                    if self._account.scope and not self._account_busy
                    else None
                )
                if not self._save_owned_library(context):
                    return False
        except Exception as error:
            self._set_error(error)
            return False
        self.saved.emit()
        if sync_identity is not None:
            self.accountCommand("sync", "", expected_identity=sync_identity)
        return True

    @Slot(str, "QVariantList", result=bool)
    def savePreference(self, method: str, args: list) -> bool:
        """Persist one allowlisted control against current storage, never Save All."""
        try:
            with self._dictionary_service.transaction():
                if not self._save_preference(method, args):
                    return False
        except Exception as error:
            self._set_error(error)
            return False
        self.saved.emit()
        return True

    def _save_preference(self, method: str, args: list) -> bool:
        before = None
        hotkeys_attempted = False
        try:
            before = self._config_repository.load()
            try:
                change = self._preference_change(method, args, before)
                candidate = change(before)
                draft = change(self._config)
                candidate = self._text_actions.sync_legacy_routes(candidate, before)
                draft = self._text_actions.sync_legacy_routes(draft, self._config)
                if (
                    candidate.hotkeys != before.hotkeys
                    or draft.hotkeys != self._config.hotkeys
                ):
                    candidate = self._text_actions.sync_legacy_hotkeys(
                        candidate, before
                    )
                    draft = self._text_actions.sync_legacy_hotkeys(draft, self._config)
            except MeetingPromptError as error:
                self._set_error(error)
                return False
            except (TypeError, ValueError):
                self._set_error(ValueError("Invalid settings value"))
                return False
            hotkey_method = method in {
                "setHotkey",
                "resetHotkey",
                "resetAllHotkeys",
            }
            if hotkey_method:
                capture = self._hotkey_capture_action
                if not self.cancelHotkeyCapture():
                    # A failed restore must remain retryable.
                    self._hotkey_capture_action = capture
                    self.hotkeyChanged.emit()
                    return False
            if (
                self._hotkey_applier is not None
                # Clearing an optional dictation action does not change bindings
                # and must also work while the account catalog is unavailable.
                and method != "setDictationCleanupLevel"
                and (hotkey_method or candidate.text_actions != before.text_actions)
                and (
                    candidate.hotkeys != before.hotkeys
                    or candidate.text_actions != before.text_actions
                    or self._hotkey_reapply_required
                )
            ):
                hotkeys_attempted = True
                self._apply_config_hotkeys(candidate)
            if method == "setAutostart":
                saved = _apply_config_with_autostart_transaction(
                    candidate, self.repositories, self._autostart_registry
                )
            else:
                saved = self._config_repository.apply(candidate)
        except Exception as error:
            if hotkeys_attempted and before is not None:
                try:
                    self._apply_config_hotkeys(before, restore=True)
                    self._hotkey_reapply_required = False
                except Exception:
                    self._hotkey_reapply_required = True
                    self._set_error(
                        ValueError(
                            "Não foi possível restaurar os atalhos. Tente novamente."
                        )
                    )
                    return False
            self._set_error(error)
            return False
        if hotkeys_attempted:
            self._hotkey_reapply_required = False
        self._update_config(draft)
        dirty = self._config != saved
        if self._dirty != dirty:
            self._dirty = dirty
            self.dirtyChanged.emit()
        if method == "useLocalAsr":
            self.selectWorkflow(WorkflowScope.TRANSCRIPTION.value)
        elif method == "setOpenCodeRouteModel":
            self.personalSetupStateChanged.emit()
        self._set_error(None)
        return True

    def _preference_change(
        self, method: str, args: list, before: AppConfig
    ) -> Callable[[AppConfig], AppConfig]:
        """Small explicit write set; text, credentials and libraries are excluded."""
        bool_fields = {
            "setHistoryEnabled": "history_enabled",
            "setUsageMetricsEnabled": "usage_metrics_enabled",
            "setAutomaticUpdates": "automatic_updates",
            "setLocalStreaming": "local_asr_streaming",
            "setLocalAsrCloudRefinement": "local_asr_cloud_refinement",
        }
        bool_methods = {
            *bool_fields,
            "setAutostart",
            "setRouteEnabled",
            "setRecordingVadEnabled",
        }
        text_methods = {
            "setDictationWritingStyle",
            "setDictationCleanupLevel",
            "setMode",
            "setLanguage",
            "setRouteProviderId",
            "setRouteModelId",
            "resetHotkey",
        }
        if not isinstance(method, str) or not isinstance(args, list):
            raise ValueError("Invalid settings value")
        if method == "setRouteServiceTier":
            valid = (
                len(args) == 5
                and all(type(arg) is str for arg in args[:4])
                and type(args[4]) is int
            )
        elif method == "setOpenCodeRouteModel":
            valid = len(args) == 2 and all(type(arg) is str for arg in args)
        elif method in bool_methods:
            valid = len(args) == 1 and type(args[0]) is bool
        elif method in text_methods:
            valid = len(args) == 1 and type(args[0]) is str
        elif method == "selectMicrophone":
            valid = len(args) == 1 and (args[0] is None or type(args[0]) is str)
        elif method == "setHotkey":
            valid = (
                len(args) == 2
                and type(args[0]) is str
                and isinstance(args[1], (str, dict))
            )
        elif method == "setMeetingPrompts":
            valid = len(args) == 1 and isinstance(args[0], list)
        else:
            valid = method in {"resetAllHotkeys", "useLocalAsr"} and not args
        if not valid:
            raise ValueError("Invalid settings value")
        if method == "setMeetingPrompts":
            # A prompt shortcut must not repeat a dictation or text action
            # shortcut, even though it is registered only during a meeting.
            prompts = parse_prompts(args[0])
            check_conflicts(prompts, self._text_actions.bindings())
            return lambda config: replace(config, meeting_prompts=prompts)
        if method == "setDictationCleanupLevel":
            from shared.dictation_policy import cleanup_level

            level = cleanup_level(args[0] or None)
            return lambda config: replace(
                self._text_actions.without_after_action(config),
                dictation_cleanup_level=level,
            )
        if method == "setDictationWritingStyle":
            from shared.writing_style_policy import writing_style

            style = writing_style(args[0] or None)
            return lambda config: replace(
                config,
                dictation_writing_style=style,
            )
        if method in bool_fields:
            if method == "setLocalAsrCloudRefinement":

                def change_local_cloud_permission(config):
                    scope = WorkflowScope.LOCAL_ASR_REFINEMENT
                    route = config.workflow(scope)
                    if route.provider_id == APPLE_CLARITY_PROVIDER_ID:
                        return replace(config, local_asr_cloud_refinement=False)
                    return replace(
                        config,
                        local_asr_cloud_refinement=args[0],
                        workflows=config.workflows.with_route(
                            scope, replace(route, enabled=args[0])
                        ),
                    )

                return change_local_cloud_permission
            return lambda config: replace(config, **{bool_fields[method]: args[0]})
        if method == "setAutostart":
            return lambda config: replace(
                config, startup=replace(config.startup, autostart=args[0])
            )
        if method in {"setMode", "setLanguage"}:
            if method == "setMode":
                self._choice(args[0], (*SUPPORTED_UI_MODES, "transcription"), "mode")
                field, value = "mode", "prompt"
            else:
                field, value = (
                    "language",
                    self._choice(args[0], SUPPORTED_LANGUAGES, "language"),
                )
            return lambda config: replace(
                config, ui=replace(config.ui, **{field: value})
            )
        if method == "selectMicrophone":
            selected = str(args[0] or "").strip() or None
            if selected and not self._microphone_supports_explicit_selection():
                raise ValueError(
                    "Explicit microphone selection is unavailable with SoX PulseAudio"
                )
            microphone = MicrophoneSettings(selected)
            return lambda config: replace(config, microphone=microphone)
        if method == "setRecordingVadEnabled":
            return lambda config: replace(
                config,
                recording_controls=replace(
                    config.recording_controls,
                    vad=replace(config.recording_controls.vad, enabled=args[0]),
                ),
            )
        if method in {
            "setHotkey",
            "resetHotkey",
            "resetAllHotkeys",
        }:
            if method in {"setHotkey", "resetHotkey"}:
                try:
                    action = _hotkey_action(args[0])
                    definition = (
                        HotkeyDefinition.from_mapping(args[1])
                        if method == "setHotkey"
                        else None
                    )
                except (TypeError, ValueError):
                    raise ValueError("Invalid settings value") from None
                if definition is None:
                    return lambda config: replace(
                        config,
                        hotkeys=config.hotkeys.with_hotkey(
                            action, self._default_hotkeys.definition(action)
                        ),
                    )
                return lambda config: replace(
                    config, hotkeys=config.hotkeys.with_hotkey(action, definition)
                )

            def reset_app_hotkeys(config):
                app_actions = (
                    HotkeyAction.RECORDING,
                    HotkeyAction.VOICE_TRANSLATION,
                    HotkeyAction.VISIBILITY,
                )
                bindings = {
                    **config.hotkeys.hotkeys,
                    **{
                        action: self._default_hotkeys.definition(action)
                        for action in app_actions
                    },
                }
                hotkeys = replace(config.hotkeys, hotkeys=bindings)
                return replace(config, hotkeys=hotkeys)

            return reset_app_hotkeys
        scope = self._selected_scope
        if method == "setRouteServiceTier":
            scope, model, tier, account_id, generation = args
            state = self.chatgptState
            if (
                WORKFLOW_CAPABILITIES.get(scope) != ProviderCapability.TEXT_GENERATION
                or not account_id
                or account_id != self._chatgpt_model_account(model, tier)
                or generation != state["generation"]
            ):
                raise ValueError("Choose a speed available for this ChatGPT model.")

            def change_speed(config: AppConfig) -> AppConfig:
                route = config.workflow(scope)
                if (route.provider_id, route.model_id, route.account_id) != (
                    "chatgpt",
                    model,
                    account_id,
                ):
                    raise ValueError("The ChatGPT model changed.")
                return replace(
                    config,
                    workflows=config.workflows.with_route(
                        scope, replace(route, service_tier=tier, independent=True)
                    ),
                )

            return change_speed
        if method == "setOpenCodeRouteModel":
            scope, model = args
            if (
                WORKFLOW_CAPABILITIES.get(scope) != ProviderCapability.TEXT_GENERATION
                or model not in self._opencode_models
                or self._provider_state("opencode")["busy"]
            ):
                raise ValueError("Choose an available free OpenCode model.")

            def change_open_code_route(config: AppConfig) -> AppConfig:
                current = config.workflow(scope)
                route = replace(
                    current,
                    provider_id="opencode",
                    model_id=model,
                    enabled=scope == WorkflowScope.REWRITE.value
                    or (
                        current.enabled
                        and not (
                            scope == WorkflowScope.LOCAL_ASR_REFINEMENT.value
                            and current.provider_id == APPLE_CLARITY_PROVIDER_ID
                        )
                    ),
                    independent=True,
                    custom_endpoint="",
                    account_id="",
                    service_tier="",
                )
                return replace(
                    config, workflows=config.workflows.with_route(scope, route)
                )

            return change_open_code_route
        if method == "useLocalAsr":
            if self.localAsrStatus != "installed":
                raise ValueError("Instale o modelo local antes de usar.")
            scope = WorkflowScope.TRANSCRIPTION.value
        old_route = before.workflow(scope)
        fields: dict[str, Any] = {"independent": True}
        if method == "setRouteProviderId":
            provider = args[0].strip().lower()
            if provider not in self.providersForScope(scope):
                raise ValueError("This provider does not support this task")
            fields["provider_id"] = provider
            if provider != old_route.provider_id:
                metadata = PROVIDER_REGISTRY.describe(provider)
                fields["model_id"] = (
                    metadata.default_audio_model
                    if WORKFLOW_CAPABILITIES[scope]
                    == ProviderCapability.AUDIO_TRANSCRIPTION
                    else metadata.default_text_model
                )
                fields["custom_endpoint"] = ""
                fields["account_id"] = ""
                fields["service_tier"] = ""
                if (
                    scope == WorkflowScope.LOCAL_ASR_REFINEMENT.value
                    and APPLE_CLARITY_PROVIDER_ID in {provider, old_route.provider_id}
                ):
                    fields["enabled"] = False
        elif method == "setRouteModelId":
            metadata = PROVIDER_REGISTRY.describe(old_route.provider_id)
            audio = (
                WORKFLOW_CAPABILITIES[scope] == ProviderCapability.AUDIO_TRANSCRIPTION
            )
            model = args[0].strip() or (
                metadata.default_audio_model if audio else metadata.default_text_model
            )
            fields["model_id"] = (
                PROVIDER_REGISTRY.canonical_audio_model(old_route.provider_id, model)
                if audio
                else model
            )
            fields["account_id"] = (
                self._chatgpt_model_account(model)
                if old_route.provider_id == "chatgpt"
                else ""
            )
            if (
                model != old_route.model_id
                or fields["account_id"] != old_route.account_id
            ):
                fields["service_tier"] = ""
        elif method == "setRouteEnabled":
            fields["enabled"] = args[0]
        else:  # useLocalAsr
            fields.update(
                provider_id=LOCAL_ASR_PROVIDER_ID,
                model_id=self._local_profile,
                account_id="",
                custom_endpoint="",
                enabled=True,
            )

        def change_route(config: AppConfig) -> AppConfig:
            route = config.workflow(scope)
            changes = dict(fields)
            # Provider changes reset saved connection defaults, while pending
            # endpoint/model edits remain in the Settings draft.
            if (
                "custom_endpoint" in changes
                and route.custom_endpoint != old_route.custom_endpoint
            ):
                changes.pop("custom_endpoint")
            if (
                method == "setRouteProviderId"
                and "model_id" in changes
                and route.model_id != old_route.model_id
            ):
                changes.pop("model_id")
            config = replace(
                config,
                workflows=config.workflows.with_route(scope, replace(route, **changes)),
            )
            route = config.workflow(scope)
            # Keep the persisted compatibility projection in the draft too.
            # Otherwise a successful scoped write would still appear dirty.
            if scope == "transcription":
                provider_config = getattr(config, route.provider_id)
                config = replace(
                    config,
                    selection=replace(
                        config.selection, transcription_provider=route.provider_id
                    ),
                    **{
                        route.provider_id: replace(
                            provider_config, audio_model=route.model_id
                        )
                    },
                )
            elif scope == "refinement":
                config = replace(
                    config,
                    selection=replace(
                        config.selection,
                        refinement_provider=route.provider_id,
                        refinement_model=route.model_id,
                    ),
                )
            elif scope == "local_asr_refinement":
                config = replace(
                    config,
                    local_asr_cloud_refinement=(
                        route.enabled and route.provider_id != APPLE_CLARITY_PROVIDER_ID
                    ),
                )
            if method == "useLocalAsr":
                config = replace(config, local_asr_device=self._local_device)
            return config

        return change_route

    def _save_owned_library(self, context) -> bool:
        """Persist settings and library, including rollback, under one owner guard."""
        persisted_before: AppConfig | None = None
        hotkeys_applied = False
        persisted_config = None
        try:
            persisted_before = self._config_repository.load()
            if self._hotkey_applier is not None and (
                persisted_before.hotkeys != self._config.hotkeys
                or persisted_before.text_actions != self._config.text_actions
            ):
                self._apply_config_hotkeys(self._config)
                hotkeys_applied = True
            persisted_config = _apply_config_with_autostart_transaction(
                self._config,
                self.repositories,
                self._autostart_registry,
            )
            self._require_library_context(context)
            if self._dictionary_draft != self._dictionary_service.state:
                self._dictionary_service.replace(
                    self._dictionary_draft, expected_context=context
                )
        except Exception as error:  # Validation/storage errors are user-facing.
            if persisted_config is not None and persisted_before is not None:
                try:
                    _apply_config_with_autostart_transaction(
                        persisted_before, self.repositories, self._autostart_registry
                    )
                except Exception:
                    self._set_error(
                        ValueError(
                            "Não foi possível salvar o dicionário nem restaurar todas as configurações. Verifique as opções antes de tentar novamente."
                        )
                    )
                    return False
            if hotkeys_applied and self._hotkey_applier is not None:
                try:
                    assert persisted_before is not None
                    self._apply_config_hotkeys(persisted_before, restore=True)
                except Exception:
                    pass
            self._set_error(error)
            return False
        self._dictionary_baseline = self._dictionary_draft
        self._replace_loaded_config(persisted_config)
        self._set_error(None)
        return True

    @Slot(str, result=bool)
    def persistMode(self, value: str) -> bool:
        """Persist only the UI mode without applying the editable Settings draft."""

        try:
            self._choice(value, (*SUPPORTED_UI_MODES, "transcription"), "mode")
            normalized = "prompt"
        except ValueError as error:
            self._set_error(error)
            return False
        return self._persist_ui_preference(
            lambda config: replace(
                config,
                ui=replace(config.ui, mode=normalized),
            )
        )

    @Slot(str, result=bool)
    def persistLanguage(self, value: str) -> bool:
        """Persist only the UI language without applying the editable Settings draft."""

        try:
            normalized = self._choice(value, SUPPORTED_LANGUAGES, "language")
        except ValueError as error:
            self._set_error(error)
            return False
        return self._persist_ui_preference(
            lambda config: replace(
                config,
                ui=replace(config.ui, language=normalized),
            )
        )

    @Slot(bool, result=bool)
    def setLocalAsrCloudRefinement(self, value: bool) -> bool:
        return self._update_config(
            replace(self._config, local_asr_cloud_refinement=bool(value))
        )

    def _hotkey_mapping(self, action: HotkeyAction) -> dict[str, Any]:
        settings = self._hotkey_settings_controller.settings
        try:
            definition = settings.definition(action)
        except KeyError:
            # A profile without this binding must not display an inactive
            # shortcut as if it were registered by the native backend.
            return {
                "id": action.value,
                "label": _HOTKEY_ACTION_LABELS[action],
                "display": "Not configured",
                "key": "",
                "modifiers": [],
            }
        mapping = definition.to_mapping()
        return {
            "id": action.value,
            "label": _HOTKEY_ACTION_LABELS[action],
            "display": definition.display,
            "key": mapping["key"],
            "modifiers": list(mapping["modifiers"]),
        }

    def _provider_config(self, provider_id: str):
        return getattr(self._config, provider_id)

    @staticmethod
    def _default_provider_base_url(provider_id: str) -> str:
        return str(PROVIDER_REGISTRY.describe(provider_id).default_base_url or "")

    def _provider_state(self, provider_id: str) -> dict[str, Any]:
        metadata = PROVIDER_REGISTRY.describe(provider_id)
        if provider_id == "chatgpt":
            state = self.chatgptState
            activity = self._provider_activity.get(provider_id, {})
            return {
                "providerId": provider_id,
                "displayName": metadata.display_name,
                "kind": "cloud",
                "status": activity.get("status")
                or (
                    "configured"
                    if state["connected"] and state["planEnabled"]
                    else "not_configured"
                ),
                "busy": state["busy"] or bool(activity.get("busy")),
                "error": activity.get("error") or state["error"],
                "configured": state["connected"] and state["planEnabled"],
                "hasApiKey": False,
                "baseUrl": metadata.default_base_url,
                "models": [],
                "textModels": list(activity.get("textModels", [])),
            }
        if provider_id == "opencode":
            activity = self._provider_activity.get(provider_id, {})
            return {
                "providerId": provider_id,
                "displayName": metadata.display_name,
                "kind": "cloud",
                "status": activity.get("status", "not_configured"),
                "busy": self._personal_setup["busy"] or bool(activity.get("busy")),
                "error": activity.get("error", ""),
                "configured": bool(self._opencode_models),
                "hasApiKey": False,
                "baseUrl": "",
                "models": [],
                "textModels": list(self._opencode_models),
            }
        if provider_id == LOCAL_ASR_PROVIDER_ID:
            state = self._local_state
            return {
                "providerId": provider_id,
                "displayName": metadata.display_name,
                "kind": "local",
                "status": state.status,
                "detail": state.detail,
                "error": state.detail if state.status in {"error", "invalid"} else "",
                "busy": self._local_product.busy,
                "configured": state.status == "installed",
                "hasApiKey": False,
                "baseUrl": "",
                "requirements": _format_local_requirements(state.requirements or {}),
                "progress": state.fraction,
            }
        config = self._provider_config(provider_id)
        activity = self._provider_activity.get(provider_id, {})
        has_key = bool(config.api_key.strip())
        ready = has_key or (
            provider_id == "openai" and self._personal_local_endpoint(config.base_url)
        )
        status = str(
            activity.get("status") or ("configured" if ready else "not_configured")
        )
        return {
            "providerId": provider_id,
            "displayName": metadata.display_name,
            "kind": "cloud",
            "status": status,
            "detail": "",
            "error": str(activity.get("error") or ""),
            "busy": bool(activity.get("busy", False)),
            "configured": ready and status in {"configured", "active"},
            "hasApiKey": has_key,
            "baseUrl": config.base_url or metadata.default_base_url,
            "models": list(activity.get("models", [])),
            "textModels": list(activity.get("textModels", [])),
        }

    @Slot(str, result=str)
    def providerName(self, provider_id: str) -> str:
        normalized = str(provider_id or "").strip().lower()
        if normalized not in PROVIDER_REGISTRY.provider_ids:
            return normalized
        return PROVIDER_REGISTRY.describe(normalized).display_name

    @Slot(str, int, bool, object)
    def _finish_provider_validation(
        self,
        provider_id: str,
        generation: int,
        success: bool,
        payload: object,
    ) -> None:
        chatgpt_state = self.chatgptState
        if self._account_shutdown or generation != self._provider_generations.get(
            provider_id
        ):
            return
        self._provider_tokens.pop(provider_id, None)
        data = payload if isinstance(payload, dict) else {}
        if not success:
            self._provider_activity[provider_id] = {
                "status": "error",
                "error": str(data.get("error") or "Provider validation failed"),
                "models": [],
                "textModels": [],
                "busy": False,
            }
            self._set_error(ValueError(self._provider_activity[provider_id]["error"]))
            self.providerStateChanged.emit()
            return
        try:
            if provider_id not in {"chatgpt", "opencode"}:
                self._persist_provider_credentials(
                    provider_id,
                    str(data.get("api_key") or ""),
                    str(data.get("base_url") or ""),
                )
        except Exception as error:
            self._provider_activity[provider_id] = {
                "status": "error",
                "error": str(error).strip() or type(error).__name__,
                "models": [],
                "textModels": [],
                "busy": False,
            }
            self._set_error(error)
            self.providerStateChanged.emit()
            return
        self._provider_activity[provider_id] = {
            "status": "active",
            "error": "",
            "models": list(data.get("models") or []),
            "textModels": list(data.get("text_models") or []),
            "busy": False,
        }
        if provider_id == "chatgpt":
            self._model_catalogs[
                (
                    provider_id,
                    chatgpt_state["accountId"],
                    str(chatgpt_state["generation"]),
                )
            ] = data["catalog"]
        elif provider_id == "opencode":
            self._remember_open_code_catalog(data["catalog"])
        if provider_id == self._selected_provider_id:
            self._provider_api_key_draft = ""
            self._provider_base_url_draft = self._config_provider_base_url(provider_id)
        self._set_error(None)
        self.configChanged.emit()
        self.providerStateChanged.emit()
        self.personalSetupStateChanged.emit()

    def _remember_open_code_catalog(self, catalog):
        self._opencode_models = catalog.text_models
        self._opencode_model_labels = dict(catalog.display_names)
        self._model_catalogs[("opencode", "", "")] = catalog
        self.modelCatalogChanged.emit()

    def _config_provider_base_url(self, provider_id: str) -> str:
        config = self._provider_config(provider_id)
        return config.base_url or self._default_provider_base_url(provider_id)

    def _persist_provider_credentials(
        self,
        provider_id: str,
        api_key: str,
        base_url: str,
        *,
        persisted_config: AppConfig | None = None,
    ) -> AppConfig:
        """Persist only provider credentials, without applying the QML draft."""

        persisted = persisted_config or self._config_repository.load()
        persisted_provider = getattr(persisted, provider_id)
        updated_persisted = replace(
            persisted,
            **{
                provider_id: replace(
                    persisted_provider,
                    api_key=str(api_key or "").strip(),
                    base_url=str(base_url or "").strip(),
                )
            },
        )
        saved = self._config_repository.apply(updated_persisted)

        # Keep unrelated unsaved Settings edits in the local draft while
        # reflecting the credential that was just persisted.
        draft_provider = self._provider_config(provider_id)
        self._config = replace(
            self._config,
            **{
                provider_id: replace(
                    draft_provider,
                    api_key=str(api_key or "").strip(),
                    base_url=str(base_url or "").strip(),
                )
            },
        )
        return saved

    @Slot(object)
    def _apply_local_state(self, state: object) -> None:
        if self._account_shutdown:
            return
        if isinstance(state, tuple):
            generation, state = state
            if generation != self._local_generation:
                return
        if isinstance(state, LocalASRProductState):
            if (
                state.status == "installing"
                and self._local_state.status != "installing"
            ):
                self._install_metric = (
                    self._local_profile if self._config.usage_metrics_enabled else None
                )
            elif state.status != "installing" and self._install_metric is not None:
                model, self._install_metric = self._install_metric, None
                result = {
                    "installed": "installed",
                    "error": "install_failed",
                    "cancelled": "install_cancelled",
                }.get(state.status)
                if result and self._config.usage_metrics_enabled:
                    self._usage_metrics.outcome("local_asr", model, result)
            self._local_state = state
            if state.status != "installed":
                self._local_speed = {}
                self._local_benchmark_detail = ""
            elif state.stage == "complete":
                if state.speed:
                    self._local_speed = state.speed
                else:
                    self._measure_speech()
            for key in tuple(self._model_catalogs):
                if key[0] == LOCAL_ASR_PROVIDER_ID:
                    self._model_catalogs.pop(key)
            self.providerStateChanged.emit()
            self.personalSetupStateChanged.emit()

    def _microphone_supports_explicit_selection(self) -> bool:
        backend_method = getattr(
            self._microphone_backend,
            "supports_explicit_microphone_selection",
            None,
        )
        if callable(backend_method):
            try:
                return bool(backend_method())
            except Exception:
                return False
        return platform.system() in {"Windows", "Darwin"}

    def _microphone_selectable_devices(self) -> tuple[Any, ...]:
        if not self._microphone_supports_explicit_selection():
            return ()
        backend_filter = getattr(
            self._microphone_backend,
            "selectable_microphone_devices",
            None,
        )
        if callable(backend_filter):
            try:
                return tuple(backend_filter(self._microphone_inventory))
            except Exception:
                return ()
        return tuple(self._microphone_inventory.available_devices)

    def _microphone_selection(self) -> MicrophoneSelection:
        return self._microphone_inventory.resolve(self._config.microphone.selected_id)

    def _microphone_selection_for_test(self) -> MicrophoneSelection | None:
        if self._microphone_inventory.error_code == "not_refreshed":
            return None
        requested_id = self._config.microphone.selected_id
        if not self._microphone_supports_explicit_selection():
            requested_id = None
        selection = self._microphone_inventory.resolve(requested_id)
        if selection.state is MicrophoneSelectionState.SELECTED:
            selectable_ids = {
                device.stable_id for device in self._microphone_selectable_devices()
            }
            if selection.selected_id not in selectable_ids:
                return MicrophoneSelection(
                    MicrophoneSelectionState.UNAVAILABLE,
                    requested_id=requested_id,
                    reason="unsafe_backend_name",
                )
        return selection

    def _microphone_status(self) -> tuple[str, str]:
        requested_id = self._config.microphone.selected_id
        if not self._microphone_supports_explicit_selection():
            if requested_id:
                return (
                    "Explicit input selection is unavailable with SoX PulseAudio; "
                    "System default remains active.",
                    "warning",
                )
            return (
                "Explicit input selection is unavailable with SoX PulseAudio; "
                "System default remains active.",
                "info",
            )

        if self._microphone_inventory.error_code in {
            "not_refreshed",
            "portaudio_unavailable",
            "enumeration_failed",
        }:
            return (
                "Input inventory unavailable; System default remains active.",
                "info",
            )

        selection = self._microphone_selection()
        if selection.state is MicrophoneSelectionState.SELECTED:
            selectable_ids = {
                device.stable_id for device in self._microphone_selectable_devices()
            }
            if selection.selected_id not in selectable_ids:
                return (
                    "Saved microphone cannot be routed safely; choose System default.",
                    "error",
                )
        if not selection.can_record:
            from shared.localization import translate

            return (
                translate(
                    "No safe input device ({code}).",
                    code=self._microphone_inventory.error_code or "unavailable",
                ),
                "error",
            )
        if selection.is_fallback:
            assert selection.device is not None
            from shared.localization import translate

            return (
                translate(
                    "Saved microphone unavailable; using current default: {name}",
                    name=selection.device.name,
                ),
                "warning",
            )
        assert selection.device is not None
        return (
            f"{selection.device.name} · {selection.device.host_api or 'default'}",
            "ok",
        )

    @Slot(int, bool, object)
    def _finish_microphone_test(
        self,
        generation: int,
        success: bool,
        payload: object,
    ) -> None:
        if generation != self._microphone_test_generation:
            return
        self._microphone_test_busy = False
        self._microphone_test_level = 0.0
        self.microphoneLevelChanged.emit()
        if self._microphone_test_cancel.is_set():
            self._microphone_test_status = "Test stopped."
        elif success:
            try:
                peak = float(payload)
            except (TypeError, ValueError):
                peak = 0.0
            self._microphone_test_status = (
                "Microphone input detected."
                if peak > 0.01
                else "No input detected. Check your microphone or choose another input."
            )
        else:
            from shared.localization import translate

            message = str(payload or "Input test failed")
            self._microphone_test_status = translate(
                "Input test failed: {message}", message=translate(message)
            )
        self.microphoneTestChanged.emit()

    def _selected_route(self) -> WorkflowRoute:
        return self._config.workflow(self._selected_scope)

    @staticmethod
    def _canonical_scope(scope: str | WorkflowScope) -> str:
        if isinstance(scope, WorkflowScope):
            return scope.value
        normalized = str(scope or "").strip().lower()
        if normalized not in WORKFLOW_SCOPES:
            raise ValueError(f"Unknown workflow scope: {normalized or '<empty>'}")
        return normalized

    @staticmethod
    def _choice(value: object, choices: tuple[str, ...], field_name: str) -> str:
        normalized = str(value or "").strip().lower()
        if normalized not in choices:
            choices_text = ", ".join(choices)
            raise ValueError(
                f"Invalid {field_name} '{normalized}'; choose one of: {choices_text}"
            )
        return normalized

    @staticmethod
    def _route_mapping(route: WorkflowRoute, scope: str) -> dict[str, Any]:
        return {
            "scope": scope,
            "providerId": route.provider_id,
            "modelId": route.model_id,
            "prompt": route.prompt,
            "customEndpoint": route.custom_endpoint,
            "enabled": route.enabled,
        }

    def _update_selected_route(
        self, change: Callable[[WorkflowRoute], WorkflowRoute]
    ) -> bool:
        route = replace(change(self._selected_route()), independent=True)
        return self._update_config(
            replace(
                self._config,
                workflows=self._config.workflows.with_route(
                    self._selected_scope, route
                ),
            )
        )

    def _update_config(self, config: AppConfig) -> bool:
        self._set_error(None)
        if self._config.usage_metrics_enabled and not config.usage_metrics_enabled:
            self._usage_metrics.discard()
            self._install_metric = None
        if config == self._config:
            return True
        config = self._text_actions.sync_legacy_routes(config, self._config)
        hotkeys_changed = config.hotkeys != self._config.hotkeys
        if hotkeys_changed:
            config = self._text_actions.sync_legacy_hotkeys(config, self._config)
        microphone_changed = (
            config.microphone != self._config.microphone
            or config.recording_controls != self._config.recording_controls
        )
        if config.microphone != self._config.microphone:
            self.stopMicrophoneTest()
        route_changed = config.workflow(self._selected_scope) != self._config.workflow(
            self._selected_scope
        )
        self._config = config
        capture_restored = True
        capture_changed = bool(self._hotkey_capture_action)
        if hotkeys_changed:
            self._hotkey_settings_controller.replace(config.hotkeys)
            capture_restored = self.cancelHotkeyCapture()
        if not self._dirty:
            self._dirty = True
            self.dirtyChanged.emit()
        self.configChanged.emit()
        self.textActionsChanged.emit()
        if hotkeys_changed and not capture_changed:
            self.hotkeyChanged.emit()
        if microphone_changed:
            self.microphoneChanged.emit()
        if route_changed:
            self.routeChanged.emit()
        return capture_restored

    def _persist_ui_preference(
        self,
        change: Callable[[AppConfig], AppConfig],
    ) -> bool:
        """Read-modify-write one persisted preference, leaving the draft intact."""

        try:
            persisted_config = self._config_repository.load()
            self._config_repository.apply(change(persisted_config))
        except Exception as error:  # Repository errors belong in the QML state.
            self._set_error(error)
            return False
        self._set_error(None)
        return True

    def _replace_loaded_config(self, config: AppConfig) -> None:
        hotkeys_changed = config.hotkeys != self._config.hotkeys
        capture_changed = bool(self._hotkey_capture_action)
        microphone_changed = (
            config.microphone != self._config.microphone
            or config.recording_controls != self._config.recording_controls
        )
        route_changed = config.workflow(self._selected_scope) != self._config.workflow(
            self._selected_scope
        )
        config_changed = config != self._config
        self._config = config
        self._hotkey_settings_controller.replace(config.hotkeys)
        self.cancelHotkeyCapture()
        self._provider_api_key_draft = ""
        self._provider_base_url_draft = self._config_provider_base_url(
            self._selected_provider_id
        )
        if config_changed:
            self.configChanged.emit()
            self.textActionsChanged.emit()
        if microphone_changed:
            self.microphoneChanged.emit()
        if hotkeys_changed and not capture_changed:
            self.hotkeyChanged.emit()
        self.providerStateChanged.emit()
        if route_changed:
            self.routeChanged.emit()
        if self._dirty:
            self._dirty = False
            self.dirtyChanged.emit()

    def _set_error(self, error: BaseException | None) -> None:
        message = "" if error is None else str(error).strip()
        if not message and error is not None:
            message = type(error).__name__
        if message == self._last_error:
            return
        self._last_error = message
        self.errorChanged.emit()


__all__ = ["QmlSettingsController"]
