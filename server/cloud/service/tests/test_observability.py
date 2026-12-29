from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from cloud.service.middleware import MetricsPrivacy


class ObservabilityTests(TestCase):
    def test_operator_sees_only_warnings_in_complete_recent_minutes(self):
        from cloud.service.admin_analytics import dictations

        now = timezone.now().replace(second=0, microsecond=0)
        with patch("cloud.service.usage_metrics.timezone.now", return_value=now):
            response = self.client.post(
                "/v1/metrics/dictation",
                {
                    "platform": "windows",
                    "model": "whisper-base",
                    "activity": "month",
                    "counts": {
                        "lt3": 10,
                        "lt10": 10,
                        "failed": 4,
                        "install_failed": 3,
                        "installed": 7,
                    },
                },
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 204)
            self.assertEqual(dictations(7)["warnings"], [])
            with patch(
                "cloud.service.admin_analytics.timezone.now",
                return_value=now + timedelta(minutes=1),
            ):
                self.assertEqual(len(dictations(7)["warnings"]), 3)
            with patch(
                "cloud.service.admin_analytics.timezone.now",
                return_value=now + timedelta(minutes=16),
            ):
                self.assertEqual(dictations(7)["warnings"], [])

    def test_strip_addresses_before_other_middleware(self):
        request = self._request()
        MetricsPrivacy(lambda req: None)(request)
        for name in (
            "HTTP_X_FORWARDED_FOR",
            "HTTP_X_REAL_IP",
            "REMOTE_ADDR",
            "HTTP_USER_AGENT",
        ):
            self.assertNotIn(name, request.META)
        self.assertEqual(request.META["HTTP_X_FORWARDED_PROTO"], "https")

    def _request(self):
        from django.test import RequestFactory

        return RequestFactory().post(
            "/v1/metrics/dictation",
            HTTP_X_FORWARDED_FOR="192.0.2.1",
            HTTP_X_REAL_IP="192.0.2.2",
            HTTP_USER_AGENT="test-browser",
            HTTP_X_FORWARDED_PROTO="https",
        )
