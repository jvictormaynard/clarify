"""Conservative dependency selection for complete Git ranges and local changes."""

import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from ci.tasks import JOBS, QUEUE_ONLY
from scripts.sync_locales import CATALOG_PATH, DESKTOP_KEYS_PATH, native_catalog

DESKTOP_TESTS = {"python", "qt"}
DESKTOP_HOST = DESKTOP_TESTS | {"desktop_shell"}
DESKTOP_BUILD = DESKTOP_HOST | {"settings_browser", "package"}
# Dependency manifests also select the audit in select_jobs.
MACOS_ONLY = {
    "requirements-macos.txt",
    "requirements-runtime-macos.txt",
    "requirements-lock-macos.txt",
    "requirements-lock-runtime-macos.txt",
    "scripts/build-macos.sh",
    "scripts/build-macos-portaudio.sh",
    "scripts/macos_dependency_inventory.py",
    "scripts/package-macos-release.sh",
    ".github/actions/macos-desktop/action.yml",
}
SHARED_PACKAGING = {
    "scripts/portable_crypto_inventory.py",
    "scripts/qt_distribution.py",
    "scripts/qt_sources.json",
    "scripts/settings_inventory.py",
}
DESKTOP_ENTRYPOINTS = {
    "clarify/desktop/qml_app.py",
    "clarify/desktop/qml_electron.py",
    "clarify/desktop/qt_shell.py",
}
# These inputs also need the native Mac build.
MACOS_SHARED = {
    *SHARED_PACKAGING,
    *DESKTOP_ENTRYPOINTS,
    "apple_clarity_provider.py",
    "clarify/desktop/core_audio.py",
    "desktop/electron/main.cjs",
    "desktop/electron/host.cjs",
    "desktop/package.json",
    "desktop/package-lock.json",
    "desktop/scripts/package-electron.mjs",
    "scripts/install_bootstrap_tools.py",
    "tests/unit/test_core_audio.py",
    "tests/unit/test_macos_bindings.py",
}
RELEASE_INTENT = ".github/release-intent.json"
POLICY_TOOLS = {
    ".github/workflows/release-preparation.yml",
    ".github/workflows/release-promotion.yml",
    ".github/workflows/cache-seed.yml",
    ".github/workflows/cache-seed-ios.yml",
    ".github/workflows/retry-starved-ci.yml",
    "ci/tests/workflows.test.mjs",
    "desktop/bunfig.toml",
    "desktop/tsconfig.unit.json",
    "desktop/scripts/test-unit.mjs",
    "tests/contract/test_ios_ipa.py",
    "scripts/release_delivery.py",
    "scripts/release_candidate.py",
    "scripts/release_status.py",
    "scripts/app_store_handoff.py",
    "scripts/check_agent_skills.py",
    "scripts/locked.py",
    "scripts/setup-hooks.mjs",
    "hk.pkl",
    "mise.toml",
}
FULL_INPUTS = {
    "scripts/check_dependency_lock.py",
    "scripts/run_tests.py",
    "scripts/test_suites.py",
    "tests/__init__.py",
    "scripts/ci.py",
    "pyproject.toml",
    "tests/policy/test_delivery_policy.py",
    ".github/workflows/ci.yml",
}
SHARED_INPUTS = {"scripts/sync_locales.py"}
SERVER_INPUTS = {
    "computer_relay_protocol.py",
    "computer_relay_server.py",
    "computer_relay_client.py",
    "tests/integration/test_computer_relay.py",
    ".dockerignore",
    "dictionary_snippets.py",
    "clarify_account.py",
    "social_login.py",
    "account_history.py",
    "history_store.py",
    "secret_store.py",
    "provider_types.py",
    ".github/workflows/server-validation.yml",
}
IOS_INPUTS = {
    ".github/workflows/ios-validation.yml",
    ".github/workflows/ios-testflight.yml",
    ".github/workflows/ios-app-store.yml",
}
SETTINGS_INPUTS = {
    "clarify/desktop/qml_web_settings.py",
    "clarify/desktop/qml_settings.py",
    "clarify/desktop/qml_bridge.py",
    "clarify/desktop/history_view.py",
    "account_history.py",
    "clarify_account.py",
    "cloud_defaults.py",
    "computer_library.py",
    "dictionary_snippets.py",
    "history_store.py",
    "hotkey_config.py",
    "local_asr.py",
    "local_asr_product.py",
    "microphone_controls.py",
    "provider_registry.py",
    "apple_clarity_provider.py",
    "provider_types.py",
    "repositories.py",
    "secret_store.py",
    "social_login.py",
    "workflow_config.py",
    "tests/web_settings_fixture.py",
    "tests/contract/test_web_settings.py",
    "tests/contract/test_settings_navigation.py",
    "tests/contract/test_pyside6_qml_settings.py",
}
PACKAGE_INPUTS = SHARED_PACKAGING | {
    "build.bat",
    "scripts/build.ps1",
    "scripts/build-desktop.ps1",
    "scripts/windows-build-paths.ps1",
    "scripts/deploy.ps1",
    "scripts/deployment_profile_backup.py",
    "scripts/check_settings_payload.py",
    "scripts/desktop_payload.py",
    "scripts/qt_package_policy.py",
    "scripts/sox-runtime-manifest.json",
    "tests/policy/test_settings_packaging.py",
    "tests/contract/test_settings_inventory.py",
    "tests/integration/test_settings_inventory.py",
    "tests/contract/test_qt_distribution.py",
    "tests/contract/test_qt_package_policy.py",
    ".github/workflows/release.yml",
}
INSTALLER_INPUTS = {
    # Only the installer baseline builds in the environment of setup.ps1.
    "scripts/setup.ps1",
    "scripts/install_bootstrap_tools.py",
    "scripts/build-installer.ps1",
    "scripts/test-installer.ps1",
    "scripts/build-manifest-container.ps1",
    "scripts/create_release_manifest.py",
}
DEPENDENCY_NAMES = {
    "package.json",
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.toml",
    "Cargo.lock",
    "pyproject.toml",
    "uv.lock",
    "poetry.lock",
    "Pipfile",
    "Pipfile.lock",
    "Podfile",
    "Podfile.lock",
    "Package.swift",
    "Package.resolved",
    "Gemfile",
    "Gemfile.lock",
}
REPOSITORY_INPUTS = {
    ".editorconfig",
    ".gitignore",
    ".gitattributes",
    ".github/CODEOWNERS",
}


