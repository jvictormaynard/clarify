"""Release effects use a local fake HTTP server, never GitHub or Apple."""

import base64
from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import io
import os
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from ci import evidence
from ci.tasks import release_jobs
from scripts import release_status as report_status
from scripts import release_delivery as delivery
from scripts import app_store_handoff as store

SOURCE = "a" * 40
BASE = "b" * 40
TAG_OBJECT = "c" * 40
REPOSITORY = "jvictormaynard/clarify"
ROOT = Path(__file__).resolve().parents[2]


class ReleaseNotesTests(unittest.TestCase):
    CHANGELOG = """# Changelog

## [Unreleased]

### Added

- A future feature.

## [1.2.4] - 2026-10-25

### Fixed

- Preserve the user's text, including `code` and [links](https://example.com).

## [1.2.3] - 2026-10-20

### Added

- An older feature.

[Unreleased]: https://example.com/compare/v1.2.4...HEAD
[1.2.4]: https://example.com/compare/v1.2.3...v1.2.4
"""

    def test_notes_include_only_the_requested_version_before_distribution(self):
        notes = delivery.community_release_notes(self.CHANGELOG, "v1.2.4")
        self.assertTrue(
            notes.startswith(
                "### Fixed\n\n- Preserve the user's text, including `code` and "
                "[links](https://example.com).\n"
            )
        )
        self.assertIn(
            "https://github.com/jvictormaynard/clarify/blob/v1.2.4/CHANGELOG.md",
            notes,
        )
        self.assertIn("Windows SmartScreen", notes)
        self.assertIn("Clarify-macos-arm64.zip", notes)
        self.assertIn("Clarify-macos-arm64.zip.sha256", notes)
        legacy = delivery.community_release_notes(
            "## [0.18.0] - 2026-11-19\n\n- Correct startup.\n", "v0.18.0"
        )
        self.assertIn("The downloads on this page are for Windows.", legacy)
        self.assertNotIn("Clarify-macos-arm64.zip", legacy)
        self.assertEqual(
            delivery.community_release_notes(
                self.CHANGELOG.replace("\n", "\r\n"), "v1.2.4"
            ),
            notes,
        )
        self.assertNotIn("A future feature", notes)
        self.assertNotIn("An older feature", notes)
        self.assertNotIn("[Unreleased]:", notes)
        oldest = delivery.changelog_section(self.CHANGELOG, "1.2.3")
        self.assertEqual(oldest, "### Added\n\n- An older feature.")

    def test_missing_duplicate_undated_and_empty_sections_are_rejected(self):
        documents = [
            "## [Unreleased]\n\n- A future feature.\n",
            self.CHANGELOG + "\n## [1.2.4] - 2026-10-25\n\n- Duplicate.\n",
            "## [1.2.4]\n\n- Missing date.\n",
            "## [1.2.4] - 2026-10-25\n\n### Fixed\n\n<!-- No changes yet. -->\n",
        ]
        for document in documents:
            with self.subTest(document=document):
                with self.assertRaises(delivery.ReleaseError):
                    delivery.community_release_notes(document, "v1.2.4")
        with self.assertRaises(delivery.ReleaseError):
            delivery.community_release_notes(self.CHANGELOG, "main")


