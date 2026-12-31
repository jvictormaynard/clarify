"""Read-only release observations. This report does not authorize publication."""

from datetime import datetime, timezone
from urllib.parse import quote
import re
import subprocess

from ci import impact

from scripts import release_delivery as release


class ReadOnlyGitHub(release.GitHub):
    """Keep all reused release verifiers on the GET transport boundary."""

    def request(self, method, path, body=None, *, missing=False):
        release.require(method == "GET" and body is None, "Status permits GET only")
        return super().request(method, path, missing=missing)


def component_tag(component, tag):
    pattern = (
        r"v(\d+\.\d+\.\d+)"
        if component == "desktop"
        else r"ios/v(\d+\.\d+\.\d+)-build([1-9][0-9]{0,8})"
    )
    match = re.fullmatch(pattern, tag or "")
    release.require(match is not None, "Tag does not identify the selected component")
    return release.version(match[1]) + (
        () if component == "desktop" else (int(match[2]),)
    )


def verified(check):
    try:
        result = check()
        return {"state": "verified" if result is not False else "missing"}
    except (ValueError, KeyError, TypeError, OSError):
        # Do not echo source documents, HTTP bodies or private URLs.
        return {
            "state": "unverified",
            "reason": "Existing verifier did not confirm this gate",
        }


def run_record(run):
    return {
        "run_id": run["id"],
        "attempt": run.get("run_attempt", 1),
        "status": run.get("status", "unknown"),
        "conclusion": run.get("conclusion"),
    }


def compare(api, previous_tag, source):
    base = release.tag_source(api, previous_tag)
    release.require(base is not None, "Previous published tag has no source")
    path = f"/compare/{base}...{source}"
    comparison = api.request("GET", path)
    release.require(
        comparison.get("status") in {"ahead", "identical"}
        and comparison.get("merge_base_commit", {}).get("sha") == base,
        "Previous published source is not an ancestor of the selected source",
    )
    return base, path, comparison


def source_ci(api, source, component):
    runs = api.pages(
        f"/actions/workflows/ci.yml/runs?head_sha={source}&event=push", "workflow_runs"
    )
    runs = [run for run in runs if run.get("head_sha") == source]
    ci = {
        "state": "missing",
        "coverage": "unverified",
        "required_coverage": sorted(release.release_jobs(component)),
    }
    if runs:
        run = max(
            runs, key=lambda row: (int(row["id"]), int(row.get("run_attempt", 1)))
        )
        ci.update(run_record(run))
        ci["state"] = "observed"

        def check_ci():
            release.validate_run(api, run, source)
            release.check_jobs(api, run, component)

        ci["coverage"] = verified(check_ci)["state"]
    return ci


def desktop_platforms(path):
    """Estimate product impact, independently of jobs selected to test CI itself."""
    if (
        path.startswith(
            (".agents/", ".github/", "ci/", "tests/", "desktop/test-support/")
        )
        or any(
            part == "tests" or part.endswith("-tests") for part in path.split("/")[:-1]
        )
        or path in impact.POLICY_TOOLS | impact.FULL_INPUTS | {"version.py"}
        or impact.documentation(path)
    ):
        return set()
    if (
        path in impact.MACOS_ONLY
        or path.startswith(
            (
                "clarify/desktop/macos_",
                "clarify/desktop/native/",
                "desktop/electron/native/mac_",
            )
        )
        or path in {"apple_clarity_provider.py", "clarify/desktop/core_audio.py"}
    ):
        return {"macOS"}
    if path.startswith(
        ("windows_", "scripts/windows_", "installer/", "portable_update_windows.")
    ) or path.endswith((".ps1", "-windows.txt")):
        return {"Windows"}
    return (
        {"Windows", "macOS"} if impact.base_jobs(path) & impact.DESKTOP_BUILD else set()
    )


def desktop_notes(changelog):
    """Classify reviewed Unreleased bullets without guessing from commit subjects."""
    text = re.sub(r"<!--.*?-->", "", changelog, flags=re.DOTALL)
    parts = re.split(r"^## \[Unreleased\]\s*$", text, flags=re.MULTILINE)
    release.require(len(parts) == 2, "Expected one Unreleased section")
    notes = {}
    heading = "Unclassified"
    for line in parts[1].splitlines():
        if line.startswith(("## ", "[Unreleased]:")):
            break
        if line.startswith("### "):
            heading = line[4:].strip()
        elif (
            line.startswith(("- ", "* "))
            and line[2:].strip()
            and heading not in {"iPhone", "iOS", "Mobile", "Server"}
        ):
            notes.setdefault(heading, []).append(line[2:].strip())
    return notes


