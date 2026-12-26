"""The renderer, the Electron allowlist and the Python host accept the same calls."""

import json
from pathlib import Path
import re
import unittest

from clarify.desktop.qml_electron import WORKFLOW_METHODS
from clarify.desktop.qml_web_settings import METHODS

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
# The host answers these itself, before the generic method tables.
HOST_WORKFLOW = {
    "refreshMicrophones",
    "selectQuickMicrophone",
    "installUpdate",
    "quit",
    "toggleWindow",
}
HOST_SETTINGS = {
    "snapshot",
    "poll",
    "getDiagnostics",
    "getComputerPairing",
    "beginRecordingPlayback",
    "endRecordingPlayback",
    "recordingRecoveryAudio",
    "recordingRecovery",
    "getHistoryPage",
    "getHistoryTextPart",
    "copyHistoryText",
    "exportHistory",
    "historyCorrection",
}


def _names(pattern, text):
    match = re.search(pattern, text, re.S)
    assert match, pattern
    return set(re.findall(r"'(\w+)'", match.group(1)))


class ElectronBridgeMethodsTests(unittest.TestCase):
    def test_every_pill_call_reaches_python(self):
        pill = _names(
            r"type Method = (.*?);", (DESKTOP / "src/pill.tsx").read_text("utf-8")
        )
        electron = _names(
            r"workflowMethods = new Set\(\[(.*?)\]\)",
            (DESKTOP / "electron/bridge.cjs").read_text("utf-8"),
        )
        self.assertEqual(pill - electron, set())
        self.assertEqual(electron - set(WORKFLOW_METHODS) - HOST_WORKFLOW, set())

    def test_every_settings_call_reaches_python(self):
        allowed = set(
            json.loads((DESKTOP / "electron/settings-methods.json").read_text("utf-8"))
        )
        source = (DESKTOP / "src/settings/bridge.ts").read_text("utf-8")
        invoked = set(re.findall(r'method: "(\w+)"', source))
        invoked |= set(re.findall(r'queuedCall<[^>]*>\("(\w+)"', source))
        self.assertEqual(invoked - allowed, set())
        self.assertEqual(allowed - set(METHODS) - HOST_SETTINGS, set())


if __name__ == "__main__":
    unittest.main()