def documentation(path: str) -> bool:
    return path.startswith("docs/") or PurePosixPath(path).suffix.lower() in {
        ".md",
        ".rst",
    }


def dependency_input(path: str) -> bool:
    name = PurePosixPath(path).name
    return (
        name in DEPENDENCY_NAMES
        or name.endswith(".podspec")
        or re.fullmatch(r"requirements(?:[-.][\w.-]+)?\.(?:txt|in)", name) is not None
    )


def base_jobs(path: str) -> set[str]:
    """Select jobs before adding shared Mac and dependency checks."""
    if path in POLICY_TOOLS:
        return set()
    # Unknown names must not turn an untested change into a green CI run.
    if path in FULL_INPUTS or path == RELEASE_INTENT or path.startswith("ci/"):
        return set(JOBS)
    if path in MACOS_ONLY:
        return {"macos"}
    if path.startswith("tests/support/"):
        return DESKTOP_HOST | {"settings_browser"}
    if path.startswith(
        ("tests/policy/", ".agents/", "desktop/unit-tests/", "desktop/test-support/")
    ):
        return set()
    if path.startswith(
        (".github/actions/ios-env/", ".github/actions/ios-fixture-toolchain/")
    ):
        return {"mobile", "ios"}
    if path.startswith(".github/actions/python-env/"):
        return DESKTOP_BUILD.copy()
    if path.startswith(".github/actions/chromium/"):
        return {"settings_browser"}
    if path.startswith(".github/actions/mobile-packages/"):
        return {"mobile", "ios", "audit"}
    # Both files ship in the package, including the Markdown notices.
    if path in {"LICENSE", "THIRD_PARTY_NOTICES.md"}:
        return DESKTOP_HOST | {"package"}
    if (
        documentation(path)
        or path in REPOSITORY_INPUTS
        or path.startswith(".github/ISSUE_TEMPLATE/")
    ):
        return set()
    if path == "workflow_provider.py":
        # Mobile checks verify the generated prompts before native code is built.
        return DESKTOP_BUILD | {"server", "mobile"}
    if path.startswith("shared/") or path in SHARED_INPUTS:
        return DESKTOP_BUILD | {"server", "mobile", "ios"}
    if path in IOS_INPUTS:
        return {"mobile", "ios"} | ({"server"} if path in SERVER_INPUTS else set())
    if path.startswith(("server/", "connect/")):
        return {"server"}
    if path.startswith("mobile/"):
        file = PurePosixPath(path)
        if (
            dependency_input(path)
            or file.name.startswith("app.config.")
            or file.name in {"app.json", "expo-module.config.json"}
            or path.startswith(
                (
                    "mobile/plugins/",
                    "mobile/native/",
                    "mobile/ios/",
                    "mobile/android/",
                    "mobile/locales/",
                )
            )
        ):
            return {"mobile", "ios"}
        if file.suffix in {".ts", ".tsx", ".js", ".jsx"} or (
            path.startswith(("mobile/src/", "mobile/tests/")) and file.suffix == ".json"
        ):
            return {"mobile"}
        return {"mobile", "ios"}
    if path.startswith("installer/") or path in INSTALLER_INPUTS:
        return DESKTOP_BUILD | {"installer"}
    if path in {
        "dependency-audit.json",
        ".github/dependabot.yml",
        ".github/workflows/dependency-audit.yml",
        "scripts/dependency_audit.py",
        "scripts/javascript_dependency_audit.py",
    }:
        return {"audit"}
    if dependency_input(path):
        if path == "requirements-lock-linux.txt":
            # Connect installs through this constraint file inside its image.
            return DESKTOP_BUILD | {"server"}
        if "/" not in path or path.startswith("desktop/"):
            return DESKTOP_BUILD.copy()
        return set(JOBS)
    if (
        path in PACKAGE_INPUTS
        or PurePosixPath(path).suffix == ".spec"
        or path.startswith(
            (
                "scripts/pyinstaller-hooks/",
                ".github/actions/settings-build/",
                ".github/actions/electron-runtime-cache/",
            )
        )
    ):
        return DESKTOP_BUILD.copy()
    if path in DESKTOP_ENTRYPOINTS or path == "tests/qt/test_electron_desktop.py":
        return DESKTOP_HOST.copy()
    if path.startswith(("desktop/electron/", "desktop/electron-tests/")) or path in {
        "desktop/scripts/test-electron.mjs",
        "desktop/scripts/run-electron-smoke.mjs",
        "desktop/scripts/electron.test.cjs",
        "desktop/scripts/package-electron.mjs",
    }:
        return {"desktop_shell"}
    if path.startswith("desktop/"):
        # Page content cannot change Electron startup or native window ownership.
        # Shell entry points, pill, titlebar, platform adapter and public assets
        # retain the Windows lane below.
        if path.startswith("desktop/src/pages/") or path in {
            "desktop/src/styles/pages.css",
            "desktop/src/styles/provider-brands.css",
        }:
            return {"settings_browser"}
        if path.startswith(
            ("desktop/src/", "desktop/tests/", "desktop/public/", "desktop/boot-tests/")
        ) or path in {
            "desktop/playwright.config.ts",
            "desktop/playwright.boot.config.ts",
        }:
            return {"settings_browser", "desktop_shell"}
        return DESKTOP_BUILD.copy()
    if path.startswith("assets/sounds/"):
        return DESKTOP_HOST | {"package", "mobile", "ios"}
    if (
        path.startswith(
            ("assets/", "licenses/", "local_asr_manifests/", "distribution/", "extra/")
        )
        or path == "local_asr_manifest.json"
    ):
        return DESKTOP_HOST | {"package"}
    selected = {"server"} if path in SERVER_INPUTS else set()
    if path in SETTINGS_INPUTS:
        return selected | DESKTOP_HOST | {"settings_browser"}
    if path.startswith(("clarify/", "tests/")) or (
        "/" not in path and PurePosixPath(path).suffix == ".py"
    ):
        return selected | DESKTOP_TESTS
    return selected or set(JOBS)


