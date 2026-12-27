import json
from pathlib import Path
import unicodedata
import unittest
from unittest.mock import patch

from dictionary_snippets import (
    DictionaryEntry,
    DictionarySnippetService,
    DictionarySnippets,
    DictionarySnippetsError,
    LocalDictionarySnippetsRepository,
    Snippet,
)
from provider_types import ProviderConnection, TranscriptionRequest
from provider_registry import build_provider_registry
from provider_http import redact_sensitive


from tests.support.dictionary import (
    _FakeResponse,
    _FakeHttp,
    DictionaryFixture,
)


class DictionarySnippetTests(DictionaryFixture, unittest.TestCase):
    def test_round_trip_preserves_unicode_punctuation_and_multiline_replacement(self):
        state = DictionarySnippets(
            dictionary=(
                DictionaryEntry(
                    "João 🚀",
                    pronunciation="zh-ow",
                    aliases=("Joao", "ジョアン"),
                ),
            ),
            snippets=(
                Snippet(
                    ";meeting",
                    "Agenda:\n1. Confirm scope\n2. Share notes",
                ),
            ),
        )
        self.repository.save(state)

        loaded = LocalDictionarySnippetsRepository(self.path).load()

        self.assertEqual(loaded, state)
        self.assertIn("João 🚀", self.path.read_text(encoding="utf-8"))
        self.assertIn(
            "Agenda:\\n1. Confirm scope", self.path.read_text(encoding="utf-8")
        )

    def test_unversioned_document_migrates_to_v1(self):
        self.path.write_text(
            json.dumps(
                {
                    "dictionary": [{"term": "Clarify"}],
                    "snippets": [{"trigger": "addr", "replacement": "address"}],
                }
            ),
            encoding="utf-8",
        )

        loaded = self.repository.load()

        self.assertEqual(loaded.schema_version, 1)
        self.assertEqual(loaded.dictionary[0].term, "Clarify")
        self.assertEqual(loaded.snippets[0].replacement, "address")

    def test_failed_replacement_leaves_previous_state_unchanged(self):
        original = DictionarySnippets(
            dictionary=(DictionaryEntry("OpenWhispr"),),
            snippets=(Snippet("brb", "be right back"),),
        )
        self.repository.save(original)
        service = DictionarySnippetService(self.repository)

        with self.assertRaises(DictionarySnippetsError):
            service.replace(
                {
                    "schema_version": 1,
                    "dictionary": [{"term": "OpenWhispr"}, {"term": "OpenWhispr"}],
                    "snippets": [],
                }
            )

        self.assertEqual(service.state, original)
        self.assertEqual(self.repository.load(), original)

    def test_invalid_and_future_schema_are_rejected_without_mutation(self):
        original = DictionarySnippets(snippets=(Snippet("sig", "Regards"),))
        self.repository.save(original)
        service = DictionarySnippetService(self.repository)

        for document in (
            {
                "schema_version": 99,
                "dictionary": [],
                "snippets": [],
            },
            {
                "schema_version": "one",
                "dictionary": [],
                "snippets": [],
            },
        ):
            with self.assertRaises(DictionarySnippetsError):
                service.replace(document)

        self.assertEqual(service.state, original)
        self.assertEqual(self.repository.load(), original)

    def test_snippets_are_longest_first_and_respect_unicode_word_boundaries(self):
        service = DictionarySnippetService(self.repository)
        service.replace(
            DictionarySnippets(
                snippets=(
                    Snippet("meet", "short"),
                    Snippet("meet me", "long"),
                    Snippet("café", "coffee", case_sensitive=False),
                    Snippet("straße", "street", case_sensitive=False),
                    Snippet("cafe", "base-only", case_sensitive=False),
                )
            )
        )

        self.assertEqual(
            service.expand(
                "meet me, meet meeting café CAFÉ xmeet café-bar STRASSE cafe\u0301"
            ),
            "long, short meeting coffee coffee xmeet coffee-bar street coffee",
        )

        base_only = DictionarySnippetService(self.repository)
        base_only.replace(DictionarySnippets(snippets=(Snippet("cafe", "base"),)))
        self.assertEqual(base_only.expand("cafe\u0301"), "cafe\u0301")

    def test_casefold_expansions_do_not_match_only_part_of_a_cluster(self):
        service = DictionarySnippetService(self.repository)
        service.replace(DictionarySnippets(snippets=(Snippet("s", "letter"),)))

        self.assertEqual(service.expand("ß"), "ß")

        service.replace(
            DictionarySnippets(
                snippets=(
                    Snippet("s", "letter"),
                    Snippet("ß", "sharp-s"),
                )
            )
        )

        self.assertEqual(service.expand("ß"), "sharp-s")

    def test_nfc_matching_preserves_hangul_jamo_composition(self):
        service = DictionarySnippetService(self.repository)
        service.replace(DictionarySnippets(snippets=(Snippet("가", "ga"),)))

        self.assertEqual(service.expand("가"), "ga")
        self.assertEqual(service.expand("각"), "각")

    def test_nfc_matching_covers_newer_starter_compositions_when_available(self):
        starter = "\U00016d67"
        composed = "\U00016d68"
        if unicodedata.name(starter, "") == "":
            self.skipTest("this Python Unicode database predates Kirat Rai")
        self.assertEqual(unicodedata.normalize("NFC", starter * 2), composed)
        service = DictionarySnippetService(self.repository)
        service.replace(DictionarySnippets(snippets=(Snippet(composed, "rai"),)))
        self.assertEqual(service.expand(starter * 2), "rai")

    def test_snippet_prefilter_skips_offset_maps_only_for_definite_misses(self):
        service = DictionarySnippetService(self.repository, max_expansion_chars=16)
        service.replace(
            DictionarySnippets(
                snippets=(
                    Snippet("ID", "identifier", case_sensitive=True),
                    Snippet("straße", "street"),
                    Snippet("café", "coffee"),
                )
            )
        )
        with patch(
            "dictionary_snippets._canonical_text",
            side_effect=AssertionError("unexpected offset map"),
        ):
            self.assertEqual(service.expand("STR-ASSE!"), "street")
            self.assertEqual(service.expand("Résumé with id."), "Résumé with id.")

        self.assertEqual(service.expand("xSTRASSE STRASSE"), "xSTRASSE street")
        self.assertEqual(service.expand("Hot cafe\u0301."), "Hot coffee.")
        with self.assertRaisesRegex(DictionarySnippetsError, "expanded text"):
            service.expand("ID ID")

    def test_trie_prefix_index_avoids_boundary_checks_for_unmatched_prefixes(self):
        service = DictionarySnippetService(self.repository)
        service.replace(
            DictionarySnippets(
                snippets=tuple(
                    Snippet(f"trigger-{index}", "replacement") for index in range(512)
                )
            )
        )

        with patch(
            "dictionary_snippets._has_word_boundaries",
            wraps=lambda text, start, end: True,
        ) as boundary:
            self.assertEqual(service.expand("z" * 10_000), "z" * 10_000)
        self.assertEqual(boundary.call_count, 0)

    def test_case_sensitive_and_disabled_rules_are_explicit(self):
        service = DictionarySnippetService(self.repository)
        service.replace(
            DictionarySnippets(
                snippets=(
                    Snippet("ID", "sensitive", case_sensitive=True),
                    Snippet("todo", "done", enabled=False),
                )
            )
        )

        self.assertEqual(service.expand("ID id todo"), "sensitive id todo")

    def test_empty_replacement_can_delete_a_bounded_trigger(self):
        service = DictionarySnippetService(self.repository)
        service.replace(DictionarySnippets(snippets=(Snippet("noise", ""),)))

        self.assertEqual(service.expand("keep noise."), "keep .")

    def test_context_is_bounded_ordered_and_request_never_requires_provider_branch(
        self,
    ):
        service = DictionarySnippetService(self.repository)
        service.replace(
            DictionarySnippets(
                dictionary=(
                    DictionaryEntry("First"),
                    DictionaryEntry("Second", aliases=("2nd",)),
                )
            )
        )

        request = TranscriptionRequest(
            Path("audio.wav"), "model", "en", "instruction", "prompt", 0.0
        )
        contextual = service.apply_context(request, max_chars=250)

        self.assertIsNot(contextual, request)
        self.assertIn("First", contextual.dictionary_context)
        self.assertIn("Second", contextual.dictionary_context)
        self.assertNotIn("api_key", contextual.dictionary_context)
        self.assertEqual(request.dictionary_context, "")

        with self.assertRaises(ValueError):
            TranscriptionRequest(
                Path("audio.wav"),
                "model",
                "en",
                "instruction",
                "prompt",
                0.0,
                dictionary_context="x" * 4097,
            ).effective_prompt()

    def test_expansion_rejects_unbounded_input(self):
        service = DictionarySnippetService(self.repository, max_expansion_chars=10)
        with self.assertRaises(DictionarySnippetsError):
            service.expand("12345678901")

        service.replace(DictionarySnippets(snippets=(Snippet("x", "0123456789"),)))
        with self.assertRaises(DictionarySnippetsError):
            service.expand("x x")

    def test_supported_cloud_adapters_forward_context_without_workflow_branches(self):
        audio_path = Path(self.directory.name) / "audio.wav"
        audio_path.write_bytes(b"RIFFfake")
        context = "Use the preferred term: Clarify."

        gemini_http = _FakeHttp(
            _FakeResponse(
                {
                    "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                }
            )
        )
        gemini_registry = build_provider_registry(gemini_http)
        gemini_registry.transcribe(
            "gemini",
            TranscriptionRequest(
                audio_path,
                "gemini-2.5-flash",
                "en",
                "instruction",
                "prompt",
                0.0,
                dictionary_context=context,
            ),
            ProviderConnection("key", "https://proxy.example"),
        )
        self.assertIn(
            context,
            gemini_http.calls[0][2]["json"]["contents"][0]["parts"][1]["text"],
        )

        compatible_http = _FakeHttp(_FakeResponse({"text": "ok"}))
        compatible_registry = build_provider_registry(compatible_http)
        compatible_registry.transcribe(
            "openai",
            TranscriptionRequest(
                audio_path,
                "whisper-1",
                "en",
                "instruction",
                "prompt",
                0.0,
                dictionary_context=context,
            ),
            ProviderConnection("key", "https://proxy.example/v1"),
        )
        self.assertEqual(
            compatible_http.calls[0][2]["data"]["prompt"],
            f"prompt\n\n{context}",
        )

    def test_dictionary_context_is_redacted_if_a_diagnostic_event_receives_it(self):
        context = "private project codename and pronunciation"
        redacted = redact_sensitive({"dictionary_context": context})
        self.assertEqual(redacted["dictionary_context"], "[REDACTED]")

    def test_groq_upload_uses_only_complete_enabled_canonical_terms(self):
        terms = (
            "First " + "a" * 244,
            "Second " + "b" * 243,
            "Third " + "c" * 244,
        )
        service = DictionarySnippetService(self.repository)
        original = DictionarySnippets(
            dictionary=(
                DictionaryEntry("Disabled", enabled=False),
                *(
                    DictionaryEntry(
                        term, pronunciation="hint", aliases=(f"alias-{index}",)
                    )
                    for index, term in enumerate(terms)
                ),
                DictionaryEntry("Outside the speech prompt budget " + "d" * 150),
            )
        )
        service.replace(original)
        request = service.apply_context(
            TranscriptionRequest(
                Path("recording.wav"),
                "whisper-large-v3-turbo",
                "pt",
                "Rewrite.",
                "Preserve my custom editing prompt.",
                0.1,
                audio_bytes=b"RIFFfixture",
            )
        )
        http = _FakeHttp(_FakeResponse({"text": "short transcript"}))
        registry = build_provider_registry(http)

        registry.transcribe(
            "groq",
            request,
            ProviderConnection("fixture", "https://api.groq.com/openai/v1"),
        )

        self.assertEqual(http.calls[0][2]["data"]["prompt"], ", ".join(terms))
        self.assertLessEqual(len(http.calls[0][2]["data"]["prompt"]), 896)
        self.assertEqual(service.state, original)


if __name__ == "__main__":
    unittest.main()
