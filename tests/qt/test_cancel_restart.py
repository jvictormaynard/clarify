"""Exercise ESC/next shortcut with the real Qt owner, scheduler and bridge."""

import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
from clarify.desktop.qml_bridge import QmlWorkflowBridge
from clarify.desktop.qml_runtime import (
    QtRecordingSession,
    QtRecordingAudioGateway,
    QtWorkflowScheduler,
)
from workflows import WorkflowService, WorkflowPhase, SelectionTarget
from tests.support.workflows import FakeProvider, FakeClock
from tests.support.recording import Config, Clipboard, Statistics


class Recorder:
    sox = "test-sox"

    def start(self, path, cancel_event):
        path.write_bytes(b"a" * 1600)

    def stop(self):
        pass

    def cancel(self):
        pass


class CancelRestartTests(unittest.TestCase):
    def test_immediate_stop_waits_for_capture_and_worker_detach_before_restart(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor

        recorder = Recorder()
        recorder.stop = Mock()
        entered, release = threading.Event(), threading.Event()

        def before_recording(_cancel):
            entered.set()
            self.assertTrue(release.wait(2))

        audio = QtRecordingAudioGateway(recorder)
        session = audio.create_session()
        session.before_recording = before_recording
        with ThreadPoolExecutor(2) as workers:
            startup = workers.submit(session.start)
            try:
                self.assertTrue(entered.wait(1))
                stopping = workers.submit(session.stop)
                session.attach_worker(stopping)
                recorder.stop.assert_not_called()
            finally:
                release.set()
            startup.result()
            self.assertEqual(stopping.result().audio_bytes, b"a" * 1600)
            session.complete()
            self.assertIsNone(audio.create_session())
            session.detach_worker(stopping)
            replacement = audio.create_session()
            self.assertIsNotNone(replacement)
            replacement.cancel()

    def test_account_change_blocks_new_capture_before_it_allocates_audio(self):
        account = SimpleNamespace(busy=True)
        gateway = QtRecordingAudioGateway(Recorder(), SimpleNamespace(account=account))
        with patch("clarify.desktop.qml_runtime.QtRecordingSession") as session:
            self.assertIsNone(gateway.create_session())
            session.assert_not_called()
            account.busy = False
            self.assertIs(gateway.create_session(), session.return_value)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, predicate, timeout=2):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.002)
        self.assertTrue(predicate(), "Lifecycle did not settle")

    def test_cancel_snapshot_does_not_finish_stream_and_undo_token_is_live(self):
        with (
            TemporaryDirectory() as directory,
            patch(
                "clarify.desktop.qml_runtime._data_directory",
                return_value=Path(directory),
            ),
        ):
            session = QtRecordingSession(Recorder())
            session.start()
            old_token = session.provider_cancel_token
            stream = Mock()
            stream.finish.side_effect = AssertionError(
                "ESC must not finalize inference"
            )
            session.local_stream = stream
            snapshot = session.stop_for_cancel()
            session.complete()
            stream.finish.assert_not_called()
            stream.cancel.assert_called()
            self.assertTrue(old_token.cancelled)
            self.assertFalse(snapshot.cancel_token.cancelled)
            self.assertEqual(snapshot.audio_bytes, b"a" * 1600)
            self.assertIsNone(snapshot.pretranscribed)
            self.assertFalse(session.audio_path.exists())

    def test_failed_live_finish_keeps_snapshot_for_full_decode_and_retry(self):
        with (
            TemporaryDirectory() as directory,
            patch(
                "clarify.desktop.qml_runtime._data_directory",
                return_value=Path(directory),
            ),
        ):
            session = QtRecordingSession(Recorder())
            session.start()
            stream = Mock()
            stream.finish.side_effect = RuntimeError("finalization timed out")
            stream.worker.is_alive.return_value = False
            session.local_stream = stream
            snapshot = session.stop()
            stream.cancel.assert_called()
            self.assertEqual(snapshot.audio_bytes, b"a" * 1600)
            self.assertIsNone(snapshot.pretranscribed)
            session.fail(RuntimeError("Transcription processing failed"))

    def test_cancel_during_live_finish_is_not_treated_as_a_live_failure(self):
        from workflows import CancellationToken

        with (
            TemporaryDirectory() as directory,
            patch(
                "clarify.desktop.qml_runtime._data_directory",
                return_value=Path(directory),
            ),
        ):
            session = QtRecordingSession(Recorder())
            session.start()

            def cancel_for_undo(_audio):
                # stop_for_cancel cancels this request and installs a new token.
                session.provider_cancel_token.cancel()
                session.provider_cancel_token = CancellationToken()
                raise RuntimeError("Capture recognition was cancelled")

            stream = Mock()
            stream.finish.side_effect = cancel_for_undo
            session.local_stream = stream
            with self.assertRaises(RuntimeError):
                session.stop()
            stream.worker.join.assert_not_called()
            session.cancel()

    def test_next_hotkey_waits_for_owner_then_starts_without_second_press(self):
        with (
            TemporaryDirectory() as directory,
            patch(
                "clarify.desktop.qml_runtime._data_directory",
                return_value=Path(directory),
            ),
        ):
            scheduler = QtWorkflowScheduler()
            audio = QtRecordingAudioGateway(Recorder())
            service = WorkflowService(
                FakeProvider(),
                audio,
                Clipboard(),
                Config(),
                Statistics(),
                scheduler,
                FakeClock(),
            )
            bridge = QmlWorkflowBridge(
                service,
                dispatch_runner=scheduler.run_dispatch,
                target_provider=lambda: SelectionTarget(1),
            )
            try:
                self.assertTrue(bridge.handleHotkey("recording_hotkey"))
                self.wait(
                    lambda: bridge.recording and audio._active.start_finished.is_set()
                )
                old = audio._active
                # Deterministically hold the release barrier beyond the cancel
                # worker. Previously READY consumed the queued shortcut here,
                # while create_session returned None: no second state followed.
                held_worker = object()
                old.attach_worker(held_worker)
                self.assertTrue(bridge.handleHotkey("escape"))
                self.wait(lambda: bridge.cancellationVisible)
                self.wait(lambda: old._terminal and len(old._workers) == 1)
                self.assertTrue(bridge.handleHotkey("recording_hotkey"))
                self.assertTrue(bridge.transitionPending)
                self.assertTrue(scheduler.wait_for_dispatches(1))
                self.assertEqual(service.state.phase, WorkflowPhase.CANCELLED)
                old.detach_worker(held_worker)
                self.wait(lambda: bridge.recording and audio._active is not old)
                self.assertFalse(bridge.transitionPending)
                # An expired timer belonging to the old pill cannot kill capture.
                bridge.dismissFeedback(service.state.operation_id - 1)
                self.assertTrue(bridge.recording)
            finally:
                service.cancel_active()
                audio.wait_for_shutdown(2)
                scheduler.wait_for_dispatches(2)
                self.app.processEvents()

    def test_cancel_undo_reuses_audio_without_new_capture(self):
        with (
            TemporaryDirectory() as directory,
            patch(
                "clarify.desktop.qml_runtime._data_directory",
                return_value=Path(directory),
            ),
        ):
            scheduler = QtWorkflowScheduler()
            audio = QtRecordingAudioGateway(Recorder())
            provider = FakeProvider()
            service = WorkflowService(
                provider,
                audio,
                Clipboard(),
                Config(),
                Statistics(),
                scheduler,
                FakeClock(),
            )
            bridge = QmlWorkflowBridge(
                service,
                dispatch_runner=scheduler.run_dispatch,
                target_provider=lambda: SelectionTarget(1),
            )
            try:
                bridge.handleHotkey("recording_hotkey")
                self.wait(
                    lambda: bridge.recording and audio._active.start_finished.is_set()
                )
                owner = audio._active
                bridge.handleHotkey("escape")
                self.wait(lambda: bridge.canUndoCancellation)
                self.assertTrue(bridge.undoCancellation())
                self.wait(lambda: service.state.phase == WorkflowPhase.COMPLETED)
                self.assertIs(audio._active, owner)
                self.assertEqual(
                    provider.transcription_request[0].audio_bytes, b"a" * 1600
                )
                self.assertFalse(
                    provider.transcription_request[0].cancel_token.cancelled
                )
            finally:
                service.cancel_active()
                audio.wait_for_shutdown(2)
                scheduler.wait_for_dispatches(2)
                self.app.processEvents()

    def test_hotkey_immediately_after_escape_is_not_a_stop_command(self):
        from tests.support.workflow_bridge import DeterministicWorkflowService
        from workflows import CancelDictation, WorkflowState

        service = DeterministicWorkflowService()
        service.publish(WorkflowState(phase=WorkflowPhase.RECORDING, operation_id=1))
        queued = []
        bridge = QmlWorkflowBridge(service, dispatch_runner=queued.append)
        self.assertTrue(bridge.handleHotkey("escape"))
        self.assertTrue(bridge.handleHotkey("recording_hotkey"))
        self.assertEqual(len(queued), 1, "New hotkey must not dispatch StopDictation")
        queued.pop(0)()
        self.assertIsInstance(service.commands[0], CancelDictation)
        self.assertEqual(len(queued), 1, "New recording must run when READY arrives")
        queued.pop(0)()
        self.assertTrue(bridge.recording)

    def test_repeated_cancel_and_other_shortcuts_do_not_need_dismiss(self):
        from tests.support.workflows import FakeClipboard, FakeStatistics

        with (
            TemporaryDirectory() as directory,
            patch(
                "clarify.desktop.qml_runtime._data_directory",
                return_value=Path(directory),
            ),
        ):
            scheduler = QtWorkflowScheduler()
            audio = QtRecordingAudioGateway(Recorder())
            clipboard = FakeClipboard()
            service = WorkflowService(
                FakeProvider(),
                audio,
                clipboard,
                Config(),
                FakeStatistics(),
                scheduler,
                FakeClock(),
            )
            bridge = QmlWorkflowBridge(
                service,
                dispatch_runner=scheduler.run_dispatch,
                target_provider=clipboard.capture_target,
            )
            try:
                for _ in range(10):
                    self.assertTrue(bridge.handleHotkey("recording_hotkey"))
                    self.wait(
                        lambda: (
                            bridge.recording and audio._active.start_finished.is_set()
                        )
                    )
                    self.assertTrue(bridge.handleHotkey("escape"))
                    self.wait(lambda: bridge.canUndoCancellation)
                self.assertTrue(bridge.handleHotkey("rewrite_hotkey"))
                self.wait(lambda: bridge._state.phase == WorkflowPhase.COMPLETED)
                self.assertTrue(bridge.handleHotkey("recording_hotkey"))
                self.wait(
                    lambda: bridge.recording and audio._active.start_finished.is_set()
                )
                bridge.handleHotkey("escape")
                self.wait(lambda: bridge.canUndoCancellation)
                self.assertTrue(bridge.handleHotkey("translation_hotkey"))
                self.wait(
                    lambda: service.state.phase == WorkflowPhase.TRANSLATION_PICKER
                )
            finally:
                service.cancel_active()
                audio.wait_for_shutdown(2)
                scheduler.wait_for_dispatches(2)
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
