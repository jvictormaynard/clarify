"""Run Python with this platform's locked packages.

uv builds the environment on the first run and then reuses it. A clone or a
worktree needs no setup step before its Git hooks can run.
"""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def command(arguments):
    return [
        "uv",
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
    raise SystemExit(subprocess.run(command(sys.argv[1:]), check=False).returncode)
