"""A stuck interpreter exit must not keep the single-instance guard."""

from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]

# The blocking atexit handler stands in for PortAudio's Pa_Terminate, which
# can deadlock in CoreAudio after the Qt shutdown handlers have run.
SCRIPT = """
import atexit, sys, threading
sys.path.insert(0, sys.argv[1])
from clarify.desktop import qml_app
qml_app.EXIT_WATCHDOG_SECONDS = 0.5
qml_app.main = lambda: 0
atexit.register(threading.Event().wait)
qml_app.run()
"""


class ExitWatchdogTests(unittest.TestCase):
    def test_process_ends_when_finalization_blocks(self):
        result = subprocess.run(
            [sys.executable, "-B", "-c", SCRIPT, str(ROOT)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("Timeout", result.stderr)


if __name__ == "__main__":
    unittest.main()
