"""Saved meeting prompts: validation, defaults and meeting-only shortcuts."""

import unittest

from hotkey_config import HotkeyAction, HotkeyDefinition, HotkeySettings
from meeting_prompts import (
    DEFAULT_PROMPTS,
    MeetingPromptError,
    check_conflicts,
    config_prompts,
    parse_prompts,
    with_prompt_shortcuts,
)


class MeetingPromptTests(unittest.TestCase):
    def test_defaults_show_a_translated_name_and_ask_for_the_meeting_language(self):
        self.assertEqual(
            [prompt.id for prompt in DEFAULT_PROMPTS],
            ["summary", "actions", "missed", "next"],
        )
        self.assertEqual(DEFAULT_PROMPTS[3].label("pt"), "O que devo dizer agora?")
        self.assertEqual(DEFAULT_PROMPTS[3].label("de"), "What should I say next?")
        self.assertTrue(
            all("language of the meeting" in prompt.text for prompt in DEFAULT_PROMPTS)
        )
        self.assertIn("1 to 3 sentences", DEFAULT_PROMPTS[3].text)
        # A missing or damaged list keeps the defaults instead of losing the feature.
        self.assertEqual(config_prompts({}), DEFAULT_PROMPTS)
        self.assertEqual(
            config_prompts({"meeting_prompts": [{"id": "x y"}]}), DEFAULT_PROMPTS
        )

    def test_screenshots_require_an_explicit_boolean_and_a_shortcut(self):
        old = {"id": "next", "text": "Answer", "shortcut": "Ctrl+Shift+N"}
        self.assertFalse(parse_prompts([old])[0].include_screen)
        enabled = {**old, "includeScreen": True}
        prompt = parse_prompts([enabled])[0]
        self.assertTrue(prompt.include_screen)
        self.assertEqual(parse_prompts([prompt.to_mapping()]), (prompt,))
        for invalid in (
            {**enabled, "shortcut": None},
            {**old, "includeScreen": "false"},
        ):
            with self.assertRaises(MeetingPromptError):
                parse_prompts([invalid])

    def test_invalid_lists_are_rejected_with_a_stable_code(self):
        prompt = {
            "id": "c1",
            "name": "Risks",
            "text": "List the risks.",
            "shortcut": None,
        }
        for values, code in (
            ([prompt, prompt], "meeting_prompt_invalid"),
            ([{**prompt, "name": ""}], "meeting_prompt_name"),
            ([{**prompt, "text": " "}], "meeting_prompt_text"),
            ([{**prompt, "shortcut": "L"}], "meeting_prompt_shortcut"),
            ([prompt] * 13, "meeting_prompt_invalid"),
            (
                [
                    {**prompt, "shortcut": "Ctrl+Shift+N"},
                    {**prompt, "id": "c2", "shortcut": "Ctrl+Shift+N"},
                ],
                "meeting_prompt_conflict",
            ),
        ):
            with self.assertRaises(MeetingPromptError) as raised:
                parse_prompts(values)
            self.assertEqual(str(raised.exception), code)

    def test_shortcuts_join_the_bindings_without_taking_another_shortcut(self):
        bindings = HotkeySettings.defaults()
        prompts = parse_prompts(
            [
                {
                    "id": "next",
                    "name": "",
                    "text": "What now?",
                    "shortcut": "Ctrl+Shift+N",
                },
                {"id": "c1", "name": "Taken", "text": "Hi", "shortcut": "Alt+L"},
            ]
        )
        with self.assertRaises(MeetingPromptError):
            check_conflicts(prompts, bindings)
        combined = with_prompt_shortcuts(bindings, prompts)
        self.assertEqual(
            combined.hotkeys["meeting_prompt:next"],
            HotkeyDefinition.from_mapping("Ctrl+Shift+N"),
        )
        self.assertNotIn(
            "meeting_prompt:c1", combined.hotkeys, "a taken shortcut is skipped"
        )
        self.assertEqual(combined.hotkeys[HotkeyAction.RECORDING].display, "Alt+L")


if __name__ == "__main__":
    unittest.main()
