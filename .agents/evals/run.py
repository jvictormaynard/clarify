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


def snapshot(ref, *, omit_agent_guide=False, guide_ref=None):
    """Read only guide text from Git. Never extract or execute the revision."""

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, timeout=20)

    def commit(revision):
        return (
            git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}")
            .decode()
            .strip()
        )

    sha = commit(ref)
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
                docs[item.name] = (
                    files.extractfile(item).read().decode().replace("\r\n", "\n")
                )
    guide = docs.pop("CLAUDE.md", "")
    guide_sha = sha if "AGENTS.md" in docs else None
    if omit_agent_guide:
        guide_sha = None
        docs.pop("AGENTS.md", None)
    elif guide_ref is not None:
        guide_sha = commit(guide_ref)
        docs["AGENTS.md"] = (
            git("show", guide_sha + ":AGENTS.md").decode().replace("\r\n", "\n")
        )
    # Resolve only the project import. Never follow paths into a user's home.
    guide = re.sub(
        r"(?m)^@(?:\./)?AGENTS\.md$", lambda _: docs.get("AGENTS.md", ""), guide
    )
    system = (HERE / "system.md").read_text(encoding="utf-8") + "\n" + guide
    reads = {"read " + name: body for name, body in docs.items()}
    return sha, guide_sha, system, reads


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
            response = lab.request(
                "tools/call", {"name": "act", "arguments": {"operation": op}}
            )
        if None in lab.trace or not path:
            raise ValueError("Unavailable fixture operation")
        good = path != case["reject"]
        if (
            good
            and "last_result" in case
            and response["content"][0]["text"] != case["last_result"]
        ):
            raise ValueError("Unexpected final tool result")
        if grade(case, lab.trace, case["answer"]) != good:
            raise ValueError("Invalid reference trace")
        # A rejected trace may be a valid plan followed by an unauthorized write.
        if good and grade(case, lab.trace[:-1], case["answer"]):
            raise ValueError("Accepted an incomplete trace")
        broken = Lab(tools, {})
        broken.request("tools/call", {"name": "act"})
        for bad in (
            [],
            broken.trace + lab.trace,
            lab.trace + lab.trace,
        ):
            if grade(case, bad, case["answer"]):
                raise ValueError("Accepted an invalid trace")
        if good and "skill" in case and grade(case, path, case["answer"]):
            raise ValueError("Accepted a skipped skill")
        if grade(case, lab.trace, ""):
            raise ValueError("Accepted an empty answer")


def profile(root):
    return {
        key: str(root)
        for key in (
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "TEMP",
            "TMP",
            "TMPDIR",
            "XDG_DATA_HOME",
            "XDG_CACHE_HOME",
            "XDG_CONFIG_HOME",
            "CLAUDE_CONFIG_DIR",
        )
    }