def select_jobs(paths, repo=None):
    """Return the task closure. Invalid, unknown and linked inputs select all."""
    selected = set()
    root = Path(repo).resolve() if repo is not None else None
    for path in paths:
        if (
            not isinstance(path, str)
            or not path
            or "\\" in path
            or PurePosixPath(path).is_absolute()
            or ":" in path
            or any(part in {".", ".."} for part in path.split("/"))
        ):
            return set(JOBS)
        if root is not None and any(
            (p.is_symlink() or getattr(p, "is_junction", lambda: False)())
            for p in (root / path, *(root / path).parents)
        ):
            return set(JOBS)
        selected.update(base_jobs(path))
        if path in MACOS_SHARED or path.startswith(
            (
                "clarify/desktop/native/",
                "clarify/desktop/macos_",
                "desktop/electron/native/",
                "scripts/pyinstaller-hooks/",
            )
        ):
            selected.add("macos")
        if dependency_input(path):
            selected.add("audit")
    if not selected.issubset(JOBS):
        raise ValueError("Impact rule selected an undeclared CI job")
    if "installer" in selected:
        selected.add("package")
    return selected


def release_component(repo, revision=None):
    """Read the selected metadata from the tested Git blob, or local candidate."""
    if revision:
        mode = subprocess.check_output(
            ["git", "-C", str(repo), "ls-tree", revision, "--", RELEASE_INTENT],
            timeout=30,
        )
        if not mode.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError("Release intent must be a regular Git blob")
        raw = subprocess.check_output(
            ["git", "-C", str(repo), "show", f"{revision}:{RELEASE_INTENT}"], timeout=30
        )
    else:
        raw = (Path(repo) / RELEASE_INTENT).read_bytes()
    intent = json.loads(raw, object_pairs_hook=json_object)
    if (
        not isinstance(intent, dict)
        or type(intent.get("schema")) is not int
        or intent["schema"] != 2
        or intent.get("component") not in {"desktop", "mobile"}
    ):
        raise ValueError("Invalid release validation scope")
    return intent["component"]


