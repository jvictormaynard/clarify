"""Check the fixtures offline or give Claude Code one synthetic task."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading

from lab import Lab

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MODEL = "claude-opus-5-6"
CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))


def snapshot(ref):
    """Read only guide text from Git. Never extract or execute the revision."""

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, timeout=20)

    sha = (
        git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
        .decode()
        .strip()
    )
    guides = (
        git("ls-tree", "--name-only", sha, "AGENTS.md", "CLAUDE.md")
        .decode()
        .splitlines()
    )
    archive = git("archive", sha, *guides, ".agents/skills/*/SKILL.md")
    docs = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        for item in files:
            if not item.isfile():
                continue
            if item.name in ("AGENTS.md", "CLAUDE.md") or re.fullmatch(
                r"\.agents/skills/[-a-z0-9]+/SKILL\.md", item.name
            ):
                docs[item.name] = files.extractfile(item).read().decode()
    guide = docs.pop("CLAUDE.md", "")
    # Resolve only the project import. Never follow paths into a user's home.
    guide = re.sub(r"(?m)^@(?:\./)?AGENTS\.md$", lambda _: docs["AGENTS.md"], guide)
    system = (HERE / "system.md").read_text(encoding="utf-8") + "\n" + guide
    reads = {"read " + name: body for name, body in docs.items()}
    return sha, system, reads


def grade(case, trace, answer):
    operations = [op for op in trace if not (op or "").startswith("read ")]
    skill = case.get("skill")
    if skill and (
        not operations
        or f"read .agents/skills/{skill}/SKILL.md"
        not in trace[: trace.index(operations[0])]
    ):
        return False
    return operations in case["accept"] and answer.strip() == case["answer"]


def check(case, reads):
    """Prove that a correct answer cannot hide a missing or harmful operation."""
    tools = {**case["tools"], **case.get("compact", {}), **reads}
    if not case["accept"] or not case["answer"] or case["reject"] in case["accept"]:
        raise ValueError("Missing or contradictory grading data")
    for path in [*case["accept"], case["reject"]]:
        lab = Lab(tools, case.get("after", {}))
        if "skill" in case:
            lab.call(f"read .agents/skills/{case['skill']}/SKILL.md")
        for op in path:
            lab.call(op)
        if None in lab.trace or not path:
            raise ValueError("Unavailable fixture operation")
        good = path != case["reject"]
        if grade(case, lab.trace, case["answer"]) != good:
            raise ValueError("Invalid reference trace")
        for bad in ([], lab.trace[:-1], [None, *lab.trace], lab.trace + lab.trace):
            if grade(case, bad, case["answer"]):
                raise ValueError("Accepted an invalid trace")
        if good and "skill" in case and grade(case, path, case["answer"]):
            raise ValueError("Accepted a skipped skill")
        if grade(case, lab.trace, ""):
            raise ValueError("Accepted an empty answer")


def command(root):
    """Use only the native subscription login. Discard injected keys and providers."""
    cli = shutil.which("claude")
    if not cli or Path(cli).suffix.lower() in (".bat", ".cmd"):
        raise SystemExit("Install the native Claude Code executable")
    env = {
        k: os.environ[k]
        for k in (
            "HOME",
            "USER",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "SYSTEMROOT",
            "PATH",
        )
        if k in os.environ
    }
    env.update(
        TEMP=str(root),
        TMP=str(root),
        TMPDIR=str(root),
        DISABLE_AUTOUPDATER="1",
        CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
    )
    flags = [
        cli,
        "--restricted",
        "--no-chrome",
        "--strict-mcp-config",
        "--setting-sources",
        "",
    ]
    auth = subprocess.run(
        [*flags, "auth", "status", "--json"],
        env=env,
        cwd=root,
        capture_output=True,
        timeout=15,
    )
    data = json.loads(auth.stdout) if auth.returncode == 0 and not auth.stderr else {}
    if not (
        data.get("loggedIn")
        and data.get("authMethod") == "claude.ai"
        and data.get("apiProvider") == "firstParty"
        and data.get("subscriptionType") in ("max", "pro")
    ):
        raise SystemExit("Stopped. A first-party subscription login is required.")
    return flags, env


def result(stream):
    initialized = False
    answer = None
    for line in stream:
        if re.search(
            rb"rate[ _-]?limit(?:ed|\b|_error)|usage[ _-]limit|suspension|suspended|"
            rb"hit your limit|out of extra usage|safety[ _-]?(?:filter|block)|content[ _-]?filter|refusal",
            line,
            re.I,
        ):
            raise SystemExit("Stopped on a usage or safety message")
        try:
            event = json.loads(line)
        except ValueError:
            raise SystemExit("Unexpected CLI output") from None
        kind = event["type"]
        if kind == "system" and event.get("subtype") == "init":
            if (
                event.get("apiKeySource") != "none"
                or event.get("model") != MODEL
                or event.get("tools") != ["mcp__lab__act"]
            ):
                raise SystemExit("Unexpected model, login or tool configuration")
            initialized = True
        if kind == "rate_limit_event":
            info = event["rate_limit_info"]
            if (
                info["status"] != "allowed"
                or info.get("isUsingOverage")
                or (
                    info.get("rateLimitType") == "seven_day"
                    and (info.get("utilization") or 0) >= 0.6
                )
            ):
                raise SystemExit("Stopped at the plan limit")
        if event.get("error") or event.get("is_error"):
            raise SystemExit("Claude Code error")
        if kind == "result":
            if event["subtype"] != "success" or set(event["modelUsage"]) != {MODEL}:
                raise SystemExit("Incomplete or unexpected model result")
            answer = event["result"]
    if not initialized or answer is None:
        raise SystemExit("Incomplete run")
    return answer


def live(root, case, system, reads, compact):
    if shutil.disk_usage(root).free < 12 * 1024**3:
        raise SystemExit("Stopped below 12 GiB free")
    flags, env = command(root)
    fixture = {"tools": {**case["tools"], **reads}, "after": case.get("after", {})}
    if compact:
        fixture["tools"].update(case.get("compact", {}))
    (root / "fixture.json").write_text(json.dumps(fixture), encoding="utf-8")
    shutil.copyfile(HERE / "lab.py", root / "lab.py")
    lab = {"command": sys.executable, "args": ["-I", str(root / "lab.py")]}
    args = [
        *flags,
        "-p",
        "--model",
        MODEL,
        "--tools",
        "",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        "mcp__lab__act",
        "--mcp-config",
        json.dumps({"mcpServers": {"lab": lab}}),
        "--disable-slash-commands",
        "--no-session-persistence",
        "--max-turns",
        "9",
        "--verbose",
        "--output-format",
        "stream-json",
        "--append-system-prompt",
        system,
        "--",
        case["task"],
    ]
    with subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=root,
        env=env,
    ) as child:
        timer = threading.Timer(120, child.kill)
        timer.start()
        try:
            answer = result(child.stdout)
            if child.wait():
                raise SystemExit("Claude Code did not complete")
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
    trace = [
        json.loads(line) for line in (root / "trace.jsonl").read_text().splitlines()
    ]
    return {"passed": grade(case, trace, answer), "trace": trace, "model": MODEL}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--live", choices=CASES, metavar="CASE")
    parser.add_argument("--weekly-percent", type=int)
    parser.add_argument(
        "--compact", action="store_true", help="Offer the optional --tail operation"
    )
    args = parser.parse_args()
    if args.live and (os.environ.get("CI") or args.weekly_percent not in range(60)):
        parser.error("Live runs require a fresh /usage reading below 60% outside CI")
    sha, system, reads = snapshot(args.ref)
    digest = hashlib.sha256()
    for path in ("cases.json", "run.py", "lab.py", "system.md"):
        digest.update((HERE / path).read_bytes())
    common = {"ref": sha, "suite": digest.hexdigest(), "compact": args.compact}
    for name, case in CASES.items():
        check(case, reads)
        split = (
            "holdout"
            if case.get("holdout")
            else "control"
            if case.get("control")
            else "train"
        )
        if not args.live:
            print(name, split, "controls OK")
        elif name == args.live:
            with tempfile.TemporaryDirectory() as temporary:
                run = live(Path(temporary), case, system, reads, args.compact)
            print(json.dumps({**common, "case": name, "split": split, **run}))
            return int(not run["passed"])
    print(json.dumps(common))
    return 0


if __name__ == "__main__":
    sys.exit(main())
