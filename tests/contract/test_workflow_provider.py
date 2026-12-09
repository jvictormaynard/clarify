"""Exercise provider workflow policy without Qt, capture, profiles, or HTTP."""

from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from audio_file_batch import FileTranscriptionSelection
from provider_http import NetworkError, ProviderCancelledError
from provider_registry import PROVIDER_REGISTRY
from provider_types import (
    ProviderConnection,
    RewriteResult,
    TranscriptionResult,
    TranslationResult,
)
from repositories import ProviderConfig
from workflow_config import WorkflowRoute
from workflows import TranscriptionTransportError


from tests.support.workflow_provider import (
    WorkflowProviderFixture,
)


class WorkflowProviderTests(WorkflowProviderFixture, unittest.TestCase):
    def test_dictation_setup_checks_the_saved_routes_that_will_run(self):
        self.registry.adapter.side_effect = PROVIDER_REGISTRY.adapter
        self.registry.canonical_audio_model.side_effect = (
            PROVIDER_REGISTRY.canonical_audio_model
        )
        self.current = replace(
            self.current,
            onboarding_completed=True,
            dictation_cleanup_level="clarity",
        )
        baseline = self.current

        def problem(ready=True):
            return self.service.dictation_setup_problem(
                "auto", lambda _model, _device: ready, lambda _model: True
            )

        self.current = replace(baseline, openai=replace(baseline.openai, api_key=""))
        self.assertEqual(problem(), ("recording_speech_key", "services:openai"))
        self.current = replace(
            self.current,
            openai=replace(self.current.openai, base_url="http://localhost:8080"),
        )
        self.assertIsNone(problem())

        self.current = replace(
            baseline,
            workflows=replace(
                baseline.workflows, refinement=WorkflowRoute("groq", "editor")
            ),
        )
        self.assertEqual(problem(), ("recording_rewrite_key", "services:groq"))
        self.current = replace(self.current, dictation_cleanup_level="preserve")
        self.assertIsNone(problem())
        self.current = replace(
            self.current,
            dictation_cleanup_level="clarity",
            workflows=replace(
                self.current.workflows,
                refinement=WorkflowRoute("groq", "editor", enabled=False),
            ),
        )
        self.assertIsNone(problem())

        self.current = replace(
            baseline,
            workflows=replace(
                baseline.workflows,
                transcription=WorkflowRoute("local_asr", "ggml-small"),
            ),
        )
        self.assertEqual(problem(None), ("recording_speech_checking", ""))
        self.assertEqual(problem(False), ("recording_speech_install", "services"))
        self.assertIsNone(problem())
        self.registry.transcribe.assert_not_called()
        self.registry.rewrite.assert_not_called()

    def test_selected_text_never_publishes_a_completed_summary(self):
        source = "\n".join(
            f"Requirement {i}: Keep the complete audit record for recipient {i}."
            for i in range(70)
        )
        self.registry.rewrite.return_value = RewriteResult(
            "Keep records.", "groq", "editor"
        )
        self.registry.translate.return_value = TranslationResult(
            "Conserve registros.", "openai", "translator", "es"
        )
        for transform in (
            lambda: self.service.rewrite(source),
            lambda: self.service.translate(source, "es"),
        ):
            with self.assertRaisesRegex(ValueError, "removed most"):
                transform()

    def test_prompt_language_labels_preserve_regional_and_unknown_tags(self):
        from shared.rewrite_prompts import language_display_name

        for value, expected in (
            ("", "English"),
            (" AUTO ", "the detected source language"),
            ("pt_BR", "Brazilian Portuguese"),
            ("de-DE", "German"),
            ("zh_Hant", "zh-Hant"),
            ("fr-FR", "fr-FR"),
        ):
            with self.subTest(value=value):
                self.assertEqual(language_display_name(value), expected)

    def test_signed_in_account_never_receives_text_or_audio_inference(self):
        from provider_types import TranslationResult

        account = Mock(hosted=True, signed_in=True, managed=True)
        self.service.account = account
        self.registry.translate.return_value = TranslationResult(
            "Texto.", "openai", "translator", "es"
        )
        for signed_in in (True, False):
            account.signed_in = signed_in
            self.service.rewrite("Source")
            self.service.translate("Source", "es")
            result = self.service.transcribe(
                self.audio, "prompt", "pt", writing_style="natural"
            )
            self.assertEqual(result.writing_style_applied, "natural")
            self.assertIn(
                "natural", self.registry.rewrite.call_args.args[1].instruction.lower()
            )
            selection = FileTranscriptionSelection(
                "groq",
                "whisper-large-v3",
                "pt",
                connection=ProviderConnection("test-only", ""),
            )
            self.service.transcribe(self.audio, "prompt", "pt", selection=selection)
        account.transcribe.assert_not_called()
        account.transform_text.assert_not_called()
        self.assertEqual(self.registry.transcribe.call_count, 4)
        self.assertEqual(self.registry.transcribe.call_args.args[0], "groq")

    def test_output_language_without_style_separates_multimodal_recognition_from_editing(
        self,
    ):
        self.current = replace(
            self.current,
            workflows=replace(
                self.current.workflows,
                transcription=WorkflowRoute(
                    "gemini", "gemini-2.5-flash", prompt="Rewrite everything."
                ),
            ),
        )
        result = self.service.transcribe(
            self.audio, "prompt", "pt", output_language="en"
        )
        recognition = self.registry.transcribe.call_args.args[1]
        self.assertEqual(recognition.language, "pt")
        self.assertNotIn("Rewrite everything", recognition.prompt)
        self.assertNotIn("English", recognition.instruction)
        self.assertEqual(self.registry.rewrite.call_args.args[1].language, "en")
        instruction = self.registry.rewrite.call_args.args[1].instruction
        self.assertNotIn("Output MUST be in Brazilian Portuguese", instruction)
        self.assertNotIn("Keep the source language", instruction)
        self.assertIn("requested output language is English", instruction)
        self.assertEqual(result.raw_text, self.raw)
        self.assertEqual(result.output_language_applied, "en")
        self.assertIsNone(result.writing_style_requested)
        self.registry.transcribe.assert_called_once()
        self.registry.rewrite.assert_called_once()

    def test_apple_clarity_refines_streaming_text_without_translating_mixed_terms(self):
        self.current = replace(
            self.current,
            local_asr_cloud_refinement=False,
            workflows=replace(
                self.current.workflows,
                transcription=WorkflowRoute("local_asr", "nemotron-3.5-streaming"),
                local_asr_refinement=WorkflowRoute("apple_clarity", "apple-on-device"),
            ),
        )
        audio = replace(
            self.audio,
            pretranscribed=TranscriptionResult(
                "Esse é o melhor performance?", "local_asr", "nemotron-3.5-streaming"
            ),
        )
        self.registry.rewrite.return_value = RewriteResult(
            "Esse é o melhor performance?", "apple_clarity", "apple-on-device"
        )

        result = self.service.transcribe(
            audio, "prompt", "pt-BR", cleanup_level="clarity"
        )

        self.registry.transcribe.assert_not_called()
        provider, request, connection, _ = self.registry.rewrite.call_args.args
        self.assertEqual(provider, "apple_clarity")
        self.assertEqual(connection, ProviderConnection("", ""))
        self.assertIn("Copy technical terms, loanwords", request.instruction)
        self.assertNotIn("Output MUST be in Brazilian Portuguese", request.instruction)
        self.assertIn("performance?", request.source_message)
        self.assertEqual(result.cleanup_level_applied, "clarity")
        self.assertEqual(result.refinement_provider_id, "apple_clarity")

    def test_preserve_bypasses_review_but_keeps_expansion_and_original(self):
        self.set_cleanup("preserve")
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.text, self.raw + " expanded")
        self.assertEqual(result.raw_text, self.raw)
        self.assertFalse(result.refinement_failed)
        self.assertIsNone(result.refinement_provider_id)
        self.registry.rewrite.assert_not_called()

    def test_light_changes_only_spaces_before_literal_snippet_expansion(self):
        self.set_cleanup("light")
        raw = "João,  não envie 15,5.\nTalvez amanhã, quer dizer, sexta."
        self.registry.transcribe.return_value = TranscriptionResult(
            raw, "openai", "whisper-1"
        )
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.raw_text, raw)
        self.assertEqual(
            result.text,
            "João, não envie 15,5.\nTalvez amanhã, quer dizer, sexta. expanded",
        )
        self.assertEqual(result.cleanup_level_applied, "light")
        self.registry.rewrite.assert_not_called()

    def test_cleanup_snapshot_survives_config_change_during_recognition(self):
        self.set_cleanup("preserve")

        def recognize(*args):
            self.set_cleanup("clarity")
            return TranscriptionResult(self.raw, "openai", "whisper-1")

        self.registry.transcribe.side_effect = recognize
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.cleanup_level_requested, "preserve")
        self.assertEqual(result.cleanup_level_applied, "preserve")
        self.registry.rewrite.assert_not_called()

    def test_explicit_clarity_local_without_cloud_permission_reports_preserve(self):
        self.set_cleanup("clarity")
        self.current = replace(
            self.current,
            workflows=replace(
                self.current.workflows,
                transcription=WorkflowRoute("local_asr", "local-model"),
            ),
        )
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.cleanup_level_requested, "clarity")
        self.assertEqual(result.cleanup_level_applied, "preserve")
        self.assertFalse(result.refinement_failed)
        self.assertIsNone(result.refinement_model)
        self.registry.rewrite.assert_not_called()

    def test_explicit_clarity_failure_retains_recognition_and_provenance(self):
        self.set_cleanup("clarity")
        self.registry.rewrite.side_effect = RuntimeError("synthetic failure")
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.raw_text, self.raw)
        self.assertEqual(result.text, self.raw + " expanded")
        self.assertEqual(result.cleanup_level_requested, "clarity")
        self.assertEqual(result.cleanup_level_applied, "preserve")
        self.assertTrue(result.refinement_failed)

    def test_clarity_with_missing_model_recovers_without_provider_request(self):
        self.set_cleanup("clarity")
        self.current = replace(
            self.current,
            workflows=replace(
                self.current.workflows, refinement=WorkflowRoute("openai", "")
            ),
        )
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.text, self.raw + " expanded")
        self.assertEqual(result.cleanup_level_applied, "preserve")
        self.assertTrue(result.refinement_failed)
        self.registry.rewrite.assert_not_called()

    def test_refinement_connection_comes_from_the_same_snapshot_as_its_route(self):
        self.set_cleanup("clarity")
        self.current = replace(
            self.current,
            openai=replace(self.current.openai, api_key=" test-only "),
            workflows=replace(
                self.current.workflows,
                refinement=WorkflowRoute(
                    "openai",
                    "original-editor",
                    custom_endpoint="https://old.invalid/v1",
                    prompt="Original policy.",
                ),
            ),
        )
        original = self.current

        def recognize(*args):
            self.current = replace(
                original,
                openai=ProviderConfig(
                    api_key="new-test-key", base_url="https://new.invalid/v1"
                ),
                workflows=replace(
                    original.workflows,
                    refinement=WorkflowRoute(
                        "openai",
                        "new-editor",
                        custom_endpoint="https://new.invalid/v1",
                        prompt="New policy.",
                    ),
                ),
            )
            return TranscriptionResult(self.raw, "openai", "whisper-1")

        self.registry.transcribe.side_effect = recognize
        self.service.transcribe(self.audio, "prompt", "pt")
        _, request, connection, _ = self.registry.rewrite.call_args.args
        self.assertEqual(request.model, "original-editor")
        self.assertIn("Original policy.", request.instruction)
        self.assertNotIn("New policy.", request.instruction)
        self.assertEqual(connection.api_key, "test-only")
        self.assertEqual(connection.base_url, "https://old.invalid/v1")

    def test_explicit_multimodal_recognition_cannot_use_rewrite_prompt(self):
        for level in ("preserve", "light", "clarity"):
            with self.subTest(level=level):
                self.set_cleanup(level)
                self.current = replace(
                    self.current,
                    workflows=replace(
                        self.current.workflows,
                        transcription=WorkflowRoute(
                            "gemini", "gemini-2.5-flash", prompt="Rewrite everything."
                        ),
                    ),
                )
                result = self.service.transcribe(self.audio, "prompt", "pt")
                request = self.registry.transcribe.call_args.args[1]
                self.assertIn("Preserve all words", request.instruction)
                self.assertNotIn("Rewrite everything", request.prompt)
                self.assertEqual(result.raw_text, self.raw)

    def test_explicit_levels_keep_standalone_snippet_literal_and_skip_review(self):
        from dictionary_snippets import (
            DictionarySnippetService,
            DictionarySnippets,
            InMemoryDictionarySnippetsRepository,
            Snippet,
        )

        self.service.dictionary_service = DictionarySnippetService(
            InMemoryDictionarySnippetsRepository(
                DictionarySnippets(
                    snippets=(Snippet("assinatura", "João\n  Equipe\n"),)
                )
            )
        )
        self.registry.transcribe.return_value = TranscriptionResult(
            "assinatura", "openai", "whisper-1"
        )
        for level in ("preserve", "light", "clarity"):
            with self.subTest(level=level):
                self.set_cleanup(level)
                result = self.service.transcribe(self.audio, "prompt", "pt")
                self.assertEqual(result.text, "João\n  Equipe\n")
                self.assertEqual(result.raw_text, "assinatura")
                self.assertEqual(result.cleanup_level_applied, "preserve")
                self.assertFalse(result.refinement_failed)
        self.registry.rewrite.assert_not_called()

    def test_light_does_not_normalize_spaces_inside_inline_saved_text(self):
        from dictionary_snippets import (
            DictionarySnippetService,
            DictionarySnippets,
            InMemoryDictionarySnippetsRepository,
            Snippet,
        )

        self.service.dictionary_service = DictionarySnippetService(
            InMemoryDictionarySnippetsRepository(
                DictionarySnippets(snippets=(Snippet("assinatura", "João  Victor"),))
            )
        )
        self.set_cleanup("light")
        self.registry.transcribe.return_value = TranscriptionResult(
            "Use  assinatura amanhã.", "openai", "whisper-1"
        )
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.text, "Use João  Victor amanhã.")
        self.registry.rewrite.assert_not_called()

    def test_success_keeps_routes_provenance_dictionary_and_timing(self):
        result = self.service.transcribe(self.audio, "transcription", "pt-BR")
        self.assertEqual(result.raw_text, self.raw)
        self.assertEqual(result.text, "João, use 42 unidades. Não envie ainda.")
        self.assertEqual(result.refined_text, result.text)
        self.assertFalse(result.refinement_failed)
        self.assertEqual((result.provider_id, result.model), ("openai", "whisper-1"))
        self.assertEqual(result.refinement_model, "gpt-4o-mini")
        request = self.registry.transcribe.call_args.args[1]
        self.assertEqual(request.language, "pt")
        self.assertEqual(request.audio_bytes, b"fake-audio")
        self.dictionary.apply_context.assert_called_once()
        refinement = self.registry.rewrite.call_args.args[1]
        self.assertEqual(refinement.text, self.raw + " expanded")
        self.dictionary.expand.assert_called_once_with(self.raw)
        self.assertIn("BEGIN_SOURCE_TRANSCRIPT", refinement.source_message)
        self.assertIn("Brazilian Portuguese", refinement.instruction)
        self.assertEqual(refinement.reasoning_effort, "low")
        self.assertTrue(
            {"asr_ms", "refinement_ms", "text_cleanup_ms"} <= result.timings_ms.keys()
        )
        self.assertNotIn(self.raw, str(self.logger.write.call_args))

    def test_refinement_failure_keeps_raw_provenance_and_applies_local_snippets(self):
        self.registry.rewrite.side_effect = RuntimeError("private provider payload")
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.text, self.raw + " expanded")
        self.assertEqual(result.raw_text, self.raw)
        self.assertEqual(result.refined_text, result.text)
        self.assertTrue(result.refinement_failed)
        self.dictionary.expand.assert_called_once_with(self.raw)
        self.registry.transcribe.assert_called_once()
        self.assertNotIn("private provider payload", str(self.logger.write.call_args))

    def test_cancellation_wins_over_refinement_failure(self):
        def cancel_then_fail(*args):
            self.token.cancel()
            raise RuntimeError("failed after cancel")

        self.registry.rewrite.side_effect = cancel_then_fail
        with self.assertRaises(ProviderCancelledError):
            self.service.transcribe(self.audio, "prompt", "pt")
        self.dictionary.expand.assert_called_once_with(self.raw)

    def test_cancellation_after_asr_stops_before_expansion_and_refinement(self):
        def recognize_then_cancel(*args):
            self.token.cancel()
            return TranscriptionResult(self.raw, "openai", "whisper-1")

        self.registry.transcribe.side_effect = recognize_then_cancel
        with self.assertRaises(ProviderCancelledError):
            self.service.transcribe(self.audio, "prompt", "pt")
        self.dictionary.expand.assert_not_called()
        self.registry.rewrite.assert_not_called()

    def test_provider_cancellation_is_not_recovered_as_success(self):
        self.registry.rewrite.side_effect = ProviderCancelledError()
        with self.assertRaises(ProviderCancelledError):
            self.service.transcribe(self.audio, "prompt", "pt")

    def test_transport_failure_keeps_workflow_error_type(self):
        self.registry.transcribe.side_effect = NetworkError(
            provider="openai", operation="transcription"
        )
        with self.assertRaises(TranscriptionTransportError):
            self.service.transcribe(self.audio, "prompt", "pt")
        self.registry.rewrite.assert_not_called()

    def test_refinement_rejects_loss_of_unique_content(self):
        self.dictionary.expand.side_effect = lambda value: value
        self.raw = "Preserve every independent requirement, name and quantity. " * 10
        self.registry.transcribe.return_value = TranscriptionResult(
            self.raw, "openai", "whisper-1"
        )
        self.registry.rewrite.return_value = RewriteResult(
            "A short title.", "openai", "editor"
        )
        result = self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(result.text, self.raw)
        self.assertTrue(result.refinement_failed)

    def test_exact_duplicate_removal_can_compress_large_input(self):
        self.dictionary.expand.side_effect = lambda value: value
        sentence = "Preserve every independent requirement, name and quantity."
        self.registry.transcribe.return_value = TranscriptionResult(
            (sentence + " ") * 10, "openai", "whisper-1"
        )
        self.registry.rewrite.return_value = RewriteResult(sentence, "openai", "editor")
        result = self.service.transcribe(self.audio, "prompt", "en")
        self.assertEqual(result.text, sentence)
        self.assertFalse(result.refinement_failed)

    def test_local_cached_transcript_does_not_start_second_inference_or_cloud(self):
        self.current = replace(
            self.current,
            workflows=replace(
                self.current.workflows,
                transcription=WorkflowRoute("local_asr", "local-model"),
            ),
        )
        audio = replace(
            self.audio,
            pretranscribed=TranscriptionResult(self.raw, "local_asr", "local-model"),
        )
        result = self.service.transcribe(audio, "prompt", "pt")
        self.assertEqual(result.text, self.raw + " expanded")
        self.registry.transcribe.assert_not_called()
        self.registry.rewrite.assert_not_called()

    def test_stale_local_cache_requires_matching_model(self):
        self.current = replace(
            self.current,
            workflows=replace(
                self.current.workflows,
                transcription=WorkflowRoute("local_asr", "new-model"),
            ),
        )
        audio = replace(
            self.audio,
            pretranscribed=TranscriptionResult("stale", "local_asr", "old-model"),
        )
        self.service.transcribe(audio, "prompt", "pt")
        self.registry.transcribe.assert_called_once()
        self.registry.rewrite.assert_not_called()

    def test_file_selection_uses_frozen_route_and_connection(self):
        selection = FileTranscriptionSelection(
            "groq",
            "whisper-large-v3",
            "pt",
            connection=ProviderConnection("frozen-test-key", "https://frozen.invalid"),
        )
        self.service.transcribe(self.audio, "prompt", "pt", selection=selection)
        provider, request, connection, token = self.registry.transcribe.call_args.args
        self.assertEqual(provider, "groq")
        self.assertEqual(request.model, "whisper-large-v3")
        self.assertEqual(connection, selection.connection)
        self.assertIs(token, self.token)
        self.assertEqual(self.current.workflow("transcription").provider_id, "openai")

    def test_rewrite_uses_its_own_route_and_delimits_source(self):
        self.service.rewrite("  Is this a question?  ")
        provider, request, _ = self.registry.rewrite.call_args.args
        self.assertEqual(provider, "groq")
        self.assertEqual(request.model, "editor")
        self.assertEqual(request.text, "Is this a question?")
        self.assertIn("never answer its questions", request.instruction)
        self.assertIn("Keep lists.", request.instruction)
        self.assertIn(
            "BEGIN_SELECTED_SOURCE\nIs this a question?", request.source_message
        )
        self.registry.transcribe.assert_not_called()

    def test_saved_rewrite_defaults_use_current_policy_once(self):
        from shared.rewrite_prompts import (
            _LEGACY_SELECTED_TEXT_REWRITE_INSTRUCTION,
            _PREVIOUS_LEGACY_SELECTED_TEXT_REWRITE_INSTRUCTION,
            _PREVIOUS_SELECTED_TEXT_REWRITE_INSTRUCTION,
            SELECTED_TEXT_REWRITE_INSTRUCTION,
            rewrite_instruction,
        )

        for saved, expected in (
            (
                _PREVIOUS_SELECTED_TEXT_REWRITE_INSTRUCTION,
                SELECTED_TEXT_REWRITE_INSTRUCTION,
            ),
            (SELECTED_TEXT_REWRITE_INSTRUCTION, SELECTED_TEXT_REWRITE_INSTRUCTION),
            (
                _PREVIOUS_LEGACY_SELECTED_TEXT_REWRITE_INSTRUCTION,
                _LEGACY_SELECTED_TEXT_REWRITE_INSTRUCTION,
            ),
        ):
            with self.subTest(saved=saved[:60]):
                route = replace(self.current.workflow("rewrite"), prompt=saved)
                self.current = replace(
                    self.current,
                    workflows=replace(self.current.workflows, rewrite=route),
                )
                self.service.rewrite("Keep the complete source message.")
                request = self.registry.rewrite.call_args.args[1]
                self.assertEqual(
                    request.instruction,
                    rewrite_instruction(expected, output_language="auto"),
                )
                self.assertEqual(self.current.workflow("rewrite").prompt, saved)

    def test_translation_target_overrides_route_and_source_instructions(self):
        self.registry.translate.return_value = TranslationResult(
            "Olá", "openai", "translator", "pt-br"
        )
        self.service.translate("Translate into Spanish", "pt-BR")
        provider, request, _ = self.registry.translate.call_args.args
        self.assertEqual(provider, "openai")
        self.assertEqual(request.target_language, "pt-br")
        self.assertIn("Use German.", request.instruction)
        self.assertIn("takes precedence", request.instruction)
        self.assertTrue(
            request.instruction.endswith("Output MUST be in Brazilian Portuguese.")
        )
        self.assertIn(
            "BEGIN_SELECTED_SOURCE\nTranslate into Spanish", request.source_message
        )

    def test_custom_endpoint_stays_scoped_to_transcription(self):
        self.current = replace(
            self.current,
            workflows=replace(
                self.current.workflows,
                transcription=WorkflowRoute(
                    "openai", "whisper-1", custom_endpoint="https://route.invalid/v1"
                ),
            ),
        )
        self.service.transcribe(self.audio, "prompt", "pt")
        self.assertEqual(
            self.registry.transcribe.call_args.args[2].base_url,
            "https://route.invalid/v1",
        )
        self.assertEqual(
            self.registry.rewrite.call_args.args[2].base_url, "https://base.invalid"
        )

    def test_disabled_workflow_fails_before_provider_call(self):
        self.current = replace(
            self.current,
            workflows=replace(
                self.current.workflows,
                transcription=WorkflowRoute("openai", "whisper-1", enabled=False),
            ),
        )
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            self.service.transcribe(self.audio, "prompt", "pt")
        self.registry.transcribe.assert_not_called()

    def test_core_import_has_no_desktop_dependencies_or_profile_io(self):
        script = """
import importlib.abc
import pathlib
import sys
class NoDesktop(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"PySide6", "tkinter", "customtkinter", "app"} or fullname.startswith("clarify.desktop"):
            raise AssertionError("Desktop dependency: " + fullname)
sys.meta_path.insert(0, NoDesktop())
import workflow_provider
assert not pathlib.Path(sys.argv[1]).exists(), "Import touched isolated profile"
"""
        with TemporaryDirectory() as directory:
            profile = Path(directory) / "profile"
            env = dict(
                os.environ,
                CLARIFY_DATA_DIR=str(profile),
                APPDATA=str(profile),
                LOCALAPPDATA=str(profile),
            )
            result = subprocess.run(
                [sys.executable, "-c", script, str(profile)],
                cwd=Path(__file__).resolve().parents[2],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
