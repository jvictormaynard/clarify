"""Prepare reviewed client releases and promote only their exact green source.

This module uses the GitHub API and the shared CI evidence authenticator. It does
not execute version files, accept arbitrary repositories, or accept arbitrary refs.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ci import evidence
from ci.tasks import release_jobs

REPOSITORY = "jvictormaynard/clarify"
INTENT = ".github/release-intent.json"
CI_PATH = ".github/workflows/ci.yml"
WORKFLOWS = {"desktop": "release.yml", "mobile": "ios-testflight.yml"}
LAST_WINDOWS_ONLY_DESKTOP_VERSION = "0.18.0"
MACOS_ZIP = "Clarify-macos-arm64.zip"
MACOS_CHECKSUM = MACOS_ZIP + ".sha256"
WINDOWS_UPDATE_ASSETS = {
    "Clarify-portable-update.json",
    "Clarify-portable-update.json.sig",
}
ASSETS = {
    "Clarify.exe",
    "Clarify.exe.sha256",
    "Clarify.sbom.json",
    "Clarify-qt-sources.zip",
    "Clarify-windows-x64.zip",
    "sox-14.4.2-source.tar.gz",
} | WINDOWS_UPDATE_ASSETS
COMMON_CHECKS = {"CI required", "Repository and delivery policy"}
COMMUNITY_NOTICE = """This is an unsigned community portable release.

Windows SmartScreen may show a warning because the executable does not have a paid Authenticode publisher signature. Verify Clarify.exe with Clarify.exe.sha256 before launching it.

This portable release includes Ed25519-authenticated update metadata. Starting with v0.5.0, Clarify checks for newer stable releases and can install them automatically when enabled in Settings. Updates wait until work is complete and Settings are closed, then restart the app. If startup fails, the previous executable is restored.

