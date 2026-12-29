"""Exercise first dictation with the desktop runtime and isolated OS boundaries."""

from contextlib import ExitStack
from multiprocessing import get_context
import os
import sys
import time
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from clarify.desktop import qml_runtime as qt
from clarify.desktop.dictation_practice import PracticeController, practice_readiness
from clarify.desktop.practice_local_model import (
    LocalModelReadiness,
    installed_model_stamp,
)
from clarify.desktop.qml_bridge import QmlWorkflowBridge
from clarify.desktop.qml_settings import QmlSettingsController
from clarify.desktop.qt_shell import WindowsGlobalHotkeyBackend
from clarify.desktop.recording_shortcut import RecordingShortcut
from clarify_account import AccountService
from local_asr_product import LocalASRProductState
from microphone_controls import MicrophoneInventory, MicrophoneDevice
from provider_registry import PROVIDER_REGISTRY
from provider_types import ModelCatalog, RewriteResult, TranscriptionResult
from tests.support.core_audio import BufferedInput
from tests.support.clipboard import FakeClipboardAdapter
from tests.support.native_hotkeys import _User32
from tests.support.native_shell import FakeNativeEventTarget, FakeWindow
from tests.support.secret_store import MemorySecretStore

PCM = b"\x00\x04\x00\xfc" * 512
SENTENCE = "Send the notes to João."


class FirstDictationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.launch(self.root, MemorySecretStore(), _User32())
        self.assertTrue(self.settings.onboardingRequired)
        self.assertEqual(
            self.bridge.recording_problem, ("recording_setup_incomplete", "onboarding")
        )

    def fake(self, name, value):
        return self.enterContext(patch(name, return_value=value))

    def launch(self, root, keys, user32, devices=None):
        self.root, self.keys, self.user32 = root, keys, user32
        self.enterContext(patch.dict(os.environ, CLARIFY_DATA_DIR=str(root)))
        self.fake("repositories.create_secret_store", keys)
        self.fake("chatgpt_auth.get_chatgpt_session", Mock())
        self.enterContext(patch.object(qt, "DictationCuePlayer"))
        self.enterContext(
            patch(
                "clarify.desktop.qml_settings.sys", Mock(wraps=sys, platform="darwin")
            )
        )
        self.fake("clarify.desktop.macos_keyboard.keyboard_access_allowed", True)
        self.fake("clarify.desktop.macos_clipboard.accessibility_allowed", True)
        self.permission = self.fake(
            "clarify.desktop.macos_microphone_permission.microphone_permission_status",
            "allowed",
        )
        self.enterContext(
            patch.object(qt, "platform", SimpleNamespace(system=lambda: "Darwin"))
        )
        self.stream = Mock(return_value=BufferedInput())
        self.fake(
            "clarify.desktop.qml_runtime._load_sounddevice",
            SimpleNamespace(RawInputStream=self.stream, PortAudioError=OSError),
        )
        self.inventory = Mock()
        self.inventory.snapshot.return_value = (
            devices
            or MicrophoneInventory.from_records(
                [
                    MicrophoneDevice(
                        "usb", "USB microphone", input_channels=1, backend_index=4
                    )
                ],
                default_id="usb",
            )
        )
        self.pack = Mock()
        self.pack.status.return_value = {"state": "installed"}
        self.pack.platform_supported.return_value = True
        self.pack.installed_file_stamp.side_effect = lambda: (
            self.pack.status.return_value["state"]
        )
        self.fake("local_asr_catalog.installer_for", self.pack)
        self.fake("local_asr_catalog.measured_device", "cpu")
        self.enterContext(
            patch.object(PROVIDER_REGISTRY.adapter("local_asr"), "select_backend")
        )
        self.enterContext(
            patch.object(
                PROVIDER_REGISTRY, "discover_models", return_value=ModelCatalog()
            )
        )
        self.clipboard = FakeClipboardAdapter()
        self.paste = Mock(return_value=True)
        self.enterContext(
            patch.object(
                qt,
                "QtClipboardGateway",
                return_value=qt.QtClipboardGateway(
                    platform_name="Windows",
                    adapter=self.clipboard,
                    foreground_window=lambda: 42,
                    executable_for_window=lambda _: "editor.exe",
                    send_ctrl_v=self.paste,
                    restore_delay=0,
                ),
            )
        )
        self.user32.GetAsyncKeyState = Mock(return_value=0)
        self.repos = qt.create_runtime_repositories()
        account = AccountService(
            self.root,
            secrets=self.keys,
            request=Mock(side_effect=AssertionError("Unexpected HTTP")),
        )
        with patch.object(qt, "AccountService", return_value=account):
            runtime = self.runtime = qt.create_real_workflow_runtime(
                qt.QtWorkflowScheduler(), repositories=self.repos
            )
        self.desktop = self.enterContext(ExitStack())
        self.desktop.callback(runtime.shutdown)
        self.audio = runtime.recording_audio
        self.audio.recorder.microphone_inventory_source = self.inventory
        registry = runtime.provider_registry
        registry.cancel = registry.shutdown = Mock()
        registry.transcribe = self.transcribe = Mock(side_effect=self.recognize)
        registry.rewrite = self.rewrite = Mock(
            return_value=RewriteResult(SENTENCE, "openai", "test")
        )
        self.events = FakeNativeEventTarget()
        self.keys_backend = WindowsGlobalHotkeyBackend(
            self.events,
            user32=self.user32,
            settings=account.desktop_text_actions.bindings(),
            message_decoder=lambda _, key: key,
        )
        self.desktop.callback(self.keys_backend.stop)
        self.settings = settings = QmlSettingsController(
            self.repos,
            account_service=account,
            microphone_backend=self.audio.recorder,
            text_action_service=account.desktop_text_actions,
            local_product=Mock(
                state=LocalASRProductState("installed"), busy=False, installer=self.pack
            ),
            hotkey_applier=self.keys_backend.reconfigure,
            hotkey_capture_changed=self.keys_backend.set_capture_active,
        )
        self.desktop.callback(settings.shutdown)
        self.bridge = bridge = QmlWorkflowBridge(
            runtime.workflow_service,
            app_config=self.repos.config.load(),
            dispatch_runner=runtime.scheduler.run_dispatch,
            target_provider=runtime.clipboard.capture_target,
            recording_setup=lambda: runtime.dictation_setup(
                bridge.language, models.ready, lambda _: False
            ),
        )
        self.models = models = LocalModelReadiness(
            runtime.scheduler,
            changed=bridge.refreshRecordingSetup,
            stamp=installed_model_stamp,
        )
        self.desktop.callback(models.close)
        settings.bindRecordingSetup(
            lambda: bridge.recording_problem, bridge.recordingSetupRequested.emit
        )
        settings.saved.connect(bridge.refreshRecordingSetup)
        self.keys_backend.availabilityChanged.connect(settings.setUnavailableHotkeys)
        self.now = 0
        self.shortcut = RecordingShortcut(bridge.handleHotkey, clock=lambda: self.now)
        self.keys_backend.triggered.connect(self.shortcut.handle)
        self.keys_backend.start(FakeWindow())
        bridge.refreshRecordingSetup()
        self.wait(lambda: not settings.microphoneInventoryBusy)

    def wait(self, ready):
        deadline = time.monotonic() + 5
        while not ready() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.002)
        self.assertTrue(
            ready(),
            (
                self.bridge.surface,
                self.bridge.recording_problem,
                self.settings.lastError,
            ),
        )

    def recognize(self, provider, request, connection, cancel):
        with wave.open(str(request.audio_path)) as wav:
            self.assertEqual(wav.readframes(wav.getnframes()), PCM)
        return TranscriptionResult(
            SENTENCE if provider == "local_asr" else "send the notes to joão",
            provider,
            request.model,
        )

    def blocked(self, problem, destination):
        self.bridge.startRecordingFromButton()
        self.assertFalse(self.bridge.handleHotkey("recording_hold_press"))
        self.assertEqual(
            self.settings.recordingSetup, {"message": problem, "page": destination}
        )
        opened = []
        self.bridge.recordingSetupRequested.connect(opened.append)
        self.assertTrue(self.settings.openRecordingSetup())
        self.assertEqual(opened, [destination])
        self.stream.assert_not_called()
        self.assertFalse(self.audio.busy)

    def complete_local(self):
        self.assertTrue(
            self.settings.personalSetupCommand(
                "complete",
                '{"language":"en","speechModelId":"ggml-base","textProvider":"none","textModelId":""}',
            )
        )
        self.wait(lambda: not self.settings.personalSetupState["busy"])

    def setup_local(self, *, skip_practice=True):
        self.complete_local()
        self.assertEqual(self.settings.personalSetupState["error"], "")
        self.wait(lambda: self.bridge.recording_problem is None)

        self.assertTrue(self.settings.onboardingPracticePending)
        self.settings.bindPractice(
            PracticeController(
                self.runtime.practice_workflow,
                language=lambda: self.bridge.language,
                readiness=lambda: practice_readiness(
                    self.settings, lambda: True, lambda: self.bridge.recording_problem
                ),
            )
        )
        self.assertTrue(self.settings.practiceCommand("open"))
        if skip_practice:
            self.assertTrue(self.settings.practiceCommand("done"))

    def test_fresh_profile(self):
        self.blocked("recording_setup_incomplete", "onboarding")
        self.setup_local()
        self.dictate("local_asr")

    def test_missing_key(self):
        self.pack.platform_supported.return_value = False
        self.assertTrue(self.settings.completeOnboarding("cloud-settings", ""))
        for provider, problem in (
            ("gemini", "recording_speech_key"),
            ("openai", "recording_rewrite_key"),
        ):
            self.blocked(problem, f"services:{provider}")
            self.assertTrue(self.settings.selectProvider(provider))
            self.settings.setProviderApiKey(f"fixture-{provider}")
            self.assertFalse(self.settings.providerHasApiKey)
            self.assertTrue(self.settings.validateProvider())
            self.wait(lambda: not self.settings.providerBusy)
            self.assertTrue(self.settings.providerHasApiKey)
        self.restart("gemini")

    def test_missing_model(self):
        self.pack.status.return_value = {"state": "not_installed"}
        self.complete_local()
        self.assertIn("Install", self.settings.personalSetupState["error"])
        self.assertTrue(self.settings.onboardingRequired)
        self.pack.status.return_value = {"state": "installed"}
        self.setup_local()
        self.pack.status.return_value = {"state": "not_installed"}
        self.models.refresh_if_changed()
        self.wait(
            lambda: self.bridge.recording_problem != ("recording_speech_checking", "")
        )
        self.blocked("recording_speech_install", "services")
        self.pack.status.return_value = {"state": "installed"}
        self.models.refresh_if_changed()
        self.wait(lambda: self.bridge.recording_problem is None)
        self.restart()

    def test_shortcut_conflict(self):
        self.setup_local()
        self.user32.fail_keys.add(ord("L"))
        self.assertTrue(self.settings.beginHotkeyCapture("recording_hotkey"))
        self.assertTrue(self.settings.cancelHotkeyCapture())
        self.assertEqual(self.settings.hotkeyUnavailable, ["Alt+L"])
        self.assertTrue(
            self.settings.savePreference("setHotkey", ["recording_hotkey", "Ctrl+B"])
        )
        self.assertEqual(self.settings.hotkeyUnavailable, [])
        # On relaunch another app also owns the show/hide shortcut. Recording must still work.
        self.user32.fail_keys.add(ord("R"))
        self.restart()

    def test_denied_permission(self):
        self.permission.return_value = "settings"
        self.setup_local(skip_practice=False)
        self.assertEqual(self.settings.practiceState["blocked"], "practice_permissions")
        self.settings.practiceCommand("start")
        self.assertEqual(self.settings.practiceState["phase"], "ready")
        self.assertFalse(self.audio.busy)
        with patch.object(
            self.settings, "_open_privacy_settings", return_value=True
        ) as open_pane:
            self.assertTrue(self.settings.dictationPermissionCommand("microphone"))
            open_pane.assert_called_once_with("Privacy_Microphone")
        self.stream.assert_not_called()
        self.permission.return_value = "allowed"
        self.assertTrue(self.settings.onboardingPracticePending)
        self.assertEqual(self.settings.practiceState["blocked"], "")
        self.assertTrue(self.settings.practiceCommand("done"))
        self.restart()

    def test_disconnected_microphone(self):
        self.setup_local()
        self.assertTrue(self.settings.selectQuickMicrophone("usb"))
        self.inventory.snapshot.return_value = MicrophoneInventory.from_records(
            [], default_id=None
        )
        self.assertTrue(self.settings.refreshMicrophones())
        self.wait(lambda: not self.settings.microphoneInventoryBusy)
        self.assertEqual(self.settings.microphoneStatusKind, "error")
        self.bridge.startRecordingFromButton()
        self.wait(
            lambda: self.bridge.failureSetupPage == "dictation" and not self.audio.busy
        )
        self.stream.assert_not_called()
        self.inventory.snapshot.return_value = MicrophoneInventory.from_records(
            [
                MicrophoneDevice(
                    "builtin", "Built-in", input_channels=1, backend_index=2
                )
            ],
            default_id="builtin",
        )
        self.assertTrue(self.settings.refreshMicrophones())
        self.wait(lambda: not self.settings.microphoneInventoryBusy)
        self.assertEqual(self.settings.microphoneStatusKind, "warning")
        self.assertTrue(self.settings.selectQuickMicrophone(""))
        self.restart()

    def restart(self, provider="local_asr"):
        self.transcribe.assert_not_called()
        self.rewrite.assert_not_called()
        self.assertFalse(self.clipboard.writes)
        self.assertFalse(self.repos.usage_stats.load_events())
        self.desktop.close()
        self.assertFalse(self.user32.registered)
        process = get_context("spawn").Process(
            target=_reopen,
            args=(
                self.root,
                self.keys,
                self.user32.fail_keys,
                self.inventory.snapshot.return_value,
                provider,
            ),
        )
        process.start()
        self.addCleanup(process.close)
        process.join(20)
        if process.is_alive():
            process.kill()
            process.join()
            self.fail("Desktop did not exit after dictation")
        self.assertEqual(process.exitcode, 0)
        self.assertEqual(len(self.repos.usage_stats.load_events()), 1)

    def dictate(self, provider):
        self.wait(lambda: self.bridge.recording_problem is None)
        self.assertFalse(self.settings.onboardingRequired)
        self.assertFalse(self.settings.onboardingPracticePending)
        self.assertEqual(
            self.settings.hotkeyUnavailable,
            ["Alt+R"] if ord("R") in self.user32.fail_keys else [],
        )
        self.assertEqual(self.settings.quickMicrophoneId, "")
        key = "B" if ord("L") in self.user32.fail_keys else "L"
        self.assertIn((0x5101, ord(key)), self.user32.registered)
        self.user32.GetAsyncKeyState.side_effect = lambda code: (
            0 if code == 0x1B else 0x8000
        )
        self.events.installed[-1].nativeEventFilter(b"windows_generic_MSG", 0x5101)
        self.wait(lambda: self.stream.called and self.bridge.recording)
        self.assertIsNone(self.stream.call_args.kwargs.get("device"))
        self.stream.return_value.feed(PCM)
        self.wait(lambda: self.audio.recorder.capture_active)
        self.now += 1
        self.user32.GetAsyncKeyState.side_effect = None
        self.wait(
            lambda: not self.audio.busy and bool(self.repos.usage_stats.load_events())
        )
        self.transcribe.assert_called_once()
        actual, request, connection, _ = self.transcribe.call_args.args
        self.assertEqual(actual, provider)
        self.assertEqual(
            request.model, self.repos.config.load().workflow("transcription").model_id
        )
        if provider == "local_asr":
            self.assertEqual(request.model, "ggml-base")
            self.rewrite.assert_not_called()
        else:
            self.assertEqual(connection.api_key, "fixture-gemini")
            self.rewrite.assert_called_once()
            self.assertEqual(self.rewrite.call_args.args[0], "openai")
            self.assertEqual(self.rewrite.call_args.args[2].api_key, "fixture-openai")
        self.assertEqual(self.clipboard.writes, [SENTENCE])
        self.paste.assert_called_once_with(SENTENCE)
        self.assertEqual(self.clipboard.text(), "previous")
        (event,) = self.repos.usage_stats.load_events()
        self.assertEqual(event["type"], "recording")
        self.assertEqual(event["models"][0]["provider"], provider)
        self.assertEqual(event["word_count"], len(SENTENCE.split()))
        self.assertFalse(Path(request.audio_path).exists())


def _reopen(root, keys, busy, devices, provider):
    # A new interpreter gets only the profile, fake key store and OS conditions.
    case = FirstDictationTests()
    case.setUpClass()
    try:
        case.launch(root, keys, _User32(busy), devices)
        case.dictate(provider)
    finally:
        case.doCleanups()