def recommendation(plan, notes, platforms):
    """Advisory only. Never promote a larger version to escape a reservation."""

    def decision(action, reason, kind=None):
        option = plan["choices"].get(kind)
        if option and not option["can_prepare"]:
            action, reason = (
                "review",
                f"Resolve the blocked {kind} line before choosing a version.",
            )
            kind = option = None
        return {
            "action": action,
            "reason": reason,
            "bump": kind,
            "version": option["first_free"] if option else None,
        }

    public, packaged = (
        release.version(plan[k]) for k in ("public_version", "packaged_version")
    )
    if public > packaged:
        return decision(
            "finalize",
            "Record the published desktop version before preparing another one.",
        )
    if platforms is None:
        return decision("review", "The complete change range could not be verified.")
    if not platforms:
        return decision("wait", "No desktop product files changed.")
    if not notes:
        return decision(
            "review",
            "Check the affected files for user impact. No desktop change is documented.",
        )
    kinds = set(notes)
    if "Breaking" in kinds:
        return decision(
            "review", "Review compatibility and approve a migration plan.", "major"
        )
    if kinds - {"Hotfix", "Fixed", "Security", "Added"}:
        return decision(
            "review", "Classify the desktop changes before choosing a version."
        )
    if "Hotfix" in kinds:
        if "Added" in kinds:
            return decision("review", "Separate the urgent fix from new features.")
        return decision(
            "hotfix", "Validate the urgent fix before an out-of-cycle release.", "patch"
        )
    if "Added" in kinds:
        return decision("weekly", "New compatible desktop functionality.", "minor")
    return decision("weekly", "Compatible desktop fixes.", "patch")


def desktop_plan(api):
    source = release.sha(api.request("GET", "/git/ref/heads/main")["object"]["sha"])
    _, match, _ = release.desktop_metadata(api, source)
    plan = release.desktop_version_plan(api, match[1])
    tag = "v" + plan["public_version"]
    base, _, comparison = compare(api, tag, source)
    files = comparison["files"]
    paths = {f["filename"] for f in files} | {
        f["previous_filename"] for f in files if "previous_filename" in f
    }
    # A full GitHub comparison page can hide files. Use the same pinned Git
    # objects locally, never the caller's working tree or a moving branch.
    if len(files) >= 300:
        try:
            paths = set(impact.changed_paths(".", base, source))
        except (OSError, subprocess.SubprocessError):
            paths = None
    affected = {path: desktop_platforms(path) for path in sorted(paths or ())}
    platforms = sorted(set().union(*affected.values())) if paths is not None else None
    notes = desktop_notes(api.file("CHANGELOG.md", source))
    advice = recommendation(plan, notes, platforms)
    ci = source_ci(api, source, "desktop")
    intent = release.intent_at(api, source)
    blockers = []
    pending = (
        intent
        and release.deferred_desktop(intent)
        and release.version(intent["version"]) > release.version(plan["public_version"])
    )
    if (
        pending
        and intent["evidence"]["public_version"] == plan["public_version"]
        and verified(lambda: release.dedicated_plan(api, source, intent))["state"]
        == "verified"
    ):
        advice = {
            "action": "inspect_candidate",
            "reason": "Review the prepared source with status before another build.",
            "version": intent["version"],
            "bump": None,
        }
        runs = candidates(
            api, "desktop", source, release.build_tag(intent, source), intent["version"]
        )
        if not any(
            item["producer"]["state"] == "verified"
            for run in runs
            for item in run["artifacts"]
        ):
            blockers.append("No verified candidate producer and artifact.")
    else:
        blockers.append("No verified desktop preparation for this main commit.")
        if pending and advice["action"] != "finalize":
            advice = {
                "action": "review",
                "version": None,
                "bump": None,
                "reason": f"Inspect the earlier {intent['version']} intent and its original merge before preparing again.",
            }
    if ci["coverage"] != "verified":
        blockers.append("Full desktop CI coverage is unverified for this commit.")
    blockers.append(
        "Artifact bytes, native acceptance and publication permissions require separate verification."
    )
    return {
        "source_sha": source,
        **plan,
        "changes": {
            "compare_url": f"https://github.com/{release.REPOSITORY}/compare/{base}...{source}",
            "commits": comparison["total_commits"],
            "changed_paths": len(paths) if paths is not None else None,
            "recent_subjects": [
                row["commit"]["message"].partition("\n")[0]
                for row in comparison.get("commits", [])
                if len(row["parents"]) == 1
            ][-10:],
            "desktop_paths": [path for path, targets in affected.items() if targets],
            "platforms": platforms,
            "desktop_notes": notes,
        },
        "recommendation": advice,
        "ci": ci,
        "publication_blockers": blockers,
    }