The Windows executable is still unsigned. The sponsored Authenticode MSI and its separate signed-CAB update channel remain disabled."""


class ReleaseError(ValueError):
    """An unverified release must have no publication effects."""


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def exact_keys(value, keys):
    require(
        isinstance(value, dict) and set(value) == set(keys),
        "Invalid release intent fields",
    )


def version(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value),
        "Use stable X.Y.Z without leading zeros",
    )
    parts = tuple(map(int, value.split(".")))
    require(
        all(part <= 65535 for part in parts), "Version exceeds Windows version limits"
    )
    return parts


def desktop_requires_macos(channel, target_version):
    require(channel in {"preview", "stable"}, "Unknown candidate channel")
    parts = version(target_version)
    return channel == "preview" or parts > version(LAST_WINDOWS_ONLY_DESKTOP_VERSION)


def desktop_assets(channel, target_version=LAST_WINDOWS_ONLY_DESKTOP_VERSION):
    """The versionless stable inventory is the legacy Windows asset set."""
    macos = desktop_requires_macos(channel, target_version)
    assets = set(ASSETS)
    if channel == "preview":
        assets.difference_update(WINDOWS_UPDATE_ASSETS)
        assets.add("Clarify-preview.json")
    if macos:
        assets.update({MACOS_ZIP, MACOS_CHECKSUM})
    return assets


def changelog_section(changelog, target):
    """Return one dated release section without adjacent versions or link indexes."""
    version(target)
    text = changelog.replace("\r\n", "\n")
    headings = list(
        re.finditer(r"^## \[" + re.escape(target) + r"\][^\n]*$", text, re.MULTILINE)
    )
    require(len(headings) == 1, "Changelog must contain exactly one release section")
    heading = headings[0]
    require(
        re.fullmatch(
            r"## \[" + re.escape(target) + r"\] - \d{4}-\d{2}-\d{2}",
            heading.group(),
        ),
        "Changelog release section must have a date",
    )
    remainder = text[heading.end() :]
    boundary = re.search(r"^## |^\[[^\]\n]+\]:", remainder, re.MULTILINE)
    section = remainder[: boundary.start() if boundary else len(remainder)].strip()
    visible = re.sub(r"<!--.*?-->", "", section, flags=re.DOTALL)
    require(
        any(
            line.strip().strip("-*+ ")
            for line in visible.splitlines()
            if not line.lstrip().startswith("#")
        ),
        "Changelog release section must describe changes",
    )
    return section


def community_release_notes(changelog, tag, intent=None):
    require(isinstance(tag, str) and tag.startswith("v"), "Use a stable vX.Y.Z tag")
    link = f"blob/{tag}/CHANGELOG.md"
    if intent:
        require(
            deferred_desktop(intent) and release_tag(intent) == tag,
            "Unexpected release intent",
        )
        changelog = release_changelog(changelog, intent)
        # A deferred tag predates the dated entry. Link the actual public range.
        link = f"compare/v{intent['evidence']['public_version']}...{tag}"
    section = changelog_section(changelog, tag[1:])
    distribution = "The downloads on this page are for Windows.\n\n"
    if desktop_requires_macos("stable", tag[1:]):
        distribution = (
            "Download `Clarify-windows-x64.zip` for Windows or "
            f"`{MACOS_ZIP}` for a Mac with Apple Silicon and macOS 13 or later.\n\n"
            f"Verify the macOS ZIP with `{MACOS_CHECKSUM}` before opening it.\n\n"
            "#### Windows\n\n"
        )
    return (
        section
        + f"\n\n[Full changelog](https://github.com/{REPOSITORY}/{link})"
        + "\n\n### Distribution\n\n"
        + distribution
        + COMMUNITY_NOTICE
        + "\n"
    )


def write_release_notes(tag, output):
    require(isinstance(tag, str) and tag.startswith("v"), "Use a stable vX.Y.Z tag")
    version(tag[1:])
    require(output, "Release notes need an output file")
    try:
        changelog = subprocess.run(
            ["git", "show", f"refs/tags/{tag}:CHANGELOG.md"],
            check=True,
            capture_output=True,
            encoding="utf-8",
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise ReleaseError("Cannot read CHANGELOG.md from the release tag") from error
    intent = None
    if f"## [{tag[1:]}]" not in changelog:
        intent = validate_intent(
            decode(
                subprocess.check_output(
                    ["git", "show", f"refs/tags/{tag}:{INTENT}"], encoding="utf-8"
                )
            )
        )
    Path(output).write_text(
        community_release_notes(changelog, tag, intent), encoding="utf-8", newline="\n"
    )


def sha(value):
    require(
        isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value),
        "Expected an exact commit SHA",
    )
    return value


def build_number(value):
    require(
        isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,8}", value),
        "Use a positive decimal mobile build number",
    )
    return int(value)


def preview_tag(source, run_id, run_attempt=1):
    sha(source)
    require(
        isinstance(run_id, str) and re.fullmatch(r"[1-9][0-9]*", run_id),
        "Preview requires a workflow run ID",
    )
    require(
        type(run_attempt) is int and 1 <= run_attempt <= 100, "Invalid preview attempt"
    )
    return "preview/" + run_id + "-" + str(run_attempt) + "-" + source[:12]


def prepare_desktop_preview(root, source, run_id, run_attempt=1):
    """Disable the feed in disposable build inputs; never change a stable tag."""
    tag = preview_tag(source, run_id, run_attempt)
    policy = root / "distribution/portable-update-policy.json"
    payload = decode(policy.read_text(encoding="utf-8"))
    require(payload.get("channel") == "stable", "Expected the pinned stable policy")
    module = (root / "version.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "([0-9.]+)"$', module, re.MULTILINE)
    require(match is not None, "Cannot read the packaged version")
    version(match[1])
    # load_policy rejects any channel except stable before creating a transport.
    # The build's payload check still verifies these exact generated input bytes.
    payload["channel"] = "preview"
    policy.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    identity = {
        "schema": 1,
        "channel": "preview",
        "source_sha": source,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "tag": tag,
        "version": match[1],
        "updater_enabled": False,
    }
    output = root / "dist/Clarify-preview.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    return identity


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON fields are not allowed")
        result[key] = value
    return result


def decode(data):
    return json.loads(data, object_pairs_hook=object_pairs)


def validate_intent(intent):
    exact_keys(
        intent, {"schema", "component", "version", "base_sha", "notes", "evidence"}
    )
    require(
        type(intent["schema"]) is int and intent["schema"] == 2,
        "Unsupported release intent schema",
    )
    require(intent["component"] in WORKFLOWS, "Unknown release component")
    version(intent["version"])
    sha(intent["base_sha"])
    require(
        isinstance(intent["notes"], str) and 1 <= len(intent["notes"].strip()) <= 12000,
        "Release notes are required (maximum 12000 characters)",
    )
    evidence = intent["evidence"]
    if intent["component"] == "desktop":
        # The reviewed source authorizes a build. Native acceptance can only
        # identify the final packaged candidate, so it belongs to publication.
        fields = {"report_url"}
        # Older sealed candidates did not record their public baseline.
        if isinstance(evidence, dict) and "public_version" in evidence:
            fields.add("public_version")
            require(
                version(evidence["public_version"]) < version(intent["version"]),
                "Desktop target must follow its public version",
            )
        if isinstance(evidence, dict) and "review" in evidence:
            require(
                "public_version" in fields,
                "Pin the public desktop version with the review",
            )
            fields.add("review")
            reviewed_notes(evidence["review"], intent["base_sha"])
        exact_keys(evidence, fields)
    else:
        mobile_fields = {
            "build",
            "highest_build",
            "pending_builds_checked",
            "checked_at",
            "report_url",
        }
        # Older, already sealed TestFlight intents predate this field.
        if isinstance(evidence, dict) and "public_version" in evidence:
            mobile_fields.add("public_version")
            major, minor, patch = version(evidence["public_version"])
            require(
                version(intent["version"])
                in {
                    (major, minor, patch + 1),
                    (major, minor + 1, 0),
                    (major + 1, 0, 0),
                },
                "Choose the next patch, minor or major from the public App Store version",
            )
        if isinstance(evidence, dict) and "internal_testing" in evidence:
            mobile_fields.add("internal_testing")
            require(
                type(evidence["internal_testing"]) is bool,
                "Internal TestFlight selection must be a boolean",
            )
        exact_keys(evidence, mobile_fields)
        require(
            evidence["pending_builds_checked"] is True,
            "Check App Store Connect builds and pending submissions before reserving a build",
        )
        require(
            build_number(evidence["build"]) > build_number(evidence["highest_build"]),
            "Mobile build is already reserved or uploaded",
        )
        try:
            checked = datetime.strptime(
                evidence["checked_at"], "%Y-%m-%dT%H:%M:%SZ"
            ).replace(tzinfo=timezone.utc)
        except (TypeError, ValueError) as error:
            raise ReleaseError("Use a UTC App Store Connect check timestamp") from error
        require(checked.year >= 2026, "Invalid App Store Connect check timestamp")
    require(
        isinstance(evidence["report_url"], str)
        and re.fullmatch(
            r"https://github\.com/jvictormaynard/clarify/(?:issues|pull|actions/runs)/[1-9][0-9]*(?:#[A-Za-z0-9_-]+)?",
            evidence["report_url"],
        ),
        "Evidence must link to a canonical GitHub report or workflow run",
    )
    return intent


def release_tag(intent):
    if intent["component"] == "desktop":
        return "v" + intent["version"]
    return "ios/v" + intent["version"] + "-build" + intent["evidence"]["build"]


def deferred_desktop(intent):
    # Older, already sealed desktop releases were prepared on their stable tag.
    return intent["component"] == "desktop" and "public_version" in intent["evidence"]


def candidate_tag(source):
    return "desktop-candidate-" + sha(source)


def build_tag(intent, source):
    return candidate_tag(source) if deferred_desktop(intent) else release_tag(intent)


def preparation_branch(intent):
    suffix = "-" + intent["base_sha"][:12] if deferred_desktop(intent) else ""
    return "release-preparation/" + release_tag(intent) + suffix


def preparation_title(intent):
    return "release: prepare " + intent["component"] + " " + release_tag(intent)


class GitHub:
    """Small stdlib transport. The injectable base URL is used only by tests."""

    def __init__(self, token, base_url="https://api.github.com"):
        require(bool(token), "A configured GitHub token is required")
        self.token = token
        self.base = base_url + "/repos/" + REPOSITORY

    def request(self, method, path, body=None, *, missing=False):
        require(
            path.startswith("/") and ".." not in path.split("/"), "Invalid API path"
        )
        request = Request(
            self.base + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                data = response.read()
                return decode(data) if data else None
        except HTTPError as error:
            if missing and error.code == 404:
                return None
            raise ReleaseError(f"GitHub {method} failed: HTTP {error.code}") from error

    def pages(self, path, key=None):
        rows = []
        separator = "&" if "?" in path else "?"
        for page in range(1, 11):
            result = self.request("GET", f"{path}{separator}per_page=100&page={page}")
            items = result[key] if key else result
            require(isinstance(items, list), "Invalid paginated GitHub response")
            rows.extend(items)
            if len(items) < 100:
                return rows
        raise ReleaseError("GitHub pagination exceeded the release safety limit")

    def file(self, path, ref, *, missing=False):
        item = self.request(
            "GET", "/contents/" + path + "?ref=" + quote(ref, safe=""), missing=missing
        )
        if item is None:
            return None
        require(
            item.get("type") == "file" and item.get("encoding") == "base64",
            "Expected a source file",
        )
        return base64.b64decode(item["content"]).decode("utf-8")


def validate_run(api, run, expected_sha=None):
    require(
        run.get("repository", {}).get("full_name") == REPOSITORY
        and run.get("head_repository", {}).get("full_name") == REPOSITORY,
        "CI must run in the canonical repository",
    )
    require(
        run.get("event") == "push" and run.get("head_branch") == "main",
        "CI must be a main push run",
    )
    require(
        run.get("status") == "completed" and run.get("conclusion") == "success",
        "CI is not green",
    )
    require(
        run.get("path") in {CI_PATH, CI_PATH + "@main", CI_PATH + "@refs/heads/main"},
        "Unexpected CI workflow path",
    )
    workflow = api.request("GET", f"/actions/workflows/{int(run['workflow_id'])}")
    require(
        workflow.get("path") == CI_PATH and workflow.get("name") == "CI",
        "Unexpected CI workflow identity",
    )
    source = sha(run.get("head_sha"))
    require(
        expected_sha is None or source == expected_sha,
        "CI SHA does not match the release source",
    )
    return source


def internal_ci_proof(api, run, source):
    """Bind internal reuse to successful installed coverage in one CI attempt."""
    validate_run(api, run, source)
    attempt = int(run.get("run_attempt", 1))
    jobs = api.pages(f"/actions/runs/{int(run['id'])}/attempts/{attempt}/jobs", "jobs")
    coverage = {
        "Mobile checks": ["Check Expo configuration"],
        "ios validation / Native keyboard and library tests": [
            "Test Swift contracts",
            "Test native keyboard and library integration",
            "Test installed keyboard typing and activation",
        ],
        "CI required": [],
    }
    pr_attempt = None
    pr_jobs = []
    result_jobs = []
    task_by_job = {
        "Mobile checks": "mobile",
        "ios validation / Native keyboard and library tests": "ios",
    }
    if any(
        not any(
            job.get("name") == name and job.get("conclusion") == "success"
            for job in jobs
        )
        for name in task_by_job
    ):
        receipt = evidence.release_receipt(api, run, source)
        reused = set(receipt["reused"])
        if reused & {"mobile", "ios"}:
            pr_attempt = decode(receipt["needs"]["plan"]["outputs"]["reuse"])
            pr_run_id = pr_attempt["run_id"]
            pr_attempt_number = pr_attempt["attempt"]
            pr_head = receipt["source"]["parents"][1]
            pr_run = api.request("GET", f"/actions/runs/{pr_run_id}")
            evidence.complete(pr_run)
            require(
                pr_run["id"] == pr_run_id
                and pr_run["run_attempt"] == pr_attempt_number
                and pr_run["head_sha"] == pr_head,
                "Authenticated PR CI attempt changed",
            )
            pr_jobs = api.pages(
                f"/actions/runs/{pr_run_id}/attempts/{pr_attempt_number}/jobs", "jobs"
            )
            current_pr = api.request("GET", f"/actions/runs/{pr_run_id}")
            evidence.complete(current_pr)
            require(
                current_pr["id"] == pr_run_id
                and current_pr["run_attempt"] == pr_attempt_number
                and current_pr["head_sha"] == pr_head,
                "Authenticated PR CI attempt changed during verification",
            )
    else:
        reused = set()
    for name, steps in coverage.items():
        from_pr = task_by_job.get(name) in reused
        producer_jobs = pr_jobs if from_pr else jobs
        matches = [job for job in producer_jobs if job.get("name") == name]
        require(
            len(matches) == 1, "Internal CI proof job missing or duplicated: " + name
        )
        job = matches[0]
        require(
            job.get("status") == "completed" and job.get("conclusion") == "success",
            "Internal CI proof job is not green: " + name,
        )
        for step_name in steps:
            found = [
                step for step in job.get("steps", []) if step.get("name") == step_name
            ]
            require(
                len(found) == 1
                and found[0].get("status") == "completed"
                and found[0].get("conclusion") == "success",
                "Internal CI proof step is not green: " + step_name,
            )
        record = {"job_id": job["id"], "name": name, "steps": steps}
        if from_pr:
            record.update(run_id=pr_attempt["run_id"], attempt=pr_attempt["attempt"])
        result_jobs.append(record)
    current = api.request("GET", f"/actions/runs/{int(run['id'])}")
    require(
        current.get("id") == run["id"]
        and int(current.get("run_attempt", 1)) == attempt,
        "Internal CI proof attempt changed during verification",
    )
    validate_run(api, current, source)
    return {
        "source": source,
        "run_id": run["id"],
        "attempt": attempt,
        "workflow": CI_PATH,
        "jobs": result_jobs,
        "internalManualReturn": True,
    }


def intent_at(api, source):
    data = api.file(INTENT, source, missing=True)
    return None if data is None else validate_intent(decode(data))


def check_metadata(api, intent, source):
    target = intent["version"]
    base = intent["base_sha"]
    if intent["component"] == "desktop":
        base_module, before, base_package = desktop_metadata(api, base)
        current_module, after, current_package = desktop_metadata(api, source)
        previous, current = before[1], after[1]
        if deferred_desktop(intent):
            require(
                current_module == base_module
                and current_package == base_package
                and version(target) > version(previous),
                "Desktop preparation must keep the packaged version unchanged",
            )
            require_history_review(api, intent)
            release_changelog(api.file("CHANGELOG.md", source), intent)
            return
        require(current == target, "Desktop intent and packaged version differ")
        expected_module = re.sub(
            r'(?m)^__version__ = "[0-9.]+"$',
            '__version__ = "' + target + '"',
            base_module,
        )
        base_package["version"] = target
        require(
            current_module == expected_module and current_package == base_package,
            "Only desktop version values can change in release metadata",
        )
        changelog = api.file("CHANGELOG.md", source)
        require(
            re.search(
                r"^## \[" + re.escape(target) + r"\] - \d{4}-\d{2}-\d{2}$",
                changelog,
                re.MULTILINE,
            ),
            "Desktop changelog must contain the prepared release",
        )
        require(version(target) > version(previous), "Desktop version must increase")
    else:
        current_doc = decode(api.file("mobile/app.json", source))
        previous_doc = decode(api.file("mobile/app.json", base))
        current = current_doc["expo"]
        previous = previous_doc["expo"]
        require(
            current["version"] == target
            and current["ios"]["buildNumber"] == intent["evidence"]["build"],
            "Mobile intent and app identity differ",
        )
        require(
            build_number(current["ios"]["buildNumber"])
            > build_number(previous["ios"]["buildNumber"]),
            "Mobile build must increase",
        )
        if "public_version" not in intent["evidence"]:
            require(
                version(target) >= version(previous["version"]),
                "Legacy mobile version cannot decrease",
            )
        previous["version"] = target
        previous["ios"]["buildNumber"] = intent["evidence"]["build"]
        require(
            current_doc == previous_doc,
            "Only mobile version and build can change in release metadata",
        )


def dedicated_plan(api, source, intent):
    summaries = api.pages(f"/commits/{source}/pulls")
    candidates = []
    for summary in summaries:
        pr = api.request("GET", f"/pulls/{int(summary['number'])}")
        if pr.get("merged") and pr.get("merge_commit_sha") == source:
            candidates.append(pr)
    # A prior intent on a later ordinary code or documentation commit is inert.
    if not candidates or not any(
        pr.get("head", {}).get("ref") == preparation_branch(intent) for pr in candidates
    ):
        return False
    require(
        len(candidates) == 1, "Release source must identify one merged preparation PR"
    )
    pr = candidates[0]
    require(
        pr.get("state") == "closed" and pr.get("title") == preparation_title(intent),
        "Unexpected preparation PR identity",
    )
    require(
        pr.get("base", {}).get("ref") == "main"
        and pr["base"].get("repo", {}).get("full_name") == REPOSITORY
        and pr["head"].get("repo", {}).get("full_name") == REPOSITORY,
        "Preparation PR must belong to canonical main",
    )
    merger = pr.get("merged_by", {}).get("login", "")
    require(
        bool(re.fullmatch(r"[A-Za-z0-9-]+", merger)),
        "Preparation PR needs a maintainer merge",
    )
    permission = api.request("GET", "/collaborators/" + merger + "/permission")
    require(
        permission.get("permission") in {"admin", "maintain", "write"},
        "Preparation PR must be approved by a maintainer merge",
    )
    files = api.pages(f"/pulls/{int(pr['number'])}/files")
    allowed = (
        {INTENT, "CHANGELOG.md", "version.py", "package.json"}
        if intent["component"] == "desktop"
        else {INTENT, "mobile/app.json"}
    )
    if deferred_desktop(intent):
        allowed = {INTENT}
    paths = {item["filename"] for item in files}
    require(
        INTENT in paths
        and paths <= allowed
        and all(item["status"] in {"added", "modified"} for item in files),
        "Preparation PR must contain only its release metadata",
    )
    comparison = api.request("GET", f"/compare/{intent['base_sha']}...{source}")
    require(
        comparison.get("status") == "ahead"
        and comparison.get("total_commits", 999) <= 10,
        "Prepared source does not follow the reviewed base",
    )
    changes = comparison.get("files", [])
    require(
        {item["filename"] for item in changes} == paths
        and all(item["status"] in {"added", "modified"} for item in changes),
        "Source changed after preparation; prepare and validate it again",
    )
    check_metadata(api, intent, source)
    return True


def check_jobs(api, run, component):
    attempt = int(run.get("run_attempt", 1))
    jobs = api.pages(f"/actions/runs/{int(run['id'])}/attempts/{attempt}/jobs", "jobs")
    require(component in WORKFLOWS, "Unknown release component")
    required = COMMON_CHECKS
    for name in required:
        matches = [job for job in jobs if job.get("name") == name]
        require(
            len(matches) == 1
            and matches[0].get("conclusion") == "success"
            and matches[0].get("status") == "completed",
            "Required CI job is not green: " + name,
        )

    coverage = evidence.release_coverage(api, run, run["head_sha"])
    require(
        release_jobs(component) <= coverage,
        "Authenticated CI coverage is incomplete for " + component,
    )


def create_tag(api, tag, source):
    obj = api.request(
        "POST",
        "/git/tags",
        {
            "tag": tag,
            "message": "Clarify " + tag,
            "object": source,
            "type": "commit",
        },
    )
    api.request(
        "POST", "/git/refs", {"ref": "refs/tags/" + tag, "sha": sha(obj["sha"])}
    )


def tag_source(api, tag):
    ref = api.request("GET", "/git/ref/tags/" + tag, missing=True)
    if ref is None:
        return None
    obj = ref["object"]
    for _ in range(5):
        if obj.get("type") == "commit":
            return sha(obj["sha"])
        require(obj.get("type") == "tag", "Unsupported release tag object")
        obj = api.request("GET", "/git/tags/" + sha(obj["sha"]))["object"]
    raise ReleaseError("Release tag nesting exceeds the safety limit")


def existing_publication(api, intent):
    if intent["component"] != "desktop":
        return False
    release = api.request("GET", "/releases/tags/" + release_tag(intent), missing=True)
    if release is None:
        return False
    assets = [asset["name"] for asset in release.get("assets", [])]
    expected = desktop_assets("stable", intent["version"])
    require(
        not release.get("draft")
        and not release.get("prerelease")
        and len(assets) == len(expected)
        and set(assets) == expected,
        "Existing release is incomplete; inspect it without replacing assets",
    )
    return True


def published_desktop_version(releases):
    published = [
        row["tag_name"][1:]
        for row in releases
        if not row.get("draft")
        and not row.get("prerelease")
        and row.get("published_at")
        and re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", row.get("tag_name", ""))
    ]
    require(published, "No published desktop version found")
    return max(published, key=version)


def compare(api, previous_tag, source):
    base = tag_source(api, previous_tag)
    require(base is not None, "Previous published tag has no source")
    path = f"/compare/{base}...{source}"
    comparison = api.request("GET", path)
    require(
        comparison.get("status") in {"ahead", "identical"}
        and comparison.get("merge_base_commit", {}).get("sha") == base,
        "Previous published source is not an ancestor of the selected source",
    )
    return base, path, comparison


def desktop_history(api, public, source):
    """Partition the exact comparison into first-parent integrations, oldest first."""
    base, path, comparison = compare(api, "v" + public, source)
    rows = comparison["commits"]
    count = comparison["total_commits"]
    if len(rows) < count:
        rows = api.pages(path, "commits")
    commits = {sha(row["sha"]): row for row in rows}
    require(
        len(commits) == len(rows) == count and base not in commits,
        "Incomplete or duplicate desktop history",
    )
    chain = []
    cursor = source
    while cursor != base:
        require(
            cursor in commits and commits[cursor]["parents"] and len(chain) < count,
            "Public release is not on the first-parent history of main",
        )
        chain.append(cursor)
        cursor = sha(commits[cursor]["parents"][0]["sha"])
    # Assign shared ancestors once, to the earliest change that brought them in.
    groups = {}
    for key in reversed(chain):
        group = groups[key] = []
        pending = [key]
        while pending:
            commit = pending.pop()
            if commit not in commits:
                continue
            row = commits.pop(commit)
            group.append(
                {"sha": commit, "subject": row["commit"]["message"].partition("\n")[0]}
            )
            pending.extend(sha(parent["sha"]) for parent in row["parents"])
    require(not commits, "Unaccounted commits in desktop history")
    return base, comparison, groups


PUBLIC_KINDS = ("Breaking", "Added", "Fixed", "Security", "Hotfix")
EXCLUSIONS = {"Internal", "OtherPlatform", "Reverted", "Duplicate"}


def reviewed_notes(review, source):
    """Each integration has one release bullet or a documented exclusion."""
    exact_keys(review, {"public_sha", "source_sha", "changes"})
    sha(review["public_sha"])
    require(
        review["source_sha"] == source, "Main changed. Review the new desktop range."
    )
    changes = review["changes"]
    require(isinstance(changes, dict), "Expected desktop decisions keyed by SHA")
    notes = {}
    for commit, decision in changes.items():
        sha(commit)
        exact_keys(decision, {"kind", "text"})
        kind, text = decision["kind"], decision["text"]
        require(
            isinstance(kind, str) and (kind in PUBLIC_KINDS or kind in EXCLUSIONS),
            f"Unclassified desktop change {commit}",
        )
        require(
            isinstance(text, str)
            and text.strip()
            and text.isprintable()
            and "<!--" not in text,
            "Each change needs one visible note or exclusion reason",
        )
        if kind in PUBLIC_KINDS:
            notes.setdefault(kind, []).append(text.strip())
    return notes


def desktop_bump(notes):
    if "Hotfix" in notes and ("Added" in notes or "Breaking" in notes):
        return None
    if "Breaking" in notes:
        return "major"
    if "Added" in notes:
        return "minor"
    return "patch" if notes else None


def require_history_review(api, intent):
    evidence = intent["evidence"]
    review = evidence.get("review")
    require(review, "Run desktop-plan and review every change before preparation")
    source = intent["base_sha"]
    base, _, groups = desktop_history(api, evidence["public_version"], source)
    require_review_range(review, base, groups)
    notes = reviewed_notes(review, source)
    bump = desktop_bump(notes)
    require(bump, "No public desktop changes or mixed hotfix and features")
    before = version(evidence["public_version"])
    after = version(intent["version"])
    actual = next(
        kind
        for kind, old, new in zip(("major", "minor", "patch"), before, after)
        if new != old
    )
    require(bump == actual, "Version does not match the reviewed desktop changes")


def require_review_range(review, base, groups):
    require(
        review["public_sha"] == base and review["changes"].keys() == groups.keys(),
        "Desktop review must cover exactly the current public-to-main range",
    )


def render_desktop_notes(intent):
    notes = reviewed_notes(intent["evidence"]["review"], intent["base_sha"])
    require(desktop_bump(notes), "No publishable desktop notes")
    return "\n\n".join(
        "### " + kind + "\n\n" + "\n".join("- " + text for text in notes[kind])
        for kind in PUBLIC_KINDS
        if kind in notes
    )


def desktop_version_plan(api, packaged):
    """Keep immutable tag reservations distinct from the version users received."""
    public = published_desktop_version(api.pages("/releases"))
    public_parts = version(public)
    major, minor, patch = public_parts
    packaged_parts = version(packaged)
    reserved = {
        row["name"][1:]
        for row in api.pages("/tags")
        if re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", row["name"])
        and version(row["name"][1:]) > public_parts
    }
    choices = {}
    for kind, (x, y, z) in {
        "patch": (major, minor, patch + 1),
        "minor": (major, minor + 1, 0),
        "major": (major + 1, 0, 0),
    }.items():
        target = f"{x}.{y}.{z}"
        # Only an unbroken sequence of occupied tags can force a patch gap.
        # Never roll a reservation into a different minor or major.
        while f"{x}.{y}.{z}" in reserved:
            z += 1
        free = f"{x}.{y}.{z}" if max(x, y, z) <= 65535 else None
        choices[kind] = {
            "target": target,
            "first_free": free,
            "can_prepare": free is not None
            and version(free) > packaged_parts >= public_parts,
        }
    return {
        "public_version": public,
        "packaged_version": packaged,
        "reserved_versions": sorted(reserved, key=version),
        "choices": choices,
    }


def require_desktop_target(plan, target):
    require(
        any(
            option["can_prepare"] and target == option["first_free"]
            for option in plan["choices"].values()
        ),
        "Desktop target unavailable. Run desktop-plan and review public and reserved versions.",
    )


def require_new_desktop_release(api, intent, *, draft_id=None):
    if intent["component"] != "desktop":
        return
    target = version(intent["version"])
    releases = api.pages("/releases")
    for release in releases:
        tag = release.get("tag_name", "")
        if tag == release_tag(intent) and release.get("draft"):
            require(
                draft_id is not None and release.get("id") == draft_id,
                "Inspect the existing release draft before continuing",
            )
        if release.get("draft") or release.get("prerelease"):
            continue
        if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
            continue
        require(
            version(tag[1:]) < target,
            "Desktop release is superseded by an equal or newer published version",
        )
    baseline = intent["evidence"].get("public_version")
    if baseline:
        require(
            published_desktop_version(releases) == baseline,
            "Public desktop version changed after preparation. Review the release again.",
        )


def mobile_upload_never_started(jobs):
    gates = [job for job in jobs if job.get("name") == "release_gate"]
    if len(gates) != 1:
        return False
    if gates[0].get("conclusion") == "skipped":
        # Tests/status/availability inputs cannot sign or upload.
        return True
    uploads = [job for job in jobs if job.get("name") == "Test, sign and upload iOS"]
    if (
        gates[0].get("status") != "completed"
        or len(uploads) != 1
        or uploads[0].get("status") != "completed"
    ):
        return False
    gate_result = gates[0].get("conclusion")
    upload_result = uploads[0].get("conclusion")
    if gate_result in {"failure", "cancelled", "timed_out"}:
        return upload_result == "skipped"
    steps = [
        step
        for step in uploads[0].get("steps", [])
        if step.get("name") == "Upload directly to App Store Connect"
    ]
    return (
        gate_result == "success"
        and upload_result == "failure"
        and len(steps) == 1
        and steps[0].get("status") == "completed"
        and steps[0].get("conclusion") == "skipped"
    )


def publication_runs(api, intent, source):
    runs = []
    for run in api.pages(
        f"/actions/workflows/{WORKFLOWS[intent['component']]}/runs?head_sha={source}",
        "workflow_runs",
    ):
        if (
            run.get("event") not in {"push", "workflow_dispatch"}
            or run.get("head_sha") != source
            or run.get("head_branch") != build_tag(intent, source)
        ):
            continue
        if intent["component"] == "mobile":
            jobs = api.pages(
                f"/actions/runs/{int(run['id'])}/jobs?filter=latest", "jobs"
            )
            if mobile_upload_never_started(jobs):
                attempts = int(run.get("run_attempt", 1))
                require(1 <= attempts <= 100, "Publication retry limit exceeded")
                if all(
                    mobile_upload_never_started(
                        api.pages(
                            f"/actions/runs/{int(run['id'])}/attempts/{attempt}/jobs",
                            "jobs",
                        )
                    )
                    for attempt in range(1, attempts)
                ):
                    continue
        runs.append(run)
    return runs


def require_main_source(api, source):
    """Require the exact reviewed source to remain reachable in canonical main."""
    source = sha(source)
    main = sha(api.request("GET", "/git/ref/heads/main")["object"]["sha"])
    if main == source:
        return
    comparison = api.request("GET", f"/compare/{source}...{main}")
    require(
        comparison.get("status") == "ahead"
        and comparison.get("merge_base_commit", {}).get("sha") == source,
        "Reviewed source is not reachable in canonical main",
    )


def promote(api, event, *, components=WORKFLOWS):
    require(
        event.get("repository", {}).get("full_name") == REPOSITORY,
        "Unexpected event repository",
    )
    supplied = event["workflow_run"]
    run = api.request("GET", f"/actions/runs/{int(supplied['id'])}")
    source = validate_run(api, run, supplied.get("head_sha"))
    require_main_source(api, source)
    intent = intent_at(api, source)
    if intent is None:
        return "no-intent"
    component = intent["component"]
    if component not in components:
        return "component-disabled"
    if not dedicated_plan(api, source, intent):
        return "no-preparation-pr"
    check_jobs(api, run, component)
    internal_testing = component == "mobile" and intent["evidence"].get(
        "internal_testing"
    )
    if internal_testing:
        internal_ci_proof(api, run, source)
    tag = build_tag(intent, source)
    existing = tag_source(api, tag)
    require(
        existing is None or existing == source,
        "Existing tag points to another source; never move it",
    )
    if existing_publication(api, intent):
        require(
            existing == source and tag_source(api, release_tag(intent)) == source,
            "Published release has no matching source tag",
        )
        return "already-published"
    require_new_desktop_release(api, intent)
    if deferred_desktop(intent):
        require(
            tag_source(api, release_tag(intent)) is None, "Stable tag already reserved"
        )
        _, match, _ = desktop_metadata(api, source)
        require_desktop_target(desktop_version_plan(api, match[1]), intent["version"])
    if publication_runs(api, intent, source):
        require(existing == source, "Publication run has no matching source tag")
        return "already-dispatched"
    # Recheck immediately before mutation. A later main push cannot move this tag.
    require_main_source(api, source)
    if existing is None:
        create_tag(api, tag, source)
    # GITHUB_TOKEN-created tag pushes do not start workflows. Dispatch explicitly.
    api.request(
        "POST",
        f"/actions/workflows/{WORKFLOWS[intent['component']]}/dispatches",
        {
            "ref": tag,
            "inputs": {
                "source_sha": source,
                **(
                    {
                        "mode": "testflight",
                        **({"internal_testing": "true"} if internal_testing else {}),
                    }
                    if component == "mobile"
                    else {"action": "build-candidate", "channel": "stable"}
                ),
            },
        },
    )
    return "dispatched"


def verify_source(api, component, source, tag, *, reuse_proof=None):
    """Authorize tested source through the reviewed intent and canonical CI gate."""
    require_main_source(api, source)
    intent = intent_at(api, source)
    require(
        intent is not None
        and intent["component"] == component
        and release_tag(intent) == tag,
        "Publication requires the reviewed release intent and exact tag",
    )
    require(
        tag_source(api, build_tag(intent, source)) == source,
        "Immutable tag does not match publication source",
    )
    require(
        dedicated_plan(api, source, intent),
        "Publication source has no dedicated merged preparation PR",
    )
    runs = api.pages(
        f"/actions/workflows/ci.yml/runs?head_sha={source}&event=push", "workflow_runs"
    )
    require(bool(runs), "No post-merge CI exists for the publication source")
    run = max(runs, key=lambda item: (item["id"], item.get("run_attempt", 1)))
    validate_run(api, run, source)
    check_jobs(api, run, component)
    if reuse_proof is not None:
        require(component == "mobile", "CI reuse is only for internal TestFlight")
        reuse_proof.update(internal_ci_proof(api, run, source))
    return intent


def verify_publication(
    api,
    component,
    source,
    tag,
    run_id,
    run_attempt=1,
    *,
    availability_only=False,
    reuse_proof=None,
):
    require(
        component == "mobile", "Desktop publication requires an authenticated candidate"
    )
    intent = verify_source(api, component, source, tag, reuse_proof=reuse_proof)
    if availability_only:
        require(component == "mobile", "Availability mode is only for TestFlight")
        return "availability"
    if existing_publication(api, intent):
        return "skip"
    require_new_desktop_release(api, intent)
    if component == "mobile":
        prior = [
            run
            for run in publication_runs(api, intent, source)
            if int(run["id"]) != int(run_id)
            # A first attempt still queued behind this serialized workflow has
            # never uploaded. A queued retry can have earlier upload history.
            and not (run.get("status") == "queued" and run.get("run_attempt") == 1)
        ]
        if prior:
            require(
                all(
                    run.get("status") == "completed"
                    and run.get("conclusion") == "success"
                    for run in prior
                ),
                "A prior upload run exists; inspect or rerun that run",
            )
            return "skip"
        require(1 <= int(run_attempt) <= 100, "Publication retry limit exceeded")
        uploaded = False
        for attempt in range(1, int(run_attempt)):
            jobs = api.pages(
                f"/actions/runs/{int(run_id)}/attempts/{attempt}/jobs", "jobs"
            )
            for job in jobs:
                for step in job.get("steps", []):
                    if step.get("name") == "Upload directly to App Store Connect":
                        outcome = step.get("conclusion")
                        require(
                            outcome in {"success", "skipped"},
                            "Prior upload outcome is ambiguous; inspect Apple and use mode=availability",
                        )
                        uploaded = uploaded or outcome == "success"
        if uploaded:
            return "availability"
    return "publish"


def desktop_metadata(api, source):
    module = api.file("version.py", source)
    match = re.search(r'^__version__ = "([0-9.]+)"$', module, re.MULTILINE)
    require(match is not None, "Cannot read desktop version without executing source")
    version(match[1])
    package = decode(api.file("package.json", source))
    require(
        package["version"] == match[1], "Desktop package and executable versions differ"
    )
    return module, match, package


def release_changelog(changelog, intent, date=None):
    date = date or datetime.now(timezone.utc).date()
    target = intent["version"]
    public = intent["evidence"]["public_version"]
    if "review" in intent["evidence"]:
        notes = render_desktop_notes(intent)
        boundary = re.search(
            r"^## \[\d+\.\d+\.\d+\]|^\[Unreleased\]:", changelog, re.MULTILINE
        )
        require(
            boundary and f"## [{target}]" not in changelog,
            "Invalid desktop release history",
        )
        position = boundary.start()
        changelog = (
            changelog[:position]
            + f"## [{target}] - {date}\n\n{notes}\n\n"
            + changelog[position:]
        )
    else:
        # Reconstruct a historical tag prepared before review-backed notes.
        require(
            f"## [{target}]" not in changelog
            and changelog.count("## [Unreleased]") == 1,
            "Changelog release boundary is invalid",
        )
        changelog = changelog.replace(
            "## [Unreleased]", f"## [Unreleased]\n\n## [{target}] - {date}", 1
        )
    prefix = f"https://github.com/{REPOSITORY}/compare/"
    links = f"[Unreleased]: {prefix}v{target}...HEAD\n[{target}]: {prefix}v{public}...v{target}"
    if "review" in intent["evidence"] and "[Unreleased]:" not in changelog:
        result = changelog.rstrip() + "\n\n" + links + "\n"
    else:
        result, count = re.subn(
            rf"^\[Unreleased\]: {re.escape(prefix)}v[0-9.]+\.\.\.HEAD$",
            links,
            changelog,
            flags=re.MULTILINE,
        )
        require(count == 1, "Expected one changelog comparison link")
    section = changelog_section(result, target)
    if "review" in intent["evidence"]:
        require(section == notes, "Changelog does not match the reviewed desktop notes")
    return result


def version_files(module, package, target):
    version(target)
    match = re.search(r'(?m)^__version__ = "([0-9.]+)"$', module)
    require(match and package["version"] == match[1], "Desktop versions differ")
    return {
        "version.py": module[: match.start(1)] + target + module[match.end(1) :],
        "package.json": json.dumps({**package, "version": target}, indent=2) + "\n",
    }


def finalize_desktop(api, target):
    """Propose metadata only after the stable release and its assets are visible."""
    version(target)
    tag = "v" + target
    source = tag_source(api, tag)
    require(source, "No published desktop tag")
    intent = intent_at(api, source)
    require(
        intent
        and deferred_desktop(intent)
        and release_tag(intent) == tag
        and tag_source(api, candidate_tag(source)) == source,
        "Release has no matching desktop candidate",
    )
    require(existing_publication(api, intent), "Desktop release is not published")
    latest = api.request("GET", "/releases/latest")
    require(
        latest["tag_name"] == tag and latest.get("published_at"),
        "Expected the latest public release",
    )
    require_main_source(api, source)
    main = sha(api.request("GET", "/git/ref/heads/main")["object"]["sha"])
    module, match, package = desktop_metadata(api, main)
    if match[1] == target:
        return "already-finalized"
    require(version(match[1]) < version(target), "Never downgrade desktop metadata")
    changelog = api.file("CHANGELOG.md", main)
    require(
        "review" in intent["evidence"] or changelog == api.file("CHANGELOG.md", source),
        "Changelog advanced; reconcile newer notes before finalizing",
    )
    changes = version_files(module, package, target)
    changes["CHANGELOG.md"] = release_changelog(
        changelog, intent, latest["published_at"][:10]
    )
    return metadata_pr(
        api,
        main,
        "release-preparation/finalize-" + tag,
        "release: record desktop " + tag,
        changes,
        "Record the published desktop version and changelog. This PR does not build a candidate.",
    )


def prepare(api, component, target, evidence, notes, now=None):
    require(component in WORKFLOWS, "Unknown release component")
    now = now or datetime.now(timezone.utc)
    source = sha(api.request("GET", "/git/ref/heads/main")["object"]["sha"])
    intent = validate_intent(
        {
            "schema": 2,
            "component": component,
            "version": target,
            "base_sha": source,
            "notes": notes,
            "evidence": evidence,
        }
    )
    if component == "desktop":
        _, match, _ = desktop_metadata(api, source)
        plan = desktop_version_plan(api, match[1])
        require(
            evidence.get("public_version", plan["public_version"])
            == plan["public_version"],
            "Desktop public version changed. Review desktop-plan before preparation.",
        )
        require_desktop_target(plan, target)
        intent["evidence"] = {**evidence, "public_version": plan["public_version"]}
        require_history_review(api, intent)
    else:
        require(
            "public_version" in evidence,
            "Include the current public App Store version in the Apple check",
        )
        checked = datetime.strptime(
            evidence["checked_at"], "%Y-%m-%dT%H:%M:%SZ"
        ).replace(tzinfo=timezone.utc)
        require(
            0 <= (now - checked).total_seconds() <= 86400,
            "Repeat the App Store Connect check within 24 hours before preparation",
        )
    require(
        tag_source(api, release_tag(intent)) is None, "This release tag already exists"
    )
    changes = {}
    if component == "desktop":
        release_changelog(api.file("CHANGELOG.md", source), intent, now.date())
    else:
        app = decode(api.file("mobile/app.json", source))
        require(
            build_number(evidence["build"])
            > build_number(app["expo"]["ios"]["buildNumber"]),
            "Mobile build must increase",
        )
        app["expo"]["version"] = target
        app["expo"]["ios"]["buildNumber"] = evidence["build"]
        changes["mobile/app.json"] = (
            json.dumps(app, indent=2, ensure_ascii=False) + "\n"
        )
    changes[INTENT] = json.dumps(intent, indent=2, ensure_ascii=False) + "\n"
    body = (
        "Review the release notes, evidence and exact source before merging. "
        "Maintainer merge authorizes candidate creation after green main CI. "
        "Desktop publication requires acceptance of the packaged candidate.\n\n"
        + notes
        + "\n\nEvidence: "
        + evidence["report_url"]
    )
    if component == "desktop":
        body += "\n\n## Public desktop notes\n\n" + render_desktop_notes(intent)
    return metadata_pr(
        api,
        source,
        preparation_branch(intent),
        preparation_title(intent),
        changes,
        body,
    )


def metadata_pr(api, source, branch, title, changes, body):
    require(
        api.request("GET", "/git/ref/heads/" + branch, missing=True) is None,
        "Preparation branch exists; review that PR",
    )
    require(
        api.request("GET", "/git/ref/heads/main")["object"]["sha"] == source,
        "Main advanced; prepare again",
    )
    commit = api.request("GET", "/git/commits/" + source)
    tree = api.request(
        "POST",
        "/git/trees",
        {
            "base_tree": commit["tree"]["sha"],
            "tree": [
                {"path": path, "mode": "100644", "type": "blob", "content": content}
                for path, content in changes.items()
            ],
        },
    )
    commit = api.request(
        "POST",
        "/git/commits",
        {
            "message": title,
            "tree": tree["sha"],
            "parents": [source],
        },
    )
    api.request(
        "POST", "/git/refs", {"ref": "refs/heads/" + branch, "sha": commit["sha"]}
    )
    pr = api.request(
        "POST",
        "/pulls",
        {
            "head": branch,
            "base": "main",
            "title": title,
            "body": body,
            "draft": True,
        },
    )
    return pr["html_url"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "status",
            "desktop-plan",
            "desktop-dev",
            "finalize-desktop",
            "prepare",
            "promote",
            "verify",
            "notes",
            "preview-build",
        ],
    )
    parser.add_argument("--component", choices=list(WORKFLOWS))
    parser.add_argument("--version")
    parser.add_argument("--build", default="")
    parser.add_argument("--source-sha")
    parser.add_argument("--tag")
    parser.add_argument("--output")
    parser.add_argument("--previous-tag")
    parser.add_argument(
        "--review", type=Path, help="Validate a desktop-plan review JSON file"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--availability-only", action="store_true")
    parser.add_argument("--reuse-internal-ci", action="store_true")
    args = parser.parse_args()
    reuse_proof = {} if args.reuse_internal_ci else None
    try:
        if args.command == "desktop-dev":
            package = decode(Path("package.json").read_text(encoding="utf-8"))
            version_files(
                Path("version.py").read_text(encoding="utf-8"),
                package,
                package["version"],
            )
            print(
                json.dumps(
                    {
                        "channel": "development",
                        "version": package["version"],
                        "observed_at": datetime.now(timezone.utc).isoformat(),
                        "source_sha": sha(
                            subprocess.check_output(
                                ["git", "rev-parse", "HEAD"], text=True
                            ).strip()
                        ),
                        "dirty": bool(
                            subprocess.check_output(["git", "status", "--porcelain"])
                        ),
                    },
                    indent=2,
                )
            )
            return 0
        if args.command in {"status", "desktop-plan"}:
            from scripts import release_status

            require(
                os.environ.get("GITHUB_REPOSITORY", REPOSITORY) == REPOSITORY,
                "Use the canonical repository",
            )
            api = release_status.ReadOnlyGitHub(os.environ.get("GH_TOKEN", ""))
            if args.command == "desktop-plan":
                review = (
                    decode(args.review.read_text(encoding="utf-8"))
                    if args.review
                    else None
                )
                require(
                    not args.review or isinstance(review, dict),
                    "Expected a review object",
                )
                try:
                    plan = release_status.desktop_plan(api, review)
                except release_status.release.ReleaseError as error:
                    raise ReleaseError(str(error)) from error
                print(json.dumps(plan, indent=2))
                return 0
            result = release_status.report(
                api,
                args.component,
                args.source_sha,
                tag=args.tag,
                previous_tag=args.previous_tag,
            )
            print(
                json.dumps(result, indent=2)
                if args.json
                else release_status.human_report(result)
            )
            return 0
        if args.command == "preview-build":
            require(
                os.environ.get("GITHUB_REPOSITORY") == REPOSITORY
                and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
                and os.environ.get("GITHUB_REF", "").startswith("refs/heads/")
                and os.environ.get("GITHUB_SHA") == sha(args.source_sha),
                "Preview requires a manual branch dispatch and its exact SHA",
            )
            run_id = os.environ["GITHUB_RUN_ID"]
            prepare_desktop_preview(
                Path.cwd(),
                args.source_sha,
                run_id,
                int(os.environ.get("GITHUB_RUN_ATTEMPT", "1")),
            )
            return 0
        if args.command == "notes":
            write_release_notes(args.tag, args.output)
            return 0
        require(
            os.environ.get("GITHUB_REPOSITORY") == REPOSITORY,
            "Use the canonical repository",
        )
        api = GitHub(os.environ.get("GH_TOKEN", ""))
        if args.command == "finalize-desktop":
            require(
                os.environ.get("GITHUB_REF") == "refs/heads/main",
                "Run finalization from main",
            )
            result = finalize_desktop(api, args.version)
        elif args.command == "prepare":
            require(
                os.environ.get("GITHUB_REF") == "refs/heads/main",
                "Run preparation from main",
            )
            evidence = decode(os.environ.get("RELEASE_EVIDENCE", "{}"))
            require(
                (args.component == "mobile" and evidence.get("build") == args.build)
                or (args.component == "desktop" and not args.build),
                "Build input must match the mobile reservation evidence",
            )
            result = prepare(
                api,
                args.component,
                args.version,
                evidence,
                os.environ.get("RELEASE_NOTES", ""),
            )
        elif args.command == "promote":
            components = WORKFLOWS.keys()
            if os.environ.get("CLARIFY_RELEASE_PROMOTION_ENABLED") != "true":
                components = {
                    component
                    for component in WORKFLOWS
                    if os.environ.get(
                        f"CLARIFY_{component.upper()}_RELEASE_PROMOTION_ENABLED"
                    )
                    == "true"
                }
            require(bool(components), "Release promotion is disabled")
            require(
                os.environ.get("GITHUB_EVENT_NAME") == "workflow_run",
                "Use a completed CI event",
            )
            result = promote(
                api,
                decode(
                    Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")
                ),
                components=components,
            )
        else:
            require(
                os.environ.get("GITHUB_REF") == "refs/tags/" + (args.tag or ""),
                "Publication must dispatch an immutable tag",
            )
            require(
                os.environ.get("GITHUB_SHA") == args.source_sha,
                "Workflow source SHA differs from release source",
            )
            result = verify_publication(
                api,
                args.component,
                args.source_sha,
                args.tag,
                os.environ["GITHUB_RUN_ID"],
                int(os.environ.get("GITHUB_RUN_ATTEMPT", "1")),
                availability_only=args.availability_only,
                reuse_proof=reuse_proof,
            )
        if reuse_proof is not None:
            require(
                bool(reuse_proof) and bool(args.output),
                "Missing internal CI proof output",
            )
            path = Path(args.output)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(reuse_proof, indent=2) + "\n", encoding="utf-8")
        print(result)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write("result=" + result + "\n")
                if reuse_proof:
                    output.write("reuse_ci=true\n")
    except (
        ReleaseError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        subprocess.CalledProcessError,
    ) as error:
        # Source documents and HTTP bodies may contain credentials. Do not echo them.
        print(
            "Release gate failed. Check source, intent, CI, token permissions and evidence.",
            file=sys.stderr,
        )
        if isinstance(error, ReleaseError):
            print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