class FakeGitHub(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.respond("GET")

    def do_POST(self):
        self.respond("POST")

    def respond(self, method):
        state = self.server.state
        parsed = urlsplit(self.path)
        path = parsed.path.removeprefix("/repos/" + REPOSITORY)
        query = parse_qs(parsed.query)
        body = (
            json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if method == "POST"
            else None
        )
        state.calls.append((method, path, body))
        status = 200
        value = None
        if method == "GET" and path.startswith("/contents/"):
            data = state.files.get((path.removeprefix("/contents/"), query["ref"][0]))
            if data is not None:
                value = {
                    "type": "file",
                    "encoding": "base64",
                    "content": base64.b64encode(data.encode()).decode(),
                }
            else:
                status = 404
        elif method == "GET" and path == "/git/ref/heads/main":
            value = {"object": {"sha": state.main}}
        elif method == "GET" and path in state.routes:
            value = state.routes[path]
        elif method == "GET" and path.startswith("/git/ref/tags/"):
            value = (
                None
                if state.tag is None
                else {
                    "object": state.tag
                    if isinstance(state.tag, dict)
                    else {"sha": state.tag, "type": "commit"}
                }
            )
            status = 404 if value is None else 200
        elif method == "GET" and path.startswith("/git/ref/heads/release-preparation/"):
            status = 404
        elif method == "GET" and path.startswith("/releases/tags/"):
            value = state.release
            status = 404 if value is None else 200
        elif method == "GET" and path.endswith("/runs"):
            value = {
                "workflow_runs": [state.run]
                if path == "/actions/workflows/ci.yml/runs"
                else state.publication_runs
            }
        elif method == "POST" and path == "/git/tags":
            value = {"sha": TAG_OBJECT}
        elif method == "POST" and path == "/git/refs":
            if body["ref"].startswith("refs/tags/"):
                state.tag = SOURCE
            value = {"ref": body["ref"]}
        elif method == "POST" and path.endswith("/dispatches"):
            state.publication_runs = [
                {
                    "id": 999,
                    "head_sha": SOURCE,
                    "head_branch": body["ref"],
                    "event": "workflow_dispatch",
                    "status": "queued",
                    "conclusion": None,
                }
            ]
            status = 204
        elif method == "POST" and path in {"/git/trees", "/git/commits"}:
            value = {"sha": "d" * 40}
        elif method == "POST" and path == "/pulls":
            value = {"html_url": "https://github.com/jvictormaynard/clarify/pull/200"}
        else:
            state.unexpected.append((method, path))
            status = 500
        encoded = b"" if status == 204 else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


class ReleaseDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.api = delivery.GitHub(
            "fake-test-token", f"http://127.0.0.1:{cls.server.server_port}"
        )

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        coverage = patch.object(
            evidence,
            "release_coverage",
            create=True,
            return_value=release_jobs("desktop") | release_jobs("mobile"),
        )
        self.coverage = coverage.start()
        self.addCleanup(coverage.stop)
        self.server.state = self
        self.calls = []
        self.unexpected = []
        self.main = SOURCE
        self.tag = None
        self.release = None
        self.publication_runs = []
        self.intent = {
            "schema": 2,
            "component": "desktop",
            "version": "1.2.4",
            "base_sha": BASE,
            "notes": "Fix clipboard restoration. Windows acceptance passed.",
            "evidence": {
                "report_url": "https://github.com/jvictormaynard/clarify/issues/123#issuecomment-100",
            },
        }
        self.run = {
            "id": 42,
            "workflow_id": 7,
            "repository": {"full_name": REPOSITORY},
            "head_repository": {"full_name": REPOSITORY},
            "event": "push",
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
            "head_sha": SOURCE,
            "path": ".github/workflows/ci.yml",
        }
        self.pr = {
            "number": 200,
            "merged": True,
            "state": "closed",
            "merge_commit_sha": SOURCE,
            "title": "release: prepare desktop v1.2.4",
            "merged_by": {"login": "maintainer"},
            "base": {"ref": "main", "repo": {"full_name": REPOSITORY}},
            "head": {
                "ref": "release-preparation/v1.2.4",
                "repo": {"full_name": REPOSITORY},
            },
        }
        paths = [
            ".github/release-intent.json",
            "version.py",
            "package.json",
            "CHANGELOG.md",
        ]
        self.changes = [{"filename": path, "status": "modified"} for path in paths]
        self.jobs = [
            {"name": name, "status": "completed", "conclusion": "success"}
            for name in (
                "Tests (ubuntu-latest)",
                "Tests (windows-latest)",
                "Package Windows executable",
                "CI required",
                "Repository and delivery policy",
                "Mobile checks",
                "iOS validation / Native tests and unsigned build",
            )
        ]
        self.routes = {
            "/releases": [],
            "/actions/runs/42": self.run,
            "/actions/workflows/7": {"name": "CI", "path": ".github/workflows/ci.yml"},
            "/actions/runs/42/attempts/1/jobs": {"jobs": self.jobs},
            "/commits/" + SOURCE + "/pulls": [{"number": 200}],
            "/pulls/200": self.pr,
            "/pulls/200/files": self.changes,
            "/collaborators/maintainer/permission": {"permission": "admin"},
            "/compare/" + BASE + "..." + SOURCE: {
                "status": "ahead",
                "total_commits": 2,
                "commits": [
                    self.commit(SOURCE, BASE, TAG_OBJECT),
                    self.commit(TAG_OBJECT, BASE),
                ],
                "files": self.changes,
            },
            "/git/commits/" + SOURCE: {"tree": {"sha": "e" * 40}},
        }
        self.files = {
            ("version.py", BASE): '__version__ = "1.2.3"\n',
            ("package.json", BASE): '{"version": "1.2.3"}',
            ("version.py", SOURCE): '__version__ = "1.2.4"\n',
            ("package.json", SOURCE): '{"version": "1.2.4"}',
            (
                "CHANGELOG.md",
                SOURCE,
            ): "## [Unreleased]\n\n## [1.2.4] - 2026-10-25\n\n### Fixed\n\n- Fix clipboard restoration.\n\n[Unreleased]: https://github.com/jvictormaynard/clarify/compare/v1.2.4...HEAD\n",
            (
                "mobile/app.json",
                BASE,
            ): '{"expo":{"version":"0.9.1","ios":{"buildNumber":"32"}}}',
            (
                "mobile/app.json",
                SOURCE,
            ): '{"expo":{"version":"0.9.2","ios":{"buildNumber":"33"}}}',
        }
        self.save_intent()
        self.event = {
            "repository": {"full_name": REPOSITORY},
            "workflow_run": deepcopy(self.run),
        }

    def tearDown(self):
        self.assertEqual(self.unexpected, [])

    def save_intent(self):
        self.files[(".github/release-intent.json", SOURCE)] = json.dumps(self.intent)

    def test_status_pins_source_and_never_writes(self):
        api = report_status.ReadOnlyGitHub("fake", self.api.base.split("/repos/")[0])
        with (
            patch.dict(os.environ, {"GH_TOKEN": "fake"}, clear=True),
            patch(
                "sys.argv",
                [
                    "release_delivery.py",
                    "status",
                    "--component",
                    "desktop",
                    "--source-sha",
                    SOURCE,
                    "--json",
                ],
            ),
            patch.object(report_status, "ReadOnlyGitHub", return_value=api),
            patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            self.assertEqual(delivery.main(), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["source_sha"], SOURCE)
        self.assertEqual(result["tag"], "v1.2.4")
        self.assertEqual(result["ci"]["coverage"], "verified")
        self.assertEqual(result["preparation"]["state"], "verified")
        self.assertEqual(result["included_changes"]["state"], "unknown")
        self.assertEqual(result["acceptance"]["state"], "unknown")
        self.assertEqual(result["publication"]["state"], "missing")
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))
        for method in ("POST", "PATCH", "DELETE", "PUT"):
            with self.subTest(method=method), self.assertRaises(delivery.ReleaseError):
                api.request(method, "/git/refs", {})
        with self.assertRaises(delivery.ReleaseError):
            report_status.report(api, "desktop", "main")
        with self.assertRaises(delivery.ReleaseError):
            report_status.report(api, "desktop", SOURCE, tag="ios/v1.2.4-build1")
        self.tag = BASE
        with self.assertRaisesRegex(delivery.ReleaseError, "another source"):
            report_status.report(api, "desktop", SOURCE)

    def test_status_does_not_turn_green_aggregate_or_pending_ci_into_coverage(self):
        for outcome in ("failure", None, "success"):
            with self.subTest(outcome=outcome):
                self.run.update(
                    conclusion=outcome,
                    status="in_progress" if outcome is None else "completed",
                )
                self.coverage.return_value = set()
                result = report_status.report(self.api, "desktop", SOURCE)
                self.assertEqual(result["ci"]["coverage"], "unverified")
                self.assertIn("CI coverage", result["next_action"])
        with patch.object(self.api, "pages", return_value=[]):
            result = report_status.report(self.api, "desktop", SOURCE)
            self.assertEqual(result["ci"]["state"], "missing")

    def test_status_mobile_keeps_apple_and_other_component_intent_unknown(self):
        result = report_status.report(self.api, "mobile", SOURCE)
        self.assertEqual(result["tag"], "ios/v0.9.2-build33")
        self.assertEqual(result["preparation"]["state"], "unverified")
        self.assertEqual(result["publication"]["state"], "unknown")
        self.assertEqual(result["acceptance"]["state"], "unknown")

    def test_status_candidate_existence_and_success_do_not_prove_acceptance(self):
        # A successful run and artifact listing do not authenticate a producer.
        self.publication_runs = [
            {**self.run, "id": 55, "run_attempt": 2, "head_branch": "v1.2.4"}
        ]
        self.routes["/actions/runs/55"] = self.publication_runs[0]
        self.routes["/actions/runs/55/artifacts"] = {
            "artifacts": [
                {
                    "id": 88,
                    "name": "desktop-candidate-55-2",
                    "digest": "sha256:" + "f" * 64,
                    "expired": True,
                }
            ]
        }
        result = report_status.report(self.api, "desktop", SOURCE)
        artifact = result["candidates"][0]["artifacts"][0]
        self.assertEqual(artifact["producer"]["state"], "unverified")
        self.assertEqual(result["acceptance"]["state"], "unknown")
        self.assertEqual(result["publication"]["state"], "missing")
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))

    def test_status_range_requires_published_component_ancestor_and_complete_commits(
        self,
    ):
        self.routes["/releases"] = [
            {"tag_name": "v1.2.3", "published_at": "2026-10-01"},
            {"tag_name": "ios/v1.2.3-build99", "published_at": "2026-10-02"},
        ]
        self.tag = BASE
        comparison = self.routes["/compare/" + BASE + "..." + SOURCE]
        comparison.update(
            merge_base_commit={"sha": BASE},
            total_commits=1,
            commits=[
                {
                    "sha": SOURCE,
                    "commit": {"message": "Fix shared clipboard\n\nDetails"},
                }
            ],
        )
        result = report_status.included_changes(
            self.api, "desktop", SOURCE, "v1.2.4", None
        )
        self.assertEqual(result["previous_tag"], "v1.2.3")
        self.assertEqual(result["previous_source_sha"], BASE)
        self.assertEqual(
            result["commits"], [{"sha": SOURCE, "subject": "Fix shared clipboard"}]
        )
        for previous in ("ios/v1.2.3-build99", "v1.2.2", "v1.2.4"):
            with (
                self.subTest(previous=previous),
                self.assertRaises(delivery.ReleaseError),
            ):
                report_status.included_changes(
                    self.api, "desktop", SOURCE, "v1.2.4", previous
                )
        for values in ({"status": "diverged"}, {"status": "ahead", "total_commits": 2}):
            comparison.update(values)
            with self.assertRaises(delivery.ReleaseError):
                report_status.included_changes(
                    self.api, "desktop", SOURCE, "v1.2.4", None
                )

    def mutations(self):
        return [(path, body) for method, path, body in self.calls if method == "POST"]

    def promote(self):
        return delivery.promote(self.api, self.event)

    def mobile(self):
        self.intent.update(
            component="mobile",
            version="0.9.2",
            evidence={
                "build": "33",
                "highest_build": "32",
                "pending_builds_checked": True,
                "checked_at": "2026-10-25T12:00:00Z",
                "report_url": "https://github.com/jvictormaynard/clarify/actions/runs/100",
            },
        )
        self.pr["title"] = "release: prepare mobile ios/v0.9.2-build33"
        self.pr["head"]["ref"] = "release-preparation/ios/v0.9.2-build33"
        self.changes[:] = [
            {"filename": path, "status": "modified"}
            for path in (".github/release-intent.json", "mobile/app.json")
        ]
        self.save_intent()

    def test_green_preparation_creates_exact_annotated_tag_and_explicit_dispatch(self):
        self.assertEqual(self.promote(), "dispatched")
        self.assertEqual(
            self.mutations(),
            [
                (
                    "/git/tags",
                    {
                        "tag": "v1.2.4",
                        "message": "Clarify v1.2.4",
                        "object": SOURCE,
                        "type": "commit",
                    },
                ),
                ("/git/refs", {"ref": "refs/tags/v1.2.4", "sha": TAG_OBJECT}),
                (
                    "/actions/workflows/release.yml/dispatches",
                    {
                        "ref": "v1.2.4",
                        "inputs": {
                            "source_sha": SOURCE,
                            "action": "build-candidate",
                            "channel": "stable",
                        },
                    },
                ),
            ],
        )

    def test_mobile_dispatch_preserves_exact_build_and_selects_testflight_mode(self):
        self.mobile()
        self.assertEqual(self.promote(), "dispatched")
        self.assertEqual(
            self.mutations()[-1],
            (
                "/actions/workflows/ios-testflight.yml/dispatches",
                {
                    "ref": "ios/v0.9.2-build33",
                    "inputs": {"source_sha": SOURCE, "mode": "testflight"},
                },
            ),
        )

    def test_availability_recovery_checks_source_without_repeating_an_ambiguous_upload(
        self,
    ):
        self.mobile()
        self.tag = SOURCE
        self.publication_runs = [
            {
                "id": 800,
                "head_sha": SOURCE,
                "head_branch": "ios/v0.9.2-build33",
                "event": "workflow_dispatch",
                "status": "completed",
                "conclusion": "failure",
            }
        ]
        self.routes["/actions/runs/800/jobs"] = {"jobs": []}
        self.assertEqual(
            delivery.verify_publication(
                self.api,
                "mobile",
                SOURCE,
                "ios/v0.9.2-build33",
                900,
                availability_only=True,
            ),
            "availability",
        )
        self.assertEqual(self.mutations(), [])
        self.tag = BASE
        with self.assertRaises(delivery.ReleaseError):
            delivery.verify_publication(
                self.api,
                "mobile",
                SOURCE,
                "ios/v0.9.2-build33",
                900,
                availability_only=True,
            )

    def test_app_store_handoff_producer_requires_the_exact_completed_signed_delivery(
        self,
    ):
        self.mobile()
        self.tag = SOURCE
        producer = dict(
            self.run,
            id=900,
            workflow_id=9,
            event="workflow_dispatch",
            head_branch="ios/v0.9.2-build33",
            path=".github/workflows/ios-testflight.yml",
            run_attempt=1,
        )
        self.routes["/actions/runs/900"] = producer
        self.routes["/actions/workflows/9"] = {
            "path": ".github/workflows/ios-testflight.yml"
        }
        steps = [
            {"name": name, "conclusion": "success", "status": "completed"}
            for name in (
                "Verify signed app and both extensions",
                "Upload directly to App Store Connect",
                "Verify processing and publish to the existing internal group",
                "Seal TestFlight candidate evidence",
                "Preserve TestFlight candidate evidence",
            )
        ]
        self.routes["/actions/runs/900/attempts/1/jobs"] = {
            "jobs": [
                {
                    "name": "Test, sign and upload iOS",
                    "run_attempt": 1,
                    "status": "completed",
                    "conclusion": "success",
                    "steps": steps,
                }
            ]
        }
        store.verify_producer(self.api, SOURCE, "ios/v0.9.2-build33", 900, 1)
        for key, value in (
            ("head_sha", BASE),
            ("conclusion", "failure"),
            ("event", "push"),
            ("run_attempt", 2),
            ("path", ".github/workflows/ios-qa.yml"),
        ):
            original = producer[key]
            producer[key] = value
            with self.subTest(key=key), self.assertRaises(delivery.ReleaseError):
                store.verify_producer(self.api, SOURCE, "ios/v0.9.2-build33", 900, 1)
            producer[key] = original
        steps[1]["conclusion"] = "skipped"
        with self.assertRaises(delivery.ReleaseError):
            store.verify_producer(self.api, SOURCE, "ios/v0.9.2-build33", 900, 1)
        self.assertEqual(self.mutations(), [])

    def test_manual_app_store_handoff_never_claims_submission_or_public_availability(
        self,
    ):
        self.mobile()
        now = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)
        apple_id = "12345678-1234-1234-1234-123456789abc"
        verification = {
            "sha256": "d" * 64,
            "bytes": 123,
            "bundles": [
                {"bundleId": name, "version": "0.9.2", "build": "33"}
                for name in (
                    "com.jvictormaynard.clarify",
                    "com.jvictormaynard.clarify.keyboard",
                    "com.jvictormaynard.clarify.activity",
                )
            ],
        }
        availability = {
            "id": apple_id,
            "version": "0.9.2",
            "build": "33",
            "processing": "VALID",
            "internalState": "IN_BETA_TESTING",
            "group": "Clarify Interno",
            "availableInGroup": True,
            "existingTesters": 1,
        }
        evidence = {
            "report_url": "https://github.com/jvictormaynard/clarify/issues/123",
            "checked_at": "2026-10-30T11:00:00Z",
            "metadata_reviewed": True,
            "native_accepted": True,
            "store_policy_reviewed": True,
            "existing_submissions_checked": True,
            "manual_release": True,
            "store_state": "PREPARE_FOR_SUBMISSION",
        }
        for action, state in (
            ("prepare-submission", "PREPARE_FOR_SUBMISSION"),
            ("prepare-release", "PENDING_DEVELOPER_RELEASE"),
        ):
            evidence["store_state"] = state
            result = store.handoff(
                self.intent, verification, availability, apple_id, action, evidence, now
            )
            self.assertFalse(result["apple_mutation_performed"])
            self.assertFalse(result["public_availability_verified"])
            self.assertEqual(result["ipa_sha256"], "d" * 64)
            for obj, key, value in (
                (availability, "id", "87654321-1234-1234-1234-123456789abc"),
                (availability, "build", "32"),
                (verification, "sha256", "bad"),
                (evidence, "store_state", "WAITING_FOR_REVIEW"),
                (evidence, "checked_at", "2026-10-28T11:00:00Z"),
                (evidence, "store_policy_reviewed", False),
                (evidence, "manual_release", False),
            ):
                original = obj[key]
                obj[key] = value
                with (
                    self.subTest(action=action, key=key),
                    self.assertRaises(delivery.ReleaseError),
                ):
                    store.handoff(
                        self.intent,
                        verification,
                        availability,
                        apple_id,
                        action,
                        evidence,
                        now,
                    )
                obj[key] = original

    def test_mobile_promotion_and_publication_need_no_desktop_jobs(self):
        self.mobile()
        desktop_jobs = {
            "Tests (ubuntu-latest)",
            "Tests (windows-latest)",
            "Package Windows executable",
        }
        original_jobs = deepcopy(self.jobs)
        self.routes["/actions/runs/999/jobs"] = {
            "jobs": [{"name": "release_gate", "conclusion": "success"}]
        }
        for desktop_conclusion in (None, "skipped"):
            with self.subTest(desktop_conclusion=desktop_conclusion):
                self.jobs[:] = [
                    dict(job, conclusion=desktop_conclusion)
                    if job["name"] in desktop_jobs
                    else job
                    for job in deepcopy(original_jobs)
                    if desktop_conclusion is not None or job["name"] not in desktop_jobs
                ]
                self.tag = None
                self.publication_runs = []
                self.calls.clear()
                self.assertEqual(self.promote(), "dispatched")
                self.assertEqual(
                    self.mutations()[-1][0],
                    "/actions/workflows/ios-testflight.yml/dispatches",
                )
                self.calls.clear()
                self.assertEqual(
                    delivery.verify_publication(
                        self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 999
                    ),
                    "publish",
                )
                self.assertEqual(self.mutations(), [])

    def test_internal_promotion_checks_proof_and_only_enabled_component(self):
        self.mobile()
        self.intent["evidence"]["internal_testing"] = True
        self.save_intent()
        self.assertEqual(
            delivery.promote(self.api, self.event, components={"desktop"}),
            "component-disabled",
        )
        self.assertEqual(self.mutations(), [])
        with patch.object(
            delivery, "internal_ci_proof", side_effect=delivery.ReleaseError("missing")
        ):
            with self.assertRaisesRegex(delivery.ReleaseError, "missing"):
                delivery.promote(self.api, self.event, components={"mobile"})
        self.assertEqual(self.mutations(), [])
        with patch.object(delivery, "internal_ci_proof") as proof:
            self.assertEqual(
                delivery.promote(self.api, self.event, components={"mobile"}),
                "dispatched",
            )
            proof.assert_called_once_with(self.api, self.run, SOURCE)
        self.assertEqual(
            self.mutations()[-1][1]["inputs"],
            {"mode": "testflight", "source_sha": SOURCE, "internal_testing": "true"},
        )

    def test_final_ci_gate_must_be_unique_completed_and_successful(self):
        original_jobs = deepcopy(self.jobs)
        for component, tag in (
            ("desktop", "v1.2.4"),
            ("mobile", "ios/v0.9.2-build33"),
        ):
            if component == "mobile":
                self.mobile()
            self.tag = SOURCE
            for outcome in (
                "absent",
                "skipped",
                "failure",
                "cancelled",
                "pending",
                "duplicate",
            ):
                with self.subTest(component=component, outcome=outcome):
                    self.jobs[:] = deepcopy(original_jobs)
                    self.publication_runs = []
                    gate = next(
                        job for job in self.jobs if job["name"] == "CI required"
                    )
                    if outcome == "absent":
                        self.jobs.remove(gate)
                    elif outcome == "duplicate":
                        self.jobs.append(dict(gate))
                    elif outcome == "pending":
                        gate.update(status="in_progress", conclusion=None)
                    else:
                        gate["conclusion"] = outcome
                    self.calls.clear()
                    with self.assertRaisesRegex(delivery.ReleaseError, "CI required"):
                        self.promote()
                    with self.assertRaisesRegex(delivery.ReleaseError, "CI required"):
                        delivery.verify_source(self.api, component, SOURCE, tag)
                    self.assertEqual(self.mutations(), [])

    def test_internal_reuse_requires_exact_canonical_ci_and_installed_proof(self):
        steps = [
            "Test Swift contracts",
            "Test installed keyboard typing and activation",
            "Test native keyboard and library integration",
        ]
        jobs = [
            {
                "id": 100,
                "name": "ios validation / Native keyboard and library tests",
                "status": "completed",
                "conclusion": "success",
                "steps": [
                    {"name": name, "status": "completed", "conclusion": "success"}
                    for name in steps
                ],
            }
        ]
        jobs.extend(
            [
                {
                    "id": 101,
                    "name": "Mobile checks",
                    "status": "completed",
                    "conclusion": "success",
                    "steps": [
                        {
                            "name": "Check Expo configuration",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ],
                },
                {
                    "id": 102,
                    "name": "CI required",
                    "status": "completed",
                    "conclusion": "success",
                },
            ]
        )
        jobs.append(
            {
                "id": 103,
                "name": "Repository and delivery policy",
                "status": "completed",
                "conclusion": "success",
            }
        )
        self.routes["/actions/runs/42/attempts/1/jobs"] = {"jobs": jobs}
        self.routes["/actions/runs/42"] = self.run
        receipt = delivery.internal_ci_proof(self.api, self.run, SOURCE)
        self.assertEqual(receipt["source"], SOURCE)
        self.assertEqual(receipt["run_id"], 42)
        pr_run = dict(
            self.run,
            id=43,
            event="pull_request",
            head_sha=BASE,
            name="CI",
            run_attempt=1,
        )
        self.routes["/actions/runs/43"] = pr_run
        self.routes["/actions/runs/43/attempts/1/jobs"] = {"jobs": jobs[:2]}
        self.routes["/actions/runs/42/attempts/1/jobs"] = {"jobs": jobs[2:]}
        main_receipt = {
            "source": {"parents": [SOURCE, BASE]},
            "reused": ["mobile", "ios"],
            "needs": {
                "plan": {"outputs": {"reuse": json.dumps({"run_id": 43, "attempt": 1})}}
            },
        }
        with patch.object(evidence, "release_receipt", return_value=main_receipt):
            reused = delivery.internal_ci_proof(self.api, self.run, SOURCE)
            self.assertEqual(reused["source"], SOURCE)
            self.assertEqual(reused["jobs"][0]["run_id"], 43)
            self.assertEqual(reused["jobs"][1]["attempt"], 1)
            self.assertNotIn("run_id", reused["jobs"][-1])
            self.routes["/actions/runs/43"] = dict(pr_run, run_attempt=2)
            with self.assertRaisesRegex(delivery.ReleaseError, "PR CI attempt changed"):
                delivery.internal_ci_proof(self.api, self.run, SOURCE)
        self.routes["/actions/runs/42/attempts/1/jobs"] = {"jobs": jobs}
        for change in (
            {"run_attempt": 2, "status": "in_progress", "conclusion": None},
            {"run_attempt": 2},
            {"status": "in_progress", "conclusion": None},
            {"id": 43},
            {"head_sha": BASE},
        ):
            self.routes["/actions/runs/42"] = dict(self.run, **change)
            with (
                self.subTest(current_run=change),
                self.assertRaises(delivery.ReleaseError),
            ):
                delivery.internal_ci_proof(self.api, self.run, SOURCE)
        self.routes["/actions/runs/42"] = self.run
        for change in (
            {"head_sha": BASE},
            {"conclusion": "failure"},
            {"head_branch": "feature"},
            {"repository": {"full_name": "fork/repo"}},
        ):
            with self.subTest(change=change), self.assertRaises(delivery.ReleaseError):
                delivery.internal_ci_proof(self.api, dict(self.run, **change), SOURCE)
        self.mobile()
        self.tag = SOURCE
        proof = {}
        self.assertEqual(
            delivery.verify_publication(
                self.api,
                "mobile",
                SOURCE,
                "ios/v0.9.2-build33",
                1000,
                reuse_proof=proof,
            ),
            "publish",
        )
        self.assertEqual(proof, receipt)
        for outcome in ("missing", "failure", "skipped", "cancelled"):
            with self.subTest(outcome=outcome):
                broken = deepcopy(jobs)
                if outcome == "missing":
                    broken[0]["steps"].pop(1)
                else:
                    broken[0]["steps"][1]["conclusion"] = outcome
                self.routes["/actions/runs/42/attempts/1/jobs"] = {"jobs": broken}
                with self.assertRaises(delivery.ReleaseError):
                    delivery.verify_publication(
                        self.api,
                        "mobile",
                        SOURCE,
                        "ios/v0.9.2-build33",
                        1000,
                        reuse_proof={},
                    )
        self.assertEqual(self.mutations(), [])

    def test_release_requires_full_authenticated_target_coverage(self):
        for component in ("desktop", "mobile"):
            if component == "mobile":
                self.mobile()
            tag = delivery.release_tag(self.intent)
            for missing in release_jobs(component):
                with self.subTest(component=component, missing=missing):
                    self.coverage.return_value = release_jobs(component) - {missing}
                    self.tag = SOURCE
                    with self.assertRaisesRegex(delivery.ReleaseError, "coverage"):
                        delivery.verify_source(self.api, component, SOURCE, tag)
                    self.tag = None
                    with self.assertRaisesRegex(delivery.ReleaseError, "coverage"):
                        self.promote()
                    self.assertEqual(self.mutations(), [])
            self.coverage.return_value = release_jobs(component)
            self.tag = SOURCE
            self.assertEqual(
                delivery.verify_source(self.api, component, SOURCE, tag), self.intent
            )
            self.coverage.assert_called_with(self.api, self.run, SOURCE)

    def test_unavailable_or_untrusted_coverage_cannot_authorize_promotion(self):
        self.coverage.side_effect = ValueError("Missing authenticated receipt")
        with self.assertRaisesRegex(ValueError, "receipt"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_release_rejects_source_outside_main(self):
        self.main = BASE
        self.tag = SOURCE
        for status, ancestor in (("diverged", BASE), ("behind", BASE), ("ahead", BASE)):
            with self.subTest(status=status):
                self.routes[f"/compare/{SOURCE}...{BASE}"] = {
                    "status": status,
                    "merge_base_commit": {"sha": ancestor},
                }
                with self.assertRaisesRegex(delivery.ReleaseError, "reachable"):
                    delivery.verify_source(self.api, "desktop", SOURCE, "v1.2.4")
                with self.assertRaisesRegex(delivery.ReleaseError, "reachable"):
                    self.promote()
                self.assertEqual(self.mutations(), [])

    def test_release_requires_policy_in_addition_to_target_receipt(self):
        self.jobs[:] = [
            j for j in self.jobs if j["name"] != "Repository and delivery policy"
        ]
        with self.assertRaisesRegex(
            delivery.ReleaseError, "Repository and delivery policy"
        ):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_release_target_jobs_are_complete_and_policy_is_separate(self):
        self.assertEqual(
            release_jobs("desktop"),
            {
                "python",
                "qt",
                "settings_browser",
                "desktop_shell",
                "package",
                "audit",
            },
        )
        self.assertEqual(release_jobs("mobile"), {"mobile", "ios", "audit"})
        with self.assertRaises(ValueError):
            release_jobs("server")

    def test_reviewed_source_can_be_promoted_after_main_advances(self):
        self.main = BASE
        self.routes[f"/compare/{SOURCE}...{BASE}"] = {
            "status": "ahead",
            "merge_base_commit": {"sha": SOURCE},
        }
        self.assertEqual(self.promote(), "dispatched")
        self.assertEqual(self.tag, SOURCE)

    def test_retired_intent_schema_cannot_authorize_a_candidate(self):
        self.intent["schema"] = 1
        with self.assertRaisesRegex(delivery.ReleaseError, "schema"):
            delivery.validate_intent(self.intent)

    def test_code_push_without_release_intent_has_no_release_effect(self):
        self.files.pop((".github/release-intent.json", SOURCE))
        self.assertEqual(self.promote(), "no-intent")
        self.assertEqual(self.mutations(), [])

    def test_docs_or_code_push_with_prior_intent_has_no_release_effect(self):
        self.pr["merge_commit_sha"] = BASE
        self.assertEqual(self.promote(), "no-preparation-pr")
        self.assertEqual(self.mutations(), [])

    def test_ci_failure_wrong_workflow_sha_fork_and_stale_are_rejected(self):
        mutations = [
            {"conclusion": "failure"},
            {"status": "in_progress"},
            {"event": "pull_request"},
            {"head_branch": "feature"},
            {"path": ".github/workflows/fake.yml"},
            {"head_sha": BASE},
            {"head_repository": {"full_name": "fork/clarify"}},
            {"repository": {"full_name": "fork/clarify"}},
        ]
        for changes in mutations:
            with self.subTest(changes=changes):
                saved = deepcopy(self.run)
                self.run.update(changes)
                with self.assertRaises(delivery.ReleaseError):
                    self.promote()
                self.run.clear()
                self.run.update(saved)
        self.main = BASE
        self.routes[f"/compare/{SOURCE}...{BASE}"] = {
            "status": "diverged",
            "merge_base_commit": {"sha": BASE},
        }
        with self.assertRaisesRegex(delivery.ReleaseError, "reachable"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_event_repository_and_workflow_identity_are_rechecked_via_api(self):
        self.event["repository"]["full_name"] = "fork/clarify"
        with self.assertRaisesRegex(delivery.ReleaseError, "event repository"):
            self.promote()
        self.event["repository"]["full_name"] = REPOSITORY
        self.routes["/actions/workflows/7"]["path"] = ".github/workflows/other.yml"
        with self.assertRaisesRegex(delivery.ReleaseError, "workflow identity"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_preparation_title_main_base_and_merge_are_required(self):
        self.pr["title"] = "release: unrelated work"
        with self.assertRaisesRegex(delivery.ReleaseError, "PR identity"):
            self.promote()
        self.pr["title"] = "release: prepare desktop v1.2.4"
        self.pr["base"]["ref"] = "other-branch"
        with self.assertRaisesRegex(delivery.ReleaseError, "canonical main"):
            self.promote()
        self.pr["base"]["ref"] = "main"
        self.pr["merged"] = False
        self.assertEqual(self.promote(), "no-preparation-pr")
        self.assertEqual(self.mutations(), [])

    def test_annotated_tag_is_peeled_to_exact_source(self):
        self.tag = {"sha": TAG_OBJECT, "type": "tag"}
        self.routes["/git/tags/" + TAG_OBJECT] = {
            "object": {"sha": SOURCE, "type": "commit"}
        }
        self.assertEqual(self.promote(), "dispatched")
        self.assertEqual(len(self.mutations()), 1)

    def test_official_api_main_path_suffix_is_valid_but_other_refs_fail(self):
        self.run["path"] = ".github/workflows/ci.yml@main"
        self.assertEqual(self.promote(), "dispatched")
        self.calls.clear()
        self.run["path"] = ".github/workflows/ci.yml@feature"
        with self.assertRaisesRegex(delivery.ReleaseError, "workflow path"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_absent_preparation_token_fails_before_any_http_write(self):
        with self.assertRaisesRegex(delivery.ReleaseError, "configured GitHub token"):
            delivery.GitHub("")
        self.assertEqual(self.calls, [])

    def test_required_checks_must_be_green_and_present(self):
        next(job for job in self.jobs if job["name"] == "CI required")["conclusion"] = (
            "skipped"
        )
        with self.assertRaisesRegex(delivery.ReleaseError, "Required CI job"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_preparation_requires_canonical_pr_maintainer_and_metadata_only(self):
        self.pr["head"]["repo"]["full_name"] = "fork/clarify"
        with self.assertRaisesRegex(delivery.ReleaseError, "canonical main"):
            self.promote()
        self.pr["head"]["repo"]["full_name"] = REPOSITORY
        self.routes["/collaborators/maintainer/permission"] = {"permission": "read"}
        with self.assertRaisesRegex(delivery.ReleaseError, "maintainer"):
            self.promote()
        self.routes["/collaborators/maintainer/permission"] = {"permission": "write"}
        self.changes.append({"filename": "workflows.py", "status": "modified"})
        with self.assertRaisesRegex(delivery.ReleaseError, "only its release metadata"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_code_changed_since_source_preparation_is_rejected(self):
        comparison = self.routes["/compare/" + BASE + "..." + SOURCE]
        comparison["files"] = self.changes + [
            {"filename": "workflows.py", "status": "modified"}
        ]
        with self.assertRaisesRegex(delivery.ReleaseError, "after preparation"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_same_tag_is_dispatched_without_recreating_and_rerun_is_inert(self):
        self.tag = SOURCE
        self.assertEqual(self.promote(), "dispatched")
        self.assertEqual(len(self.mutations()), 1)
        self.assertEqual(self.promote(), "already-dispatched")
        self.assertEqual(len(self.mutations()), 1)

    def test_existing_tag_mismatch_never_moves_tag(self):
        self.tag = BASE
        with self.assertRaisesRegex(delivery.ReleaseError, "never move"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_existing_complete_release_is_not_republished(self):
        self.tag = SOURCE
        self.release = {
            "draft": False,
            "prerelease": False,
            "assets": [{"name": name} for name in delivery.ASSETS],
        }
        with self.assertRaisesRegex(delivery.ReleaseError, "incomplete"):
            self.promote()
        self.release["assets"].extend(
            {"name": name}
            for name in ("Clarify-macos-arm64.zip", "Clarify-macos-arm64.zip.sha256")
        )
        self.assertEqual(self.promote(), "already-published")
        self.assertEqual(self.mutations(), [])

    def test_partial_release_is_not_overwritten(self):
        self.tag = SOURCE
        self.release = {"draft": True, "assets": [{"name": "Clarify.exe"}]}
        with self.assertRaisesRegex(delivery.ReleaseError, "incomplete"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_candidate_source_authenticates_exact_tag_ci_and_review_after_main_advances(
        self,
    ):
        self.tag = SOURCE
        self.main = BASE
        self.routes[f"/compare/{SOURCE}...{BASE}"] = {
            "status": "ahead",
            "merge_base_commit": {"sha": SOURCE},
        }
        self.assertEqual(
            delivery.verify_source(self.api, "desktop", SOURCE, "v1.2.4"), self.intent
        )
        self.tag = BASE
        with self.assertRaisesRegex(delivery.ReleaseError, "Immutable tag"):
            delivery.verify_source(self.api, "desktop", SOURCE, "v1.2.4")
        with self.assertRaisesRegex(delivery.ReleaseError, "authenticated candidate"):
            delivery.verify_publication(self.api, "desktop", SOURCE, "v1.2.4", 1000)
        self.assertEqual(self.mutations(), [])

    def test_superseded_desktop_release_cannot_be_promoted(self):
        self.tag = SOURCE
        for published in ("v1.2.4", "v1.2.5", "v2.0.0"):
            self.routes["/releases"] = [
                {"tag_name": published, "draft": False, "prerelease": False}
            ]
            with self.assertRaisesRegex(delivery.ReleaseError, "superseded"):
                self.promote()
        self.assertEqual(self.mutations(), [])

    def test_corrected_mobile_dispatch_can_follow_a_gate_failure_without_upload(self):
        self.mobile()
        self.tag = SOURCE
        self.publication_runs = [
            {
                "id": 900,
                "event": "workflow_dispatch",
                "head_sha": SOURCE,
                "head_branch": "ios/v0.9.2-build33",
                "status": "completed",
                "conclusion": "failure",
            }
        ]
        safe_jobs = [
            {"name": "release_gate", "conclusion": "failure", "status": "completed"},
            {
                "name": "Test, sign and upload iOS",
                "conclusion": "skipped",
                "status": "completed",
            },
        ]
        self.routes["/actions/runs/900/jobs"] = {"jobs": safe_jobs}
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 1000
            ),
            "publish",
        )
        before_upload = [
            dict(safe_jobs[0], conclusion="success"),
            dict(
                safe_jobs[1],
                conclusion="failure",
                steps=[
                    {
                        "name": "Upload directly to App Store Connect",
                        "status": "completed",
                        "conclusion": "skipped",
                    }
                ],
            ),
        ]
        self.routes["/actions/runs/900/jobs"] = {"jobs": before_upload}
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 1000
            ),
            "publish",
        )
        # Latest jobs alone cannot prove that an earlier attempt never uploaded.
        self.publication_runs[0]["run_attempt"] = 2
        for outcome in ("success", "failure", "cancelled", None):
            with self.subTest(prior_upload=outcome):
                self.routes["/actions/runs/900/attempts/1/jobs"] = {
                    "jobs": [
                        {"name": "release_gate", "conclusion": "success"},
                        {
                            "name": "Test, sign and upload iOS",
                            "steps": [
                                {
                                    "name": "Upload directly to App Store Connect",
                                    "conclusion": outcome,
                                }
                            ],
                        },
                    ]
                }
                with self.assertRaisesRegex(delivery.ReleaseError, "prior upload"):
                    delivery.verify_publication(
                        self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 1000
                    )
        self.assertEqual(self.mutations(), [])

    def test_mobile_status_runs_on_release_tag_do_not_suppress_upload(self):
        self.mobile()
        self.tag = SOURCE
        self.publication_runs = [
            {
                "id": 900,
                "event": "workflow_dispatch",
                "head_sha": SOURCE,
                "head_branch": "ios/v0.9.2-build33",
                "status": "completed",
                "conclusion": "success",
            }
        ]
        self.routes["/actions/runs/900/jobs"] = {
            "jobs": [{"name": "release_gate", "conclusion": "skipped"}]
        }
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 1000
            ),
            "publish",
        )

    def test_older_mobile_run_cannot_reupload_after_a_replacement_run(self):
        self.mobile()
        self.tag = SOURCE
        replacement = {
            "id": 1000,
            "event": "workflow_dispatch",
            "head_sha": SOURCE,
            "head_branch": "ios/v0.9.2-build33",
            "status": "completed",
            "conclusion": "success",
        }
        self.publication_runs = [replacement]
        self.routes["/actions/runs/1000/jobs"] = {
            "jobs": [{"name": "release_gate", "conclusion": "success"}]
        }
        self.routes["/actions/runs/900/attempts/1/jobs"] = {
            "jobs": [{"name": "release_gate", "conclusion": "failure"}]
        }
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900, 2
            ),
            "skip",
        )
        for status, conclusion in (
            ("completed", "failure"),
            ("completed", "cancelled"),
            ("in_progress", None),
        ):
            with self.subTest(status=status, conclusion=conclusion):
                replacement.update(status=status, conclusion=conclusion)
                with self.assertRaisesRegex(delivery.ReleaseError, "prior upload"):
                    delivery.verify_publication(
                        self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900, 2
                    )
        self.assertEqual(self.mutations(), [])

    def test_concurrent_checks_only_mobile_run_cannot_block_signed_upload(self):
        self.mobile()
        self.tag = SOURCE
        checks = {
            "id": 1000,
            "event": "workflow_dispatch",
            "head_sha": SOURCE,
            "head_branch": "ios/v0.9.2-build33",
            "status": "in_progress",
            "conclusion": None,
            "run_attempt": 1,
        }
        self.publication_runs = [checks]
        self.routes["/actions/runs/1000/jobs"] = {
            "jobs": [{"name": "release_gate", "conclusion": "skipped"}]
        }
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900
            ),
            "publish",
        )
        # Current skipped gates do not erase uncertain earlier upload history.
        checks["run_attempt"] = 2
        self.routes["/actions/runs/1000/attempts/1/jobs"] = {
            "jobs": [{"name": "release_gate", "conclusion": "success"}]
        }
        with self.assertRaisesRegex(delivery.ReleaseError, "prior upload"):
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900
            )
        self.assertEqual(self.mutations(), [])

    def test_new_queued_mobile_dispatch_waits_without_blocking_the_active_upload(self):
        self.mobile()
        self.tag = SOURCE
        queued = {
            "id": 1000,
            "event": "workflow_dispatch",
            "head_sha": SOURCE,
            "head_branch": "ios/v0.9.2-build33",
            "status": "queued",
            "conclusion": None,
            "run_attempt": 1,
        }
        self.publication_runs = [queued]
        for queued_id in (899, 1000):
            with self.subTest(queued_id=queued_id):
                queued["id"] = queued_id
                self.routes[f"/actions/runs/{queued_id}/jobs"] = {"jobs": []}
                self.assertEqual(
                    delivery.verify_publication(
                        self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900
                    ),
                    "publish",
                )
        # A queued rerun can have uploaded in an earlier attempt.
        queued["run_attempt"] = 2
        with self.assertRaisesRegex(delivery.ReleaseError, "prior upload"):
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900
            )
        self.assertEqual(self.mutations(), [])

    def test_mobile_publication_rerun_does_not_upload_twice(self):
        self.mobile()
        self.tag = SOURCE
        self.publication_runs = [
            {
                "id": 900,
                "event": "workflow_dispatch",
                "head_sha": SOURCE,
                "head_branch": "ios/v0.9.2-build33",
                "status": "completed",
                "conclusion": "success",
            }
        ]
        self.routes["/actions/runs/900/jobs"] = {
            "jobs": [{"name": "release_gate", "conclusion": "success"}]
        }
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 1000
            ),
            "skip",
        )
        self.publication_runs[0]["conclusion"] = "failure"
        with self.assertRaisesRegex(delivery.ReleaseError, "prior upload"):
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 1000
            )
        # Rerunning the original failed run is permitted for operator repair.
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900
            ),
            "publish",
        )

    def test_versions_manual_evidence_unknown_fields_and_builds_fail_closed(self):
        for invalid in (
            "1.02.3",
            "v1.2.3",
            "1.2.3-rc.1",
            "1.2.3;echo x",
            "1.2.3\n",
            "65536.0.0",
        ):
            with (
                self.subTest(version=invalid),
                self.assertRaises(delivery.ReleaseError),
            ):
                delivery.version(invalid)
        for update in (
            {"windows_accepted": False},
            {"tested_sha": SOURCE},
            {"report_url": "https://example.com/report"},
        ):
            evidence = dict(self.intent["evidence"])
            self.intent["evidence"].update(update)
            with self.assertRaises(delivery.ReleaseError):
                delivery.validate_intent(self.intent)
            self.intent["evidence"] = evidence
        self.intent["extra"] = True
        with self.assertRaises(delivery.ReleaseError):
            delivery.validate_intent(self.intent)
        self.intent.pop("extra")
        self.mobile()
        for update in (
            {"build": "32"},
            {"build": "033"},
            {"build": "-1"},
            {"pending_builds_checked": False},
            {"checked_at": "yesterday"},
        ):
            evidence = dict(self.intent["evidence"])
            self.intent["evidence"].update(update)
            with self.assertRaises(delivery.ReleaseError):
                delivery.validate_intent(self.intent)
            self.intent["evidence"] = evidence
        with self.assertRaises(delivery.ReleaseError):
            delivery.decode('{"schema":1,"schema":1}')

    def test_packaged_version_mismatch_is_rejected(self):
        self.files[("package.json", SOURCE)] = '{"version":"1.2.5"}'
        with self.assertRaisesRegex(delivery.ReleaseError, "versions differ"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_release_metadata_cannot_hide_product_code_or_config_changes(self):
        self.files[("version.py", SOURCE)] += "print('unexpected product code')\n"
        with self.assertRaisesRegex(delivery.ReleaseError, "Only desktop version"):
            self.promote()
        self.files[("version.py", SOURCE)] = '__version__ = "1.2.4"\n'
        self.files[("package.json", SOURCE)] = (
            '{"version":"1.2.4","scripts":{"build":"unexpected"}}'
        )
        with self.assertRaisesRegex(delivery.ReleaseError, "Only desktop version"):
            self.promote()
        self.mobile()
        app = json.loads(self.files[("mobile/app.json", SOURCE)])
        app["expo"]["plugins"] = ["unreviewed-plugin"]
        self.files[("mobile/app.json", SOURCE)] = json.dumps(app)
        with self.assertRaisesRegex(delivery.ReleaseError, "Only mobile version"):
            self.promote()
        self.assertEqual(self.mutations(), [])

    def test_rerun_after_successful_upload_only_completes_availability(self):
        self.mobile()
        self.tag = SOURCE
        self.routes["/actions/runs/900/attempts/1/jobs"] = {
            "jobs": [
                {
                    "steps": [
                        {
                            "name": "Upload directly to App Store Connect",
                            "conclusion": "success",
                        }
                    ]
                }
            ]
        }
        self.assertEqual(
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900, 2
            ),
            "availability",
        )
        self.routes["/actions/runs/900/attempts/1/jobs"]["jobs"][0]["steps"][0][
            "conclusion"
        ] = "failure"
        with self.assertRaisesRegex(delivery.ReleaseError, "ambiguous"):
            delivery.verify_publication(
                self.api, "mobile", SOURCE, "ios/v0.9.2-build33", 900, 2
            )
        self.assertEqual(self.mutations(), [])

    @staticmethod
    def commit(key, *parents):
        return {
            "sha": key,
            "parents": [{"sha": parent} for parent in parents],
            "commit": {"message": "Test change"},
        }

    def review(self, public="1.2.4", base=BASE, source=SOURCE, kind="Fixed"):
        self.routes["/git/ref/tags/v" + public] = {
            "object": {"type": "commit", "sha": base}
        }
        self.routes[f"/compare/{base}...{source}"] = {
            "status": "ahead",
            "merge_base_commit": {"sha": base},
            "total_commits": 1,
            "commits": [self.commit(source, base)],
            "files": [{"filename": "windows_clipboard.py"}],
        }
        return {
            **self.intent["evidence"],
            "public_version": public,
            "review": {
                "public_sha": base,
                "source_sha": source,
                "changes": {source: {"kind": kind, "text": "Restore the clipboard."}},
            },
        }

    def test_desktop_plan_separates_public_reserved_and_packaged_versions(self):
        self.routes["/releases"] = [
            {"tag_name": "v1.2.2", "published_at": "2026-10-01"},
            {"tag_name": "v1.2.10", "published_at": "2026-10-03", "prerelease": True},
            {"tag_name": "v2.0.0", "draft": True},
            {"tag_name": "preview/62-1-abcdef", "published_at": "2026-10-02"},
            {"tag_name": "ios/v5.0.0-build32", "published_at": "2026-10-03"},
            {"tag_name": "v1.1.9", "published_at": "2026-10-04"},
        ]
        self.routes["/tags"] = [
            {"name": name}
            for name in ("v1.2.4", "v1.2.3", "v1.2.2", "v1.2.10", "preview/1")
        ]
        self.tag = BASE
        self.routes[f"/compare/{BASE}...{SOURCE}"].update(
            merge_base_commit={"sha": BASE},
            files=[{"filename": "windows_clipboard.py"}],
        )
        self.files["CHANGELOG.md", SOURCE] = ReleaseNotesTests.CHANGELOG.replace(
            "### Added", "### Fixed", 1
        )
        api = report_status.ReadOnlyGitHub("fake", self.api.base.split("/repos/")[0])
        with (
            patch("sys.argv", ["release_delivery.py", "desktop-plan"]),
            patch.object(report_status, "ReadOnlyGitHub", return_value=api),
            patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            self.assertEqual(delivery.main(), 0)
        plan = json.loads(output.getvalue())
        self.assertEqual(plan["public_version"], "1.2.2")
        self.assertEqual(plan["packaged_version"], "1.2.4")
        self.assertEqual(plan["source_sha"], SOURCE)
        self.assertEqual(plan["reserved_versions"], ["1.2.3", "1.2.4", "1.2.10"])
        self.assertEqual(
            plan["choices"]["patch"],
            {"target": "1.2.3", "first_free": "1.2.5", "can_prepare": True},
        )
        self.assertEqual(plan["choices"]["minor"]["first_free"], "1.3.0")
        self.assertEqual(plan["choices"]["major"]["first_free"], "2.0.0")
        self.assertEqual(plan["changes"]["platforms"], ["Windows"])
        self.assertEqual(plan["recommendation"]["action"], "review")
        self.assertEqual(plan["changes"]["desktop_notes"], {})
        self.assertEqual(set(plan["review"]["changes"]), {SOURCE})
        self.assertEqual(plan["review_counts"], {"Unclassified": 1})
        self.assertEqual(len(plan["changes"]["integrations"][0]["commits"]), 2)
        plan["review"]["changes"][SOURCE] = {
            "kind": "Fixed",
            "text": "Repair clipboard.",
        }
        plan = report_status.desktop_plan(api, plan["review"])
        self.assertEqual(plan["recommendation"]["version"], "1.2.5")
        self.assertEqual(plan["recommendation"]["action"], "weekly")
        self.assertEqual(plan["ci"]["coverage"], "verified")
        self.assertTrue(plan["publication_blockers"])
        self.assertEqual(self.mutations(), [])

    def test_desktop_advice_uses_reviewed_changes(self):
        self.routes["/tags"] = []
        self.routes["/releases"] = [
            {"tag_name": "v1.2.3", "published_at": "2026-10-01"}
        ]
        plan = delivery.desktop_version_plan(self.api, "1.2.3")
        for heading, action, version in (
            ("Added", "weekly", "1.3.0"),
            ("Fixed", "weekly", "1.2.4"),
            ("Security", "weekly", "1.2.4"),
            ("Hotfix", "hotfix", "1.2.4"),
            ("Breaking", "review", "2.0.0"),
        ):
            with self.subTest(heading=heading):
                notes = {heading: ["Reviewed note."]}
                advice = report_status.recommendation(plan, notes, ["macOS"])
                self.assertEqual(
                    (advice["action"], advice["version"]), (action, version)
                )

        def advise(headings, platforms=("Windows",)):
            return report_status.recommendation(plan, headings, platforms)

        self.assertEqual(advise({"Hotfix", "Added"})["action"], "review")
        self.assertEqual(advise(None, [])["action"], "wait")
        self.assertEqual(advise({})["action"], "wait")
        plan["choices"]["patch"]["can_prepare"] = False
        self.assertIsNone(advise({"Fixed"})["version"])
        plan["packaged_version"] = "1.2.2"
        self.assertEqual(advise({"Fixed"})["action"], "finalize")

    def test_desktop_plan_does_not_infer_a_release_from_ci_or_incomplete_paths(self):
        self.routes["/tags"] = []
        self.routes["/releases"] = [
            {"tag_name": "v1.2.4", "published_at": "2026-10-01"}
        ]
        self.tag = BASE
        comparison = self.routes[f"/compare/{BASE}...{SOURCE}"]
        files = [
            {"filename": name}
            for name in (
                "mobile/app.json",
                "ci/impact.py",
                "docs/guide.md",
                "tests/unit/test_meetings.py",
                ".github/workflows/release.yml",
            )
        ]
        comparison.update(merge_base_commit={"sha": BASE}, files=files)
        self.files["CHANGELOG.md", SOURCE] = ReleaseNotesTests.CHANGELOG
        self.assertEqual(
            report_status.desktop_plan(self.api)["recommendation"]["action"], "wait"
        )
        files.append(
            {
                "filename": "docs/moved.md",
                "previous_filename": "clarify/desktop/macos_clipboard.py",
            }
        )
        self.assertEqual(
            report_status.desktop_plan(self.api)["changes"]["platforms"], ["macOS"]
        )
        comparison["files"] = files * 50
        with patch.object(report_status.impact, "changed_paths", side_effect=OSError):
            result = report_status.desktop_plan(self.api)
            self.assertIsNone(result["recommendation"]["version"])
            self.assertEqual(result["recommendation"]["action"], "review")
        with patch.object(
            report_status.impact, "changed_paths", return_value=["shared/strings.json"]
        ) as diff:
            result = report_status.desktop_plan(self.api)
            self.assertEqual(result["changes"]["platforms"], ["Windows", "macOS"])
            diff.assert_called_once_with(".", BASE, SOURCE)
        self.assertFalse(self.mutations())

    def test_review_groups_merged_branches_and_direct_commits_exactly_once(self):
        self.routes["/tags"] = []
        self.routes["/releases"] = [
            {"tag_name": "v1.2.4", "published_at": "2026-10-01"}
        ]
        evidence = self.review()
        direct, branch = "d" * 40, "e" * 40
        comparison = self.routes[f"/compare/{BASE}...{SOURCE}"]
        comparison.update(
            total_commits=3,
            commits=[
                self.commit(SOURCE, direct, branch),
                self.commit(branch, direct),
                self.commit(direct, BASE),
            ],
        )
        self.routes[f"/commits/{direct}/pulls"] = []
        self.routes[f"/commits/{SOURCE}/pulls"] = [
            {**self.pr, "merged_at": "2026-10-02"}
        ]
        plan = report_status.desktop_plan(self.api)
        groups = plan["changes"]["integrations"]
        self.assertEqual([g["sha"] for g in groups], [direct, SOURCE])
        self.assertEqual(groups[0]["pull_requests"], [])
        self.assertEqual(groups[1]["pull_requests"][0]["number"], 200)
        self.assertEqual([c["sha"] for c in groups[1]["commits"]], [SOURCE, branch])
        with self.assertRaisesRegex(delivery.ReleaseError, "cover exactly"):
            delivery.prepare(self.api, "desktop", "1.2.5", evidence, "Review")
        evidence["review"]["changes"][direct] = {"kind": "Internal", "text": "Only CI"}
        self.assertEqual(
            report_status.desktop_plan(self.api, evidence["review"])["recommendation"][
                "version"
            ],
            "1.2.5",
        )
        complete = comparison["commits"].copy()
        comparison["commits"].pop()
        with patch.object(self.api, "pages", return_value=complete) as pages:
            self.assertEqual(
                delivery.desktop_history(self.api, "1.2.4", SOURCE)[2].keys(),
                {direct, SOURCE},
            )
            pages.assert_called_once_with(f"/compare/{BASE}...{SOURCE}", "commits")
        with self.assertRaisesRegex(delivery.ReleaseError, "Incomplete"):
            delivery.prepare(self.api, "desktop", "1.2.5", evidence, "Review")
        self.assertFalse(self.mutations())

    def test_desktop_review_rejects_missing_stale_and_nonpublic_decisions_before_writes(
        self,
    ):
        self.routes["/tags"] = []
        self.routes["/releases"] = [
            {"tag_name": "v1.2.4", "published_at": "2026-10-01"}
        ]
        for override in (
            {"source_sha": BASE},
            {"public_sha": SOURCE},
            {"changes": {}},
            {"changes": {SOURCE: {"kind": "Fixed", "text": " "}}},
            {"changes": {SOURCE: {"kind": "Fixed", "text": "Ok\n### iPhone"}}},
            {"changes": {SOURCE: {"kind": "iPhone", "text": "Keyboard."}}},
            {
                "changes": {
                    SOURCE: {"kind": "Added", "text": "New feature needs minor."}
                }
            },
            {"changes": {SOURCE: {"kind": "Internal", "text": "Only CI."}}},
            {"changes": {SOURCE: {"kind": "OtherPlatform", "text": "Mobile."}}},
        ):
            with (
                self.subTest(override=override),
                self.assertRaises(delivery.ReleaseError),
            ):
                evidence = self.review()
                evidence["review"].update(override)
                delivery.prepare(self.api, "desktop", "1.2.5", evidence, "Review")
        self.assertFalse(self.mutations())

    def test_desktop_preparation_rejects_unexplained_gaps_before_writing(self):
        self.routes["/tags"] = [{"name": "v1.2.4"}]
        with self.assertRaisesRegex(delivery.ReleaseError, "No published desktop"):
            delivery.prepare(
                self.api, "desktop", "1.2.5", self.intent["evidence"], "Fix."
            )
        self.routes["/releases"] = [
            {"tag_name": "v1.2.2", "published_at": "2026-10-01"}
        ]
        for target in ("1.2.3", "1.2.5", "1.8.0", "3.0.0"):
            with (
                self.subTest(target=target),
                self.assertRaisesRegex(delivery.ReleaseError, "desktop-plan"),
            ):
                delivery.prepare(
                    self.api, "desktop", target, self.intent["evidence"], "Fix."
                )
        self.assertEqual(self.mutations(), [])

    def unreleased(self):
        return self.files["CHANGELOG.md", SOURCE].replace(
            "## [Unreleased]", "## [Unreleased]\n\n- Fix microphone startup."
        )

    def test_desktop_comparison_spans_unpublished_versions(self):
        self.routes["/releases"] = [
            {"tag_name": "v1.1.9", "published_at": "2026-10-01"}
        ]
        self.routes["/tags"] = [{"name": f"v1.2.{i}"} for i in range(5)]
        self.files["CHANGELOG.md", SOURCE] = self.unreleased()
        delivery.prepare(
            self.api, "desktop", "1.2.5", self.review("1.1.9", kind="Added"), "Fix."
        )
        files = {
            item["path"]: item["content"] for item in self.mutations()[0][1]["tree"]
        }
        intent = delivery.validate_intent(json.loads(files[delivery.INTENT]))
        self.assertEqual(intent["evidence"]["public_version"], "1.1.9")
        changelog = delivery.release_changelog(
            self.files["CHANGELOG.md", SOURCE], intent
        )
        self.assertIn("/compare/v1.1.9...v1.2.5", changelog)
        self.routes["/releases"].append(
            {"tag_name": "v1.2.4", "published_at": "2026-10-02"}
        )
        with self.assertRaisesRegex(delivery.ReleaseError, "changed after preparation"):
            delivery.require_new_desktop_release(self.api, intent)

    def test_publisher_can_finish_only_its_own_draft(self):
        self.routes["/releases"] = [{"tag_name": "v1.2.4", "draft": True, "id": 789}]
        for other in (None, 8):
            with self.assertRaisesRegex(
                delivery.ReleaseError, "existing release draft"
            ):
                delivery.require_new_desktop_release(
                    self.api, self.intent, draft_id=other
                )
        delivery.require_new_desktop_release(self.api, self.intent, draft_id=789)

    def test_corrected_candidate_can_use_same_version_without_reserving_stable_tag(
        self,
    ):
        self.intent["evidence"] = self.review("1.2.3", base=TAG_OBJECT, source=BASE)
        self.routes["/tags"] = []
        self.save_intent()
        self.routes["/releases"] = [
            {"tag_name": "v1.2.3", "published_at": "2026-10-01"}
        ]
        for name in ("package.json", "version.py"):
            self.files[name, SOURCE] = self.files[name, BASE]
        self.files["CHANGELOG.md", SOURCE] = self.unreleased().replace("1.2.4", "1.2.3")
        self.pr["head"]["ref"] = delivery.preparation_branch(self.intent)
        self.assertNotEqual(
            self.pr["head"]["ref"],
            delivery.preparation_branch({**self.intent, "base_sha": SOURCE}),
        )
        with self.assertRaisesRegex(delivery.ReleaseError, "only its release metadata"):
            self.promote()
        self.changes[:] = self.changes[:1]
        self.tag = BASE
        self.routes[f"/compare/{TAG_OBJECT}...{SOURCE}"] = {
            "merge_base_commit": {"sha": TAG_OBJECT},
            "status": "ahead",
            "total_commits": 2,
            "commits": [self.commit(SOURCE, BASE), self.commit(BASE, TAG_OBJECT)],
            "files": self.changes,
        }
        self.routes[f"/commits/{BASE}/pulls"] = []
        report = report_status.desktop_plan(self.api)
        self.assertEqual(report["recommendation"]["action"], "inspect_candidate")
        with patch.dict(self.pr["head"], ref="feature/ordinary"):
            stale = report_status.desktop_plan(self.api)
            self.assertEqual(stale["recommendation"]["action"], "review")
            self.assertIn("earlier 1.2.4", stale["recommendation"]["reason"])
        self.assertIn(
            "No verified candidate producer and artifact.",
            report["publication_blockers"],
        )
        self.assertFalse(self.mutations())
        self.tag = None
        self.assertEqual(self.promote(), "dispatched")
        candidate = "desktop-candidate-" + SOURCE
        self.assertEqual(self.mutations()[0][1]["tag"], candidate)
        self.assertEqual(self.mutations()[-1][1]["ref"], candidate)
        self.assertNotIn("refs/tags/v1.2.4", str(self.mutations()))

    def test_reviewed_changelog_preserves_pending_notes_and_does_not_require_unreleased(
        self,
    ):
        intent = {
            **self.intent,
            "base_sha": SOURCE,
            "version": "1.2.5",
            "evidence": self.review(),
        }
        initial = self.files["CHANGELOG.md", SOURCE]
        for changelog in (
            initial.replace(
                "## [Unreleased]", "## [Unreleased]\n\n### iPhone\n\n- Mobile only."
            ),
            initial[initial.index("## [1.2.4]") : initial.index("[Unreleased]:")],
        ):
            updated = delivery.release_changelog(changelog, intent, "2026-10-31")
            self.assertIn("## [1.2.5] - 2026-10-31", updated)
            self.assertEqual(
                delivery.changelog_section(updated, "1.2.5"),
                "### Fixed\n\n- Restore the clipboard.",
            )
            self.assertEqual("Mobile only." in updated, "Mobile only." in changelog)
            self.assertIn("compare/v1.2.4...v1.2.5", updated)
            self.assertEqual(
                delivery.changelog_section(updated, "1.2.4"),
                "### Fixed\n\n- Fix clipboard restoration.",
            )

    def test_only_complete_published_release_can_finalize_version_and_notes(self):
        self.intent["version"] = "1.2.5"
        self.intent["evidence"] = self.review(base=TAG_OBJECT, source=BASE)
        self.save_intent()
        self.tag = SOURCE
        self.main = "d" * 40
        self.routes["/git/commits/" + self.main] = {"tree": {"sha": "e" * 40}}
        self.routes[f"/compare/{SOURCE}...{self.main}"] = {
            "status": "ahead",
            "merge_base_commit": {"sha": SOURCE},
        }
        for name in ("package.json", "version.py"):
            self.files[name, self.main] = self.files[name, SOURCE]
        self.files["CHANGELOG.md", self.main] = self.unreleased().replace(
            "## [Unreleased]",
            "## [Unreleased]\n\n### iPhone\n\n- Added after the candidate.",
        )
        with self.assertRaisesRegex(delivery.ReleaseError, "not published"):
            delivery.finalize_desktop(self.api, "1.2.5")
        self.assertEqual(self.mutations(), [])
        self.release = {
            "tag_name": "v1.2.5",
            "published_at": "2026-10-31T14:00:00Z",
            "draft": False,
            "prerelease": False,
            "assets": [{"name": n} for n in delivery.desktop_assets("stable", "1.2.5")],
        }
        self.routes["/releases/latest"] = self.release
        delivery.finalize_desktop(self.api, "1.2.5")
        files = {row["path"]: row["content"] for row in self.mutations()[0][1]["tree"]}
        self.assertEqual(set(files), {"package.json", "version.py", "CHANGELOG.md"})
        self.assertIn('__version__ = "1.2.5"', files["version.py"])
        self.assertEqual(json.loads(files["package.json"])["version"], "1.2.5")
        self.assertIn("## [1.2.5] - 2026-10-31", files["CHANGELOG.md"])
        self.assertIn("Added after the candidate.", files["CHANGELOG.md"])
        self.assertEqual(
            delivery.changelog_section(files["CHANGELOG.md"], "1.2.5"),
            "### Fixed\n\n- Restore the clipboard.",
        )
        self.assertIn("/compare/v1.2.4...v1.2.5", files["CHANGELOG.md"])
        self.assertTrue(self.mutations()[-1][1]["draft"])

    def test_preparation_does_not_replace_a_reviewed_stale_baseline(self):
        self.routes["/releases"] = [
            {"tag_name": "v1.2.4", "published_at": "2026-10-01"}
        ]
        self.routes["/tags"] = [{"name": "v1.2.4"}]
        evidence = {**self.intent["evidence"], "public_version": "1.2.3"}
        with self.assertRaisesRegex(delivery.ReleaseError, "public version changed"):
            delivery.prepare(self.api, "desktop", "1.2.5", evidence, "Fix.")
        self.assertEqual(self.mutations(), [])

    def test_preparation_creates_future_metadata_only_and_draft_pr(self):
        self.routes["/releases"] = [
            {"tag_name": "v1.2.4", "published_at": "2026-10-01"}
        ]
        self.routes["/tags"] = [{"name": "v1.2.4"}]
        evidence = dict(self.intent["evidence"])
        with self.assertRaisesRegex(delivery.ReleaseError, "review every change"):
            delivery.prepare(self.api, "desktop", "1.2.5", evidence, "Fix.")
        self.assertFalse(self.mutations())
        evidence = self.review()
        result = delivery.prepare(
            self.api, "desktop", "1.2.5", evidence, "Fix clipboard restoration."
        )
        self.assertEqual(result, "https://github.com/jvictormaynard/clarify/pull/200")
        tree = self.mutations()[0][1]["tree"]
        files = {item["path"]: item["content"] for item in tree}
        self.assertEqual(set(files), {delivery.INTENT})
        self.assertEqual(json.loads(files[delivery.INTENT])["version"], "1.2.5")
        self.assertEqual(json.loads(files[delivery.INTENT])["evidence"], evidence)
        self.assertIn(
            "### Fixed\n\n- Restore the clipboard.", self.mutations()[-1][1]["body"]
        )
        self.assertTrue(self.mutations()[-1][1]["draft"])
        self.assertFalse(
            any(
                path.endswith("/dispatches") or path == "/git/tags"
                for path, _ in self.mutations()
            )
        )

    def test_mobile_public_version_is_independent_of_testflight_trains(self):
        self.mobile()
        now = datetime(2026, 10, 25, 13, tzinfo=timezone.utc)
        evidence = dict(
            self.intent["evidence"],
            public_version="0.14.0",
            build="115",
            highest_build="114",
        )
        self.files["mobile/app.json", SOURCE] = (
            '{"expo":{"version":"0.18.0","ios":{"buildNumber":"114"}}}'
        )
        for target in ("0.14.0", "0.14.2", "0.18.0", "0.15.1"):
            with self.assertRaisesRegex(delivery.ReleaseError, "public"):
                delivery.prepare(
                    self.api, "mobile", target, evidence, "New features.", now
                )
        with self.assertRaisesRegex(delivery.ReleaseError, "public"):
            delivery.prepare(
                self.api, "mobile", "0.18.0", self.intent["evidence"], "Test.", now
            )
        self.assertFalse(self.mutations())
        delivery.prepare(self.api, "mobile", "0.15.0", evidence, "New features.", now)
        files = {
            item["path"]: item["content"] for item in self.mutations()[0][1]["tree"]
        }
        self.files["mobile/app.json", BASE] = self.files["mobile/app.json", SOURCE]
        self.files["mobile/app.json", SOURCE] = files["mobile/app.json"]
        intent = delivery.validate_intent(json.loads(files[delivery.INTENT]))
        delivery.check_metadata(self.api, dict(intent, base_sha=BASE), SOURCE)
        app = json.loads(files["mobile/app.json"])["expo"]
        self.assertEqual((app["version"], app["ios"]["buildNumber"]), ("0.15.0", "115"))

    def test_mobile_preparation_requires_recent_pending_build_check(self):
        self.mobile()
        now = datetime(2026, 10, 25, 13, tzinfo=timezone.utc)
        evidence = dict(
            self.intent["evidence"],
            build="34",
            highest_build="33",
            public_version="0.9.1",
        )
        self.assertIn(
            "/pull/200",
            delivery.prepare(self.api, "mobile", "0.9.2", evidence, "Fix typing.", now),
        )
        files = {
            item["path"]: item["content"] for item in self.mutations()[0][1]["tree"]
        }
        self.assertEqual(set(files), {"mobile/app.json", ".github/release-intent.json"})
        self.assertEqual(
            json.loads(files["mobile/app.json"])["expo"]["ios"]["buildNumber"], "34"
        )
        self.calls.clear()
        evidence["checked_at"] = "2026-10-23T12:00:00Z"
        with self.assertRaisesRegex(delivery.ReleaseError, "within 24 hours"):
            delivery.prepare(self.api, "mobile", "0.9.2", evidence, "Fix typing.", now)
        self.assertEqual(self.mutations(), [])


class DesktopPreviewTests(unittest.TestCase):
    def test_preview_identity_is_unique_and_cannot_enter_the_stable_tag_namespace(self):
        self.assertEqual(
            delivery.preview_tag("a" * 40, "123"), "preview/123-1-aaaaaaaaaaaa"
        )
        for source, run in (("main", "123"), ("a" * 40, "0"), ("a" * 40, "1;exit")):
            with self.subTest(source=source, run=run):
                with self.assertRaises(delivery.ReleaseError):
                    delivery.preview_tag(source, run)


if __name__ == "__main__":
    unittest.main()
