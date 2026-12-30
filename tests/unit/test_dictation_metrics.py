import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from repositories import AppConfig, CONFIG_SCHEMA_VERSION


class DictationMetricsTests(unittest.TestCase):
    def test_batch_is_bounded_and_revocation_discards_it(self):
        from dictation_metrics import DictationMetrics

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "direct_usage_metrics_enabled": True,
                        "schema_version": CONFIG_SCHEMA_VERSION,
                    }
                )
            )
            with (
                patch("dictation_metrics.HTTPSConnection") as connect,
                patch("dictation_metrics.sys", platform="win32"),
            ):
                metrics = DictationMetrics(path)
                connect.return_value.getresponse.return_value.status = 204
                metrics.completed("local_asr", "cordel-live", 8765.4)
                metrics.discard()
                for ms in [0, 999, 1000, 3000, 10000]:
                    metrics.completed("local_asr", "cordel-1", ms)
                metrics.outcome("local_asr", "cordel-1", "failed")
                metrics.outcome("local_asr", "cordel-1", "install_cancelled")
                connect.assert_not_called()
                metrics.flush()
                request = connect.return_value.request
                request.assert_called_once()
                connect.assert_called_once_with(
                    "clarify-api.victormaynard.com", timeout=3
                )
                body = json.loads(request.call_args.args[2])
                self.assertEqual(
                    body["counts"],
                    {
                        "lt1": 2,
                        "lt3": 1,
                        "lt10": 1,
                        "ge10": 1,
                        "failed": 1,
                        "install_cancelled": 1,
                    },
                )
                self.assertEqual(body["activity"], "month")
                metrics.outcome("local_asr", "ggml-base", "installed")
                metrics.flush()
                self.assertEqual(
                    json.loads(request.call_args.args[2])["activity"], "repeat"
                )
                metrics.flush()
                self.assertEqual(request.call_count, 2)

    def test_explicit_consent_only_and_no_activity_from_older_or_newer_configs(self):
        self.assertFalse(AppConfig.from_mapping({}).usage_metrics_enabled)
        # Consent to the former relay did not include direct network logging.
        legacy = {
            "usage_metrics_enabled": True,
            "schema_version": CONFIG_SCHEMA_VERSION,
        }
        self.assertFalse(AppConfig.from_mapping(legacy).usage_metrics_enabled)
        self.assertFalse(
            AppConfig.from_mapping(
                {"direct_usage_metrics_enabled": "true"}
            ).usage_metrics_enabled
        )
        from dictation_metrics import DictationMetrics

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            metrics = DictationMetrics(path)
            with patch("dictation_metrics.HTTPSConnection") as connect:
                path.write_text(json.dumps(legacy))
                metrics._send("windows", "cordel-1", date(2026, 12, 1), {"lt1": 1})
                for value, schema in [
                    (False, CONFIG_SCHEMA_VERSION),
                    ("yes", CONFIG_SCHEMA_VERSION),
                    (True, CONFIG_SCHEMA_VERSION + 1),
                ]:
                    path.write_text(
                        json.dumps(
                            {
                                "direct_usage_metrics_enabled": value,
                                "schema_version": schema,
                            }
                        )
                    )
                    metrics._send("windows", "cordel-1", date(2026, 12, 1), {"lt1": 1})
                connect.assert_not_called()
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_only_allowlisted_counts_and_no_retry_or_identity(self):
        from dictation_metrics import DictationMetrics, model_group

        self.assertEqual(model_group("local_asr", "cordel-live"), "cordel-live")
        self.assertEqual(model_group("local_asr", "private/path"), "other-local")
        self.assertEqual(model_group("custom", "my private model"), "remote")
        self.assertEqual(
            model_group("groq", "whisper-large-v3-turbo"), "whisper-large-v3-turbo"
        )
        self.assertEqual(model_group("openai", "whisper-1"), "whisper-1")
        self.assertEqual(model_group("gemini", "gemini-2.5-flash"), "gemini-2.5-flash")
        self.assertEqual(model_group("custom", "whisper-1"), "remote")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "direct_usage_metrics_enabled": True,
                        "schema_version": CONFIG_SCHEMA_VERSION,
                    }
                )
            )
            metrics = DictationMetrics(path)
            with patch("dictation_metrics.HTTPSConnection") as connect:
                connection = connect.return_value
                response = connection.getresponse.return_value
                for day, status, activity in [
                    ("2026-12-01", 307, "month"),
                    ("2026-12-01", 204, "month"),
                    ("2026-12-01", 204, "repeat"),
                    ("2026-12-02", 204, "day"),
                    ("2027-01-01", 204, "month"),
                ]:
                    response.status = status
                    metrics._send(
                        "macos", "cordel-1", date.fromisoformat(day), {"lt1": 1}
                    )
                    method, endpoint, payload, headers = (
                        connection.request.call_args.args
                    )
                    self.assertEqual(
                        (method, endpoint), ("POST", "/v1/metrics/dictation")
                    )
                    self.assertEqual(set(headers), {"Content-Type", "User-Agent"})
                    self.assertEqual(
                        json.loads(payload),
                        {
                            "model": "cordel-1",
                            "platform": "macos",
                            "activity": activity,
                            "counts": {"lt1": 1},
                        },
                    )
                self.assertEqual(connection.request.call_count, 5)
                connection.request.side_effect = TimeoutError()
                metrics._send("macos", "other-local", date(2027, 1, 2), {"lt1": 1})
                self.assertEqual(connection.request.call_count, 6)
                self.assertEqual(connection.close.call_count, 6)
