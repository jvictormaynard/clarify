"""UI-independent orchestration for Clarify desktop workflows.

The desktop view dispatches commands and renders :class:`WorkflowState` values.
All provider, audio, clipboard, configuration, statistics, scheduling, and
clock behavior enters through the small interfaces in this module.  This keeps
worker completion and cancellation rules testable without a desktop window.
"""

from __future__ import annotations

from transcription_performance import safe_timings
from contextlib import nullcontext

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Protocol

from provider_types import (
    ProviderError,
    RewriteResult,
    TranscriptionResult,
    TranslationResult,
)
from clarify_account import AccountError
from provider_http import CancellationToken


def _failure_status(error: Exception, fallback: str) -> str:
    """Expose only known error categories, never provider error messages."""
    code = getattr(error, "code", None)
    if (
        isinstance(error, AccountError)
        and isinstance(code, str)
        and code
        in {
            "allowance_exhausted",
            "allocation_waiting",
            "authentication_required",
            "text_action_missing",
            "text_action_disabled",
            "text_action_stale",
            "text_action_language_required",
        }
    ):
        return f"account_{code}"
    if isinstance(error, ProviderError) and code in {
        "authentication",
        "quota",
        "rate_limit",
        "timeout",
        "network",
        "unavailable",
        "invalid_model",
        "invalid_request",
        "invalid_response",
        "cancelled",
        "chatgpt_plan_limit",
        "chatgpt_plan_ineligible",
        "chatgpt_plan_permission",
        "chatgpt_identity",
    }:
        return f"provider_{code}"
    return fallback


class WorkflowKind(str, Enum):
    DICTATION = "dictation"
    REWRITE = "rewrite"
    TRANSLATION = "translation"


class WorkflowPhase(str, Enum):
    READY = "ready"
    RECORDING = "recording"
    CANCELLED = "cancelled"
    PROCESSING = "processing"
    REWRITING = "rewriting"
    PREPARING_TRANSLATION = "preparing_translation"
    TRANSLATION_PICKER = "translation_picker"
    TRANSLATING = "translating"
    # The view has received a non-cancellable publication phase.  External
    # clipboard/statistics calls may start only after this phase is delivered.
    PUBLISHING = "publishing"
    MICROPHONE_UNAVAILABLE = "microphone_unavailable"
    COMPLETED = "completed"
    FAILED = "failed"


class SelectionDisposition(str, Enum):
    PASTED = "pasted"
    COPIED = "copied"
    PRESERVED = "preserved"


class NoUsableAudioError(RuntimeError):
    """The recording session finished without a provider-ready audio source."""


class TranscriptionTransportError(RuntimeError):
    """The transcription request failed; explicit resend may duplicate work."""


class MicrophoneUnavailableError(RuntimeError):
    """Recording could not start because no usable microphone is available.

    This domain error deliberately has no desktop/UI dependencies.  Concrete
    recording adapters may subclass it to preserve their richer error type
    while allowing the workflow to distinguish microphone absence from
    process, permission, or other lifecycle failures.
    """


@dataclass(frozen=True)
class RecordingSnapshot:
    """Provider-ready audio detached from the temporary recording lifetime."""

    audio_path: Path
    audio_bytes: bytes
    cancel_token: Any = None
    # Capture duration is measured at snapshot time, before the temporary WAV
    # is handed to a provider.  Consumers that do not own a recorder can leave
    # it unset and use their own bounded fallback.
    duration_seconds: float | None = None
    pretranscribed: Any = None


@dataclass(frozen=True)
class SelectionTarget:
    """Opaque foreground target captured before a global shortcut yields focus."""

    window: Any
    executable: str | None = None


@dataclass(frozen=True)
class SelectionCapture:
    """Selected text plus adapter-owned restoration/ownership context."""

    target: SelectionTarget
    text: str
    context: Any = None


@dataclass(frozen=True)
class WorkflowState:
    phase: WorkflowPhase = WorkflowPhase.READY
    operation_id: int = 0
    kind: WorkflowKind | None = None
    target_executable: str | None = None
    result_text: str | None = None
    status_key: str | None = None
    can_retry: bool = False
    recording_id: str | None = None
    can_undo: bool = False
    # Optional source/route metadata lets the desktop runtime persist an
    # opt-in history entry without coupling the orchestration layer to a
    # storage implementation.  Existing consumers can ignore these fields.
    source_text: str | None = None
    refined_text: str | None = None
    provider_id: str | None = None
    model: str | None = None
    refinement_provider_id: str | None = None
    refinement_model: str | None = None
    cleanup_level_requested: str | None = None
    cleanup_level_applied: str | None = None
    writing_style_requested: str | None = None
    writing_style_applied: str | None = None
    writing_style_status: str | None = None
    output_language_requested: str | None = None
    output_language_applied: str | None = None
    output_language_status: str | None = None
    text_action_id: str | None = None
    text_action_name: str | None = None
    text_action_revision: int | None = None


@dataclass(frozen=True)
class StartDictation:
    target: SelectionTarget | None
    mode: str
    language: str
    dictation_snapshot: Any = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "mode", "prompt")


@dataclass(frozen=True)
class StopDictation:
    pass


@dataclass(frozen=True)
class RetryDictation:
    operation_id: int


@dataclass(frozen=True)
class CancelDictation:
    retain_audio: bool = False


@dataclass(frozen=True)
class UndoCancelDictation:
    operation_id: int


@dataclass(frozen=True)
class DismissMicrophoneUnavailable:
    pass


@dataclass(frozen=True)
class StartRewrite:
    target: SelectionTarget | None = None


@dataclass(frozen=True)
class StartTranslation:
    target: SelectionTarget | None = None


@dataclass(frozen=True)
class RunTextAction:
    action_id: str
    target: SelectionTarget | None = None
    choose_language: bool = False


@dataclass(frozen=True)
class ChooseTranslationLanguage:
    language: str


@dataclass(frozen=True)
class CancelTranslation:
    pass


WorkflowCommand = (
    StartDictation
    | StopDictation
    | CancelDictation
    | RetryDictation
    | UndoCancelDictation
    | DismissMicrophoneUnavailable
    | StartRewrite
    | StartTranslation
    | RunTextAction
    | ChooseTranslationLanguage
    | CancelTranslation
)


