"""Seal a desktop candidate, or publish its authenticated bytes without a build.

The build owns packaging and signing. This owner binds its exact outputs to a
successful producer and rejects ambiguous publication state. No retry overwrites
an artifact, tag or release asset.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from . import release_delivery as release
except ImportError:
    import release_delivery as release

require = release.require
allowed_assets = release.desktop_assets
WORKFLOW = ".github/workflows/release.yml"
BUILD_JOB = "Build desktop candidate"
WINDOWS_BUILD_JOB = "Build Windows candidate inputs"
WINDOWS_DOWNLOAD_STEP = "Download Windows candidate inputs"
MACOS_BUILD_JOB = "Build macOS candidate inputs"
STAGE_VERSION = "Stage reviewed desktop version in this checkout"
MACOS_BUILD_STEPS = (
    "Build Apple Silicon app",
    "Package and verify macOS candidate inputs",
    "Upload macOS candidate inputs",
)
MACOS_DOWNLOAD_STEP = "Download macOS candidate inputs"
MACOS_STAGE_STEP = "Stage verified macOS candidate inputs"
SEAL_STEP = "Seal desktop candidate"
MANIFEST = "Clarify-candidate.json"
MAX_BYTES = 1024 * 1024 * 1024


def positive(value):
    require(
        re.fullmatch(r"[1-9][0-9]*", str(value)) is not None,
        "Expected a positive identifier",
    )
    return int(value)


def digest(value):
    require(
        isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value),
        "Expected an exact SHA-256 artifact digest",
    )
    return value


def identity(source, source_ref, run_id, attempt, channel, version):
    release.sha(source)
    release.desktop_requires_macos(channel, version)
    run_id, attempt = positive(run_id), positive(attempt)
    require(attempt <= 100, "Candidate retry limit exceeded")
    if channel == "stable":
        tag = "v" + version
        require(
            source_ref
            in {"refs/tags/" + tag, "refs/tags/" + release.candidate_tag(source)},
            "Stable candidate requires its immutable source tag",
        )
    else:
        require(
            isinstance(source_ref, str)
            and source_ref.startswith("refs/heads/")
            and len(source_ref) > 11,
            "Preview requires an exact branch source",
        )
        tag = release.preview_tag(source, str(run_id), attempt)
    return {
        "schema": 1,
        "repository": release.REPOSITORY,
        "workflow": WORKFLOW,
        "job": BUILD_JOB,
        "source_sha": source,
        "source_ref": source_ref,
        "run_id": run_id,
        "run_attempt": attempt,
        "channel": channel,
        "version": version,
        "tag": tag,
    }


def file_record(path):
    require(
        path.is_file() and not path.is_symlink() and not path.is_junction(),
        "Candidate input must be a regular file",
    )
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            hasher.update(block)
    size = path.stat().st_size
    require(0 < size <= MAX_BYTES, "Invalid candidate asset size")
    return {"sha256": hasher.hexdigest(), "size": size}


def seal(inputs, output, expected):
    """Copy only final allowed files from build output into a new artifact root."""
    require(not output.exists(), "Candidate output already exists")
    allowed = allowed_assets(expected["channel"], expected["version"])
    forbidden = release.WINDOWS_UPDATE_ASSETS - allowed
    require(
        not any((inputs / name).exists() for name in forbidden),
        "Preview must have no update metadata",
    )
    # Build directories also contain intermediate SBOM and notice files. Only
    # allowlisted files cross this boundary; publication accepts no extras.
    records = {name: file_record(inputs / name) for name in sorted(allowed)}
    output.mkdir(parents=True)
    for name in sorted(allowed):
        shutil.copyfile(inputs / name, output / name)
    manifest = dict(expected, assets=records)
    (output / MANIFEST).write_text(
        json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    verify_directory(output, expected)
    return manifest


def verify_directory(directory, expected):
    require(
        directory.is_dir()
        and not directory.is_symlink()
        and not directory.is_junction(),
        "Invalid candidate directory",
    )
    document = release.decode((directory / MANIFEST).read_text(encoding="utf-8"))
    require(set(document) == set(expected) | {"assets"}, "Unexpected manifest fields")
    require(
        all(
            type(document.get(key)) is type(value) and document.get(key) == value
            for key, value in expected.items()
        ),
        "Candidate identity differs",
    )
    allowed = allowed_assets(expected["channel"], expected["version"])
    require(
        isinstance(document["assets"], dict) and set(document["assets"]) == allowed,
        "Candidate asset inventory differs",
    )
    require(
        {entry.name for entry in directory.iterdir()} == allowed | {MANIFEST},
        "Extra or missing candidate inputs",
    )
    for name in allowed | {MANIFEST}:
        record = file_record(directory / name)
        if name != MANIFEST:
            release.exact_keys(document["assets"][name], {"sha256", "size"})
            require(
                type(document["assets"][name]["size"]) is int
                and record == document["assets"][name],
                "Candidate asset hash or size differs: " + name,
            )
    return document


def extract(data, expected_digest, output, expected):
    require(
        "sha256:" + hashlib.sha256(data).hexdigest() == digest(expected_digest),
        "Downloaded artifact digest differs",
    )
    allowed = allowed_assets(expected["channel"], expected["version"]) | {MANIFEST}
    extract_files(data, allowed, output)


def extract_files(data, allowed, output):
    require(not output.exists(), "Artifact extraction destination already exists")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        names = [entry.orig_filename for entry in entries]
        require(
            len(names) == len(allowed) and set(names) == allowed,
            "Duplicate, escaping or unexpected archive paths",
        )
        require(
            sum(entry.file_size for entry in entries) <= MAX_BYTES,
            "Candidate archive exceeds size limit",
        )
        for entry in entries:
            mode = entry.external_attr >> 16
            require(
                not entry.is_dir()
                and not (mode and stat.S_IFMT(mode) not in {0, stat.S_IFREG}),
                "Archive contains a nonregular input",
            )
            require(
                not entry.flag_bits & 1 and 0 < entry.file_size <= MAX_BYTES,
                "Invalid archived asset",
            )
        output.mkdir(parents=True)
        for entry in entries:
            with (output / entry.filename).open("xb") as stream:
                stream.write(archive.read(entry))


def windows_producer_steps(channel):
    steps = [
        "Build portable executable",
        "Verify frozen portable replacement and recovery",
    ]
    if channel == "stable":
        steps.append("Sign portable update metadata")
    return steps


def producer_steps(channel, version, *, separate_windows=False):
    steps = [WINDOWS_DOWNLOAD_STEP] if separate_windows else []
    if release.desktop_requires_macos(channel, version):
        steps.extend([MACOS_DOWNLOAD_STEP, MACOS_STAGE_STEP])
    steps.extend([SEAL_STEP, "Attest candidate provenance", "Upload desktop candidate"])
    return steps


def verify_producer_job(jobs, job_name, attempt, required_steps):
    matches = [job for job in jobs if job.get("name") == job_name]
    require(
        len(matches) == 1
        and matches[0].get("status") == "completed"
        and matches[0].get("conclusion") == "success"
        and matches[0].get("run_attempt") == attempt,
        "Candidate build job is not successful: " + job_name,
    )
    previous = 0
    for name in required_steps:
        steps = [
            step for step in matches[0].get("steps", []) if step.get("name") == name
        ]
        require(
            len(steps) == 1
            and steps[0].get("status") == "completed"
            and steps[0].get("conclusion") == "success",
            "Missing successful producer step: " + name,
        )
        number = positive(steps[0].get("number"))
        require(number > previous, "Candidate steps are out of order: " + name)
        previous = number


def authenticate(api, expected, artifact_id, artifact_digest):
    """Authenticate live run, attempt, workflow, build steps and immutable artifact."""
    run_id, attempt, artifact_id = (
        expected["run_id"],
        expected["run_attempt"],
        positive(artifact_id),
    )
    artifact_digest = digest(artifact_digest)
    run = api.request("GET", f"/actions/runs/{run_id}")
    require(
        run.get("id") == run_id
        and run.get("run_attempt") == attempt
        and run.get("repository", {}).get("full_name") == release.REPOSITORY
        and run.get("head_repository", {}).get("full_name") == release.REPOSITORY
        and run.get("event") == "workflow_dispatch"
        and run.get("head_sha") == expected["source_sha"]
        and run.get("head_branch") == expected["source_ref"].split("/", 2)[2]
        and run.get("path") == WORKFLOW
        and run.get("status") == "completed"
        and run.get("conclusion") == "success",
        "Candidate producer identity, attempt or result differs",
    )
    workflow = api.request("GET", f"/actions/workflows/{positive(run['workflow_id'])}")
    require(
        workflow.get("path") == WORKFLOW and workflow.get("name") == "Desktop Release",
        "Unexpected producer workflow",
    )
    jobs = api.pages(f"/actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs")
    channel, version = expected["channel"], expected["version"]
    separate_windows = any(job.get("name") == WINDOWS_BUILD_JOB for job in jobs)
    stage = [STAGE_VERSION] if deferred(expected) else []
    require(
        not stage or separate_windows,
        "Candidate version requires separate platform builds",
    )
    if separate_windows:
        verify_producer_job(
            jobs,
            WINDOWS_BUILD_JOB,
            attempt,
            [
                *stage,
                *windows_producer_steps(channel),
                "Upload Windows candidate inputs",
            ],
        )
    else:
        # Legacy builds signed Windows metadata either side of macOS staging.
        # Both operations had to finish before the combined job sealed the files.
        verify_producer_job(
            jobs, BUILD_JOB, attempt, [*windows_producer_steps(channel), SEAL_STEP]
        )
    verify_producer_job(
        jobs,
        BUILD_JOB,
        attempt,
        producer_steps(channel, version, separate_windows=separate_windows),
    )
    if release.desktop_requires_macos(channel, version):
        verify_producer_job(
            jobs, MACOS_BUILD_JOB, attempt, [*stage, *MACOS_BUILD_STEPS]
        )
    artifact = api.request("GET", f"/actions/artifacts/{artifact_id}")
    listed = api.pages(f"/actions/runs/{run_id}/artifacts", "artifacts")
    name = f"desktop-candidate-{run_id}-{attempt}"
    matches = [row for row in listed if row.get("name") == name]
    require(
        len(matches) == 1
        and matches[0] == artifact
        and artifact.get("id") == artifact_id
        and artifact.get("name") == name
        and artifact.get("expired") is False
        and artifact.get("digest") == artifact_digest
        and artifact.get("workflow_run", {}).get("id") == run_id
        and artifact.get("workflow_run", {}).get("head_sha") == expected["source_sha"],
        "Candidate artifact identity or digest differs",
    )
    return artifact


NATIVE_CHECKS = (
    "install_and_launch",
    "upgrade",
    "dictation_start_stop",
    "cancel_and_restart",
    "global_shortcuts",
    "paste_and_focus",
    "failure_recovery",
    "data_migration",
)


def acceptance_template(manifest, artifact_digest, public_version):
    """Populate identities only. Native results must come from the testers."""
    require(
        deferred(manifest) and manifest["channel"] == "stable",
        "Expected a stable candidate",
    )
    require(
        release.version(public_version) < release.version(manifest["version"]),
        "Invalid upgrade baseline",
    )
    return {
        "schema": 3,
        "source_sha": manifest["source_sha"],
        "candidate_digest": digest(artifact_digest),
        "version": manifest["version"],
        "upgrade_from": public_version,
        "sha256": {
            name: manifest["assets"][name]["sha256"]
            for name in ("Clarify.exe", "Clarify-windows-x64.zip", release.MACOS_ZIP)
        },
        "windows": dict.fromkeys(NATIVE_CHECKS, "not_run"),
        "macos": dict.fromkeys(NATIVE_CHECKS, "not_run"),
        "checked_at": "",
        "report_url": "",
    }


def print_acceptance_template(directory, artifact_digest):
    manifest = release.decode((directory / MANIFEST).read_text(encoding="utf-8"))
    if manifest["channel"] == "preview":
        return
    intent = release.validate_intent(
        release.decode(Path(release.INTENT).read_text(encoding="utf-8"))
    )
    template = acceptance_template(
        manifest, artifact_digest, intent["evidence"]["public_version"]
    )
    print("\n### Native acceptance checklist\n")
    print("```clarify-candidate-acceptance")
    print(json.dumps(template, indent=2))
    print("```")


def acceptance(
    expected,
    artifact_digest,
    evidence,
    now=None,
    *,
    public_version=None,
    created_at=None,
):
    if deferred(expected):
        template = acceptance_template(expected, artifact_digest, public_version)
        require(
            isinstance(evidence, dict)
            and set(evidence) == set(template)
            and type(evidence["schema"]) is int,
            "Use schema 3 for native acceptance",
        )
        for key, value in template.items():
            if key in ("windows", "macos"):
                require(
                    evidence[key] == dict.fromkeys(value, "passed"),
                    f"Incomplete native acceptance for {key}",
                )
            elif key not in ("report_url", "checked_at"):
                require(
                    evidence[key] == value, "Acceptance differs from candidate: " + key
                )
    else:
        # Legacy candidates were sealed on the stable tag before native checklists.
        macos = release.desktop_requires_macos(expected["channel"], expected["version"])
        fields = {
            "schema",
            "source_sha",
            "candidate_digest",
            "windows_accepted",
            "checked_at",
            "report_url",
        }
        if macos:
            fields.add("macos_accepted")
        release.exact_keys(evidence, fields)
        require(
            type(evidence["schema"]) is int
            and evidence["schema"] == (2 if macos else 1)
            and evidence["source_sha"] == expected["source_sha"]
            and evidence["candidate_digest"] == digest(artifact_digest)
            and evidence["windows_accepted"] is True
            and (not macos or evidence["macos_accepted"] is True),
            "Native acceptance must cover the packaged candidate",
        )
    require(
        isinstance(evidence["report_url"], str)
        and re.fullmatch(
            r"https://github\.com/jvictormaynard/clarify/issues/[1-9][0-9]*(?:#issuecomment-[1-9][0-9]*)?",
            evidence["report_url"],
        ),
        "Use a canonical candidate acceptance report",
    )
    checked = datetime.strptime(evidence["checked_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )
    require(
        0 <= ((now or datetime.now(timezone.utc)) - checked).total_seconds() <= 86400,
        "Repeat native acceptance reporting within 24 hours",
    )

    if deferred(expected):
        require(
            isinstance(created_at, str)
            and datetime.fromisoformat(created_at) <= checked,
            "Acceptance predates the candidate artifact",
        )
    return checked


def verify_acceptance_report(
    api,
    expected,
    artifact_digest,
    evidence,
    now=None,
    *,
    public_version=None,
    created_at=None,
):
    checked = acceptance(
        expected,
        artifact_digest,
        evidence,
        now,
        public_version=public_version,
        created_at=created_at,
    )
    issue = evidence["report_url"].split("/issues/", 1)[1]
    path = (
        "/issues/comments/" + issue.split("#issuecomment-")[1]
        if "#issuecomment-" in issue
        else "/issues/" + issue
    )
    report = api.request("GET", path)
    require(
        report.get("html_url") == evidence["report_url"]
        and "pull_request" not in report,
        "Acceptance report identity differs",
    )
    actor = report.get("user", {}).get("login", "")
    require(
        re.fullmatch(r"[A-Za-z0-9-]+", actor) is not None,
        "Acceptance report has no maintainer",
    )
    require(
        api.request("GET", "/collaborators/" + actor + "/permission").get("permission")
        in {"write", "maintain", "admin"},
        "Acceptance needs a maintainer report",
    )
    blocks = re.findall(
        r"```clarify-candidate-acceptance\s*\n(.*?)\n```",
        report.get("body", ""),
        re.DOTALL,
    )
    require(len(blocks) == 1, "Canonical report must have one acceptance block")
    reported = release.decode(blocks[0])
    require(
        reported == evidence
        and all(type(reported[key]) is type(value) for key, value in evidence.items()),
        "Canonical report does not accept this exact candidate",
    )
    updated = datetime.strptime(report["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )
    # The check itself is already bounded to the last 24 hours.
    require(
        checked <= updated <= (now or datetime.now(timezone.utc)),
        "Canonical acceptance report is stale",
    )


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def download(api, path):
    """Keep the API token off the signed cross-origin download redirect."""
    require(
        path.startswith("/actions/artifacts/") or path.startswith("/releases/assets/"),
        "Invalid binary API path",
    )
    request = Request(
        api.base + path,
        headers={
            "Authorization": "Bearer " + api.token,
            "Accept": (
                "application/vnd.github+json"
                if path.startswith("/actions/artifacts/")
                else "application/octet-stream"
            ),
        },
    )
    try:
        response = build_opener(NoRedirect()).open(request, timeout=60)
    except HTTPError as error:
        require(error.code in {301, 302, 303, 307}, "Artifact download failed")
        location = error.headers.get("Location", "")
        parsed = urlsplit(location)
        require(
            parsed.scheme == "https"
            and parsed.username is None
            and parsed.password is None
            and (parsed.hostname or "").endswith(
                (".githubusercontent.com", ".blob.core.windows.net")
            ),
            "Unexpected artifact download host",
        )
        response = urlopen(location, timeout=60)
    with response:
        data = response.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "Download exceeds candidate limit")
    return data


def verify_provenance(directory, expected):
    allowed = allowed_assets(expected["channel"], expected["version"])
    for name in sorted(allowed | {MANIFEST}):
        subprocess.run(
            [
                "gh",
                "attestation",
                "verify",
                str(directory / name),
                "--repo",
                release.REPOSITORY,
                "--signer-workflow",
                release.REPOSITORY + "/" + WORKFLOW,
                "--source-digest",
                expected["source_sha"],
                "--source-ref",
                expected["source_ref"],
                "--signer-digest",
                expected["source_sha"],
                "--deny-self-hosted-runners",
            ],
            check=True,
        )


def verify_macos_payload(directory, version=None):
    package = directory / release.MACOS_ZIP
    checksum = file_record(package)["sha256"]
    line = f"{checksum}  {release.MACOS_ZIP}".encode("ascii")
    with (directory / release.MACOS_CHECKSUM).open("rb") as stream:
        require(
            stream.read(len(line) + 3) in {line, line + b"\n", line + b"\r\n"},
            "macOS ZIP checksum differs",
        )
    required = {
        "Clarify.app/Contents/Info.plist",
        "Clarify.app/Contents/MacOS/Clarify",
        "Clarify.app/Contents/Helpers/Clarify Desktop.app/Contents/MacOS/Clarify Desktop",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "Clarify-qt-NOTICES.txt",
        "Clarify-settings-NOTICES.txt",
        "Clarify-crypto-NOTICES.txt",
        "Clarify-macos-NOTICES.txt",
        "Clarify-macos.sbom.json",
    }
    with zipfile.ZipFile(package) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        files = {
            entry.filename
            for entry in entries
            if not entry.is_dir()
            and entry.file_size > 0
            and stat.S_IFMT(entry.external_attr >> 16) in {0, stat.S_IFREG}
        }
        require(
            len(names) == len(entries) and required <= files,
            "macOS ZIP is missing app or distribution files, or has duplicate entries",
        )
        require(
            sum(entry.file_size for entry in entries) <= MAX_BYTES
            and all(
                (name in required or name.startswith("Clarify.app/"))
                and "\\" not in name
                and not {"", ".", ".."}.intersection(name.removesuffix("/").split("/"))
                for name in names
            ),
            "macOS ZIP contains unsafe paths or exceeds its expanded size limit",
        )
        require(archive.testzip() is None, "macOS ZIP is corrupt")
        if version is not None:
            info = archive.getinfo("Clarify.app/Contents/Info.plist")
            require(info.file_size <= 1024 * 1024, "Oversized macOS bundle metadata")
            bundle = plistlib.loads(archive.read(info))
            require(
                isinstance(bundle, dict)
                and bundle.get("CFBundleShortVersionString") == version,
                "macOS app version differs from candidate",
            )


def stage_macos_inputs(incoming, output):
    """Keep downloaded inputs separate from verified Windows build outputs."""
    names = {release.MACOS_ZIP, release.MACOS_CHECKSUM}
    require(
        incoming.is_dir()
        and not incoming.is_symlink()
        and not incoming.is_junction()
        and {entry.name for entry in incoming.iterdir()} == names,
        "Unexpected macOS transfer inventory",
    )
    for name in names:
        file_record(incoming / name)
        require(not (output / name).exists(), "macOS output already exists: " + name)
    verify_macos_payload(incoming)
    for name in sorted(names):
        with (
            (incoming / name).open("rb") as source,
            (output / name).open("xb") as target,
        ):
            shutil.copyfileobj(source, target)


def verify_payload(directory, expected, *, building=False):
    """Recheck checksum, source licenses, archive membership and stable signature."""
    executable = file_record(directory / "Clarify.exe")
    require(
        (directory / "Clarify.exe.sha256").read_text(encoding="ascii").strip()
        == executable["sha256"] + "  Clarify.exe",
        "Executable checksum differs",
    )
    require(
        file_record(directory / "sox-14.4.2-source.tar.gz")["sha256"]
        == "b45f598643ffbd8e363ff24d61166ccec4836fea6d3888881b8df53e3bb55f6c",
        "SoX source digest differs",
    )
    with zipfile.ZipFile(directory / "Clarify-windows-x64.zip") as archive:
        names = archive.namelist()
        required = {
            "Clarify.exe",
            "Clarify.exe.sha256",
            "Clarify.sbom.json",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
            "Clarify-settings-NOTICES.txt",
            "Clarify-qt-NOTICES.txt",
            "Clarify-crypto-NOTICES.txt",
        }
        require(
            len(names) == len(set(names)) and set(names) == required,
            "Portable ZIP inventory differs",
        )
        for name in ("Clarify.exe", "Clarify.exe.sha256", "Clarify.sbom.json"):
            require(
                hashlib.sha256(archive.read(name)).hexdigest()
                == file_record(directory / name)["sha256"],
                "Portable ZIP bytes differ",
            )
    if expected["channel"] == "stable":
        # OpenSSL and gh are runner tools. The publisher installs no application
        # dependencies and has no signing key. Verify against its trusted pin.
        policy = release.decode(
            (
                Path(__file__).resolve().parents[1]
                / "distribution/portable-update-policy.json"
            ).read_text(encoding="utf-8")
        )
        public_key = base64.b64decode(policy["public_key"], validate=True)
        require(
            len(public_key) == 32
            and policy["channel"] == "stable"
            and policy["algorithm"] == "Ed25519"
            and policy["repository"] == release.REPOSITORY,
            "Invalid stable update pin",
        )
        metadata_path = directory / "Clarify-portable-update.json"
        signature_path = directory / "Clarify-portable-update.json.sig"
        require(
            0 < metadata_path.stat().st_size <= 16384
            and signature_path.stat().st_size == 64,
            "Invalid signed metadata size",
        )
        if building:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey,
            )

            Ed25519PublicKey.from_public_bytes(public_key).verify(
                signature_path.read_bytes(), metadata_path.read_bytes()
            )
        else:
            with tempfile.TemporaryDirectory(prefix="clarify-public-key-") as temporary:
                key_path = Path(temporary) / "public.der"
                key_path.write_bytes(
                    bytes.fromhex("302a300506032b6570032100") + public_key
                )
                subprocess.run(
                    [
                        "openssl",
                        "pkeyutl",
                        "-verify",
                        "-pubin",
                        "-inkey",
                        str(key_path),
                        "-keyform",
                        "DER",
                        "-rawin",
                        "-in",
                        str(metadata_path),
                        "-sigfile",
                        str(signature_path),
                    ],
                    check=True,
                    capture_output=True,
                )
        metadata = release.decode(metadata_path.read_text(encoding="utf-8"))
        require(
            metadata
            == {
                "schema_version": 1,
                "repository": release.REPOSITORY,
                "channel": "stable",
                "version": expected["version"],
                "tag": expected["tag"],
                "source_sha": expected["source_sha"],
                "asset": "Clarify.exe",
                "url": f"https://github.com/{release.REPOSITORY}/releases/download/{expected['tag']}/Clarify.exe",
                "sha256": executable["sha256"],
                "size": executable["size"],
            },
            "Signed update identity differs",
        )
    else:
        preview = release.decode(
            (directory / "Clarify-preview.json").read_text(encoding="utf-8")
        )
        require(
            preview
            == {
                "schema": 1,
                "channel": "preview",
                "source_sha": expected["source_sha"],
                "run_id": str(expected["run_id"]),
                "run_attempt": expected["run_attempt"],
                "tag": expected["tag"],
                "version": expected["version"],
                "updater_enabled": False,
            }
            and type(preview["schema"]) is int
            and type(preview["run_attempt"]) is int
            and preview["updater_enabled"] is False,
            "Preview identity differs",
        )
    if release.desktop_requires_macos(expected["channel"], expected["version"]):
        verify_macos_payload(directory, expected["version"])


def deferred(expected):
    return expected["source_ref"] == "refs/tags/" + release.candidate_tag(
        expected["source_sha"]
    )


def verify_source(
    api, expected, *, building=False, allow_published=False, draft_id=None
):
    if expected["channel"] == "stable":
        intent = release.verify_source(
            api, "desktop", expected["source_sha"], expected["tag"]
        )
        require(intent["version"] == expected["version"], "Reviewed version differs")
        if deferred(expected):
            require(
                release.deferred_desktop(intent), "Missing reviewed desktop baseline"
            )
            if building:
                require(
                    release.tag_source(api, expected["tag"]) is None,
                    "Stable tag already reserved",
                )
        else:
            require(
                not release.deferred_desktop(intent), "Use the reviewed candidate tag"
            )
        if not allow_published:
            release.require_new_desktop_release(api, intent, draft_id=draft_id)
        return intent
    else:
        # The producer run authenticates the exact historical branch SHA. A
        # subsequent branch push cannot change this candidate's source identity.
        release.sha(expected["source_sha"])


def release_state(api, expected, manifest, artifact_digest, *, downloaded=False):
    current = release.tag_source(api, expected["tag"])
    require(current in {None, expected["source_sha"]}, "Existing immutable tag differs")
    if expected["channel"] == "stable" and not deferred(expected):
        require(current == expected["source_sha"], "Stable tag is missing")
    existing = api.request(
        "GET", "/releases/tags/" + quote(expected["tag"], safe=""), missing=True
    )
    if existing is None:
        require(not downloaded, "Published release disappeared")
        require(
            not deferred(expected) or current is None,
            "Stable tag already reserved; inspect the interrupted publication",
        )
        return None
    require(
        current == expected["source_sha"]
        and existing.get("draft") is False
        and existing.get("prerelease") is (expected["channel"] == "preview")
        and f"Candidate {artifact_digest}" in existing.get("body", ""),
        "Existing release is partial or belongs to another candidate; inspect without replacing assets",
    )
    assets = api.pages(f"/releases/{positive(existing['id'])}/assets")
    require(
        len(assets) == len(manifest["assets"])
        and {asset.get("name") for asset in assets} == set(manifest["assets"]),
        "Existing release asset inventory differs",
    )
    for asset in assets:
        record = manifest["assets"][asset["name"]]
        require(
            asset.get("state") == "uploaded"
            and asset.get("size") == record["size"]
            and asset.get("digest") == "sha256:" + record["sha256"],
            "Existing release asset is uncertain or replaced",
        )
        data = download(api, f"/releases/assets/{positive(asset['id'])}")
        require(
            len(data) == record["size"]
            and hashlib.sha256(data).hexdigest() == record["sha256"],
            "Downloaded release asset differs",
        )
    return existing


def upload(api, release_id, name, path):
    request = Request(
        f"https://uploads.github.com/repos/{release.REPOSITORY}/releases/{positive(release_id)}/assets?name={quote(name, safe='')}",
        data=path.read_bytes(),
        method="POST",
        headers={
            "Authorization": "Bearer " + api.token,
            "Content-Type": "application/octet-stream",
            "Accept": "application/vnd.github+json",
        },
    )
    with build_opener(NoRedirect()).open(request, timeout=120) as response:
        return release.decode(response.read())


def publish(
    api,
    directory,
    expected,
    artifact_id,
    artifact_digest,
    evidence,
    *,
    provenance=verify_provenance,
    payload=verify_payload,
    uploader=upload,
):
    manifest = verify_directory(directory, expected)

    def authorize(*, allow_published=False, draft_id=None):
        artifact = authenticate(api, expected, artifact_id, artifact_digest)
        intent = verify_source(
            api, expected, allow_published=allow_published, draft_id=draft_id
        )
        if expected["channel"] == "stable":
            verify_acceptance_report(
                api,
                manifest,
                artifact_digest,
                evidence,
                public_version=intent["evidence"].get("public_version"),
                created_at=artifact.get("created_at"),
            )
        return intent

    authorize(allow_published=True)
    existing = release_state(api, expected, manifest, artifact_digest)
    if existing is not None:
        return "already-published"
    verify_source(api, expected)
    payload(directory, expected)
    provenance(directory, expected)
    # Recheck all identities and bytes after the slow read-only verification.
    require(
        verify_directory(directory, expected) == manifest,
        "Candidate changed during verification",
    )
    require(
        release_state(api, expected, manifest, artifact_digest) is None,
        "Publication state changed",
    )
    intent = authorize()
    if expected["channel"] == "preview":
        require(
            release.tag_source(api, expected["tag"]) is None,
            "Preview tag already exists; inspect the interrupted publication",
        )
        api.request(
            "POST",
            "/git/refs",
            {"ref": "refs/tags/" + expected["tag"], "sha": expected["source_sha"]},
        )
    if not deferred(expected):
        require(
            release.tag_source(api, expected["tag"]) == expected["source_sha"],
            "Tag changed before publication",
        )
    if expected["channel"] == "stable":
        changelog = api.file("CHANGELOG.md", expected["source_sha"])
        if deferred(expected):
            changelog = release.release_changelog(changelog, intent)
        notes = release.community_release_notes(changelog, expected["tag"])
    else:
        notes = "Manual preview. Packaged updates are disabled.\n"
    draft = api.request(
        "POST",
        "/releases",
        {
            "tag_name": expected["tag"],
            "target_commitish": expected["source_sha"],
            "name": "Clarify " + expected["tag"],
            "body": notes + "\nCandidate " + artifact_digest,
            "draft": True,
            "prerelease": expected["channel"] == "preview",
            "make_latest": "false",
        },
    )
    for name, record in manifest["assets"].items():
        require(file_record(directory / name) == record, "Asset changed before upload")
        asset = uploader(api, draft["id"], name, directory / name)
        require(
            asset.get("name") == name
            and asset.get("state") == "uploaded"
            and asset.get("size") == record["size"]
            and asset.get("digest") == "sha256:" + record["sha256"],
            "Upload outcome is uncertain; inspect the draft without retrying",
        )
    assets = api.pages(f"/releases/{positive(draft['id'])}/assets")
    require(
        len(assets) == len(manifest["assets"])
        and {item.get("name") for item in assets} == set(manifest["assets"]),
        "Draft inventory differs; inspect without replacing assets",
    )
    for asset in assets:
        record = manifest["assets"][asset["name"]]
        require(
            asset.get("state") == "uploaded"
            and asset.get("digest") == "sha256:" + record["sha256"]
            and asset.get("size") == record["size"],
            "Draft asset differs; inspect without replacing assets",
        )
    authorize(draft_id=positive(draft["id"]))
    if deferred(expected):
        # Only the publisher can claim the stable tag, after verifying all uploads.
        release.create_tag(api, expected["tag"], expected["source_sha"])
    require(
        release.tag_source(api, expected["tag"]) == expected["source_sha"],
        "Tag changed during upload",
    )
    api.request(
        "PATCH",
        f"/releases/{positive(draft['id'])}",
        {
            "draft": False,
            "make_latest": "true" if expected["channel"] == "stable" else "false",
        },
    )
    release_state(api, expected, manifest, artifact_digest, downloaded=True)
    if expected["channel"] == "stable":
        require(
            api.request("GET", "/releases/latest").get("id") == draft["id"],
            "Stable latest release does not identify the published candidate",
        )
    return "published"


def build_version(root, channel, source, ref, *, stage=False, check_staged=False):
    module = (root / "version.py").read_text(encoding="utf-8")
    package = release.decode((root / "package.json").read_text(encoding="utf-8"))
    target = package["version"]
    if channel == "stable" and ref == "refs/tags/" + release.candidate_tag(source):
        intent = release.validate_intent(
            release.decode((root / release.INTENT).read_text(encoding="utf-8"))
        )
        require(release.deferred_desktop(intent), "Missing desktop candidate intent")
        target = intent["version"]
        if check_staged:
            require(
                package["version"] == target, "Staged version differs from candidate"
            )
    files = release.version_files(module, package, target)
    if stage:
        require(
            channel == "stable" and ref == "refs/tags/" + release.candidate_tag(source),
            "Only a candidate checkout can stage a version",
        )
        for name, content in files.items():
            (root / name).write_text(content, encoding="utf-8")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["build-gate", "stage-version", "seal", "publish"]
    )
    parser.add_argument("--channel", choices=["preview", "stable"], required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--version")
    parser.add_argument("--check-staged", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--attempt", type=int)
    parser.add_argument("--artifact-id")
    parser.add_argument("--artifact-digest")
    parser.add_argument("--inputs", type=Path, default=Path("dist"))
    parser.add_argument("--output", type=Path, default=Path("candidate"))
    args = parser.parse_args()
    require(
        os.environ.get("GITHUB_REPOSITORY") == release.REPOSITORY
        and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
        "Use a canonical manual release action",
    )
    if args.command == "publish":
        api = release.GitHub(os.environ.get("GH_TOKEN", ""))
        require(
            os.environ.get("CLARIFY_RELEASE_PUBLICATION_ENABLED") == "true",
            "Candidate publication is disabled",
        )
        require(
            os.environ.get("GITHUB_REF") == "refs/heads/main",
            "Publish from the trusted main workflow",
        )
        run = api.request("GET", f"/actions/runs/{positive(args.run_id)}")
        source_ref = (
            "refs/tags/" if args.channel == "stable" else "refs/heads/"
        ) + run["head_branch"]
        expected = identity(
            args.source_sha,
            source_ref,
            args.run_id,
            args.attempt,
            args.channel,
            args.version,
        )
        authenticate(api, expected, args.artifact_id, args.artifact_digest)
        with tempfile.TemporaryDirectory(prefix="clarify-candidate-") as temporary:
            directory = Path(temporary) / "candidate"
            extract(
                download(api, f"/actions/artifacts/{positive(args.artifact_id)}/zip"),
                args.artifact_digest,
                directory,
                expected,
            )
            result = publish(
                api,
                directory,
                expected,
                args.artifact_id,
                args.artifact_digest,
                release.decode(os.environ.get("CANDIDATE_ACCEPTANCE", "{}")),
            )
        print(result)
    else:
        require(
            os.environ.get("GITHUB_SHA") == args.source_sha,
            "Build source must match the exact dispatched SHA",
        )
        target = build_version(
            Path.cwd(),
            args.channel,
            args.source_sha,
            os.environ["GITHUB_REF"],
            stage=args.command == "stage-version",
            check_staged=args.check_staged,
        )
        if args.command == "stage-version":
            return
        expected = identity(
            args.source_sha,
            os.environ["GITHUB_REF"],
            os.environ["GITHUB_RUN_ID"],
            os.environ["GITHUB_RUN_ATTEMPT"],
            args.channel,
            target,
        )
        if args.command == "build-gate":
            api = release.GitHub(os.environ.get("GH_TOKEN", ""))
            verify_source(api, expected, building=True)
            require(
                api.request(
                    "GET",
                    "/releases/tags/" + quote(expected["tag"], safe=""),
                    missing=True,
                )
                is None,
                "Release exists; select and inspect its existing candidate",
            )
            if output_file := os.environ.get("GITHUB_OUTPUT"):
                macos = release.desktop_requires_macos(
                    args.channel, expected["version"]
                )
                with Path(output_file).open(
                    "a", encoding="utf-8", newline="\n"
                ) as stream:
                    stream.write(f"macos_required={json.dumps(macos)}\n")
        else:
            verify_payload(args.inputs, expected, building=sys.platform == "win32")
            seal(args.inputs, args.output, expected)
        print(json.dumps(expected, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (
        release.ReleaseError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
        zipfile.BadZipFile,
    ):
        raise SystemExit(
            "Candidate action blocked. Check source, producer, artifact digest, acceptance and publication state. No automatic upload retry is allowed."
        ) from None
