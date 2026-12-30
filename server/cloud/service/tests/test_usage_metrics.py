import json
from io import StringIO

from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import TestCase

from cloud.service.models import RateBucket


class UsageMetricsTests(TestCase):
    def test_batched_counts_are_bounded_and_separate_from_activity(self):
        from cloud.service.models import UsageTotals

        counts = {
            "lt1": 4,
            "lt3": 3,
            "lt10": 2,
            "ge10": 1,
            "failed": 1,
            "cancelled": 2,
            "installed": 1,
            "install_failed": 1,
            "install_cancelled": 1,
        }
        self.assertEqual(self.post(dict(self.sample, counts=counts)).status_code, 204)
        for invalid in [
            {},
            {"lt1": True},
            {"failed": 0},
            {"ge10": -1},
            {"lt3": 1.0},
            {"lt1": 64, "ge10": 1},
            {"installed": 1},
            {"user": 1},
            {"lt1": "2"},
            [],
        ]:
            self.assertEqual(
                self.post(dict(self.sample, counts=invalid)).status_code, 400, invalid
            )
        self.assertEqual(
            self.post(
                dict(self.sample, counts=counts, platform="ios", model="computer")
            ).status_code,
            400,
        )
        self.assertEqual(
            self.post(
                dict(self.sample, counts={"installed": 1}, activity="repeat")
            ).status_code,
            204,
        )
        row = UsageTotals.objects.get()
        self.assertEqual(
            (row.dictations, row.first_today, row.failed, row.installed, row.ge10),
            (10, 1, 1, 2, 1),
        )

    path = "/v1/metrics/dictation"
    sample = {"platform": "windows", "model": "cordel-1", "activity": "month"}

    def post(self, body, **headers):
        return self.client.post(
            self.path, body, content_type="application/json", **headers
        )

    def test_only_shared_buckets_and_totals_survive(self):
        for model, activity, address in [
            ("cordel-1", "month", "192.0.2.1"),
            ("cordel-live", "day", "192.0.2.2"),
            ("cordel-1", "repeat", "192.0.2.3"),
        ]:
            response = self.post(
                dict(self.sample, model=model, activity=activity), REMOTE_ADDR=address
            )
            self.assertEqual(response.status_code, 204)
            self.assertFalse(response.cookies)
        from cloud.service.models import UsageTotals

        self.assertEqual(UsageTotals.objects.count(), 2)
        self.assertEqual(UsageTotals.objects.get(model="cordel-1").dictations, 2)
        self.assertFalse(Session.objects.exists())
        self.assertEqual(RateBucket.objects.count(), 1)
        output = StringIO()
        call_command("usage_metrics", stdout=output)
        report = json.loads(output.getvalue())
        self.assertEqual(report["days"][0]["active_installations"], 2)
        self.assertEqual(report["months"][0]["active_installations"], 1)
        self.assertEqual(report["months"][0]["dictations"], 3)
        self.assertEqual(report["models"][0]["dictations"], 2)

    def test_rejects_identity_free_text_and_client_supplied_totals(self):
        for body in [
            dict(self.sample, transcript="private"),
            dict(self.sample, count=500),
            dict(self.sample, platform="custom"),
            dict(self.sample, model="private/custom"),
            dict(self.sample, model=["cordel-1"]),
            dict(self.sample, activity=True),
            dict(self.sample, platform="ios"),
            '{"model":"custom",' + json.dumps(self.sample)[1:],
            "[]",
        ]:
            self.assertEqual(self.post(body).status_code, 400)
        for header in (
            "HTTP_COOKIE",
            "HTTP_AUTHORIZATION",
            "HTTP_X_SESSION_TOKEN",
            "HTTP_ORIGIN",
            "QUERY_STRING",
        ):
            self.assertEqual(
                self.post(self.sample, **{header: "fake"}).status_code, 400
            )
        self.assertEqual(self.post("x" * 321).status_code, 413)
        self.assertEqual(self.client.post(self.path, self.sample).status_code, 415)
        self.assertEqual(self.client.get(self.path).status_code, 405)
        self.assertEqual(
            self.post(dict(self.sample, platform="ios", model="computer")).status_code,
            204,
        )
