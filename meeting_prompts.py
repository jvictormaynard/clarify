"""Saved meeting prompts: a name, the text sent to the meeting assistant, and
an optional global shortcut that works only while a meeting records.

The default prompts have an empty name. The interface shows their name in the
user's language, and their text asks the model to answer in the language of
the meeting, so an English prompt does not make a Portuguese meeting English.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
import re
from typing import Any

from hotkey_config import HotkeyDefinition, HotkeySettings, validate_hotkeys

MAX_PROMPTS = 12
MAX_NAME = 60
MAX_TEXT = 32_000
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}", re.ASCII)
PREFIX = "meeting_prompt:"

DEFAULT_NAMES = {
    "summary": {
        "en": "Summarize so far",
        "pt": "Resumir até agora",
        "es": "Resumir hasta ahora",
    },
    "actions": {"en": "Action items", "pt": "Tarefas", "es": "Tareas"},
    "missed": {
        "en": "What did I miss?",
        "pt": "O que eu perdi?",
        "es": "¿Qué me perdí?",
    },
    "next": {
        "en": "What should I say next?",
        "pt": "O que devo dizer agora?",
        "es": "¿Qué digo ahora?",
    },
}
_DEFAULT_TEXTS = {
    "summary": "Summarize the meeting so far in a few short points. "
    "Answer in the language of the meeting.",
    "actions": "List the action items so far. Give an owner and a date only when "
    "the meeting gives them. Answer in the language of the meeting.",
    "missed": "Tell me what happened in the last few minutes, so I can catch up. "
    "Answer in the language of the meeting.",
    "next": "From the conversation so far, suggest what I should say next. "
    "Answer in 1 to 3 sentences, in the language of the meeting.",
}


class MeetingPromptError(ValueError):
    """A stable message code safe to send to the Settings renderer."""


@dataclass(frozen=True)
class MeetingPrompt:
    id: str
    name: str
    text: str
    shortcut: HotkeyDefinition | None = None
    include_screen: bool = False

    def __post_init__(self):
        if type(self.include_screen) is not bool or (
            self.include_screen and not self.shortcut
        ):
            raise MeetingPromptError("meeting_prompt_invalid")
        if type(self.id) is not str or not _ID.fullmatch(self.id):
            raise MeetingPromptError("meeting_prompt_invalid")
        if (
            type(self.name) is not str
            or len(self.name) > MAX_NAME
            or "\x00" in self.name
        ):
            raise MeetingPromptError("meeting_prompt_name")
        # Only a default prompt may keep an empty name; it is shown translated.
        if not self.name.strip() and self.id not in DEFAULT_NAMES:
            raise MeetingPromptError("meeting_prompt_name")
        if (
            type(self.text) is not str
            or not self.text.strip()
            or len(self.text) > MAX_TEXT
            or "\x00" in self.text
        ):
            raise MeetingPromptError("meeting_prompt_text")

    def label(self, language: str) -> str:
        """The name shown in the chat; a default prompt follows the interface language."""
        if self.name.strip():
            return self.name.strip()
        names = DEFAULT_NAMES[self.id]
        return names.get(language, names["en"])

    @classmethod
    def from_mapping(cls, value: Any) -> "MeetingPrompt":
        if not isinstance(value, Mapping):
            raise MeetingPromptError("meeting_prompt_invalid")
        shortcut = value.get("shortcut")
        try:
            definition = (
                None if shortcut is None else HotkeyDefinition.from_mapping(shortcut)
            )
        except ValueError as error:
            raise MeetingPromptError("meeting_prompt_shortcut") from error
        return cls(
            str(value.get("id", "")),
            value.get("name", ""),
            value.get("text", ""),
            definition,
            value.get("includeScreen", False),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "text": self.text,
            "includeScreen": self.include_screen,
            "shortcut": self.shortcut.to_mapping() if self.shortcut else None,
        }


DEFAULT_PROMPTS = tuple(
    MeetingPrompt(prompt_id, "", text) for prompt_id, text in _DEFAULT_TEXTS.items()
)


def parse_prompts(values: Any) -> tuple[MeetingPrompt, ...]:
    """Validate a saved or submitted list. Raises MeetingPromptError."""
    if not isinstance(values, (list, tuple)) or len(values) > MAX_PROMPTS:
        raise MeetingPromptError("meeting_prompt_invalid")
    prompts = tuple(
        value if isinstance(value, MeetingPrompt) else MeetingPrompt.from_mapping(value)
        for value in values
    )
    if len({prompt.id for prompt in prompts}) != len(prompts):
        raise MeetingPromptError("meeting_prompt_invalid")
    shortcuts = [prompt.shortcut.display for prompt in prompts if prompt.shortcut]
    if len(set(shortcuts)) != len(shortcuts):
        raise MeetingPromptError("meeting_prompt_conflict")
    return prompts


def config_prompts(source: Mapping[str, Any]) -> tuple[MeetingPrompt, ...]:
    """Read the config value. A missing or damaged list falls back to the defaults."""
    if "meeting_prompts" not in source:
        return DEFAULT_PROMPTS
    try:
        return parse_prompts(source["meeting_prompts"])
    except MeetingPromptError:
        return DEFAULT_PROMPTS


def check_conflicts(prompts, bindings: HotkeySettings) -> None:
    """A prompt shortcut must not repeat any other Clarify shortcut.

    The check runs on save, so a shortcut cannot collide later when a meeting
    starts and the prompt shortcuts are registered.
    """
    taken = {definition.display for definition in bindings.hotkeys.values()}
    for prompt in prompts:
        if prompt.shortcut and prompt.shortcut.display in taken:
            raise MeetingPromptError("meeting_prompt_conflict")


def with_prompt_shortcuts(bindings: HotkeySettings, prompts) -> HotkeySettings:
    """The bindings to register while a meeting records or is paused."""
    combined = dict(bindings.hotkeys)
    taken = {definition.display for definition in combined.values()}
    for prompt in prompts:
        if prompt.shortcut and prompt.shortcut.display not in taken:
            combined[PREFIX + prompt.id] = prompt.shortcut
            taken.add(prompt.shortcut.display)
    validate_hotkeys(combined, include_defaults=False)
    return replace(bindings, hotkeys=combined)
