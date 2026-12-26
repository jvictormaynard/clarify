"""Run Python with this platform's locked packages.

uv builds the environment on the first run and then reuses it. A clone or a
worktree needs no setup step before its Git hooks can run. Any Python 3 can
start this script, and uv does not need to be on PATH.
"""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
MISSING_UV = (
    "uv is not installed. Install mise "
    "(https://mise.jdx.dev/getting-started.html), run `mise install` in this "
    "repository, then run this command again."
)


def find_uv(environment=os.environ, home=None):
    """Find uv on PATH or in the tool directory of mise, which shells can omit."""
    home = Path(home or Path.home())
    if found := shutil.which("uv", path=environment.get("PATH", "")):
        return found
    data = environment.get("MISE_DATA_DIR")
    if not data and sys.platform == "win32":
        data = Path(environment.get("LOCALAPPDATA", home / "AppData/Local")) / "mise"
    data = Path(data or home / ".local/share/mise")
    # mise can hold several versions; take the one that this repository pins.
    pin = re.search(
        r'^uv = "([^"]+)"$', (ROOT / "mise.toml").read_text(encoding="utf-8"), re.M
    )
    name = "uv.exe" if sys.platform == "win32" else "uv"
    installed = data / "installs" / "uv" / pin.group(1) if pin else None
    for candidate in (
        *([installed / name, *installed.glob(f"*/{name}")] if installed else []),
        home / ".local/bin" / name,
        home / ".cargo/bin" / name,
        Path("/opt/homebrew/bin") / name,
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def command(arguments, uv="uv"):
    return [
        uv,
        "run",
        "--quiet",
        "--no-project",
        "--python",
        "3.12",
        "--with-requirements",
        str(ROOT / f"requirements-lock-{PLATFORM}.txt"),
        "python",
        *arguments,
    ]


if __name__ == "__main__":
    uv = find_uv()
    if uv is None:
        raise SystemExit(MISSING_UV)
    raise SystemExit(subprocess.run(command(sys.argv[1:], uv), check=False).returncode)