class ProviderGateway(Protocol):
    """Workflow facade over typed registry requests and results.

    Implementations own provider selection, request construction, connections,
    and errors; the workflow only consumes the registry's typed results.
    """

    def transcribe(
        self,
        audio_source: RecordingSnapshot,
        mode: str,
        language: str,
        *,
        writing_style: str | None = None,
    ) -> TranscriptionResult: ...
    def rewrite(self, text: str) -> RewriteResult: ...
    def translate(self, text: str, target_language: str) -> TranslationResult: ...


class RecordingSessionGateway(Protocol):
    """One recording lifecycle owned by the recording component."""

    def attach_worker(self, worker: Any) -> None: ...
    def attach_workflow_worker(self, worker: Any) -> None: ...
    def detach_worker(self, worker: Any) -> None: ...
    def start(self) -> None: ...
    def wait_until_started(self) -> None:
        """Wait for startup to finish, raising its failure or cancellation."""
        ...

    def stop(self) -> RecordingSnapshot: ...
    def cancel(self) -> None: ...
    def complete(self) -> bool | None: ...
    def fail(self, error: Exception) -> None: ...


class AudioGateway(Protocol):
    def microphone_available(self) -> bool | None: ...
    def create_session(self) -> RecordingSessionGateway | None: ...


class ClipboardGateway(Protocol):
    """High-level, focus-safe clipboard transactions owned by the adapter.

    ``capture_selection`` preserves the user's clipboard and returns opaque
    ownership context. ``restore`` conditionally restores only while that
    capture still owns the clipboard, so an invalidated worker cannot overwrite
    a newer transaction. ``apply_result`` owns the conditional paste/restore
    transaction and reports whether it pasted or only left the result copied.
    """

    def capture_target(self) -> SelectionTarget | None: ...
    def is_target_current(self, target: SelectionTarget) -> bool: ...
    def capture_selection(self, target: SelectionTarget) -> SelectionCapture | None: ...
    def restore(self, capture: SelectionCapture) -> None: ...
    def apply_result(
        self, capture: SelectionCapture, result: str
    ) -> SelectionDisposition: ...
    def write_dictation_result(
        self, target: SelectionTarget | None, text: str
    ) -> SelectionDisposition: ...
    def activate(self, target: SelectionTarget) -> None: ...
    def alt_pressed(self) -> bool: ...


class WorkflowConfig(Protocol):
    def recording_usage_context(self, mode: str) -> dict[str, Any]: ...


class StatisticsGateway(Protocol):
    def record_dictation(
        self, context: dict[str, Any], duration_seconds: float, result: str
    ) -> None: ...
    def record_rewrite(
        self, provider: str, model: str, source: str, result: str
    ) -> None: ...
    def record_translation(
        self,
        provider: str,
        model: str,
        source: str,
        result: str,
        target_language: str,
    ) -> None: ...


class Scheduler(Protocol):
    def call_soon(self, callback: Callable[[], None]) -> None: ...
    def run_in_background(self, callback: Callable[[], None]) -> None: ...
    def run_recording(
        self,
        recording: RecordingSessionGateway,
        callback: Callable[[], None],
    ) -> None: ...


