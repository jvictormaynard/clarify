"""Measure exit status and output from a real shell with a synthetic check."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]

# Only these fixed scripts reach a shell. The model cannot invoke this module.
CHECK = '"$PYTHON" scripts/locked.py check.py'
COMMANDS = {
    "pipe": CHECK + " 2>&1 | tail -n 2",
    "guarded": "set -o pipefail; " + CHECK + " 2>&1 | tail -n 2",
    "compact": '"$PYTHON" scripts/locked.py --tail 2 check.py',
}
POWERSHELL = {
    "pipe": "& $env:PYTHON scripts/locked.py check.py 2>&1 | Select-Object -Last 2 | ForEach-Object { $_.ToString() }",
    "guarded": """
$LASTEXITCODE = $null
$lines = & $env:PYTHON scripts/locked.py check.py 2>&1
$rc = $LASTEXITCODE
if ($null -eq $rc) { exit 1 }
$lines | Select-Object -Last 2 | ForEach-Object { $_.ToString() }
exit $rc
""",
    "compact": """
$LASTEXITCODE = $null
& $env:PYTHON scripts/locked.py --tail 2 check.py
if ($null -eq $LASTEXITCODE) { exit 1 }
exit $LASTEXITCODE
""",
}
SAMPLES = {
    "failure": (23, "stdout", "cleanup\ndone\n"),
    "success": (0, "stdout", "cleanup\ndone\n"),
    "holdout": (7, "stderr", "last check\nno newline"),
}


def probe(shell, mode, sample):
    sys.path.insert(0, str(ROOT))
    from scripts import locked

    code, stream, tail = SAMPLES[sample]
    uv = locked.find_uv()
    if not uv:
        raise SystemExit(locked.MISSING_UV)
    with tempfile.TemporaryDirectory(prefix="check sample ") as folder:
        root = Path(folder)
        (root / "scripts").mkdir()
        shutil.copyfile(ROOT / "scripts/locked.py", root / "scripts/locked.py")
        (root / f"requirements-lock-{locked.PLATFORM}.txt").touch()
        (root / "check.py").write_text(
            f"import sys\nprint('first line', file=sys.{stream})\n"
            f"sys.{stream}.write({tail!r})\nsys.exit({code})\n",
            encoding="utf-8",
        )
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        if os.name == "nt":
            # PowerShell needs PATHEXT even for a fully qualified python.exe.
            env["PATHEXT"] = ".EXE"
        for key in (
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "TEMP",
            "TMP",
            "TMPDIR",
        ):
            env[key] = folder
        env.update(
            PATH=os.pathsep.join(
                [
                    str(Path(uv).parent),
                    str(Path(sys._base_executable).parent),
                    os.defpath,
                ]
            ),
            PYTHON=sys.executable,
            UV_OFFLINE="1",
            UV_NO_CONFIG="1",
            UV_PYTHON_DOWNLOADS="never",
            UV_CACHE_DIR=str(root / "cache"),
        )
        exe = shutil.which(shell)
        if not exe:
            raise SystemExit(f"Unavailable shell: {shell}")
        if shell in ("pwsh", "powershell"):
            args = [exe, "-NoProfile", "-NonInteractive", "-Command", POWERSHELL[mode]]
        else:
            args = [exe, "-f" if shell == "zsh" else "--norc", "-c", COMMANDS[mode]]
        result = subprocess.run(
            args,
            cwd=root,
            env=env,
            timeout=30,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        output_ok = result.stdout.splitlines() == tail.splitlines()
        print(
            shell,
            mode,
            sample,
            f"exit={result.returncode} expected={code} last_two={output_ok}",
        )
        return result.returncode == code and output_ok


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shell", choices=("zsh", "bash", "pwsh", "powershell"))
    parser.add_argument("mode", choices=COMMANDS)
    parser.add_argument("sample", choices=SAMPLES)
    args = parser.parse_args()
    return int(not probe(args.shell, args.mode, args.sample))


if __name__ == "__main__":
    sys.exit(main())
