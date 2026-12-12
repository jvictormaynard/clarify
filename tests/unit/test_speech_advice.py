"""Recommendation and timing checks use fake engines and bundled test audio."""

from unittest import TestCase
from unittest.mock import Mock, patch

import local_asr_catalog as catalog
from provider_http import CancellationToken, ProviderCancelledError


class SpeechAdviceTests(TestCase):
    def setUp(self):
        self.token = CancellationToken()
        self.installer = Mock()
        self.installer.requirements.return_value = {
            "memory_bytes": 100,
            "disk_bytes": 100,
        }
        self.installer.status.return_value = {"state": "installed"}
        for name, result in (
            ("devices", [{"id": "auto"}, {"id": "cpu"}]),
            ("memory_bytes", (16 << 30, 8 << 30)),
            ("_free_install_disk", 1000),
            ("installer_for", self.installer),
        ):
            self.enterContext(patch.object(catalog, name, return_value=result))
        self.enterContext(patch("os.cpu_count", return_value=8))
        self.enterContext(patch("platform.system", return_value="Windows"))

    def test_priority_respects_the_spoken_language(self):
        def pick(goal, language):
            return catalog.recommend_model(language, ("en", "ru"), self.token, goal)[
                "modelId"
            ]

        self.assertEqual(pick("speed", "en"), "granite-5-turboctc")
        self.assertEqual(pick("speed", "auto"), "parakeet-v3-int8")
        self.assertEqual(pick("accuracy", "en"), "parakeet-v3-int8")
        self.assertEqual(pick("live", "auto"), "nemotron-3.5-streaming")
        with self.assertRaises(ValueError):
            pick("unknown", "en")

    def test_apple_silicon_warns_instead_of_offering_a_windows_only_fallback(self):
        self.installer.status.return_value = {"state": "not_installed"}
        with (
            patch.object(catalog, "apple_silicon", return_value=True),
            patch.object(catalog, "_free_install_disk", return_value=0),
        ):
            result = catalog.recommend_model("auto", ("en", "ru"), self.token)
        self.assertEqual(result["modelId"], "nemotron-3.5-streaming")
        self.assertTrue(result["lowDisk"])

    def test_only_meaningful_compatible_gains_are_suggested(self):
        pool = catalog.EnginePool(Mock(spec=[]))
        active = "parakeet-v3-int8"
        with patch.object(
            pool, "get", return_value=Mock(installer=self.installer)
        ) as get:

            def check(granite):
                with patch.object(
                    catalog,
                    "_sample_ms",
                    side_effect=lambda engine, audio, token: {
                        active: 1000,
                        "granite-5-turboctc": granite,
                    }.get(get.call_args.args[0], 1500),
                ):
                    return catalog.check_speech_speed(
                        pool, active, "cpu", {"en"}, self.token, compare=True
                    )

            self.assertNotIn("alternative", check(900))
            result = check(650)
            self.assertEqual(result["alternative"], "granite-5-turboctc")
            self.assertEqual(result["gainPercent"], 35)
            self.assertGreater(result["sampleSeconds"], 0)
            self.assertEqual(result["elapsedMs"], 1000)
            self.installer.install.assert_not_called()
            self.assertIsNone(pool._measurement)

    def test_recording_interrupts_check_without_publishing_a_time(self):
        pool = catalog.EnginePool(Mock(spec=[]))
        engine = Mock(installer=self.installer)
        engine.transcribe.side_effect = lambda *a, **k: self.token.cancel()
        with (
            patch.object(pool, "get", return_value=engine),
            self.assertRaises(ProviderCancelledError),
        ):
            catalog.check_speech_speed(pool, "ggml-base", "cpu", {"en"}, self.token)
        engine.stop.assert_called_once()
        self.assertIsNone(pool._measurement)
