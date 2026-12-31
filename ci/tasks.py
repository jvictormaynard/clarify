"""Component commands shared by local validation and GitHub Actions.

Install the locked dependencies before execution. Commands never publish.
Workflow steps own tool installation, services, artifact transfer and permissions.
"""

import os
from pathlib import Path
import shutil
import sys

from scripts.test_suites import parse_shard

# One job runs these small checks for every change and lists all failures.
CHECKS = ("policy", "static", "settings_unit")
JOBS = (
    "python",
    "qt",
    "settings_browser",
    "desktop_shell",
    "macos",
    "package",
    "installer",
    "server",
    "mobile",
    "ios",
    "audit",
)
STANDARD = set(JOBS) - {"installer"}
# A merge queue runs every task before a change reaches main. Only then can a pull
# request leave these slow native tasks to the queue.
QUEUE_ONLY = {"desktop_shell", "macos", "package", "installer", "ios"}
ROOT = Path(__file__).resolve().parents[1]


def release_jobs(component: str) -> set[str]:
    """Return full release coverage; the small checks are a separate mandatory gate."""
    if component == "desktop":
        # The candidate workflow builds and verifies the Mac ZIP itself.
        # Do not repeat that build for a version-only preparation PR.
        return {
            "python",
            "qt",
            "settings_browser",
            "desktop_shell",
            "package",
            "audit",
        }
    if component == "mobile":
        return {"mobile", "ios", "audit"}
    raise ValueError(f"Unknown release component: {component}")


def commands(task, repo=ROOT, shard=None):
    if shard and task not in {"python", "settings_browser"}:
        raise ValueError("--shard requires --task python or settings_browser")
    repo = Path(repo).resolve()
    python = sys.executable
    checks = []

    def run(name, argv, directory="."):
        checks.append(
            {"id": name, "component": task, "argv": argv, "cwd": str(repo / directory)}
        )

    def gate(name, reason):
        checks.append({"id": name, "component": task, "reason": reason})

    def tests(*suites):
        run(
            task + "-tests",
            [
                python,
                "scripts/run_tests.py",
                *[arg for suite in suites for arg in ("--suite", suite)],
                "-v",
                *(["--shard", shard] if shard else []),
            ],
        )

    def npm(script, directory, shard=None):
        # npm.cmd cannot be executed directly by CreateProcess on Windows.
        # Use the installed npm CLI through Node; all arguments are fixed here.
        node = shutil.which("node") or "node"
        npm_bin = shutil.which("npm")
        cli = (
            Path(npm_bin).resolve().parent / "node_modules/npm/bin/npm-cli.js"
            if npm_bin
            else Path("missing")
        )
        argv = (
            [node, str(cli), "run", script] if cli.is_file() else ["npm", "run", script]
        )
        if os.name == "nt" and not cli.is_file():
            gate(f"{directory}-{script}", "Node and its npm CLI must be installed.")
        else:
            if shard:
                argv.extend(["--", f"--shard={shard}"])
            run(f"{directory}-{script}", argv, directory)

    if task == "policy":
        run("skills", [python, "scripts/check_agent_skills.py"])
        run("workflow-contracts", ["node", "--test", "ci/tests/workflows.test.mjs"])
        tests("policy")
    elif task == "static":
        run("lint", [python, "-m", "ruff", "check", "."])
        run("format", [python, "-m", "ruff", "format", "--check", "."])
        run("types", [python, "-m", "mypy"])
        run(
            "compile",
            [
                python,
                "-m",
                "compileall",
                "-q",
                "ci",
                "scripts",
                "clarify",
                "tests",
                *sorted(p.name for p in repo.glob("*.py")),
            ],
        )
    elif task == "python":
        tests("unit", "contract", "integration")
    elif task == "qt":
        tests("qt")
        if os.name == "nt":
            run(
                "windows-tests",
                [python, "scripts/run_tests.py", "--suite", "windows", "-v"],
            )
    elif task == "settings_unit":
        npm("typecheck", "desktop")
        npm("test:unit", "desktop")
    elif task == "settings_browser":
        if sys.platform not in {"win32", "linux"}:
            gate(
                "browser-process-owner",
                "Browser process supervision requires Linux or Windows.",
            )
            return checks
        # Only the boot tests use the production build. The last shard has
        # the shortest browser suite on both platforms.
        number, count = parse_shard(shard) if shard else (1, 1)
        if number == count:
            npm("build", "desktop")
            npm("test:boot", "desktop")
        npm("test:browser", "desktop", shard)
    elif task == "desktop_shell":
        if sys.platform != "win32":
            gate(
                "electron-native",
                "The Electron package and native smoke require Windows.",
            )
            return checks
        npm("test:electron", "desktop")
        npm("build:electron", "desktop")
        npm("test:electron:smoke", "desktop")
    elif task == "mobile":
        npm("check", "mobile")
        run(
            "mobile-bundle",
            [
                "node",
                "node_modules/expo/bin/cli",
                "export",
                "--platform",
                "ios",
                "--max-workers",
                "2",
                "--output-dir",
                "{validation-temp}/mobile-export",
            ],
            "mobile",
        )
    elif task == "server":
        gate(
            "server-database-container",
            "Run server-validation.yml with disposable PostgreSQL and Docker.",
        )
    elif task == "ios":
        gate(
            "ios-native",
            "Run ios-validation.yml on macOS with Xcode and the required simulator.",
        )
    elif task == "macos":
        gate(
            "macos-package",
            "Run native tests and verify the extracted app on an Apple Silicon Mac.",
        )
    elif task == "package":
        gate(
            "windows-package",
            "Run the Windows package job: native Settings, EXE, payload, startup, recovery and inventory.",
        )
    elif task == "installer":
        gate(
            "installer",
            "Run installer lifecycle checks on a disposable GitHub-hosted Windows runner.",
        )
    elif task == "audit":
        gate(
            "audits",
            "Run dependency-audit.yml with network vulnerability databases on both platforms.",
        )
    else:
        raise ValueError(f"Unknown validation task: {task}")
    return checks
