from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from ci import gate


def shard(number, ran, collected=("a", "b", "c"), count=2):
    return {
        "task": "python",
        "platform": "linux",
        "shard": f"{number}/{count}",
        "collected": list(collected),
        "ran": list(ran),
    }


class ShardProofTests(unittest.TestCase):
    group = {("python", "linux")}

    def problems(self, *reports):
        return "\n".join(gate.shard_problems(reports, self.group))

    def test_shards_must_run_every_collected_test_one_time(self):
        self.assertEqual(self.problems(shard(1, "ac"), shard(2, "b")), "")
        for reports, message in (
            ((), "no shard report"),
            ((shard(1, "abc"),), "expected the shards"),
            ((shard(1, "a"), shard(2, "b")), "did not run: ['c']"),
            ((shard(1, "ab"), shard(2, "bc")), "more than one shard"),
            ((shard(1, "a"), shard(2, "b", "ab")), "collected different tests"),
            ((shard(1, "", ""), shard(2, "", "")), "did not run"),
        ):
            with self.subTest(message=message):
                self.assertIn(message, self.problems(*reports))

    def test_the_plan_names_the_suites_that_need_a_proof(self):
        flags = {"python": "false", "settings_browser": "true", "package": "false"}
        self.assertEqual(gate.expected_groups(flags), {("settings_browser", "linux")})
        flags["package"] = "true"
        self.assertIn(("settings_browser", "windows"), gate.expected_groups(flags))

    def test_browser_reports_separate_listed_and_completed_tests(self):
        def report(results):
            test = {"title": "opens", "file": "a.spec.ts", "tests": [results]}
            suite = {"title": "group", "specs": [test]}
            return {"suites": [{"title": "a.spec.ts", "suites": [suite]}]}

        identity = "a.spec.ts > group > opens"
        for results, ran in (([], False), ([{"status": "passed"}], True)):
            found = list(gate.browser_tests(report({"results": results})))
            self.assertEqual(found, [(identity, ran)])


class BudgetTests(unittest.TestCase):
    def test_usage_summary_uses_the_budget_response(self):
        job = {
            "name": "Apple Silicon package and startup",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-01-01T00:00:00Z",
            "started_at": "2026-01-01T00:02:00Z",
            "completed_at": "2026-01-01T00:05:00Z",
        }
        api = Mock()
        api.get.return_value = {"total_count": 1, "jobs": [job]}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "summary.md"
            env = {
                "GITHUB_RUN_ID": "91",
                "GITHUB_RUN_ATTEMPT": "1",
                "GITHUB_STEP_SUMMARY": str(path),
            }
            gate.check(root, {}, api, env)
            summary = path.read_text("utf-8")
        api.get.assert_called_once()
        self.assertIn("3.0 min", summary)
        self.assertIn("120 s", summary)

    def test_a_slow_or_unknown_job_fails(self):
        def job(name, seconds, conclusion="success"):
            return {
                "name": name,
                "conclusion": conclusion,
                "started_at": "2026-01-01T00:00:00Z",
                "completed_at": f"2026-01-01T00:00:{seconds:02}Z",
            }

        budgets = {"python": 5, "python (windows": 30}
        jobs = [
            job("python (linux 1/2)", 5),
            job("python (windows 1/2)", 20),
            job("other", 59, "skipped"),
            job("CI required", 1, None),
        ]
        self.assertEqual(gate.budget_problems(jobs, budgets), [])
        jobs = [job("python (linux 2/2)", 6), job("other", 1)]
        self.assertEqual(
            gate.budget_problems(jobs, budgets),
            [
                "python (linux 2/2): 6 s is over its budget of 5 s",
                "other: no budget in ci/budgets.json",
            ],
        )


if __name__ == "__main__":
    unittest.main()