def included_changes(api, component, source, target_tag, previous_tag):
    published = [
        row
        for row in api.pages("/releases")
        if not row.get("draft")
        and not row.get("prerelease")
        and row.get("published_at")
    ]
    target = component_tag(component, target_tag)
    eligible = []
    for row in published:
        try:
            order = component_tag(component, row.get("tag_name"))
        except release.ReleaseError:
            continue
        if order < target:
            eligible.append((order, row["tag_name"]))
    if previous_tag:
        release.require(
            previous_tag in [tag for _, tag in eligible],
            "Previous tag must be an earlier published release of this component",
        )
    elif eligible:
        previous_tag = max(eligible)[1]
    else:
        return {
            "state": "unknown",
            "reason": "No previous published component tag is observable on GitHub",
        }
    base, path, comparison = compare(api, previous_tag, source)
    commits = api.pages(path, "commits")
    release.require(
        len(commits) == comparison.get("total_commits"),
        "Included-change range is incomplete",
    )
    return {
        "state": "observed",
        "previous_tag": previous_tag,
        "previous_source_sha": base,
        "source_sha": source,
        "scope": "All repository commits in this component release range; shared changes are included",
        "compare_url": f"https://github.com/{release.REPOSITORY}/compare/{quote(previous_tag, safe='')}...{source}",
        "commits": [
            {
                "sha": release.sha(row["sha"]),
                "subject": row["commit"]["message"].splitlines()[0],
            }
            for row in commits
        ],
    }


def candidates(api, component, source, tag, target_version):
    runs = api.pages(
        f"/actions/workflows/{release.WORKFLOWS[component]}/runs?head_sha={source}",
        "workflow_runs",
    )
    records = []
    for run in runs:
        if run.get("head_sha") != source or run.get("head_branch") != tag:
            continue
        record = run_record(run)
        record["artifacts"] = []
        run_id, attempt = int(run["id"]), int(run.get("run_attempt", 1))
        name = (
            f"desktop-candidate-{run_id}-{attempt}"
            if component == "desktop"
            else f"clarify-testflight-candidate-{run_id}-{attempt}"
        )
        for artifact in api.pages(f"/actions/runs/{run_id}/artifacts", "artifacts"):
            if artifact.get("name") != name:
                continue
            item = {
                key: artifact.get(key) for key in ("id", "name", "digest", "expired")
            }
            item["producer"] = {"state": "unverified"}
            if component == "desktop":
                from scripts import release_candidate

                expected = release_candidate.identity(
                    source,
                    "refs/tags/" + tag,
                    run_id,
                    attempt,
                    "stable",
                    target_version,
                )
                item["producer"] = verified(
                    lambda: release_candidate.authenticate(
                        api, expected, artifact["id"], artifact.get("digest")
                    )
                )
            record["artifacts"].append(item)
        records.append(record)
    return records


