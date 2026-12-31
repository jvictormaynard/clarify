"""Selection and terminal CI results fail closed at their public boundaries."""

import json
import os
import tempfile
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from ci import impact
from ci.tasks import JOBS, commands


class DeliveryPolicyTests(unittest.TestCase):
    def test_mac_build_has_a_native_gate_without_ios_or_windows_installer(self):
        # The Mac dictation fix in #503 used to select the entire repository.
        scripts = [
            "scripts/build-macos.sh",
            "scripts/build-macos-portaudio.sh",
            "scripts/macos_dependency_inventory.py",
            "scripts/package-macos-release.sh",
        ]
        native = {"python", "qt", "macos"}
        packaging = native | {"settings_browser", "desktop_shell", "package"}
        cases = {
            **{path: {"macos"} for path in scripts},
            ".github/actions/macos-desktop/action.yml": {"macos"},
            "requirements-lock-macos.txt": {"macos", "audit"},
            "desktop/package-lock.json": packaging | {"audit"},
            "scripts/qt_distribution.py": packaging,
            "scripts/settings_inventory.py": packaging,
            "scripts/pyinstaller-hooks/hook-module.py": packaging,
            "clarify/desktop/core_audio.py": native,
            "clarify/desktop/native/meeting_audio.m": native,
            "clarify/desktop/macos_future.py": native,
        }
        for path, jobs in cases.items():
            with self.subTest(path=path):
                self.assertEqual(impact.select_jobs([path]), jobs)
        changes = [
            *scripts,
            "clarify/desktop/core_audio.py",
            "desktop/package-lock.json",
        ]
        self.assertEqual(impact.select_jobs(changes), packaging | {"audit"})
        mixed = [
            "clarify/desktop/native/meeting_audio.m",
            "mobile/native/keyboard/Controller.swift",
        ]
        self.assertEqual(impact.select_jobs(mixed), native | {"mobile", "ios"})

    def test_dependency_closure(self):
        desktop = {"python", "qt"}
        package = desktop | {"package"}
        native = {"mobile", "ios"}
        cases = {
            "requirements-lock-linux.txt": package | {"audit", "server"},
            "desktop/src/app.tsx": {"settings_browser"},
            "clarify_account.py": desktop | {"settings_browser", "server"},
            "shared/computer_connect.json": package | native | {"server"},
            "server/cloud/service/api.py": {"server"},
            "mobile/src/history.ts": {"mobile"},
            "mobile/native/keyboard/Controller.swift": native,
            "mobile/package-lock.json": native | {"audit"},
            "installer/Clarify.wxs": {"package", "installer"},
            "assets/clarify.ico": package,
            "assets/sounds/dictation-start.wav": package | native | {"desktop_shell"},
            "distribution/portable-update-policy.json": package,
            "THIRD_PARTY_NOTICES.md": package | {"desktop_shell"},
            "workflow_provider.py": package
            | {"settings_browser", "desktop_shell", "server", "mobile"},
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertLessEqual(expected, impact.select_jobs([path]))
        paths = list(cases)
        self.assertEqual(
            impact.select_jobs(paths), impact.select_jobs(paths[::-1] + paths)
        )

    def test_electron_selection_keeps_independent_lanes_out(self):
        renderer = {"settings_browser", "desktop_shell"}
        cases = {
            "desktop/src/pages/history-page.tsx": {"settings_browser"},
            "desktop/src/styles/pages.css": {"settings_browser"},
            "desktop/src/WorkflowPill.tsx": renderer,
            "desktop/public/icon.svg": renderer,
            "desktop/electron/main.cjs": {"desktop_shell", "macos"},
            "desktop/electron/preload.cjs": {"desktop_shell"},
            "desktop/scripts/package-electron.mjs": {"desktop_shell", "macos"},
            "desktop/scripts/test-electron.mjs": {"desktop_shell"},
            "desktop/scripts/run-electron-smoke.mjs": {"desktop_shell"},
            "clarify/desktop/qml_electron.py": {
                "python",
                "qt",
                "desktop_shell",
                "macos",
            },
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(impact.select_jobs([path]), expected)
        for path in (
            "clarify/desktop/qml_app.py",
            "clarify/desktop/qt_shell.py",
            "tests/qt/test_electron_desktop.py",
            "scripts/build-desktop.ps1",
            "shared/computer_connect.json",
            "desktop/package-lock.json",
            "scripts/build.ps1",
        ):
            with self.subTest(path=path):
                self.assertIn("desktop_shell", impact.select_jobs([path]))

    def test_electron_task_uses_native_package_and_smoke_or_reports_platform_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            node = str(root / "node.exe")
            npm = root / "npm.cmd"
            cli = root / "node_modules/npm/bin/npm-cli.js"
            cli.parent.mkdir(parents=True)
            cli.touch()
            # Do not let the simulated platform change shutil's host lookup.
            with (
                patch("ci.tasks.sys.platform", "win32"),
                patch(
                    "ci.tasks.shutil.which",
                    side_effect={"node": node, "npm": str(npm)}.get,
                ),
            ):
                checks = commands("desktop_shell")
            for check in checks:
                self.assertEqual(check["argv"][:3], [node, str(cli.resolve()), "run"])
        self.assertEqual(
            [check["argv"][-1] for check in checks],
            ["test:electron", "build:electron", "test:electron:smoke"],
        )
        with (
            patch("ci.tasks.sys.platform", "linux"),
            patch("ci.tasks.shutil.which") as lookup,
        ):
            self.assertIn("reason", commands("desktop_shell")[0])
            lookup.assert_not_called()

    def test_documentation_has_only_mandatory_policy(self):
        for path in ("README.md", "mobile/README.md", "docs/release.md", "AGENTS.md"):
            self.assertEqual(impact.select_jobs([path]), set())
        self.assertEqual(impact.select_jobs(["tests/policy/test_repository.py"]), set())

    def test_agent_guidance_selects_no_product_jobs(self):
        for path in (
            ".agents/skills/example/SKILL.md",
            ".agents/skills/example/agents/openai.yaml",
            ".agents/skills/upstream-lock.json",
            ".agents/skills/licenses/example-MIT.txt",
        ):
            with self.subTest(path=path):
                self.assertEqual(impact.select_jobs([path]), set())
        self.assertEqual(
            impact.select_jobs([".agents/skills/example/scripts/check.py"]),
            set(),
        )

    def test_unknown_control_invalid_and_linked_inputs_select_every_job(self):
        for path in (
            "new-component/config.toml",
            "scripts/unknown.sh",
            ".github/workflows/new.yml",
            "ci/tasks.py",
            "scripts/run_tests.py",
            ".github/release-intent.json",
            "../README.md",
            "/README.md",
            "",
            None,
        ):
            with self.subTest(path=path):
                self.assertEqual(impact.select_jobs([path]), set(JOBS))
        with patch.object(impact, "base_jobs", return_value={"unknown_job"}):
            with self.assertRaisesRegex(ValueError, "undeclared"):
                impact.select_jobs(["new.py"])
        with patch.object(Path, "is_symlink", return_value=True):
            self.assertEqual(
                impact.select_jobs(["README.md"], repo=Path(".")), set(JOBS)
            )

    def test_main_selects_the_push_range_and_uncertainty_keeps_full_validation(self):
        with (
            patch.object(
                impact, "changed_paths", return_value=["server/start.py"]
            ) as diff,
            patch.object(impact, "git_links", return_value=False),
        ):
            self.assertEqual(
                impact.event_jobs(Path("."), "push", {"before": "b" * 40}, "a" * 40),
                {"server"},
            )
        diff.assert_called_once_with(Path("."), "b" * 40, "a" * 40)
        self.assertEqual(impact.event_jobs(Path("."), "push", {}, "a" * 40), set(JOBS))
        for name in ("schedule", "workflow_dispatch", "merge_group"):
            self.assertEqual(
                impact.event_jobs(Path("."), name, {}, "a" * 40, True), set(JOBS)
            )
        for scope in ("mobile", "desktop"):
            event = {"inputs": {"scope": scope}}
            jobs = impact.event_jobs(Path("."), "workflow_dispatch", event, "a" * 40)
            if scope == "mobile":
                self.assertEqual(jobs, {"mobile", "ios", "audit"})
            else:
                self.assertIn("macos", jobs)
        with self.assertRaises(ValueError):
            impact.event_jobs(Path("."), "untrusted-event", {}, "a" * 40)

    def test_a_pull_request_defers_native_tasks_only_to_a_real_merge_queue(self):
        event = {"pull_request": {"base": {"sha": "b" * 40}, "head": {"sha": "c" * 40}}}
        with (
            patch.object(impact, "git", return_value="b" * 40 + " " + "c" * 40),
            patch.object(impact, "changed_paths", return_value=["requirements.txt"]),
            patch.object(impact, "git_links", return_value=False),
        ):
            jobs = {
                queue: impact.event_jobs(
                    Path("."), "pull_request", event, "a" * 40, queue
                )
                for queue in (False, True)
            }
            selection = impact.event_selection(
                Path("."), "pull_request", event, "a" * 40, True
            )
            push = impact.event_jobs(
                Path("."), "push", {"before": "b" * 40}, "a" * 40, True
            )
        self.assertEqual(jobs[False] - jobs[True], {"desktop_shell", "package"})
        self.assertEqual(push, jobs[False])
        self.assertIn("desktop_shell, package", selection["reason"])
        self.assertTrue(impact.has_merge_queue([{"type": "merge_queue"}]))
        for rules in ([], [{"type": "deletion"}], {"message": "Not Found"}, None):
            self.assertFalse(impact.has_merge_queue(rules), rules)

    def test_known_release_tools_and_headless_units_do_not_select_product_builds(self):
        for path in (
            "ci/tests/workflows.test.mjs",
            ".github/workflows/retry-starved-ci.yml",
            ".github/workflows/cache-seed-ios.yml",
            "scripts/release_candidate.py",
            "scripts/release_status.py",
            "scripts/release_delivery.py",
            "scripts/app_store_handoff.py",
        ):
            with self.subTest(path=path):
                self.assertEqual(impact.select_jobs([path]), set())
        self.assertEqual(
            impact.select_jobs(["desktop/unit-tests/settings-state.test.ts"]),
            set(),
        )
        self.assertEqual(impact.select_jobs(["new-unclassified-tool.sh"]), set(JOBS))
        self.assertEqual(
            impact.select_jobs(["scripts/deployment_profile_backup.py"]),
            impact.select_jobs(["scripts/deploy.ps1"]),
        )

    def test_pull_request_tests_the_complete_merge_against_base(self):
        event = {"pull_request": {"base": {"sha": "a" * 40}, "head": {"sha": "c" * 40}}}
        self.enterContext(
            patch.object(impact, "git", return_value="a" * 40 + " " + "c" * 40)
        )
        with (
            patch.object(
                impact, "changed_paths", return_value=["server/start.py"]
            ) as diff,
            patch.object(impact, "git_links", return_value=False),
        ):
            self.assertEqual(
                impact.event_jobs(Path("."), "pull_request", event, "b" * 40),
                {"server"},
            )
        diff.assert_called_once_with(Path("."), "a" * 40, "b" * 40)
        for error in (
            ValueError("missing ref"),
            subprocess.CalledProcessError(128, "git"),
            subprocess.TimeoutExpired("git", 30),
        ):
            with patch.object(impact, "changed_paths", side_effect=error):
                self.assertEqual(
                    impact.event_jobs(Path("."), "pull_request", event, "b" * 40),
                    set(JOBS),
                )
        self.assertEqual(
            impact.event_jobs(Path("."), "pull_request", {}, "b" * 40), set(JOBS)
        )

    def test_only_complete_shas_are_git_arguments(self):
        for revision in (None, "main", "-Sfixture", "a" * 39, "a" * 40 + "\n"):
            with self.assertRaises(ValueError):
                impact.changed_paths(Path("."), revision, "b" * 40)
        with patch.object(
            impact.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(
                [], 0, b"desktop/electron/old.cjs\0docs/new name.md\0"
            ),
        ) as run:
            self.assertEqual(
                impact.changed_paths(Path("."), "a" * 40, "b" * 40),
                ["desktop/electron/old.cjs", "docs/new name.md"],
            )
        self.assertIn("--no-renames", run.call_args.args[0])
        self.assertEqual(
            impact.select_jobs(["desktop/electron/old.cjs"]), {"desktop_shell"}
        )
        self.assertEqual(
            impact.select_jobs(["desktop/electron/old.cjs", "docs/new name.md"]),
            {"desktop_shell"},
        )

    def test_uncertain_native_projection_retains_native_tests(self):
        with patch.object(impact.subprocess, "run", side_effect=OSError("unavailable")):
            self.assertFalse(
                impact.native_catalog_unchanged(Path("."), "a" * 40, "b" * 40)
            )

    def test_runner_choice_is_guarded_and_windows_stays_hosted(self):
        self.assertEqual(impact.runner_profile()["linux"], "ubuntu-24.04")
        self.assertEqual(
            impact.runner_profile("blacksmith", "Organization")["linux"],
            "blacksmith-4vcpu-ubuntu-2404",
        )
        self.assertEqual(
            impact.runner_profile("blacksmith", "Organization")["windows"],
            "windows-2025",
        )
        for provider, owner in (("typo", "Organization"), ("blacksmith", "User")):
            with self.assertRaises(ValueError):
                impact.runner_profile(provider, owner)

    def results(self):
        return {
            "plan": {"result": "success", "outputs": dict.fromkeys(JOBS, "true")},
            "policy": {"result": "success"},
            **{job: {"result": "success"} for job in JOBS},
        }

    def test_all_selected_jobs_and_matrices_must_succeed(self):
        impact.validate_ci_results(self.results())
        for job in ("plan", "policy", *JOBS):
            for state in (None, "skipped", "failure", "cancelled", "timed_out"):
                needs = self.results()
                needs[job]["result"] = state
                with self.subTest(job=job, state=state), self.assertRaises(ValueError):
                    impact.validate_ci_results(needs)
        for job in self.results():
            needs = self.results()
            del needs[job]
            with self.assertRaises(ValueError):
                impact.validate_ci_results(needs)
        needs = self.results()
        needs["unexpected"] = {"result": "success"}
        with self.assertRaises(ValueError):
            impact.validate_ci_results(needs)

    def test_unselected_jobs_allow_only_success_or_skip_and_flags_are_strict(self):
        needs = self.results()
        for job in JOBS:
            needs["plan"]["outputs"][job] = "false"
            needs[job]["result"] = "skipped"
        impact.validate_ci_results(needs)
        for value in (True, False, None, "TRUE", "", [], {}):
            invalid = self.results()
            invalid["plan"]["outputs"]["python"] = value
            with self.assertRaises(ValueError):
                impact.validate_ci_results(invalid)
        with self.assertRaises(ValueError):
            json.loads('{"job":1,"job":2}', object_pairs_hook=impact.json_object)


class NativeCatalogSelectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = {
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        self.git("init", "--quiet")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Fixture")
        self.git("config", "core.hooksPath", os.devnull)
        self.intent_path = self.root / ".github/release-intent.json"
        self.intent_path.parent.mkdir()
        (self.root / "README.md").write_text("Fixture\n", encoding="utf-8")
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.root), *args], env=self.env, text=True
        ).strip()

    def commit(self):
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "fixture")
        return self.git("rev-parse", "HEAD")

    def select(self, head):
        tree = head + "^{tree}"
        merge = self.git(
            "commit-tree", tree, "-p", self.base, "-p", head, "-m", "merge"
        )
        pr = {"base": {"sha": self.base}, "head": {"sha": head}}
        return impact.event_jobs(self.root, "pull_request", {"pull_request": pr}, merge)

    def test_pr_excludes_changes_already_on_main_when_event_reports_merge_base(self):
        (self.root / "mobile").mkdir()
        (self.root / "mobile/app.json").write_text("{}", encoding="utf-8")
        main = self.commit()
        self.git("checkout", "--quiet", "--detach", self.base)
        (self.root / "server").mkdir()
        (self.root / "server/api.py").write_text("# change", encoding="utf-8")
        head = self.commit()
        self.git("checkout", "--quiet", main)
        self.git("merge", "--quiet", head, "-m", "synthetic merge")
        merge = self.git("rev-parse", "HEAD")
        pr = {"base": {"sha": self.base}, "head": {"sha": head}}
        event = {"pull_request": pr}
        self.assertEqual(
            impact.event_jobs(self.root, "pull_request", event, merge), {"server"}
        )
        pr["head"]["sha"] = main
        self.assertEqual(
            impact.event_jobs(self.root, "pull_request", event, merge), set(JOBS)
        )

    def test_worktree_alias_preserves_selection_but_linked_inputs_expand_it(self):
        with tempfile.TemporaryDirectory() as directory:
            alias = Path(directory) / "worktree"
            try:
                alias.symlink_to(self.root, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"Directory links unavailable: {error}")
            self.assertEqual(
                impact.select_jobs(["server/api.py"], repo=alias), {"server"}
            )
            link = self.root / "server"
            link.symlink_to(alias, target_is_directory=True)
            self.assertEqual(
                impact.select_jobs(["server/api.py"], repo=alias), set(JOBS)
            )

    def test_finalization_skips_builds_only_for_exact_version_edits(self):
        from ci.tasks import release_jobs

        self.intent_path.write_text(
            json.dumps(
                {
                    "schema": 2,
                    "component": "desktop",
                    "version": "1.2.4",
                    "notes": "Fix startup.",
                    "base_sha": self.base,
                    "evidence": {
                        "public_version": "1.2.3",
                        "report_url": "https://github.com/jvictormaynard/clarify/issues/123",
                    },
                }
            )
        )
        module, package = self.root / "version.py", self.root / "package.json"

        def write_version(v):
            module.write_text(f'__version__ = "{v}"\n')
            package.write_text(
                json.dumps({"version": v, "scripts": {}}, indent=2) + "\n", newline="\n"
            )

        write_version("1.2.3")
        self.base = self.commit()
        write_version("1.2.4")
        (self.root / "CHANGELOG.md").write_text("## [1.2.4] - 2026-10-31")
        head = self.commit()
        self.assertEqual(self.select(head), set())
        self.assertEqual(
            impact.event_jobs(self.root, "push", {"before": self.base}, head), set()
        )
        for path, edit in (
            (module, 'print("extra")'),
            (package, '{"version":"1.2.4","scripts":{"test":"changed"}}'),
            (module, '__version__ = "1.2.5"'),
        ):
            write_version("1.2.4")
            path.write_text(edit)
            self.assertTrue(release_jobs("desktop") <= self.select(self.commit()))

    def test_release_scope_uses_tested_intent_and_keeps_other_changed_consumers(self):
        from ci.tasks import release_jobs

        self.intent_path.write_text(
            '{"schema":2,"component":"desktop"}', encoding="utf-8"
        )
        head = self.commit()
        # A dirty working copy cannot substitute the component tested by the event.
        self.intent_path.write_text(
            '{"schema":2,"component":"mobile"}', encoding="utf-8"
        )
        self.assertEqual(self.select(head), release_jobs("desktop"))
        self.assertEqual(
            impact.event_jobs(self.root, "push", {"before": self.base}, head),
            release_jobs("desktop"),
        )
        self.intent_path.write_text(
            '{"schema":2,"component":"desktop"}', encoding="utf-8"
        )
        (self.root / "server").mkdir()
        (self.root / "server/api.py").write_text("# changed\n", encoding="utf-8")
        self.assertEqual(
            self.select(self.commit()), release_jobs("desktop") | {"server"}
        )
        for malformed in (
            "null",
            '{"schema":2,"component":"other"}',
            '{"schema":2,"component":"desktop","component":"mobile"}',
        ):
            self.intent_path.write_text(malformed, encoding="utf-8")
            self.assertEqual(self.select(self.commit()), set(JOBS))

    def test_desktop_translation_selection_uses_tested_catalogs_not_working_files(self):
        shared = self.root / "shared"
        shared.mkdir()
        catalog = {
            "Shared": {"pt": "Comum", "en": "Shared", "es": "ComÃƒÂºn"},
            "Desktop": {"pt": "Desktop", "en": "Desktop", "es": "Desktop"},
        }
        path = shared / "ui_strings.json"
        path.write_text(json.dumps(catalog), encoding="utf-8")
        scope = shared / "desktop_ui_keys.json"
        scope.write_text('["Desktop"]', encoding="utf-8")
        self.base = self.commit()
        catalog["Desktop"]["en"] = "Desktop settings"
        catalog["Another"] = dict(catalog["Desktop"])
        scope.write_text('["Desktop", "Another"]', encoding="utf-8")
        path.write_text(json.dumps(catalog), encoding="utf-8")
        head = self.commit()
        path.write_text("not the tested catalog", encoding="utf-8")
        scope.write_text("not the tested scope", encoding="utf-8")
        self.assertEqual(
            self.select(head),
            {
                "python",
                "qt",
                "settings_browser",
                "desktop_shell",
                "package",
                "server",
                "mobile",
            },
        )

    def test_native_or_unclassified_catalog_changes_and_invalid_scope_keep_ios(self):
        shared = self.root / "shared"
        shared.mkdir()
        catalog = {
            "Shared": {"pt": "Comum", "en": "Shared", "es": "ComÃƒÂºn"},
            "Desktop": {"pt": "Desktop", "en": "Desktop", "es": "Desktop"},
        }
        path = shared / "ui_strings.json"
        scope = shared / "desktop_ui_keys.json"
        path.write_text(json.dumps(catalog), encoding="utf-8")
        scope.write_text('["Desktop"]', encoding="utf-8")
        self.base = self.commit()
        for source in ("Shared", "New"):
            with self.subTest(source=source):
                changed = {
                    **catalog,
                    source: {"pt": "Novo", "en": "New", "es": "Nuevo"},
                }
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.assertIn("ios", self.select(self.commit()))
        catalog["Desktop"]["en"] = "Desktop settings"
        path.write_text(json.dumps(catalog), encoding="utf-8")
        for invalid in ('["Missing"]', '["Desktop", "Desktop"]', "null", "{"):
            with self.subTest(scope=invalid):
                scope.write_text(invalid, encoding="utf-8")
                self.assertIn("ios", self.select(self.commit()))


if __name__ == "__main__":
    unittest.main()
