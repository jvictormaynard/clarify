"""Small Settings snapshots and explicit, bounded history reads."""

from __future__ import annotations

import re
import hashlib
import threading
import uuid

_HEX = re.compile(r"[a-f0-9]{32,64}\Z")
_CHANGED = "O histórico mudou. Atualize e tente novamente."


class HistoryView:
    def __init__(self, history, recordings=None):
        self.history = history
        self.recordings = recordings
        self._recordings = {}
        self._salt = uuid.uuid4().hex
        self._lock = threading.RLock()
        self._key = None
        self._rows = []
        self._items = {}
        self._cursors = {}

    def snapshot(self):
        """Only stat files; regular Settings polling never parses transcripts."""
        return self._include_recording_revision(self.history.snapshot_stamp(self._salt))

    def _include_recording_revision(self, snapshot):
        if self.recordings is not None:
            snapshot["revision"] = hashlib.sha256(
                (snapshot["revision"] + self.recordings.revision()).encode()
            ).hexdigest()
        return snapshot

    def _check(self, context):
        if not isinstance(context, str) or not _HEX.fullmatch(context):
            raise ValueError("Invalid history context")
        current = self.snapshot()
        if context != current["context"]:
            raise ValueError(_CHANGED)
        return current

    def _text(self, record, field):
        if field not in ("text", "transcript"):
            raise ValueError("Invalid history text field")
        if field == "text" and self.recordings is not None:
            linked = self._recordings.get(record.id)
            if linked and linked.get("use_original"):
                return record.raw_text or ""
        return (
            record.raw_text or ""
            if field == "transcript"
            else record.refined_text
            if record.refined_text is not None
            else record.raw_text or ""
        )

    def _load_rows(self, current):
        if (current["context"], current["revision"]) == self._key:
            return current, None
        # A legacy migration can replace the document once. Never cache the
        # previous file's rows under the revision of its replacement.
        before = self.history.snapshot_stamp(self._salt)
        for _ in range(2):
            items = self.history.list_items(display=True)
            after = self.history.snapshot_stamp(self._salt)
            if after["context"] != current["context"]:
                raise ValueError(_CHANGED)
            if before == after:
                break
            before = after
        else:
            raise ValueError(_CHANGED)
        rows = [
            (uuid.uuid4().hex, prefix + record.id, record) for prefix, record in items
        ]
        current = self._include_recording_revision(after)
        entries = self.recordings.entries() if self.recordings is not None else []
        self._recordings = (
            self.recordings.linked(entries) if self.recordings is not None else {}
        )
        self._rows = rows
        self._items = {token: (item_id, record) for token, item_id, record in rows}
        self._cursors = {}
        self._key = (current["context"], current["revision"])
        return current, entries

    def unlinked_recordings(self, entries):
        if not any(row.get("history_id") for row in entries):
            return entries
        with (
            self.history.account.snapshot_guard(),
            self._lock,
            self.history.read_guard(),
        ):
            _, refreshed = self._load_rows(self.snapshot())
            # A working recording can be discarded during the history read.
            if refreshed is not None:
                entries = refreshed
            missing = {row["history_id"] for row in entries if row.get("history_id")}
            for _, _, record in self._rows:
                missing.discard(record.id)
                if not missing:
                    break
            return [
                row
                for row in entries
                if not row.get("history_id") or row["history_id"] in missing
            ]

    def page(self, context, cursor, query=""):
        if not isinstance(cursor, str) or (cursor and not _HEX.fullmatch(cursor)):
            raise ValueError("Invalid history cursor")
        if not isinstance(query, str) or len(query) > 200:
            raise ValueError("Invalid history query")
        query = query.strip().casefold()
        with (
            self.history.account.snapshot_guard(),
            self._lock,
            self.history.read_guard(),
        ):
            current, _ = self._load_rows(self._check(context))
            if cursor:
                if cursor not in self._cursors:
                    raise ValueError(_CHANGED)
                cursor_query, position = self._cursors[cursor]
                if cursor_query != query:
                    raise ValueError(_CHANGED)
            else:
                position = (0, 0, 0)
            offset, field_index, text_offset = position
            rows = []
            # Search the entire accessible cache, in bounded continuations.
            # Bound work even for a single giant pre-upgrade record. Overlap
            # preserves matches that cross chunk boundaries (including casefold).
            budget = 128
            while offset < len(self._rows) and len(rows) < 20 and budget:
                row = self._rows[offset]
                if not query:
                    rows.append(row)
                    offset += 1
                    budget -= 1
                    continue
                text = self._text(row[2], ("text", "transcript")[field_index])
                chunk = text[text_offset : text_offset + 4000 + len(query)]
                budget -= 1
                if query in chunk.casefold():
                    rows.append(row)
                    offset, field_index, text_offset = offset + 1, 0, 0
                elif text_offset + 4000 < len(text):
                    text_offset += 4000
                elif field_index == 0:
                    field_index, text_offset = 1, 0
                else:
                    offset, field_index, text_offset = offset + 1, 0, 0
            entries = []
            recordings = self._recordings
            for token, item_id, record in rows:
                text = self._text(record, "text")
                entries.append(
                    {
                        "id": token,
                        **(
                            {"recording": recordings[record.id]}
                            if record.id in recordings
                            else {}
                        ),
                        "timestamp": record.timestamp.timestamp(),
                        "text": text[:500],
                        "truncated": len(text) > 500,
                        "hasOriginal": bool(record.raw_text),
                        "originalDiffers": bool(record.raw_text)
                        and record.raw_text != text,
                        "sourceDevice": record.source_device or "desktop",
                        "owner": "account"
                        if item_id.startswith("account:")
                        else "local",
                    }
                )
            next_cursor = ""
            if offset < len(self._rows):
                next_cursor = uuid.uuid4().hex
                # A bounded cursor registry also makes arbitrary offsets opaque.
                if len(self._cursors) >= 2048:
                    self._cursors.pop(next(iter(self._cursors)))
                self._cursors[next_cursor] = (query, (offset, field_index, text_offset))
            return {
                **current,
                "entries": entries,
                "cursor": next_cursor,
                "hasMore": bool(next_cursor),
            }

    def _resolve(self, context, token):
        current = self._check(context)
        if not isinstance(token, str) or not _HEX.fullmatch(token):
            raise ValueError("Invalid history item")
        if (
            self._key != (current["context"], current["revision"])
            or token not in self._items
        ):
            raise ValueError(_CHANGED)
        return self._items[token]

    def text_part(self, context, token, offset, field):
        if type(offset) is not int or offset < 0 or field not in ("text", "transcript"):
            raise ValueError("Invalid history text request")
        with (
            self.history.account.snapshot_guard(),
            self._lock,
            self.history.read_guard(),
        ):
            item_id, record = self._resolve(context, token)
            text = self._text(record, field)
            if offset > len(text):
                raise ValueError("Invalid history text offset")
            # An astral code point can use 12 bytes after JSON ASCII escaping.
            # This stays below 48 KiB plus the small response envelope.
            chunk = text[offset : offset + 4000]
            next_offset = offset + len(chunk)
            return {
                "context": context,
                "revision": self._key[1],
                "id": token,
                "owner": "account" if item_id.startswith("account:") else "local",
                "text": chunk,
                "nextOffset": next_offset,
                "hasMore": next_offset < len(text),
            }

    def copy_text(self, context, token, field, revision, write):
        """Resolve and copy under the same scope/revision and storage locks.

        Never accept text from the web client or paste into another window.
        The injected writer keeps tests away from the real clipboard.
        """
        with (
            self.history.account.snapshot_guard(),
            self._lock,
            self.history.read_guard(),
        ):
            _, record = self._resolve(context, token)
            if revision != self._key[1]:
                raise ValueError(_CHANGED)
            write(self._text(record, field))
            return {"context": context, "revision": revision, "id": token}

    def delete(self, context, token):
        with self.history.account.snapshot_guard(), self._lock:
            item_id, record = self._resolve(context, token)
            recording = (
                self.recordings.linked().get(record.id)
                if self.recordings is not None
                else None
            )
            if recording and recording.get("status") == "processing":
                raise ValueError("Recording is processing")
            self.history.delete(item_id)
            if recording:
                self.recordings.delete(recording["id"])

    def clear(self, context):
        with self.history.account.snapshot_guard(), self._lock:
            self._check(context)
            self.history.clear()
