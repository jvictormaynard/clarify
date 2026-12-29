"""Recording input ownership and delayed shortcut release regression tests."""

import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from clarify.desktop.qml_bridge import QmlWorkflowBridge
from clarify.desktop.qt_shell import WindowsGlobalHotkeyBackend
from clarify.desktop.recording_shortcut import RecordingShortcut
from workflows import (
    CancelDictation,
    DismissMicrophoneUnavailable,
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
        self.now = 0.0
        self.shortcut = RecordingShortcut(
            self.bridge.handleHotkey, clock=lambda: self.now
        )
        self.addCleanup(self.shortcut.reset)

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

    def test_double_tap_keeps_the_same_start_and_third_press_stops_it(self):
        locked = []
        self.shortcut.locked.connect(lambda: locked.append(self.now))
        self.shortcut.handle("recording_hold_press")
        self.now = 0.1
        self.shortcut.handle("recording_hold_release")
        self.now = 0.3
        self.shortcut.handle("recording_hold_press")
        self.shortcut.handle("recording_hold_release")

        self.assertEqual(locked, [0.3])
        self.assertEqual(len(self.queue), 1)
        self.queue.pop(0)()
        self.service.publish(WorkflowPhase.RECORDING)
        self.assertTrue(self.bridge.showRecordingStop)
        self.assertEqual(self.queue, [])

        self.now = 1.0
        self.shortcut.handle("recording_hold_press")
        self.shortcut.handle("recording_hold_release")
        self.assertEqual(locked, [0.3])
        self.assertEqual(len(self.queue), 1)
        self.queue.pop(0)()
        self.assertEqual(
            [type(command) for command in self.service.commands],
            [StartDictation, StopDictation],
        )

    def test_modifier_debounce_does_not_shorten_double_tap_window(self):
        self.shortcut.handle("recording_shortcut_modifier_down")
        self.now = 0.1
        self.shortcut.handle("recording_shortcut_tap")
        self.now = 0.45
        self.shortcut.handle("recording_shortcut_modifier_down")
        self.now = 0.5
        self.shortcut.expire()
        self.now = 0.65
        self.shortcut.handle("recording_hold_press")
        self.shortcut.handle("recording_hold_release")

        self.assertEqual(len(self.queue), 1)
        self.queue.pop(0)()
        self.service.publish(WorkflowPhase.RECORDING)
        self.assertTrue(self.bridge.showRecordingStop)
        self.assertEqual(self.queue, [])

    def test_new_dictation_retries_after_microphone_loss(self):
        for start in (
            self.bridge.startRecordingFromButton,
            lambda: self.bridge.handleHotkey("recording_hotkey"),
            lambda: self.shortcut.handle("recording_hold_press"),
        ):
            with self.subTest(start=start):
                self.service.publish(WorkflowPhase.MICROPHONE_UNAVAILABLE)
                start()
                self.assertEqual(len(self.queue), 1)
                self.queue.pop(0)()
                self.assertIsInstance(
                    self.service.commands[-1], DismissMicrophoneUnavailable
                )
                self.service.publish(WorkflowPhase.READY)
                self.queue.pop(0)()
                self.assertIsInstance(self.service.commands[-1], StartDictation)

    def test_rejected_shortcut_start_leaves_the_next_hold_available(self):
        self.service.publish(WorkflowPhase.MICROPHONE_UNAVAILABLE)
        self.shortcut.handle("recording_hold_press")
        self.queue.pop(0)()
        self.assertIsInstance(self.service.commands[-1], DismissMicrophoneUnavailable)
        self.now = 1.0
        self.shortcut.handle("recording_hold_release")
        self.service.publish(WorkflowPhase.READY)
        self.assertEqual(self.queue, [])
        self.shortcut.handle("recording_hold_press")
        self.assertEqual(len(self.queue), 1)
        with patch.object(self.service, "dispatch", return_value=False):
            self.queue.pop(0)()
        self.shortcut.reset()
        self.shortcut.handle("recording_hold_press")
        self.assertEqual(len(self.queue), 1)

    def test_single_short_tap_discards_capture_even_during_startup(self):
        self.shortcut.handle("recording_hold_press")
        self.now = 0.1
        self.shortcut.handle("recording_hold_release")
        self.now = 0.5
        self.shortcut.expire()
        self.queue.pop(0)()
        self.service.publish(WorkflowPhase.RECORDING)
        self.queue.pop(0)()
        self.assertEqual(self.service.commands[-1], CancelDictation(retain_audio=False))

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
        self.shortcut.handle("recording_hold_press")
        self.shortcut.handle("recording_hold_press")
        self.bridge.startRecordingFromButton()
        self.assertEqual(len(self.queue), 1)
        self.now = 0.5
        self.shortcut.handle("recording_hold_release")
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
