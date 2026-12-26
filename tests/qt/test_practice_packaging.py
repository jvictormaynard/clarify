"""Import the desktop runtime from the deployment stage, outside the checkout."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[2]


class PracticePackagingTests(unittest.TestCase):
    def test_desktop_stage_contains_importable_runtime_modules(self):
        script = (ROOT / "scripts/deploy.ps1").read_text(encoding="utf-8")
        desktop = ROOT / "clarify/desktop"
        with TemporaryDirectory() as directory:
            stage = Path(directory)
            destination = stage / "clarify/desktop"
            destination.mkdir(parents=True)
            shutil.copy2(ROOT / "clarify/__init__.py", stage / "clarify")
            desktop_filter = re.search(
                r'Get-ChildItem \$repoQmlPython -Filter "([^"]+)" -File \| Copy-Item',
                script,
            ).group(1)
            for source in desktop.glob(desktop_filter):
                shutil.copy2(source, destination)
            backend = re.search(
                r"foreach \(\$backendModule in @\((.*?)\)\)", script, re.S
            ).group(1)
            for name in re.findall(r'"([^"]+)"', backend):
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, target)
            shared = re.search(
                r"foreach \(\$catalogFile in @\((.*?)\)\)", script, re.S
            ).group(1)
            (stage / "shared").mkdir()
            for name in re.findall(r'"([^"]+)"', shared):
                shutil.copy2(ROOT / "shared" / name, stage / "shared")
            shutil.copy2(ROOT / "local_asr_manifest.json", stage)
            shutil.copytree(ROOT / "local_asr_manifests", stage / "local_asr_manifests")
            command = (
                "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                "import clarify.desktop.qml_app; "
                "from clarify.desktop import meetings, meeting_assistant, meeting_screen; "
                "import clarify.mcp, social_login, windows_job; "
                "from clarify.desktop import dictation_practice, practice_local_model, computer_webrtc; "
                "import computer_live, local_asr_live, local_asr_live_assets; "
                "import opencode_provider, opencode_acp, opencode_runtime; "
                "assert all(Path(m.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve()) "
                "for m in (meetings, meeting_assistant, meeting_screen, clarify.mcp, social_login, "
                "windows_job, dictation_practice, practice_local_model, computer_webrtc, "
                "computer_live, local_asr_live, local_asr_live_assets, "
                "opencode_provider, opencode_acp, opencode_runtime))"
            )
            result = subprocess.run(
                [sys.executable, "-I", "-c", command, str(stage)],
                cwd=stage,
                env={
                    **os.environ,
                    "CLARIFY_DATA_DIR": str(stage / "profile"),
                    "QT_QPA_PLATFORM": "offscreen",
                },
                capture_output=True,
                text=True,
                timeout=45,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