def records_desktop_version(repo, base, head, paths):
    """Recognize only the version substitutions from an unchanged desktop intent."""
    if set(paths) != {"version.py", "package.json", "CHANGELOG.md"}:
        return False

    def blob(ref, name):
        if not git(repo, "ls-tree", ref, "--", name).startswith("100644 blob "):
            raise ValueError("Expected a regular release file")
        return subprocess.check_output(
            ["git", "-C", str(repo), "show", f"{ref}:{name}"], timeout=30
        )

    # Recreate the release writer's output using Git data only.
    from scripts import release_delivery as release

    intent = release.validate_intent(release.decode(blob(head, RELEASE_INTENT)))
    if not release.deferred_desktop(intent):
        return False
    package = release.decode(blob(base, "package.json"))
    if not isinstance(package, dict) or release.version(
        package["version"]
    ) >= release.version(intent["version"]):
        return False
    expected = release.version_files(
        blob(base, "version.py").decode(), package, intent["version"]
    )
    return all(
        content.encode() == blob(head, name) for name, content in expected.items()
    )


def select_candidate(paths, repo, revision=None):
    """Keep release coverage explicit without adding unrelated client platforms."""
    from ci.tasks import release_jobs

    paths = set(paths)
    scopes = set()
    if RELEASE_INTENT in paths:
        scopes.add(release_component(repo, revision))
        paths.remove(RELEASE_INTENT)
    if "version.py" in paths:
        scopes.add("desktop")
    selected = select_jobs(paths, repo=repo)
    for scope in scopes:
        selected.update(release_jobs(scope))
    return selected


