"""Wire contract for the paired iPhone's view of the computer library.

The computer's persisted dictionary and snippets are the only source. A device
reads persisted rows, never desktop drafts, and replaces one section with a
content revision for compare-and-swap. The desktop composition root supplies
an owner that also rebases unsaved Settings drafts and starts account sync.
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from typing import Any, Protocol

from dictionary_snippets import (
    MAX_DICTIONARY_ENTRIES,
    MAX_SNIPPETS,
    DictionaryEntry,
    DictionarySnippets,
    DictionarySnippetService,
    Snippet,
    account_snippet_entries,
)


SECTIONS = ("dictionary", "snippets")
# The iPhone accepts at most 512 KiB per response, including over the sealed
# relay. A section that cannot be returned is not accepted for writing either.
MAX_RESPONSE_BYTES = 448 * 1024
MAX_REQUEST_BYTES = 4 * 1024 * 1024
_STATUS = {
    "invalid_library": 400,
    "library_changed": 409,
    "library_context_changed": 409,
    "library_draft_conflict": 409,
    "library_too_large": 413,
    "library_busy": 503,
    "library_unavailable": 503,
}


class ComputerLibraryError(Exception):
    def __init__(self, code: str):
        if code not in _STATUS:
            raise ValueError("Unknown library error")
        super().__init__(code)
        self.code, self.status = code, _STATUS[code]


class ComputerLibraryOwner(Protocol):
    def read_library(self, section: str | None) -> dict: ...

    def write_library(self, section: str, request: dict) -> dict: ...


def _encoded(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")


def wire_context(context: str) -> str:
    """Opaque owner token; the device never receives the account scope hash."""
    return hashlib.sha256(b"clarify-computer-library\n" + context.encode()).hexdigest()


def revision(entries) -> str:
    """Content revision. An equal-content rewrite cannot invalidate a device edit."""
    return hashlib.sha256(_encoded([item.to_mapping() for item in entries])).hexdigest()


def summary(state: DictionarySnippets, context: str) -> dict:
    return {
        "schema_version": 1,
        "context": wire_context(context),
        **{
            name: {
                "revision": revision(getattr(state, name)),
                "count": len(getattr(state, name)),
            }
            for name in SECTIONS
        },
    }


def section(state: DictionarySnippets, name: str, context: str) -> dict:
    entries = getattr(state, name)
    result = {
        "schema_version": 1,
        "context": wire_context(context),
        "section": name,
        "revision": revision(entries),
        "entries": [item.to_mapping() for item in entries],
    }
    if len(_encoded(result)) > MAX_RESPONSE_BYTES:
        raise ComputerLibraryError("library_too_large")
    return result


def parse_request(name: str, request: Any) -> tuple[str, str, tuple]:
    """Validate one replacement with the desktop Settings limits."""
    if (
        name not in SECTIONS
        or type(request) is not dict
        or set(request) != {"context", "base_revision", "entries"}
        or type(request["context"]) is not str
        or type(request["base_revision"]) is not str
        or len(request["context"]) != 64
        or len(request["base_revision"]) != 64
    ):
        raise ComputerLibraryError("invalid_library")
    values = request["entries"]
    limit = MAX_DICTIONARY_ENTRIES if name == "dictionary" else MAX_SNIPPETS
    if type(values) is not list or len(values) > limit:
        raise ComputerLibraryError("invalid_library")
    entry_type = DictionaryEntry if name == "dictionary" else Snippet
    fields = set(entry_type.__dataclass_fields__)
    try:
        # Unknown fields would be dropped silently; reject them instead.
        if any(type(item) is not dict or not set(item) <= fields for item in values):
            raise ValueError()
        entries = tuple(entry_type.from_mapping(item) for item in values)
        DictionarySnippets(**{name: entries})
    except (TypeError, ValueError):
        raise ComputerLibraryError("invalid_library") from None
    if name == "snippets" and any(not item.replacement.strip() for item in entries):
        raise ComputerLibraryError("invalid_library")
    return request["context"], request["base_revision"], entries


def candidate(
    persisted: DictionarySnippets,
    name: str,
    context: str,
    request: dict,
    *,
    account_scope: bool,
) -> DictionarySnippets:
    """Check owner, revision and limits against the current persisted rows."""
    expected_context, base, entries = parse_request(name, request)
    if expected_context != wire_context(context):
        raise ComputerLibraryError("library_context_changed")
    if base != revision(getattr(persisted, name)):
        raise ComputerLibraryError("library_changed")
    try:
        result = replace(persisted, **{name: entries})
        if account_scope:
            account_snippet_entries(result.snippets)
    except ValueError:
        raise ComputerLibraryError("invalid_library") from None
    section(result, name, context)
    return result


class DirectComputerLibrary:
    """Owner for a host without desktop Settings drafts or account sync."""

    def __init__(self, service: DictionarySnippetService, context: str = "local"):
        self.service, self.context = service, context

    def read_library(self, name: str | None) -> dict:
        with self.service.transaction(expected_context=self.context):
            state = self.service.reload()
        return (
            summary(state, self.context)
            if name is None
            else section(state, name, self.context)
        )

    def write_library(self, name: str, request: dict) -> dict:
        with self.service.transaction(expected_context=self.context):
            updated = candidate(
                self.service.reload(),
                name,
                self.context,
                request,
                account_scope=False,
            )
            state = self.service.replace(updated, expected_context=self.context)
        return section(state, name, self.context)
