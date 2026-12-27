"""Worker results reach Qt without periodic queue checks."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication

from clarify.desktop.computer_webrtc import ComputerWebRTC
from clarify.desktop.qml_bridge import QmlWorkflowBridge
from clarify.desktop.qml_computer import QmlComputerController
from clarify.desktop.qml_electron import ElectronDesktopProcess
from clarify.desktop.qml_settings import QmlSettingsController
from clarify_account import AccountService
from local_asr_product import LocalASRProductState
from microphone_controls import MicrophoneInventory
from tests.support.settings import MemorySecretStore, _repositories
from workflows import WorkflowState


class QtNotificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        blocked = Mock(side_effect=AssertionError("Unexpected external call"))
        self.enterContext(patch("local_asr_catalog.devices", return_value=[]))
        self.enterContext(
            patch.object(QmlSettingsController, "_read_input_monitoring_permission")
        )
        self.settings = QmlSettingsController(
            _repositories(str(root)),
            account_service=AccountService(
                root, request=blocked, secrets=MemorySecretStore()
            ),
            local_product=Mock(state=LocalASRProductState("missing"), busy=False),
            microphone_inventory_source=Mock(
                snapshot=Mock(return_value=MicrophoneInventory.unavailable("test"))
            ),
        )
        self.addCleanup(self.settings.shutdown)
        self.settings._local_inventory_thread.join(2)
        self.settings._microphone_inventory_thread.join(2)
        self.computer = QmlComputerController(
            root / "host.sqlite3", blocked, system_name=lambda: "Fixture"
        )
        self.addCleanup(self.computer.shutdown)
        bridge = QmlWorkflowBridge(
            SimpleNamespace(state=WorkflowState(), subscribe=Mock())
        )
        self.shell = ElectronDesktopProcess(
            self.settings, bridge, QObject(), blocked, self.app
        )
        self.addCleanup(self.shell.shutdown)
        self.shell._flush = Mock()
        self.sent = []
        self.shell._send = self.sent.append
        self.remote = self.computer.webrtc = ComputerWebRTC(None)

    def deliver(self):
        # A timer cannot make these assertions pass, even on a slow machine.
        self.app.sendPostedEvents(None, QEvent.Type.MetaCall)

    def test_only_the_computer_health_check_repeats_while_idle(self):
        self.settings.bindComputer(self.computer)
        self.computer.initialize()
        intervals = [
            timer.interval()
            for owner in (self.shell, self.computer, self.settings)
            for timer in owner.findChildren(QTimer)
            if timer.isActive() and not timer.isSingleShot()
        ]
        self.assertEqual(intervals, [1000])

    def test_worker_results_are_queued_on_the_gui_thread(self):
        self.computer.initialize()
        self.computer._worker.submit(lambda: None).result(timeout=2)
        deliveries = []
        self.computer.changed.connect(lambda: deliveries.append(threading.get_ident()))
        self.settings.microphoneChanged.connect(
            lambda: deliveries.append(threading.get_ident())
        )
        self.assertTrue(self.settings.microphoneInventoryBusy)
        self.assertTrue(self.computer.snapshot()["busy"])
        self.deliver()
        self.assertEqual(deliveries, [threading.get_ident()] * 2)
        self.assertFalse(self.settings.microphoneInventoryBusy)
        self.assertEqual(self.computer.snapshot()["computerName"], "Fixture")

    def submit(self, number):
        self.remote.submit({"requestID": number, "kind": "dispatch", "value": {}})

    def test_worker_burst_after_ready_needs_one_drain_on_the_gui_thread(self):
        self.shell._receive({"event": "ready"})
        self.settings.bindComputer(self.computer)
        self.sent.clear()
        with (
            patch.object(self.remote, "drain", wraps=self.remote.drain) as drain,
            ThreadPoolExecutor(1) as worker,
        ):
            list(worker.map(self.submit, range(20)))
            drain.assert_not_called()
            self.deliver()
            drain.assert_called_once_with()
        self.assertEqual([m["requestID"] for m in self.sent], list(range(20)))

    def test_late_binding_and_restart_deliver_each_queued_reply_once(self):
        self.submit(0)
        self.settings.bindComputer(self.computer)
        self.submit(1)
        self.deliver()
        self.assertEqual(self.sent, [])
        self.shell._receive({"event": "ready"})
        self.deliver()
        self.assertEqual(
            [m["requestID"] for m in self.sent if "requestID" in m], [0, 1]
        )
        self.sent.clear()
        self.shell._failed(None)
        self.shell.restart_timer.stop()
        self.deliver()
        self.assertEqual(self.sent, [])
        self.shell._recovering = False
        self.shell._receive({"event": "ready"})
        self.deliver()
        self.assertEqual(
            [m for m in self.sent if "config" in m],
            [{"event": "computer-webrtc-config", "config": None}],
        )
        self.submit(2)
        self.shell.shutdown()
        self.sent.clear()
        self.submit(3)
        self.deliver()
        self.assertEqual(self.sent, [])