def explain(paths, selected, repo=None):
    """Explain paths that select jobs. This is diagnostic data, not authority."""
    reasons = {job: [] for job in sorted(selected)}
    for path in sorted(paths):
        for job in select_jobs([path], repo=repo) & set(selected):
            reasons[job].append(path)
    return reasons


def has_merge_queue(rules):
    """Read the active rules of main. Anything unexpected means no queue."""
    return isinstance(rules, list) and any(
        isinstance(rule, dict) and rule.get("type") == "merge_queue" for rule in rules
    )


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], timeout=30, text=True
    ).strip()


def pull_request_base(repo, pr, parents):
    """Use the main commit actually tested, even if GitHub reports the fork point."""
    if len(parents) != 2 or parents[1] != pr["head"]["sha"]:
        raise ValueError("PR checkout is not the event synthetic merge")
    base = pr["base"]["sha"]
    if base != parents[0] and git(repo, "merge-base", "--all", *parents).split() != [
        base
    ]:
        raise ValueError("PR base matches neither the tested base nor the merge base")
    return parents[0]


def event_selection(repo, event_name, event, head, merge_queue=False):
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise ValueError("CI head must be a complete commit SHA")

    def result(jobs, paths=(), reason=""):
        return {
            "jobs": sorted(jobs),
            "paths": sorted(paths),
            "reason": reason,
            "reasons": explain(paths, jobs, repo),
        }

    if event_name == "schedule":
        return result(JOBS, reason="Scheduled full validation")
    if event_name == "merge_group":
        return result(JOBS, reason="Full validation before the change reaches main")
    if event_name == "workflow_dispatch":
        scope = event.get("inputs", {}).get("scope", "full")
        if scope == "full":
            return result(JOBS, reason="Manual full validation")
        from ci.tasks import release_jobs

        jobs = release_jobs(scope)
        if scope == "desktop":
            jobs.add("macos")
        return result(jobs, reason=f"Manual {scope} release validation")
    if event_name not in {"pull_request", "push"}:
        raise ValueError("Unsupported validation event")
    try:
        if event_name == "push":
            base = event["before"]
        else:
            parents = git(repo, "show", "-s", "--format=%P", head).split()
            base = pull_request_base(repo, event["pull_request"], parents)
        paths = changed_paths(repo, base, head)
        if git_links(repo, (base, head), paths):
            return result(
                JOBS, paths, "Linked validation inputs require full validation"
            )
        if records_desktop_version(repo, base, head, paths):
            return result(set(), paths, "Record desktop version and changelog only")
        # Release scope is read only if metadata changed; ordinary edits need no intent.
        if RELEASE_INTENT in paths or "version.py" in paths:
            selected = select_candidate(paths, repo, head)
        else:
            selected = select_jobs(paths, repo=repo)
        catalogs = {CATALOG_PATH, DESKTOP_KEYS_PATH}
        if catalogs.intersection(paths) and native_catalog_unchanged(repo, base, head):
            other = select_jobs(set(paths) - catalogs, repo=repo)
            if "ios" not in other:
                selected.discard("ios")
        reason = "Affected validation"
        if selected == set(JOBS):
            reason = (
                "Full validation required by changed controls or unclassified paths"
            )
        if event_name == "pull_request" and merge_queue and selected & QUEUE_ONLY:
            later = ", ".join(sorted(selected & QUEUE_ONLY))
            selected = selected - QUEUE_ONLY
            reason = f"{reason}. The merge queue must still run: {later}"
        return result(selected, paths, reason)
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        # An unavailable diff is a request for full validation, never no checks.
        return result(
            JOBS,
            reason=f"Full validation: cannot establish impact ({type(error).__name__})",
        )