def report(api, component, source, *, tag=None, previous_tag=None):
    release.require(component in release.WORKFLOWS, "Select desktop or mobile")
    source = release.sha(source)
    intent = release.intent_at(api, source)
    if component == "desktop":
        _, match, _ = release.desktop_metadata(api, source)
        target_version = match[1]
        if intent and release.deferred_desktop(intent):
            target_version = intent["version"]
        expected_tag = "v" + target_version
        build = None
    else:
        app = release.decode(api.file("mobile/app.json", source))["expo"]
        target_version, build = app["version"], app["ios"]["buildNumber"]
        release.build_number(build)
        expected_tag = "ios/v" + target_version + "-build" + build
    release.version(target_version)
    release.require(
        tag is None or tag == expected_tag, "Tag differs from selected source metadata"
    )
    tag = expected_tag
    tag_sha = release.tag_source(api, tag)
    release.require(
        tag_sha is None or tag_sha == source, "Tag points to another source"
    )
    result = {
        "schema": 1,
        "repository": release.REPOSITORY,
        "component": component,
        "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_sha": source,
        "version": target_version,
        "build": build,
        "tag": tag,
        "tag_state": "matching" if tag_sha else "missing",
        "main_source": verified(lambda: release.require_main_source(api, source)),
        "preparation": {"state": "missing"},
    }
    if intent is not None:
        if intent["component"] == component and release.release_tag(intent) == tag:
            result["preparation"] = verified(
                lambda: release.dedicated_plan(api, source, intent)
            )
        else:
            result["preparation"] = {
                "state": "unverified",
                "reason": "Intent identifies another component or version",
            }
    ci = source_ci(api, source, component)
    result["ci"] = ci
    result["included_changes"] = included_changes(
        api, component, source, tag, previous_tag
    )
    producer_tag = (
        release.build_tag(intent, source)
        if intent and intent["component"] == component
        else tag
    )
    if producer_tag != tag:
        result["candidate_tag"] = producer_tag
    result["candidates"] = candidates(
        api, component, source, producer_tag, target_version
    )
    result["acceptance"] = {
        "state": "unknown",
        "reason": "Candidate acceptance was not authenticated by this report",
    }
    publication = api.request("GET", "/releases/tags/" + tag, missing=True)
    result["publication"] = {
        "state": "observed"
        if publication
        else "unknown"
        if component == "mobile"
        else "missing",
        "reason": "GitHub metadata does not prove candidate bytes, native acceptance or Apple availability",
    }
    if publication:
        result["publication"].update(
            {
                key: publication.get(key)
                for key in ("draft", "prerelease", "published_at")
            }
        )
    if (
        result["main_source"]["state"] != "verified"
        or result["preparation"]["state"] != "verified"
    ):
        action = "Review exact source and release preparation evidence"
    elif ci["coverage"] != "verified":
        action = "Inspect or complete exact-source component CI coverage"
    elif not result["candidates"]:
        action = "Request candidate creation through the existing release workflow"
    elif any(run["status"] != "completed" for run in result["candidates"]):
        action = "Wait for the observed candidate workflow to finish, then repeat this report"
    elif any(run["conclusion"] != "success" for run in result["candidates"]):
        action = "Inspect the failed candidate workflow before any retry or publication"
    elif component == "desktop":
        action = "Verify the candidate files, native acceptance on each included platform and publication state"
    else:
        action = "Reconcile TestFlight candidate and Apple availability through the existing App Store handoff"
    result["next_action"] = action
    return result


def human_report(result):
    lines = [
        f"{result['component']} {result['version']} ({result['tag']})",
        "Source: " + result["source_sha"],
        f"Preparation: {result['preparation']['state']}; tag: {result['tag_state']}",
        f"CI: {result['ci'].get('status', result['ci']['state'])}; coverage: {result['ci']['coverage']}",
        f"Candidate runs: {len(result['candidates'])}; acceptance: {result['acceptance']['state']}",
        f"Publication: {result['publication']['state']} (unverified)",
    ]
    for run in result["candidates"]:
        lines.append(
            f"  Run {run['run_id']} attempt {run['attempt']}: {run['status']} / {run['conclusion']}"
        )
        for artifact in run["artifacts"]:
            lines.append(
                f"    Artifact {artifact['id']}: {artifact['digest']}; producer {artifact['producer']['state']}; payload unverified"
            )
    changes = result["included_changes"]
    if changes["state"] == "observed":
        lines.append("Included changes since " + changes["previous_tag"] + ":")
        lines.extend(
            "  " + row["sha"][:12] + " " + row["subject"] for row in changes["commits"]
        )
    else:
        lines.append("Included changes: unknown. " + changes["reason"])
    lines.append("Next: " + result["next_action"])
    return "\n".join(lines)
