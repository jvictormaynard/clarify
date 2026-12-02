"""Recording input ownership and delayed shortcut release regression tests."""

import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from clarify.desktop.qml_bridge import QmlWorkflowBridge
from clarify.desktop.qt_shell import WindowsGlobalHotkeyBackend
from workflows import (
    CancelDictation,
    WorkflowPhase,
    StartDictation,
    StopDictation,
)


from tests.support.recording_controls import (
    Service,
)


class RecordingControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.service = Service()
        self.queue = []
        self.problem = None
        self.bridge = QmlWorkflowBridge(
            self.service,
            dispatch_runner=self.queue.append,
            recording_setup=lambda: (self.problem, None),
        )

    def test_setup_block_stops_button_toggle_and_hold_before_dispatch(self):
        self.problem = ("recording_speech_install", "services")
        for start in (
            self.bridge.startRecordingFromButton,
            lambda: self.bridge.handleHotkey("recording_hotkey"),
            lambda: self.bridge.handleHotkey("recording_hold_press"),
        ):
            with self.subTest(start=start):
                start()
                self.assertEqual(self.bridge.recordingSetupMessage, self.problem[0])
                self.assertTrue(self.bridge.feedbackVisible)
                self.assertEqual(self.queue, [])
                self.bridge.handleHotkey("recording_hold_release")

        pages = []
        self.bridge.recordingSetupRequested.connect(pages.append)
        self.bridge.openRecordingSetup(self.bridge.feedbackOperationId)
        self.assertEqual(pages, ["services"])
        self.assertFalse(self.bridge.feedbackVisible)
        self.problem = None
        self.bridge.refreshRecordingSetup()
        self.assertEqual(self.bridge.recordingSetupMessage, "")
        self.bridge.handleHotkey("recording_hold_press")
        self.queue.pop(0)()
        self.assertIsInstance(self.service.commands[-1], StartDictation)

    def test_setup_change_blocks_a_queued_recording(self):
        self.bridge.handleHotkey("recording_hold_press")
        self.problem = ("recording_rewrite_model", "refinement")
        self.bridge.refreshRecordingSetup()
        self.queue.pop(0)()
        self.assertEqual(self.service.commands, [])
        self.assertTrue(self.bridge.feedbackVisible)
        self.assertEqual(self.bridge.feedbackTitle, "recording_rewrite_model")
        self.bridge.handleHotkey("recording_hold_release")
        self.assertEqual(self.queue, [])

    def test_mouse_start_has_stop_and_release_does_not_stop_it(self):
        self.bridge.startRecordingFromButton()
        self.queue.pop(0)()
        self.assertIsInstance(self.service.commands[-1], StartDictation)
        self.service.publish(WorkflowPhase.RECORDING)
        self.assertTrue(self.bridge.showRecordingStop)
        self.bridge.handleHotkey("recording_hold_release")
        self.assertEqual(self.queue, [])
        self.bridge.stopRecording()
        self.bridge.stopRecording()
        self.assertEqual(len(self.queue), 1)
        self.queue.pop(0)()
        self.assertIsInstance(self.service.commands[-1], StopDictation)

    def test_release_before_recording_notification_stops_once(self):
        self.bridge.handleHotkey("recording_hold_press")
        self.bridge.handleHotkey("recording_hold_press")
        self.assertEqual(len(self.queue), 1)
        self.bridge.handleHotkey("recording_hold_release")
        self.queue.pop(0)()
        self.service.publish(WorkflowPhase.RECORDING)
        self.assertFalse(self.bridge.showRecordingStop)
        self.assertEqual(len(self.queue), 1)
        self.queue.pop(0)()
        self.assertIsInstance(self.service.commands[-1], StopDictation)

    def test_cancel_invalidates_hold_release(self):
        self.bridge.handleHotkey("recording_hold_press")
        self.queue.pop(0)()
        self.service.publish(WorkflowPhase.RECORDING)
        self.bridge.cancelRecording()
        self.queue.clear()
        self.service.publish(WorkflowPhase.READY)
        self.bridge.startRecordingFromButton()
        self.queue.pop(0)()
        self.service.publish(WorkflowPhase.RECORDING)
        self.bridge.handleHotkey("recording_hold_release")
        self.assertEqual(self.queue, [])

    def test_native_modifier_release_emits_one_release(self):
        backend = WindowsGlobalHotkeyBackend(self.app)
        backend._user32 = object()
        events = []
        backend.triggered.connect(events.append)
        with patch(
            "clarify.desktop.qt_shell.physical_key_down",
            side_effect=lambda api, key: key != 0x1B,
        ):
            backend._begin_hold((65, 18))
            backend._begin_hold((65, 18))
        with patch(
            "clarify.desktop.qt_shell.physical_key_down",
            side_effect=[False, True, False],
        ):
            backend._check_hold_release()
        backend._check_hold_release()
        self.assertEqual(events, ["recording_hold_press", "recording_hold_release"])
        self.assertFalse(backend._release_timer.isActive())

    def test_escape_with_held_modifiers_cancels_once_before_release(self):
        backend = WindowsGlobalHotkeyBackend(self.app)
        backend._user32 = object()
        events = []
        backend.triggered.connect(events.append)
        with patch(
            "clarify.desktop.qt_shell.physical_key_down",
            side_effect=lambda api, key: key != 0x1B,
        ):
            backend._begin_hold((65, 18))
        with patch("clarify.desktop.qt_shell.physical_key_down", return_value=True):
            backend._check_hold_release()
            backend._check_hold_release()
        with patch("clarify.desktop.qt_shell.physical_key_down", return_value=False):
            backend._check_hold_release()
        self.assertEqual(
            events, ["recording_hold_press", "escape", "recording_hold_release"]
        )

    def test_escape_during_startup_wins_over_release(self):
        self.bridge.handleHotkey("recording_hold_press")
        self.bridge.handleHotkey("escape")
        self.bridge.handleHotkey("recording_hold_release")
        self.queue.pop(0)()
        self.service.publish(WorkflowPhase.RECORDING)
        self.queue.pop(0)()
        self.assertIsInstance(self.service.commands[-1], CancelDictation)
        self.assertFalse(
            any(isinstance(command, StopDictation) for command in self.service.commands)
        )
