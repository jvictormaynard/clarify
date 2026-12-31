"""Prove after a run that its shards covered every test and its jobs kept their budgets."""

from datetime import datetime
import json
from pathlib import Path
import sys

from ci.diagnostics import runner_usage

BUDGETS = Path(__file__).with_name("budgets.json")


def browser_tests(report):
    """Return (identity, ran) for each test in a Playwright JSON report."""

    def visit(suite, titles):
        for spec in suite.get("specs", []):
            identity = " > ".join([spec["file"], *titles, spec["title"]])
            yield identity, any(test["results"] for test in spec["tests"])
        for child in suite.get("suites", []):
            yield from visit(child, [*titles, child["title"]])

    for suite in report["suites"]:
        yield from visit(suite, [])


def write_shard(task, shard, repo, durations, destination):
    """Save what this shard collected and what it ran, in one format for all runners."""
    if task == "python":
        report = json.loads((Path(durations) / "python-tests.json").read_text("utf-8"))
        collected = report["collected"]
        ran = [record["id"] for record in report["records"]]
    else:
        results = Path(repo) / "desktop/test-results/shard"
        everything, part = (
            list(browser_tests(json.loads((results / name).read_text("utf-8"))))
            for name in ("collected.json", "ran.json")
        )
        collected = [identity for identity, _ in everything]
        ran = [identity for identity, done in part if done]
    platform = "windows" if sys.platform == "win32" else sys.platform
    number = shard.split("/")[0]
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"{task}-{platform}-{number}.json").write_text(
        json.dumps(
            {
                "task": task,
                "platform": platform,
                "shard": shard,
                "collected": sorted(collected),
                "ran": sorted(ran),
            }
        ),
        encoding="utf-8",
    )


def expected_groups(flags):
    """Name the sharded suites that the plan selected."""
    groups = set()
    if flags.get("python") == "true":
        groups |= {("python", "linux"), ("python", "windows")}
    if flags.get("settings_browser") == "true":
        groups.add(("settings_browser", "linux"))
        if flags.get("package") == "true":
            groups.add(("settings_browser", "windows"))
    return groups


def shard_problems(reports, expected):
    problems = []
    groups = {}
    for report in reports:
        groups.setdefault((report["task"], report["platform"]), []).append(report)
    for group in sorted(expected | set(groups)):
        name = " ".join(group)
        parts = groups.get(group, [])
        if not parts:
            problems.append(f"{name}: no shard report")
            continue
        count = parts[0]["shard"].split("/")[1]
        wanted = sorted(f"{number}/{count}" for number in range(1, int(count) + 1))
        if sorted(part["shard"] for part in parts) != wanted:
            problems.append(f"{name}: expected the shards {', '.join(wanted)}")
        if any(part["collected"] != parts[0]["collected"] for part in parts):
            problems.append(f"{name}: the shards collected different tests")
        collected = [test for part in parts for test in part["collected"]]
        ran = [test for part in parts for test in part["ran"]]
        missing = sorted(set(collected) - set(ran))
        repeated = len(ran) - len(set(ran))
        if not collected or missing:
            problems.append(f"{name}: {len(missing)} tests did not run: {missing[:5]}")
        if repeated:
            problems.append(f"{name}: {repeated} tests ran in more than one shard")
    return problems


def budget_problems(jobs, budgets):
    """Compare run time without the wait for a runner. A new job needs a budget."""
    problems = []
    for job in jobs:
        if job["conclusion"] in {None, "skipped"}:
            continue
        name = job["name"]
        if name == "CI required":
            continue  # This job is still running the check.
        # The rows of a matrix share a prefix, such as "python (windows".
        prefixes = [prefix for prefix in budgets if name.startswith(prefix)]
        if not prefixes:
            problems.append(f"{name}: no budget in ci/budgets.json")
            continue
        limit = budgets[max(prefixes, key=len)]
        started, completed = (
            datetime.fromisoformat(job[key]) for key in ("started_at", "completed_at")
        )
        seconds = int((completed - started).total_seconds())
        if seconds > limit:
            problems.append(f"{name}: {seconds} s is over its budget of {limit} s")
    return problems


def check(directory, flags, api, env):
    reports = [
        json.loads(path.read_text("utf-8")) for path in Path(directory).rglob("*.json")
    ]
    problems = shard_problems(reports, expected_groups(flags))
    run = f"actions/runs/{env['GITHUB_RUN_ID']}/attempts/{env['GITHUB_RUN_ATTEMPT']}"
    listing = api.get(f"{run}/jobs?per_page=100")
    if listing["total_count"] > len(listing["jobs"]):
        raise ValueError("The run has too many jobs to check")
    budgets = json.loads(BUDGETS.read_text("utf-8"))
    problems += budget_problems(listing["jobs"], budgets)
    if summary := env.get("GITHUB_STEP_SUMMARY"):
        usage = runner_usage(listing["jobs"])
        duration = usage["execution_seconds"]
        delay = usage["max_start_delay_seconds"]
        minutes = "unknown" if duration is None else f"{duration / 60:.1f} min"
        waiting = "unknown" if delay is None else f"{delay:.0f} s"
        with Path(summary).open("a", encoding="utf-8") as output:
            print(
                "## Runner usage for this attempt\n\n"
                f"Measured execution across {usage['measured_jobs']} jobs was {minutes}. "
                f"Longest delay before starting was {waiting}. "
                f"Jobs without execution times: {usage['unmeasured_jobs']}.\n\n"
                "Excludes CI required. Concurrent jobs count separately. "
                "Billing and wall time differ from these totals.",
                file=output,
            )
    if problems:
        raise ValueError("\n".join(problems))