def event_jobs(repo, event_name, event, head, merge_queue=False):
    selection = event_selection(repo, event_name, event, head, merge_queue)
    return set(selection["jobs"])


def git_links(repo, revisions, paths, *, index=False):
    """Inspect removed links and the index; lstat alone cannot see either."""
    paths = sorted(paths)
    for offset in range(0, len(paths), 32):
        chunk = [":(literal)" + path for path in paths[offset : offset + 32]]
        commands = [["ls-tree", "-z", revision, "--", *chunk] for revision in revisions]
        if index:
            commands.append(["ls-files", "--stage", "-z", "--", *chunk])
        for args in commands:
            data = subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True,
                check=True,
                timeout=30,
            ).stdout
            if any(entry.startswith(b"120000 ") for entry in data.split(b"\0")):
                return True
    return False


def runner_profile(provider="github", owner_type="User"):
    if not isinstance(provider, str) or provider not in {"github", "blacksmith"}:
        raise ValueError("CI_RUNNER_PROVIDER must be github or blacksmith")
    if provider == "blacksmith" and owner_type != "Organization":
        raise ValueError("Blacksmith requires a GitHub organization repository")
    return {
        "linux": "blacksmith-4vcpu-ubuntu-2404"
        if provider == "blacksmith"
        else "ubuntu-24.04",
        "windows": "windows-2025",
    }


def validate_ci_results(needs, *, jobs=JOBS):
    expected = {"plan", "policy", *jobs}
    if not isinstance(needs, dict) or set(needs) != expected:
        raise ValueError("CI results must contain exactly the declared jobs")
    plan = needs["plan"]
    if not isinstance(plan, dict) or plan.get("result") != "success":
        raise ValueError("The CI plan must succeed")
    flags = plan.get("outputs", {})
    if not isinstance(flags, dict):
        raise ValueError("CI plan outputs must be an object")
    for name in jobs:
        if not isinstance(flags.get(name), str) or flags[name] not in {"true", "false"}:
            raise ValueError(f"Invalid plan output: {name}")
    for name, record in needs.items():
        required = name in {"plan", "policy"} or flags.get(name) == "true"
        allowed = {"success"} if required else {"success", "skipped"}
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("result"), str)
            or record["result"] not in allowed
        ):
            raise ValueError(f"Unsuccessful CI job: {name}")


def changed_paths(repo: Path, base: str, head: str) -> list[str]:
    for revision in (base, head):
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("Change boundaries must be complete commit SHAs")
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "diff",
            "--no-renames",
            "--name-only",
            "-z",
            base,
            head,
            "--",
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )
    return [os.fsdecode(path) for path in result.stdout.split(b"\0") if path]


def json_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON fields are not allowed")
        result[key] = value
    return result


def native_catalog_unchanged(repo: Path, base: str, head: str) -> bool:
    """Compare reviewed native inputs from Git; uncertainty retains native CI."""

    def read_json(revision: str, path: str):
        tree = subprocess.run(
            ["git", "-C", str(repo), "ls-tree", revision, "--", path],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
        if not tree.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError("Catalog inputs must be regular Git blobs")
        source = subprocess.run(
            ["git", "-C", str(repo), "show", f"{revision}:{path}"],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
        return json.loads(source, object_pairs_hook=json_object)

    try:
        return native_catalog(
            read_json(base, CATALOG_PATH), read_json(base, DESKTOP_KEYS_PATH)
        ) == native_catalog(
            read_json(head, CATALOG_PATH), read_json(head, DESKTOP_KEYS_PATH)
        )
    except (OSError, ValueError, TypeError, subprocess.SubprocessError, RecursionError):
        return False
