"""Dictation lists verified local installations and saves the chosen model."""

import time
import unittest
from unittest.mock import Mock, patch

from local_asr import LocalASRIntegrityError
from tests.support.qml_text_actions import QmlTextActionFixture


class LocalPickerTests(QmlTextActionFixture, unittest.TestCase):
    def wait_for_models(self):
        controller = self.settings
        deadline = time.monotonic() + 5
        while controller.routeModelStatus == "loading" and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)

    def test_lists_installed_profiles_and_persists_selection_without_download(self):
        controller = self.settings
        installed = {"ggml-base", "ggml-medium", "nemotron-3.5-streaming"}

        def installer(model, device):
            if model == "parakeet-v3-int8":
                from local_asr_batch_assets import installer_for_batch

                with patch("platform.system", return_value="Darwin"):
                    return installer_for_batch(model)
            return Mock(
                status=lambda *, cancel_check: {
                    "state": "installed"
                    if not cancel_check() and model in installed
                    else "not_installed"
                }
            )

        controller.selectWorkflow("transcription")
        controller.setRouteProviderId("local_asr")
        with (
            patch("local_asr_catalog.installer_for", side_effect=installer),
            patch(
                "clarify.desktop.qml_settings.PROVIDER_REGISTRY.discover_models"
            ) as cloud,
        ):
            self.assertTrue(controller.loadRouteModels())
            self.wait_for_models()
            self.assertEqual(controller.routeModelStatus, "ready")
            self.assertEqual(
                [x["id"] for x in controller.routeModelOptions],
                sorted(installed),
            )
            self.assertIn("Medium", controller.routeModelOptions[1]["label"])
            self.assertTrue(controller.setRouteModelId("nemotron-3.5-streaming"))
            self.assertTrue(controller.save())
            self.assertEqual(
                controller.repositories.config.load().local_asr.audio_model,
                "nemotron-3.5-streaming",
            )
            cloud.assert_not_called()
            controller._local_product.install_async.assert_not_called()
            installed.clear()
            self.assertTrue(controller.refreshRouteModels())
            self.wait_for_models()
            self.assertEqual(controller.routeModelOptions, [])
            self.assertEqual(controller.routeModelStatus, "empty")
            self.assertEqual(controller.routeModelId, "nemotron-3.5-streaming")

            with patch(
                "local_asr_catalog.installer_for",
                side_effect=LocalASRIntegrityError("Invalid manifest"),
            ):
                self.assertTrue(controller.refreshRouteModels())
                self.wait_for_models()
                self.assertEqual(controller.routeModelStatus, "error")
