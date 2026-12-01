"""SQLite storage and transcript projection for desktop meetings."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid


ACTIVE = ("starting", "recording", "paused", "finalizing")
COLUMNS = """id, title, created_at AS createdAt, updated_at AS updatedAt,
    started_at AS startedAt, duration, status, source, error, summary <> '' AS hasSummary,
    EXISTS (SELECT 1 FROM meeting_segments s WHERE s.meeting_id = meetings.id)
        AS hasTranscript"""


def now_ms():
    return time.time_ns() // 1_000_000


def merge_views(saved, current):
    if not saved or not current:
        return current or saved
    turns = {
        (turn["start"], turn["end"], turn["text"]): turn
        for turn in saved["turns"] + current["turns"]
    }
    return {
        "turns": list(turns.values()),
        "blocks": saved["blocks"] | current["blocks"],
    }


class MeetingReader:
    """Read committed meetings without initializing or recovering the database."""

    def __init__(self, path: Path):
        self.path = path

    def _connect(self):
        db = sqlite3.connect(
            self.path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.25
        )
        db.row_factory = sqlite3.Row
        # The desktop writer waits two seconds for a lock. Bound read scans
        # so a large MCP search cannot exhaust that wait during capture.
        deadline = time.monotonic() + 0.75
        db.set_progress_handler(lambda: time.monotonic() >= deadline, 2000)
        return db

    @staticmethod
    def entry(row):
        if row is None:
            return None
        return {
            **dict(row),
            "hasSummary": bool(row["hasSummary"]),
            "hasTranscript": bool(row["hasTranscript"]),
        }

    def list(self, query, offset, *, limit=50, since=None, until=None, recent=False):
        # The desktop orders by edits. MCP uses meeting time for date questions.
        meeting_time = "coalesce(started_at, created_at)"
        order = meeting_time if recent else "updated_at"
        conditions, params = [], []
        if since is not None:
            conditions.append(f"{meeting_time} >= ?")
            params.append(since)
        if until is not None:
            conditions.append(f"{meeting_time} < ?")
            params.append(until)
        if query:
            conditions.append("""(
                contains_text(title, ?) OR contains_text(notes, ?)
                OR contains_text(summary, ?) OR EXISTS (
                    SELECT 1 FROM meeting_segments s
                    WHERE s.meeting_id = meetings.id AND contains_text(s.text, ?)
                ) OR EXISTS (
                    SELECT 1 FROM meeting_overlap_recovery r, json_each(r.view, '$.turns') t
                    WHERE r.meeting_id = meetings.id
                    AND contains_text(json_extract(t.value, '$.text'), ?)
                )
            )""")
            params.extend([query.casefold()] * 5)

        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        with closing(self._connect()) as db:
            if query:
                db.create_function(
                    "contains_text",
                    2,
                    lambda value, term: term in (value or "").casefold(),
                )
            rows = db.execute(
                f"""SELECT {COLUMNS} FROM meetings
                {where} ORDER BY {order} DESC, id LIMIT ? OFFSET ?""",
                (*params, limit, offset),
            )
            return [self.entry(row) for row in rows]

    def get(
        self,
        meeting_id,
        *,
        detail=True,
        before=float("inf"),
        overlap=None,
        include_transcript=True,
    ):
        columns = COLUMNS + (", notes, summary" if detail else "")
        with closing(self._connect()) as db:
            # Read the metadata and segment set from the same transaction.
            db.execute("BEGIN")
            row = self.entry(
                db.execute(
                    f"SELECT {columns} FROM meetings WHERE id = ?", (meeting_id,)
                ).fetchone()
            )
            if row is None or not detail or not include_transcript:
                return row
            recovery = db.execute(
                "SELECT view FROM meeting_overlap_recovery WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            rows = db.execute(
                """SELECT start, end, text, speaker_turns FROM meeting_segments
                   WHERE meeting_id = ? AND start < ? ORDER BY start""",
                (meeting_id, before),
            ).fetchall()
            row["speakers"] = dict(
                db.execute(
                    "SELECT speaker, name FROM meeting_speakers WHERE meeting_id = ?",
                    (meeting_id,),
                )
            )

        # Release the read lock before projecting the transcript.
        view = merge_views(json.loads(recovery["view"]) if recovery else None, overlap)
        original, projected = [], []
        for item in rows:
            block = dict(item)
            turns = block.pop("speaker_turns")
            mixed = json.loads(turns) if turns else [block]
            original.extend(mixed)
            if view:
                projected.extend(view["blocks"].get(str(block["start"]), mixed))
        if view:
            row["originalSegments"] = original
            row["segments"] = sorted(
                projected + view["turns"], key=lambda turn: turn["start"]
            )
        else:
            row["segments"] = original
        return row


class MeetingStore(MeetingReader):
    def __init__(self, path: Path):
        super().__init__(path)
        if os.name != "nt":
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                pass
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meetings (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
                    started_at INTEGER, duration REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'draft', source TEXT NOT NULL DEFAULT 'mic',
                    error TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS meetings_recent ON meetings(updated_at DESC, id);
                CREATE TABLE IF NOT EXISTS meeting_segments (
                    meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                    start REAL NOT NULL, end REAL NOT NULL, text TEXT NOT NULL,
                    speaker_turns TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (meeting_id, start)
                );
                CREATE TABLE IF NOT EXISTS meeting_speakers (
                    meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                    speaker INTEGER NOT NULL, name TEXT NOT NULL,
                    PRIMARY KEY (meeting_id, speaker)
                );
                CREATE TABLE IF NOT EXISTS meeting_overlap_recovery (
                    meeting_id TEXT PRIMARY KEY REFERENCES meetings(id) ON DELETE CASCADE,
                    view TEXT NOT NULL
                );
            """)
            if not any(
                column[1] == "speaker_turns"
                for column in db.execute("PRAGMA table_info(meeting_segments)")
            ):
                db.execute(
                    "ALTER TABLE meeting_segments ADD COLUMN speaker_turns TEXT NOT NULL DEFAULT ''"
                )
            db.execute(
                "UPDATE meetings SET status = 'interrupted', error = 'capture_interrupted' "
                "WHERE status IN (?, ?, ?, ?)",
                ACTIVE,
            )

    def connect(self, *, timeout=2):
        db = sqlite3.connect(self.path, timeout=timeout)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA secure_delete = ON")
        return db

    def _connect(self):
        return self.connect()

    def create(self):
        meeting_id = str(uuid.uuid4())
        stamp = now_ms()
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO meetings(id, created_at, updated_at) VALUES (?, ?, ?)",
                (meeting_id, stamp, stamp),
            )
        return self.get(meeting_id)

    def save(self, meeting_id, patch):
        # Only the coordinator's validated editable columns reach this statement.
        fields = ", ".join(f"{key} = ?" for key in patch)
        with closing(self.connect()) as db, db:
            return (
                db.execute(
                    f"UPDATE meetings SET {fields}, updated_at = ? WHERE id = ?",
                    (*patch.values(), now_ms(), meeting_id),
                ).rowcount
                == 1
            )

    def capture_state(
        self, meeting_id, status, *, source=None, error="", recovery=None
    ):
        with closing(self.connect()) as db, db:
            db.execute(
                """UPDATE meetings SET status = ?, error = ?,
                   source = coalesce(?, source), updated_at = ?,
                   started_at = CASE WHEN ? = 'recording'
                                THEN coalesce(started_at, ?) ELSE started_at END
                   WHERE id = ?""",
                (status, error, source, now_ms(), status, now_ms(), meeting_id),
            )
            if recovery is not None:
                self._save_overlap(db, meeting_id, recovery)
        return self.get(meeting_id, detail=False)

    @staticmethod
    def _save_overlap(db, meeting_id, recovery):
        saved = db.execute(
            "SELECT view FROM meeting_overlap_recovery WHERE meeting_id = ?",
            (meeting_id,),
        ).fetchone()
        view = merge_views(json.loads(saved["view"]) if saved else None, recovery)
        db.execute(
            """INSERT INTO meeting_overlap_recovery(meeting_id, view) VALUES (?, ?)
               ON CONFLICT(meeting_id) DO UPDATE SET view = excluded.view""",
            (meeting_id, json.dumps(view, ensure_ascii=False)),
        )

    def save_overlap(self, meeting_id, recovery):
        # Optional archival can retry at the next checkpoint if SQLite is busy.
        with closing(self.connect(timeout=0.05)) as db, db:
            self._save_overlap(db, meeting_id, recovery)

    def checkpoint(self, meeting_id, start, duration, text, turns=()):
        with closing(self.connect()) as db, db:
            if text:
                db.execute(
                    """INSERT INTO meeting_segments(meeting_id, start, end, text, speaker_turns)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(meeting_id, start) DO UPDATE SET end = excluded.end,
                           text = excluded.text, speaker_turns = excluded.speaker_turns""",
                    (meeting_id, start, duration, text, self._turn_revision(turns)),
                )
            db.execute(
                "UPDATE meetings SET duration = ? WHERE id = ?", (duration, meeting_id)
            )

    def annotate(self, meeting_id, start, end, text, turns):
        with closing(self.connect()) as db, db:
            db.execute(
                """UPDATE meeting_segments SET speaker_turns = ?
                   WHERE meeting_id = ? AND start = ? AND end = ? AND text = ?""",
                (json.dumps(turns, ensure_ascii=False), meeting_id, start, end, text),
            )

    @staticmethod
    def _turn_revision(turns):
        return json.dumps(turns, ensure_ascii=False) if turns else ""

    def revise_speakers(self, meeting_id, updates, accepts, *, status):
        """Change only unchanged checkpoint rows while the capture owns them."""
        with closing(self.connect(timeout=0.05)) as db, db:
            # Acquire the writer slot before checking ownership. Stop and Resume
            # use this database to change status, so they cannot overtake a commit.
            db.execute("BEGIN IMMEDIATE")
            if not accepts():
                return []
            revised = [
                db.execute(
                    """UPDATE meeting_segments SET speaker_turns = ?
                       WHERE meeting_id = ? AND start = ? AND end = ? AND text = ?
                         AND speaker_turns = ? AND EXISTS (
                             SELECT 1 FROM meetings WHERE id = ? AND status = ?
                         )""",
                    (
                        self._turn_revision(turns),
                        meeting_id,
                        start,
                        end,
                        text,
                        self._turn_revision(previous),
                        meeting_id,
                        status,
                    ),
                ).rowcount
                == 1
                for start, end, text, previous, turns in updates
            ]
            if not accepts():
                db.rollback()
                return []
            return revised

    def name_speaker(self, meeting_id, speaker, name):
        with closing(self.connect()) as db, db:
            if name:
                db.execute(
                    """INSERT INTO meeting_speakers(meeting_id, speaker, name) VALUES (?, ?, ?)
                       ON CONFLICT(meeting_id, speaker) DO UPDATE SET name = excluded.name""",
                    (meeting_id, speaker, name),
                )
            else:
                db.execute(
                    "DELETE FROM meeting_speakers WHERE meeting_id = ? AND speaker = ?",
                    (meeting_id, speaker),
                )

    def store_summary(self, meeting, summary):
        with closing(self.connect()) as db, db:
            return (
                db.execute(
                    """UPDATE meetings SET summary = ?, updated_at = ?
                   WHERE id = ? AND title = ? AND notes = ? AND summary = ?""",
                    (
                        summary,
                        now_ms(),
                        meeting["id"],
                        meeting["title"],
                        meeting["notes"],
                        meeting["summary"],
                    ),
                ).rowcount
                == 1
            )

    def delete(self, meeting_id):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