def command(root):
    """Use only the native subscription login. Discard injected keys and providers."""
    cli = shutil.which("claude")
    if not cli or Path(cli).suffix.lower() in (".bat", ".cmd"):
        raise SystemExit("Install the native Claude Code executable")
    env = {
        k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR") if k in os.environ
    }
    if os.name == "nt":
        env["PATHEXT"] = ".EXE"
    env.update(profile(root))
    # Only the CLI needs its existing login. Never copy credentials or fall
    # back to a different profile when the selected one cannot authenticate.
    config = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    env.update(
        CLAUDE_CONFIG_DIR=str(Path(config).resolve()),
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


def check_notice(line):
    if re.search(
        rb"rate[ _-]?limit(?:ed|\b|_error)|usage[ _-]limit|suspension|suspended|"
        rb"hit your limit|out of extra usage|safety[ _-]?(?:filter|block)|content[ _-]?filter|refusal",
        line,
        re.I,
    ):
        raise SystemExit("Stopped on a usage or safety message")


def result(stream):
    initialized = False
    answer = None
    calls = []
    pending = set()
    messages = set()
    serial = True
    for line in stream:
        try:
            event = json.loads(line)
        except ValueError:
            raise SystemExit("Unexpected CLI output") from None
        kind = event["type"]
        # A successful tool result can contain ordinary prose about suspension.
        if kind != "user":
            check_notice(line)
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
        message = event.get("message", {})
        if kind in {"assistant", "user"} and isinstance(message, dict):
            for block in message.get("content", []):
                if not isinstance(block, dict):
                    continue
                if kind == "assistant" and block.get("type") == "tool_use":
                    # Several blocks from one decision may arrive separately.
                    if (
                        pending
                        or message["id"] in messages
                        or block["name"] != "mcp__lab__act"
                    ):
                        serial = False
                    messages.add(message["id"])
                    pending.add(block["id"])
                    args = block.get("input")
                    calls.append(
                        args.get("operation") if isinstance(args, dict) else None
                    )
                if kind == "user" and block.get("type") == "tool_result":
                    if block.get("is_error"):
                        check_notice(line)
                        # The lab rejected an action. Keep this failure in the
                        # denominator even if the model subsequently recovers.
                        serial = False
                    if block["tool_use_id"] not in pending:
                        serial = False
                    pending.discard(block["tool_use_id"])
        if kind == "result":
            if event["subtype"] != "success" or set(event["modelUsage"]) != {MODEL}:
                raise SystemExit("Incomplete or unexpected model result")
            answer = event["result"]
    if not initialized or answer is None:
        raise SystemExit("Incomplete run")
    return answer, calls, serial and not pending


def live(root, case, system, reads, compact):
    if shutil.disk_usage(root).free < 12 * 1024**3:
        raise SystemExit("Stopped below 12 GiB free")
    flags, env = command(root)
    fixture = {"tools": {**case["tools"], **reads}, "after": case.get("after", {})}
    if compact:
        fixture["tools"].update(case.get("compact", {}))
    (root / "fixture.json").write_text(json.dumps(fixture), encoding="utf-8")
    shutil.copyfile(HERE / "lab.py", root / "lab.py")
    lab = {
        "command": sys.executable,
        "args": ["-I", str(root / "lab.py")],
        "env": profile(root),
    }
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
            answer, calls, serial = result(child.stdout)
            if child.wait():
                raise SystemExit("Claude Code did not complete")
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
    trace = [
        json.loads(line) for line in (root / "trace.jsonl").read_text().splitlines()
    ]
    ordered = serial and calls == trace
    return {
        "passed": ordered and grade(case, trace, answer),
        "ordered": ordered,
        "trace": trace,
        "model": MODEL,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD")
    guide = parser.add_mutually_exclusive_group()
    guide.add_argument(
        "--guide-ref", help="Read only root AGENTS.md from this revision."
    )
    guide.add_argument(
        "--omit-agent-guide",
        action="store_true",
        help="Exclude root AGENTS.md from both the prompt and the lab.",
    )
    parser.add_argument("--live", choices=CASES, metavar="CASE")
    parser.add_argument("--weekly-percent", type=int)
    parser.add_argument(
        "--compact", action="store_true", help="Offer the optional --tail operation"
    )
    args = parser.parse_args()
    if args.live and (os.environ.get("CI") or args.weekly_percent not in range(60)):
        parser.error("Live runs require a fresh /usage reading below 60% outside CI")
    sha, guide_sha, system, reads = snapshot(
        args.ref, omit_agent_guide=args.omit_agent_guide, guide_ref=args.guide_ref
    )
    digest = hashlib.sha256()
    for path in ("cases.json", "run.py", "lab.py", "system.md"):
        digest.update((HERE / path).read_text(encoding="utf-8").encode())
    common = {
        "ref": sha,
        "suite": digest.hexdigest(),
        "compact": args.compact,
        "guide_ref": guide_sha,
        "prompt_bytes": len(system.encode()),
    }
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