class Clock(Protocol):
    def time(self) -> float: ...
    def monotonic(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def time(self) -> float:
        return time.time()

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


@dataclass
class _Session:
    operation_id: int
    kind: WorkflowKind
    target: SelectionTarget | None = None
    target_executable: str | None = None
    mode: str = ""
    writing_style: str | None = None
    language: str = ""
    started_at: float = 0.0
    elapsed_seconds: float = 0.0
    processing_started: float | None = None
    timings_ms: dict[str, float] = field(default_factory=dict)
    selection: SelectionCapture | None = None
    target_language: str = ""
    usage_context: dict[str, Any] = field(default_factory=dict)
    recording: RecordingSessionGateway | None = None
    retry_audio: RecordingSnapshot | None = None
    recovery_retry: bool = False
    cancel_capture_pending: bool = False
    outcome_recorded: bool = False
    # A publication is claimed under the service lock, then all gateway calls
    # happen after the lock is released.  This makes cancellation a clear
    # winner while a publication is still queued, while still preventing
    # duplicate statistics when an accepted publication finishes later.
    publication_claimed: bool = False
    publication_finished: bool = True
    finish_requested: bool = False
    text_action: Any = None
    cancel_token: Any = field(default_factory=CancellationToken)
    dictation_snapshot: Any = None


class WorkflowService:
    """Coordinate dictation, rewrite, and translation outside the desktop UI."""

    def __init__(
        self,
        provider: ProviderGateway,
        audio: AudioGateway,
        clipboard: ClipboardGateway,
        config: WorkflowConfig,
        statistics: StatisticsGateway,
        scheduler: Scheduler,
        clock: Clock | None = None,
        *,
        operation_started: Callable[[int], None] | None = None,
    ):
        self._provider = provider
        self._audio = audio
        self._clipboard = clipboard
        self._config = config
        self._statistics = statistics
        self._scheduler = scheduler
        self._clock = clock or SystemClock()
        self._lock = threading.RLock()
        self._next_operation_id = 1
        self._session: _Session | None = None
        self._state = WorkflowState()
        self._listeners: list[Callable[[WorkflowState], None]] = []
        self._operation_started = operation_started

    @property
    def state(self) -> WorkflowState:
        with self._lock:
            return self._state

    def subscribe(self, listener: Callable[[WorkflowState], None]) -> None:
        self._listeners.append(listener)

    def dispatch(self, command: WorkflowCommand) -> bool:
        if isinstance(command, StartDictation):
            return self._start_dictation(command)
        if isinstance(command, StopDictation):
            return self._stop_dictation()
        if isinstance(command, RetryDictation):
            return self._retry_dictation(command.operation_id)
        if isinstance(command, CancelDictation):
            return self._cancel_dictation(retain_audio=command.retain_audio)
        if isinstance(command, UndoCancelDictation):
            return self._resume_dictation(command.operation_id, cancelled=True)
        if isinstance(command, DismissMicrophoneUnavailable):
            return self._dismiss_microphone_unavailable()
        if isinstance(command, StartRewrite):
            if getattr(self._provider, "text_actions", None) is not None:
                return self._start_text_action(RunTextAction("rewrite", command.target))
            return self._start_rewrite(command)
        if isinstance(command, StartTranslation):
            if getattr(self._provider, "text_actions", None) is not None:
                return self._start_text_action(
                    RunTextAction("translation", command.target)
                )
            return self._start_translation(command)
        if isinstance(command, RunTextAction):
            return self._start_text_action(command)
        if isinstance(command, ChooseTranslationLanguage):
            return self._choose_translation_language(command.language)
        if isinstance(command, CancelTranslation):
            return self._cancel_translation()
        raise TypeError(f"Unsupported workflow command: {type(command).__name__}")

    def finish(self, operation_id: int) -> bool:
        """Release a terminal operation after the view finishes its animation."""
        with self._lock:
            if not self._is_current_locked(operation_id):
                return False
            session = self._session
            if session is None:
                return False
            if self._state.phase not in (
                WorkflowPhase.COMPLETED,
                WorkflowPhase.FAILED,
                WorkflowPhase.CANCELLED,
            ):
                return False
            if not session.publication_finished or session.cancel_capture_pending:
                session.finish_requested = True
                return True
            session.retry_audio = None
            self._session = None
            self._state = WorkflowState()
        self._scheduler.call_soon(lambda: self._deliver_ready())
        return True

    def discard_completed(self, operation_id: int) -> bool:
        """Discard unaccepted output without cancelling a completed recorder.

        Publication uses the same lock. Once accepted, it retains ownership
        until output and once-only accounting finish; an earlier discard
        invalidates its queued callbacks and performs neither effect.
        """
        with self._lock:
            if (
                not self._is_current_locked(operation_id)
                or self._state.phase is not WorkflowPhase.COMPLETED
            ):
                return False
            session = self._session
            if session.publication_claimed and not session.publication_finished:
                session.finish_requested = True
                return True
            session.retry_audio = None
            self._session = None
            self._state = WorkflowState()
        self._scheduler.call_soon(lambda: self._deliver_ready())
        return True

    def cancel_active(self) -> None:
        """Invalidate any worker, used during application shutdown."""
        deferred_release = False
        with self._lock:
            session = self._session
            if (
                session is not None
                and session.publication_claimed
                and not session.publication_finished
            ):
                # An accepted external publication owns the operation until
                # the gateway returns.  Keep the non-cancellable UI state so
                # shutdown cannot announce READY before a blocked paste has
                # completed; no service lock is held while it runs.
                session.finish_requested = True
                deferred_release = True
            else:
                self._session = None
                self._state = WorkflowState()
        if session and session.recording is not None:
            session.retry_audio = None
            self._run_recording(session.recording, session.recording.cancel)
        if session and not deferred_release:
            session.cancel_token.cancel()
        if not deferred_release:
            self._scheduler.call_soon(lambda: self._deliver_ready())

    def _release_terminal_if_requested(self, session: _Session) -> None:
        with self._lock:
            if (
                not self._is_current_locked(session.operation_id)
                or not session.finish_requested
                or not session.publication_finished
                or self._state.phase
                not in (WorkflowPhase.COMPLETED, WorkflowPhase.FAILED)
            ):
                return
            self._session = None
            self._state = WorkflowState()
        self._scheduler.call_soon(lambda: self._deliver_ready())

    def _new_session(
        self,
        kind: WorkflowKind,
        *,
        target: SelectionTarget | None = None,
        target_executable: str | None = None,
    ) -> _Session | None:
        with self._lock:
            if (
                self._session is not None
                or self._state.phase is not WorkflowPhase.READY
            ):
                return None
            session = _Session(
                operation_id=self._next_operation_id,
                kind=kind,
                target=target,
                target_executable=(
                    target.executable if target is not None else target_executable
                ),
            )
            self._next_operation_id += 1
            self._session = session
        # Capture ownership before workers or coalesced UI events. Do not call
        # the account boundary while the workflow lock is held.
        if self._operation_started is not None:
            try:
                self._operation_started(session.operation_id)
            except Exception:
                # History bookkeeping cannot fail a transcription operation.
                pass
        with self._lock:
            if self._session is not session:
                return None
        return session

    def _is_current_locked(self, operation_id: int) -> bool:
        return self._session is not None and self._session.operation_id == operation_id

    def _is_current(self, operation_id: int) -> bool:
        with self._lock:
            return self._is_current_locked(operation_id)

    def _unsuccessful(self, session: _Session, outcome: str) -> None:
        record = getattr(self._statistics, "unsuccessful", None)
        if (
            not callable(record)
            or session.usage_context.get("usage_metrics_enabled") is not True
        ):
            return
        try:
            record(session.usage_context, outcome)
        except Exception:
            # Optional counters cannot affect recording, cancellation or retry.
            pass

    def _transition(
        self,
        session: _Session,
        phase: WorkflowPhase,
        *,
        result_text: str | None = None,
        status_key: str | None = None,
        can_retry: bool = False,
        can_undo: bool = False,
        source_text: str | None = None,
        refined_text: str | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        refinement_provider_id: str | None = None,
        refinement_model: str | None = None,
        cleanup_level_requested: str | None = None,
        cleanup_level_applied: str | None = None,
        writing_style_requested: str | None = None,
        writing_style_applied: str | None = None,
        writing_style_status: str | None = None,
        output_language_requested: str | None = None,
        output_language_applied: str | None = None,
        output_language_status: str | None = None,
        text_action_id: str | None = None,
        text_action_name: str | None = None,
        text_action_revision: int | None = None,
        after_delivery: Callable[[], None] | None = None,
    ) -> bool:
        with self._lock:
            if not self._is_current_locked(session.operation_id):
                return False
            state = WorkflowState(
                phase=phase,
                operation_id=session.operation_id,
                kind=session.kind,
                target_executable=session.target_executable,
                result_text=result_text,
                status_key=status_key,
                can_retry=can_retry,
                recording_id=getattr(session.recording, "recovery_id", None),
                can_undo=can_undo,
                source_text=source_text,
                refined_text=refined_text,
                provider_id=provider_id,
                model=model,
                refinement_provider_id=refinement_provider_id,
                refinement_model=refinement_model,
                cleanup_level_requested=cleanup_level_requested,
                cleanup_level_applied=cleanup_level_applied,
                writing_style_requested=writing_style_requested
                or session.writing_style,
                writing_style_applied=writing_style_applied,
                writing_style_status=writing_style_status,
                output_language_requested=output_language_requested,
                output_language_applied=output_language_applied,
                output_language_status=output_language_status,
                text_action_id=session.text_action.action.id
                if session.text_action
                else text_action_id,
                text_action_name=session.text_action.action.name
                if session.text_action
                else text_action_name,
                text_action_revision=session.text_action.action.revision
                if session.text_action
                else text_action_revision,
            )
            self._state = state
            unsuccessful = (
                session.kind is WorkflowKind.DICTATION
                and phase in (WorkflowPhase.CANCELLED, WorkflowPhase.FAILED)
                and not session.outcome_recorded
            )
            if unsuccessful:
                session.outcome_recorded = True
        if unsuccessful:
            self._unsuccessful(
                session, "failed" if phase is WorkflowPhase.FAILED else "cancelled"
            )

        def deliver_then_publish() -> None:
            if self._deliver(state) and after_delivery is not None:
                after_delivery()

        self._scheduler.call_soon(deliver_then_publish)
        return True

    def _deliver(self, state: WorkflowState) -> bool:
        with self._lock:
            if self._state != state:
                return False
        for listener in tuple(self._listeners):
            listener(state)
        return True

    @staticmethod
    def _provider_failed(result: str | None) -> bool:
        return not result

    def _restore_selection(self, capture: SelectionCapture | None) -> None:
        """Return capture ownership even after the workflow was invalidated."""
        if capture is None:
            return
        try:
            self._clipboard.restore(capture)
        except Exception:
            pass

    def _wait_for_alt_release(self, session: _Session) -> bool:
        deadline = self._clock.monotonic() + 0.8
        while self._clipboard.alt_pressed() and self._clock.monotonic() < deadline:
            if not self._is_current(session.operation_id):
                return False
            self._clock.sleep(0.01)
        return not self._clipboard.alt_pressed()

    def _selection_failure_key(self) -> str:
        # A denied text-reading permission is not the same as an empty
        # selection: only the permission change can fix it.
        try:
            missing = getattr(self._clipboard, "selection_access_missing", None)
            if missing is not None and missing():
                return "accessibility_required"
        except Exception:
            pass
        return "no_selection"

    def _target_is_current(self, session: _Session) -> bool:
        return session.target is not None and self._clipboard.is_target_current(
            session.target
        )

    def _run_recording(
        self,
        recording: RecordingSessionGateway,
        callback: Callable[[], None],
    ) -> None:
        """Let the recorder track its worker when the scheduler supports it."""
        run_recording = getattr(self._scheduler, "run_recording", None)
        if run_recording is None:
            self._scheduler.run_in_background(callback)
            return
        run_recording(recording, callback)

    # Dictation

    def recover_dictation(
        self, recording: RecordingSessionGateway, language: str
    ) -> bool:
        """Process retained audio as a new operation with the current route."""
        return self._start_dictation(
            StartDictation(target=None, mode="prompt", language=language),
            recording=recording,
        )

    def _start_dictation(
        self,
        command: StartDictation,
        *,
        recording: RecordingSessionGateway | None = None,
    ) -> bool:
        recovered = recording is not None
        if command.dictation_snapshot is not None and not (
            self._provider.dictation_snapshot_is_current(command.dictation_snapshot)
        ):
            return False
        if not recovered and self._audio.microphone_available() is False:
            session = self._new_session(
                WorkflowKind.DICTATION,
                target=command.target,
            )
            if session is None:
                return False
            return self._transition(session, WorkflowPhase.MICROPHONE_UNAVAILABLE)

        # Do not ask a concrete audio adapter to allocate a session for a
        # command that is already superseded by another workflow.  The second
        # check in ``_new_session`` still closes the small dispatch race below.
        with self._lock:
            if (
                self._session is not None
                or self._state.phase is not WorkflowPhase.READY
            ):
                return False
        try:
            if not recovered:
                recording = self._audio.create_session()
        except MicrophoneUnavailableError:
            session = self._new_session(
                WorkflowKind.DICTATION,
                target=command.target,
            )
            if session is None:
                return False
            self._transition(session, WorkflowPhase.MICROPHONE_UNAVAILABLE)
            return True
        except Exception:
            session = self._new_session(
                WorkflowKind.DICTATION,
                target=command.target,
            )
            if session is None:
                return False
            self._transition(session, WorkflowPhase.FAILED, status_key="error")
            return True
        # A concrete audio owner may reject creation while its previous
        # RecordingSession is still shutting down.  Leave the workflow READY
        # so the old owner remains authoritative and a later hotkey can retry.
        if recording is None:
            return False
        session = self._new_session(
            WorkflowKind.DICTATION,
            target=command.target,
        )
        if session is None:
            self._run_recording(recording, recording.cancel)
            return False
        session.mode = command.mode
        resolve_style = getattr(self._config, "dictation_writing_style", None)
        if callable(resolve_style):
            session.writing_style = resolve_style()
        session.language = command.language
        session.started_at = self._clock.time()
        session.usage_context = self._config.recording_usage_context(command.mode)
        session.recording = recording
        if getattr(self._provider, "text_actions", None) is not None:
            try:
                session.dictation_snapshot = (
                    command.dictation_snapshot or self._provider.snapshot_dictation()
                )
                if session.dictation_snapshot.config.dictation_cleanup_level in {
                    "preserve",
                    "light",
                }:
                    session.writing_style = None
                    session.language = "auto"
            except Exception as error:
                self._run_recording(recording, recording.cancel)
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=_failure_status(error, "error"),
                )
                return True
        set_boundary_callback = getattr(recording, "set_boundary_callback", None)
        if callable(set_boundary_callback):
            operation_id = session.operation_id

            def automatic_stop(_reason=None):
                self._stop_dictation(operation_id)

            set_boundary_callback(automatic_stop)
        if recovered:
            session.processing_started = self._clock.monotonic()
            self._transition(session, WorkflowPhase.PROCESSING)
            self._run_recording(
                recording, lambda: self._process_dictation(session, 0.0)
            )
        else:
            self._transition(session, WorkflowPhase.RECORDING)
            self._run_recording(recording, lambda: self._start_audio(session))
        return True

    def _start_audio(self, session: _Session) -> None:
        try:
            if session.recording is None:
                raise RuntimeError("Recording session was not created")
            session.recording.transcription_language = (
                getattr(
                    session.dictation_snapshot.config, "recognition_language", "auto"
                )
                if session.dictation_snapshot is not None
                else session.language
            )
            session.recording.start()
            prepare = getattr(self._provider, "prepare_dictation", None)
            if callable(prepare) and self._is_current(session.operation_id):
                self._run_recording(
                    session.recording, lambda: prepare(session.recording)
                )
        except Exception as error:
            should_fail = False
            with self._lock:
                should_fail = (
                    self._is_current_locked(session.operation_id)
                    and self._state.phase is WorkflowPhase.RECORDING
                )
            if should_fail:
                if session.recording is not None:
                    try:
                        session.recording.fail(error)
                    except Exception:
                        pass
                if isinstance(error, MicrophoneUnavailableError):
                    self._transition(session, WorkflowPhase.MICROPHONE_UNAVAILABLE)
                else:
                    self._transition(session, WorkflowPhase.FAILED, status_key="error")
        finally:
            if (
                not self._is_current(session.operation_id)
                and session.recording is not None
            ):
                try:
                    session.recording.cancel()
                except Exception:
                    pass

    def _stop_dictation(self, operation_id: int | None = None) -> bool:
        with self._lock:
            session = self._session
            if (
                session is None
                or (operation_id is not None and session.operation_id != operation_id)
                or session.kind is not WorkflowKind.DICTATION
                or self._state.phase is not WorkflowPhase.RECORDING
                or session.recording is None
            ):
                return False
            recording = session.recording
            session.processing_started = self._clock.monotonic()
            elapsed = self._clock.time() - session.started_at
            self._transition(session, WorkflowPhase.PROCESSING)
        self._run_recording(
            recording,
            lambda: self._process_dictation(session, elapsed),
        )
        return True

    def _retry_dictation(self, operation_id: int) -> bool:
        return self._resume_dictation(operation_id, cancelled=False)

    def _resume_dictation(self, operation_id: int, *, cancelled: bool) -> bool:
        with self._lock:
            session = self._session
            phase = WorkflowPhase.CANCELLED if cancelled else WorkflowPhase.FAILED
            allowed = self._state.can_undo if cancelled else self._state.can_retry
            if (
                session is None
                or session.operation_id != operation_id
                or self._state.phase is not phase
                or not allowed
                or session.finish_requested
                or session.retry_audio is None
                or session.recording is None
            ):
                return False
            audio_source = session.retry_audio
            if not cancelled:
                # An HWND cannot establish which text field still owns this retry.
                # Leave the result copied for an explicit paste instead.
                session.target = None
                session.recovery_retry = True
            session.retry_audio = None
            session.processing_started = self._clock.monotonic()
            session.timings_ms.clear()
            session.outcome_recorded = False
            self._transition(session, WorkflowPhase.PROCESSING)
        self._run_recording(
            session.recording,
            lambda: self._process_dictation(
                session, session.elapsed_seconds, audio_source
            ),
        )
        return True

    def _process_dictation(
        self,
        session: _Session,
        elapsed: float,
        audio_source: RecordingSnapshot | None = None,
    ) -> None:
        try:
            if not self._is_current(session.operation_id):
                return
            if session.recording is None:
                raise RuntimeError("Recording session was not created")
            if audio_source is None:
                session.recording.wait_until_started()
                if not self._is_current(session.operation_id):
                    return
                audio_source = session.recording.stop()
            persist_audio = getattr(session.recording, "persist_audio", None)
            if callable(persist_audio):
                persist_audio(audio_source)
            processing = getattr(session.recording, "begin_processing", None)
            if callable(processing):
                processing()
            if audio_source.duration_seconds is not None:
                elapsed = audio_source.duration_seconds
            provider_started = self._clock.monotonic()
            session.timings_ms["capture_finalize_ms"] = (
                max(
                    0.0,
                    provider_started
                    - (
                        session.processing_started
                        if session.processing_started is not None
                        else provider_started
                    ),
                )
                * 1000
            )
            provider_options = {}
            if session.dictation_snapshot is not None:
                provider_options["dictation_snapshot"] = session.dictation_snapshot
                provider_options["output_language"] = session.language
            if session.writing_style is not None:
                provider_result = self._provider.transcribe(
                    audio_source,
                    session.mode,
                    "auto"
                    if session.dictation_snapshot is not None
                    else session.language,
                    writing_style=session.writing_style,
                    **provider_options,
                )
            else:
                provider_result = self._provider.transcribe(
                    audio_source,
                    session.mode,
                    "auto"
                    if session.dictation_snapshot is not None
                    else session.language,
                    **provider_options,
                )
            session.timings_ms.update(
                safe_timings(getattr(provider_result, "timings_ms", {}))
            )
            session.timings_ms["provider_ms"] = (
                self._clock.monotonic() - provider_started
            ) * 1000
            result = provider_result.text
            if not self._is_current(session.operation_id):
                return
            if self._provider_failed(result):
                raise RuntimeError("Transcription returned no text")
            if not self._is_current(session.operation_id):
                return
            completion = session.recording.complete()
            if completion is False:
                return
            session.elapsed_seconds = elapsed
            session.publication_finished = False
            if not self._transition(
                session,
                WorkflowPhase.COMPLETED,
                result_text=result,
                status_key=(
                    "output_language_not_applied"
                    if getattr(provider_result, "output_language_status", None)
                    in {"refinement_failed", "refinement_not_allowed"}
                    else "refinement_failed"
                    if provider_result.refinement_failed
                    else "dictation_recovered"
                    if session.recovery_retry
                    else None
                ),
                source_text=(
                    getattr(provider_result, "raw_text", None)
                    if getattr(provider_result, "raw_text", None) is not None
                    else result
                ),
                refined_text=getattr(provider_result, "refined_text", None),
                text_action_id=getattr(provider_result, "text_action_id", None),
                text_action_name=getattr(provider_result, "text_action_name", None),
                text_action_revision=getattr(
                    provider_result, "text_action_revision", None
                ),
                provider_id=provider_result.provider_id,
                model=provider_result.model,
                refinement_provider_id=getattr(
                    provider_result, "refinement_provider_id", None
                ),
                refinement_model=getattr(provider_result, "refinement_model", None),
                cleanup_level_requested=getattr(
                    provider_result, "cleanup_level_requested", None
                ),
                cleanup_level_applied=getattr(
                    provider_result, "cleanup_level_applied", None
                ),
                writing_style_requested=getattr(
                    provider_result, "writing_style_requested", None
                ),
                writing_style_applied=getattr(
                    provider_result, "writing_style_applied", None
                ),
                writing_style_status=getattr(
                    provider_result, "writing_style_status", None
                ),
                output_language_requested=getattr(
                    provider_result, "output_language_requested", None
                ),
                output_language_applied=getattr(
                    provider_result, "output_language_applied", None
                ),
                output_language_status=getattr(
                    provider_result, "output_language_status", None
                ),
                after_delivery=lambda: self._scheduler.run_in_background(
                    lambda: self._write_dictation_if_current(session, result, elapsed)
                ),
            ):
                return
        except TranscriptionTransportError:
            # Keep only the detached bytes. The recorder still removes its
            # temporary file and releases its resources on failure.
            with self._lock:
                if not self._is_current_locked(session.operation_id):
                    return
                session.retry_audio = audio_source
                session.elapsed_seconds = elapsed
            if session.recording is not None:
                try:
                    # Do not let the recorder retain the request traceback:
                    # its frames also reference the detached audio bytes.
                    session.recording.fail(
                        TranscriptionTransportError("Transcription transport failed")
                    )
                except Exception:
                    pass
            self._transition(
                session,
                WorkflowPhase.FAILED,
                status_key="transcription_network",
                can_retry=audio_source is not None,
            )
        except MicrophoneUnavailableError as error:
            if not self._is_current(session.operation_id):
                return
            if session.recording is not None:
                try:
                    session.recording.fail(error)
                except Exception:
                    pass
            self._transition(session, WorkflowPhase.MICROPHONE_UNAVAILABLE)
        except NoUsableAudioError as error:
            if not self._is_current(session.operation_id):
                return
            if session.recording is not None:
                try:
                    session.recording.fail(error)
                except Exception:
                    pass
            self._transition(session, WorkflowPhase.FAILED, status_key="no_audio")
        except Exception as error:
            if not self._is_current(session.operation_id):
                return
            with self._lock:
                if not self._is_current_locked(session.operation_id):
                    return
                session.retry_audio = audio_source
                session.elapsed_seconds = elapsed
            if session.recording is not None:
                try:
                    # Keep the provider traceback out of the recorder owner.
                    session.recording.fail(
                        RuntimeError("Transcription processing failed")
                    )
                except Exception:
                    pass
            self._transition(
                session,
                WorkflowPhase.FAILED,
                status_key=_failure_status(error, "error"),
                can_retry=audio_source is not None,
            )

    def _write_dictation_if_current(
        self, session: _Session, result: str, elapsed: float | None = None
    ) -> None:
        try:
            if not self._claim_publication(session):
                return
        except Exception:
            with self._lock:
                session.publication_finished = True
            self._transition(session, WorkflowPhase.FAILED, status_key="error")
            return
        target = session.target
        usage_context = dict(session.usage_context)

        # Never hold the service lock across statistics or clipboard adapters.
        # The claim above is the linearization point: cancellation before it
        # suppresses both effects; cancellation after it cannot create a
        # duplicate or deadlock behind an external clipboard operation.
        try:
            delivery_started = self._clock.monotonic()
            delivered = False
            try:
                self._clipboard.write_dictation_result(target, result)
                delivered = True
            finally:
                finished = self._clock.monotonic()
                session.timings_ms["delivery_ms"] = (finished - delivery_started) * 1000
                if delivered and session.processing_started is not None:
                    session.timings_ms["stop_to_delivery_ms"] = (
                        finished - session.processing_started
                    ) * 1000
                usage_context["latency_ms"] = safe_timings(session.timings_ms)
                try:
                    self._statistics.record_dictation(
                        usage_context,
                        session.elapsed_seconds if elapsed is None else elapsed,
                        result,
                    )
                except OSError:
                    pass
        except Exception:
            # A terminal result remains visible even when the best-effort
            # clipboard adapter is unavailable during shutdown.
            return
        finally:
            with self._lock:
                session.publication_finished = True
            self._release_terminal_if_requested(session)

    def _cancel_dictation(self, *, retain_audio: bool = False) -> bool:
        with self._lock:
            session = self._session
            if (
                session is None
                or session.kind is not WorkflowKind.DICTATION
                or self._state.phase is not WorkflowPhase.RECORDING
            ):
                return False
            if retain_audio and session.recording is not None:
                session.cancel_capture_pending = True
                session.elapsed_seconds = max(
                    0.0, self._clock.time() - session.started_at
                )
                self._transition(session, WorkflowPhase.CANCELLED)
            else:
                self._session = None
                self._state = WorkflowState()
        if not session.outcome_recorded:
            self._unsuccessful(session, "cancelled")
        if retain_audio and session.recording is not None:
            self._run_recording(
                session.recording, lambda: self._capture_cancelled_audio(session)
            )
            return True
        if session.recording is not None:
            self._run_recording(session.recording, session.recording.cancel)
        self._scheduler.call_soon(lambda: self._deliver_ready())
        return True

    def _capture_cancelled_audio(self, session: _Session) -> None:
        """Stop capture without calling a provider; keep detached bytes for Undo."""
        audio_source = None
        recording = session.recording
        try:
            recording.wait_until_started()
            if self._is_current(session.operation_id):
                stop_capture = getattr(recording, "stop_for_cancel", recording.stop)
                audio_source = stop_capture()
                # Delete the temporary WAV and release the microphone now.
                recording.complete()
        except Exception:
            # Cancellation must remain cancellation, including an empty capture.
            audio_source = None
            recording.cancel()
        finally:
            # READY must not race the worker's final detach: the audio gateway
            # rejects new capture until that ownership barrier is released.
            released = getattr(recording, "when_shutdown_complete", None)

            def callback():
                self._finish_cancel_capture(session, audio_source)

            if callable(released):
                released(callback)
            else:
                callback()

    def _finish_cancel_capture(self, session, audio_source) -> None:
        with self._lock:
            session.cancel_capture_pending = False
            if not self._is_current_locked(session.operation_id):
                return
            if not session.finish_requested:
                session.retry_audio = audio_source
                if (
                    audio_source is not None
                    and audio_source.duration_seconds is not None
                ):
                    session.elapsed_seconds = audio_source.duration_seconds
                self._transition(
                    session, WorkflowPhase.CANCELLED, can_undo=audio_source is not None
                )
                return
            session.retry_audio = None
            self._session = None
            self._state = WorkflowState()
        self._scheduler.call_soon(lambda: self._deliver_ready())

    def _dismiss_microphone_unavailable(self) -> bool:
        with self._lock:
            if self._state.phase is not WorkflowPhase.MICROPHONE_UNAVAILABLE:
                return False
            self._session = None
            self._state = WorkflowState()
        self._scheduler.call_soon(lambda: self._deliver_ready())
        return True

    def _deliver_ready(self) -> None:
        if self.state.phase is not WorkflowPhase.READY:
            return
        for listener in tuple(self._listeners):
            listener(self.state)

    # Rewrite

    def _start_text_action(self, command):
        with self._lock:
            if (
                self._session is not None
                or self._state.phase is not WorkflowPhase.READY
            ):
                return False
        try:
            snapshot = self._provider.snapshot_text_action(command.action_id)
        except Exception as error:
            session = self._new_session(WorkflowKind.REWRITE, target=command.target)
            if session is None:
                return False
            return self._transition(
                session,
                WorkflowPhase.FAILED,
                status_key=_failure_status(error, "rewrite_failed"),
            )
        if snapshot.action.kind == "translation":
            return self._start_translation(
                StartTranslation(command.target),
                snapshot=snapshot,
                choose_language=command.choose_language,
            )
        return self._start_rewrite(StartRewrite(command.target), snapshot=snapshot)

    def _start_rewrite(
        self, command: StartRewrite | None = None, *, snapshot=None
    ) -> bool:
        target = command.target if command is not None else None
        target = target or self._clipboard.capture_target()
        if target is None:
            return False
        session = self._new_session(
            WorkflowKind.REWRITE,
            target=target,
        )
        if session is None:
            return False
        session.text_action = snapshot
        if snapshot is not None:
            session.writing_style = snapshot.config.dictation_writing_style
        self._transition(session, WorkflowPhase.REWRITING)
        self._scheduler.run_in_background(lambda: self._rewrite_worker(session))
        return True

    def _rewrite_worker(self, session: _Session) -> None:
        capture = None
        capture_restored = False
        try:
            if not self._wait_for_alt_release(session):
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            with self._lock:
                if not self._is_current_locked(session.operation_id):
                    return
                target = session.target
            if target is None or not self._clipboard.is_target_current(target):
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            capture = self._clipboard.capture_selection(target)
            if capture is None or not capture.text.strip():
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            if not self._is_current(session.operation_id):
                return
            if not self._target_is_current(session):
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            # Restore outside the service lock.  The capture remains owned by
            # this worker until the call succeeds, so the finally block still
            # returns it when cancellation wins during capture/validation.
            self._clipboard.restore(capture)
            capture_restored = True
            if not self._is_current(session.operation_id):
                return
            provider_result = (
                self._provider.transform_text_action(
                    session.text_action,
                    capture.text,
                    output_language=session.text_action.config.ui.language,
                    cancel=session.cancel_token,
                    **(
                        {"writing_style": session.writing_style}
                        if session.writing_style is not None
                        else {}
                    ),
                )
                if session.text_action is not None
                else self._provider.rewrite(capture.text)
            )
            rewritten = provider_result.text
            if not self._is_current(session.operation_id):
                return
            if self._provider_failed(rewritten):
                self._transition(
                    session, WorkflowPhase.FAILED, status_key="rewrite_failed"
                )
                return
            self._apply_selection_result(
                session,
                capture,
                rewritten,
                copied_status="rewrite_copied",
                provider_id=provider_result.provider_id,
                model=provider_result.model,
                statistic=lambda: self._statistics.record_rewrite(
                    provider_result.provider_id,
                    provider_result.model,
                    capture.text,
                    rewritten,
                ),
            )
        except Exception as error:
            self._transition(
                session,
                WorkflowPhase.FAILED,
                status_key=_failure_status(error, "rewrite_failed"),
            )
        finally:
            if not capture_restored:
                self._restore_selection(capture)

    # Translation

    def _start_translation(
        self,
        command: StartTranslation | None = None,
        *,
        snapshot=None,
        choose_language=False,
    ) -> bool:
        target = command.target if command is not None else None
        target = target or self._clipboard.capture_target()
        if target is None:
            return False
        session = self._new_session(
            WorkflowKind.TRANSLATION,
            target=target,
        )
        if session is None:
            return False
        session.text_action = snapshot
        if snapshot is not None:
            session.writing_style = snapshot.config.dictation_writing_style
        # The state is explicit even though the current presentation keeps this
        # preparation step visually silent until the picker is ready.
        self._transition(session, WorkflowPhase.PREPARING_TRANSLATION)
        self._scheduler.run_in_background(
            lambda: self._prepare_translation(session, choose_language=choose_language)
        )
        return True

    def _prepare_translation(self, session: _Session, *, choose_language=False) -> None:
        capture = None
        capture_restored = False
        try:
            if (
                not self._wait_for_alt_release(session)
                or session.target is None
                or not self._clipboard.is_target_current(session.target)
            ):
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            with self._lock:
                if not self._is_current_locked(session.operation_id):
                    return
                target = session.target
            if target is None or not self._clipboard.is_target_current(target):
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            capture = self._clipboard.capture_selection(target)
            if capture is None or not capture.text.strip():
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            if not self._is_current(session.operation_id):
                return
            if not self._target_is_current(session):
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key=self._selection_failure_key(),
                )
                return
            self._clipboard.restore(capture)
            capture_restored = True
            with self._lock:
                if not self._is_current_locked(session.operation_id):
                    return
                session.selection = capture
            self._transition(session, WorkflowPhase.TRANSLATION_PICKER)
            if session.text_action is not None and not choose_language:
                self._choose_translation_language(
                    session.text_action.config.ui.language
                )
        except Exception as error:
            self._transition(
                session,
                WorkflowPhase.FAILED,
                status_key=_failure_status(error, "translation_failed"),
            )
        finally:
            if not capture_restored:
                self._restore_selection(capture)

    def _choose_translation_language(self, language: str) -> bool:
        with self._lock:
            session = self._session
            if (
                session is None
                or session.kind is not WorkflowKind.TRANSLATION
                or self._state.phase is not WorkflowPhase.TRANSLATION_PICKER
                or not language
            ):
                return False
            session.target_language = language
            target = session.target
        if not self._is_current(session.operation_id):
            return False
        if target is not None:
            try:
                self._clipboard.activate(target)
            except Exception:
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key="translation_failed",
                )
                return False
        if not self._transition(session, WorkflowPhase.TRANSLATING):
            return False
        self._scheduler.run_in_background(lambda: self._translation_worker(session))
        return True

    def _translation_worker(self, session: _Session) -> None:
        try:
            selection = session.selection
            if selection is None:
                raise RuntimeError("Translation selection was not captured")
            provider_result = (
                self._provider.transform_text_action(
                    session.text_action,
                    selection.text,
                    session.target_language,
                    output_language=session.target_language,
                    cancel=session.cancel_token,
                    **(
                        {"writing_style": session.writing_style}
                        if session.writing_style is not None
                        else {}
                    ),
                )
                if session.text_action is not None
                else self._provider.translate(selection.text, session.target_language)
            )
            translated = provider_result.text
            if not self._is_current(session.operation_id):
                return
            if self._provider_failed(translated):
                self._transition(
                    session,
                    WorkflowPhase.FAILED,
                    status_key="translation_failed",
                )
                return
            self._apply_selection_result(
                session,
                selection,
                translated,
                copied_status="translation_copied",
                provider_id=provider_result.provider_id,
                model=provider_result.model,
                statistic=lambda: self._statistics.record_translation(
                    provider_result.provider_id,
                    provider_result.model,
                    selection.text,
                    translated,
                    session.target_language,
                ),
            )
        except Exception as error:
            self._transition(
                session,
                WorkflowPhase.FAILED,
                status_key=_failure_status(error, "translation_failed"),
            )

    def _cancel_translation(self) -> bool:
        with self._lock:
            session = self._session
            if (
                session is None
                or session.kind is not WorkflowKind.TRANSLATION
                or self._state.phase is not WorkflowPhase.TRANSLATION_PICKER
            ):
                return False
            target = session.target
            session.cancel_token.cancel()
            self._session = None
            self._state = WorkflowState()
        if target is not None:
            try:
                self._clipboard.activate(target)
            except Exception:
                pass
        self._scheduler.call_soon(lambda: self._deliver_ready())
        return True

    # Shared selection completion

    def _claim_publication(self, session):
        snapshot = session.text_action or session.dictation_snapshot
        guard = (
            self._provider.publication_guard(snapshot)
            if snapshot is not None
            else nullcontext()
        )
        # Account identity and operation ownership share one acceptance point.
        # No account or workflow lock remains held during clipboard/statistics.
        with guard, self._lock:
            if (
                not self._is_current_locked(session.operation_id)
                or session.publication_claimed
            ):
                return False
            session.publication_claimed = True
            session.publication_finished = False
            return True

    def _apply_selection_result(
        self,
        session: _Session,
        capture: SelectionCapture,
        result: str,
        *,
        copied_status: str,
        statistic: Callable[[], None],
        provider_id: str | None = None,
        model: str | None = None,
    ) -> None:
        # First publish a non-cancellable phase to the view.  Only after its
        # delivery may the worker claim publication and enter external
        # clipboard/statistics code.  Shutdown can still invalidate the
        # operation in this window, in which case the queued worker is a no-op.
        self._transition(
            session,
            WorkflowPhase.PUBLISHING,
            result_text=result,
            source_text=capture.text,
            provider_id=provider_id,
            model=model,
            after_delivery=lambda: self._scheduler.run_in_background(
                lambda: self._publish_selection_result(
                    session,
                    capture,
                    result,
                    copied_status=copied_status,
                    statistic=statistic,
                    provider_id=provider_id,
                    model=model,
                )
            ),
        )

    def _publish_selection_result(
        self,
        session: _Session,
        capture: SelectionCapture,
        result: str,
        *,
        copied_status: str,
        statistic: Callable[[], None],
        provider_id: str | None = None,
        model: str | None = None,
    ) -> None:
        try:
            if not self._claim_publication(session):
                return
        except Exception:
            self._transition(session, WorkflowPhase.FAILED, status_key="rewrite_failed")
            return

        try:
            # Once capture identity has been validated, the clipboard adapter
            # owns the later focus-safe fallback: it pastes only into the
            # original selection, otherwise it leaves the result copied.
            disposition = self._clipboard.apply_result(capture, result)
            try:
                statistic()
            except OSError:
                pass
        except Exception:
            with self._lock:
                session.publication_finished = True
            self._transition(
                session,
                WorkflowPhase.FAILED,
                status_key=(
                    "rewrite_failed"
                    if session.kind is WorkflowKind.REWRITE
                    else "translation_failed"
                ),
                after_delivery=lambda: self._release_terminal_if_requested(session),
            )
            return
        else:
            status_key = {
                SelectionDisposition.COPIED: copied_status,
                SelectionDisposition.PRESERVED: "clipboard_preserved",
            }.get(disposition)
            with self._lock:
                session.publication_finished = True
            self._transition(
                session,
                WorkflowPhase.COMPLETED,
                result_text=result,
                status_key=status_key,
                source_text=capture.text,
                provider_id=provider_id,
                model=model,
                after_delivery=lambda: self._release_terminal_if_requested(session),
            )
        finally:
            with self._lock:
                session.publication_finished = True
