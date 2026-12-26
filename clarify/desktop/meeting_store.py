"""SQLite storage and transcript projection for desktop meetings."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid


ACTIVE = ("starting", "recording", "paused", "finalizing")
# Version 1 added the assistant tables. Version 2 remembers manual title edits.
# A database from a newer release opens read-only.
SCHEMA_VERSION = 2
# The assistant chat stays on this computer. These tables have no sync
# triggers, and a received document never replaces them.
ASSISTANT_SCHEMA = """
    CREATE TABLE IF NOT EXISTS meeting_assistant_messages (
        meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'done', error TEXT NOT NULL DEFAULT '',
        provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL,
        PRIMARY KEY (meeting_id, seq)
    );
    CREATE TABLE IF NOT EXISTS meeting_assistant_me (
        meeting_id TEXT PRIMARY KEY REFERENCES meetings(id) ON DELETE CASCADE,
        speaker INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS meeting_assistant_consent (
        route TEXT PRIMARY KEY, created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS meeting_assistant_digests (
        meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
        hash TEXT NOT NULL, text TEXT NOT NULL, created_at INTEGER NOT NULL,
        PRIMARY KEY (meeting_id, hash)
    );
"""
COLUMNS = """id, title, created_at AS createdAt, updated_at AS updatedAt,
    started_at AS startedAt, duration, status, source, error, summary <> '' AS hasSummary,
    EXISTS (SELECT 1 FROM meeting_segments s WHERE s.meeting_id = meetings.id)
        AS hasTranscript"""
# A synchronized copy from another device is visible only to the account that
# received it. The desktop records the signed-in account in the database, so
# the separate MCP reader applies the same rule without account access.
SYNC_ACCOUNT = "(SELECT owner FROM meeting_sync_account WHERE id = 1)"
SYNC_COLUMNS = f""", origin = 'remote' AS remote,
    sync_owner <> '' AND sync_owner IS {SYNC_ACCOUNT} AS synced"""
VISIBLE = f"(meetings.origin = 'local' OR meetings.sync_owner IS {SYNC_ACCOUNT})"
SYNC_SCHEMA = """
    CREATE TABLE IF NOT EXISTS meeting_sync_account (
        id INTEGER PRIMARY KEY CHECK (id = 1), owner TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS meeting_sync_deletes (
        meeting_id TEXT NOT NULL, owner TEXT NOT NULL,
        PRIMARY KEY (meeting_id, owner)
    );
    CREATE TABLE IF NOT EXISTS meeting_sync_cursor (
        owner TEXT PRIMARY KEY, format INTEGER NOT NULL, cursor INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS meetings_sync ON meetings(sync_owner, status);
    CREATE TRIGGER IF NOT EXISTS meeting_sync_edit
    AFTER UPDATE OF title, notes, summary, started_at, duration, status, error, source
    ON meetings BEGIN
        UPDATE meetings SET content_version = content_version + 1 WHERE id = NEW.id;
    END;
    CREATE TRIGGER IF NOT EXISTS meeting_sync_delete AFTER DELETE ON meetings
    WHEN OLD.sync_owner <> '' BEGIN
        INSERT OR IGNORE INTO meeting_sync_deletes(meeting_id, owner)
        VALUES (OLD.id, OLD.sync_owner);
    END;
""" + "".join(
    f"""
    CREATE TRIGGER IF NOT EXISTS meeting_sync_{table}_{event.lower()}
    AFTER {event} ON {table} BEGIN
        UPDATE meetings SET content_version = content_version + 1
        WHERE id = {row}.meeting_id;
    END;"""
    for table in ("meeting_segments", "meeting_speakers", "meeting_overlap_recovery")
    for event, row in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD"))
)
SYNC_FIELDS = {
    "origin": "TEXT NOT NULL DEFAULT 'local'",
    "sync_owner": "TEXT NOT NULL DEFAULT ''",
    "content_version": "INTEGER NOT NULL DEFAULT 0",
    "synced_version": "INTEGER",
    "sync_digest": "TEXT NOT NULL DEFAULT ''",
}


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
        self._sync_schema = False

    def _visibility(self, db):
        """Return extra columns and the visibility rule for this schema."""
        # Check again until the desktop migrates the database. A long-running
        # MCP reader must then apply the account visibility rule.
        if not self._sync_schema:
            columns = {row[1] for row in db.execute("PRAGMA table_info(meetings)")}
            self._sync_schema = "sync_owner" in columns and bool(
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'meeting_sync_account'"
                ).fetchone()
            )
        return (SYNC_COLUMNS, VISIBLE) if self._sync_schema else ("", "1")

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
        entry = {
            **dict(row),
            "hasSummary": bool(row["hasSummary"]),
            "hasTranscript": bool(row["hasTranscript"]),
        }
        for key in ("remote", "synced"):
            entry[key] = bool(entry.get(key))
        return entry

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

        with closing(self._connect()) as db:
            extra, visible = self._visibility(db)
            where = "WHERE " + " AND ".join([visible, *conditions])
            if query:
                db.create_function(
                    "contains_text",
                    2,
                    lambda value, term: term in (value or "").casefold(),
                )
            rows = db.execute(
                f"""SELECT {COLUMNS}{extra} FROM meetings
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
        with_version=False,
    ):
        with closing(self._connect()) as db:
            extra, visible = self._visibility(db)
            columns = COLUMNS + extra + (", notes, summary" if detail else "")
            if with_version:
                columns += ", content_version, title_locked"
            # Read the metadata and segment set from the same transaction.
            db.execute("BEGIN")
            row = self.entry(
                db.execute(
                    f"SELECT {columns} FROM meetings WHERE id = ? AND {visible}",
                    (meeting_id,),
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
        self.read_only = False
        if os.name != "nt":
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                pass
        with closing(self.connect()) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            # Every later write fails in SQLite instead of in a newer format.
            self.read_only = True
            return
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
                CREATE INDEX IF NOT EXISTS meetings_chronological
                    ON meetings(coalesce(started_at, created_at) DESC, id);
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
            present = {row[1] for row in db.execute("PRAGMA table_info(meetings)")}
            if "title_locked" not in present:
                # Older databases cannot distinguish typed and generated titles.
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "ALTER TABLE meetings ADD COLUMN title_locked INTEGER NOT NULL DEFAULT 0"
                )
                db.execute("UPDATE meetings SET title_locked = 1 WHERE title <> ''")
            for name, definition in SYNC_FIELDS.items():
                if name not in present:
                    db.execute(f"ALTER TABLE meetings ADD COLUMN {name} {definition}")
            db.executescript(SYNC_SCHEMA)
            db.executescript(ASSISTANT_SCHEMA)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            db.execute(
                "UPDATE meetings SET status = 'interrupted', error = 'capture_interrupted' "
                "WHERE status IN (?, ?, ?, ?)",
                ACTIVE,
            )

    def connect(self, *, timeout=2):
        if getattr(self, "read_only", False):
            db = sqlite3.connect(
                self.path.absolute().as_uri() + "?mode=ro", uri=True, timeout=timeout
            )
        else:
            db = sqlite3.connect(self.path, timeout=timeout)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA secure_delete = ON")
        return db

    # Meeting assistant. Messages, the user's speaker and route consent are
    # local data. They do not change updated_at or the sync version.

    def assistant_messages(self, meeting_id, limit=200):
        with closing(self.connect()) as db:
            rows = db.execute(
                """SELECT seq, role, text, status, error, provider, model,
                   created_at AS createdAt FROM (
                       SELECT * FROM meeting_assistant_messages WHERE meeting_id = ?
                       ORDER BY seq DESC LIMIT ?
                   ) ORDER BY seq""",
                (meeting_id, limit),
            )
            return [dict(row) for row in rows]

    def add_assistant_message(
        self, meeting_id, role, text, *, status="done", error="", provider="", model=""
    ):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                f"SELECT 1 FROM meetings WHERE id = ? AND {VISIBLE}", (meeting_id,)
            ).fetchone():
                return None
            seq = db.execute(
                """SELECT coalesce(max(seq), 0) + 1 FROM meeting_assistant_messages
                   WHERE meeting_id = ?""",
                (meeting_id,),
            ).fetchone()[0]
            db.execute(
                """INSERT INTO meeting_assistant_messages(meeting_id, seq, role, text,
                       status, error, provider, model, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (meeting_id, seq, role, text, status, error, provider, model, now_ms()),
            )
            return seq

    def clear_assistant(self, meeting_id):
        with closing(self.connect()) as db, db:
            db.execute(
                "DELETE FROM meeting_assistant_messages WHERE meeting_id = ?",
                (meeting_id,),
            )

    def assistant_me(self, meeting_id):
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT speaker FROM meeting_assistant_me WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            return row["speaker"] if row else None

    def set_assistant_me(self, meeting_id, speaker):
        with closing(self.connect()) as db, db:
            if speaker is None:
                db.execute(
                    "DELETE FROM meeting_assistant_me WHERE meeting_id = ?",
                    (meeting_id,),
                )
            else:
                db.execute(
                    """INSERT INTO meeting_assistant_me(meeting_id, speaker) VALUES (?, ?)
                       ON CONFLICT(meeting_id) DO UPDATE SET speaker = excluded.speaker""",
                    (meeting_id, speaker),
                )

    def assistant_digests(self, meeting_id, hashes):
        """Stored summaries of transcript chunks, by the hash of the chunk text."""
        if not hashes:
            return {}
        with closing(self.connect()) as db:
            rows = db.execute(
                f"""SELECT hash, text FROM meeting_assistant_digests
                   WHERE meeting_id = ? AND hash IN ({",".join("?" * len(hashes))})""",
                (meeting_id, *hashes),
            )
            return {row["hash"]: row["text"] for row in rows}

    def save_assistant_digest(self, meeting_id, digest_hash, text):
        with closing(self.connect()) as db, db:
            db.execute(
                """INSERT INTO meeting_assistant_digests(meeting_id, hash, text, created_at)
                   SELECT ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM meetings WHERE id = ?)
                   ON CONFLICT(meeting_id, hash) DO UPDATE SET text = excluded.text""",
                (meeting_id, digest_hash, text, now_ms(), meeting_id),
            )

    def assistant_consented(self, route):
        with closing(self.connect()) as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM meeting_assistant_consent WHERE route = ?", (route,)
                ).fetchone()
            )

    def consent_assistant(self, *routes):
        with closing(self.connect()) as db, db:
            db.executemany(
                """INSERT OR IGNORE INTO meeting_assistant_consent(route, created_at)
                   VALUES (?, ?)""",
                [(route, now_ms()) for route in routes],
            )

    def _connect(self):
        return self.connect()

    def create(self, sync_owner=""):
        meeting_id = str(uuid.uuid4())
        stamp = now_ms()
        with closing(self.connect()) as db, db:
            db.execute(
                """INSERT INTO meetings(id, created_at, updated_at, sync_owner)
                   VALUES (?, ?, ?, ?)""",
                (meeting_id, stamp, stamp, sync_owner),
            )
        return self.get(meeting_id)

    def save(self, meeting_id, patch):
        # Only the coordinator's validated editable columns reach this statement.
        fields = ", ".join(f"{key} = ?" for key in patch)
        if "title" in patch:
            fields += ", title_locked = 1"
        with closing(self.connect()) as db, db:
            return (
                db.execute(
                    f"""UPDATE meetings SET {fields}, updated_at = ?
                        WHERE id = ? AND {VISIBLE}""",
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

    def store_live_title(self, meeting, title):
        # New audio advances content_version every few seconds. The recording
        # owns the finalized prefix. Only an unchanged, untitled input qualifies.
        with closing(self.connect(timeout=0.05)) as db, db:
            return (
                db.execute(
                    f"""UPDATE meetings SET title = ?, updated_at = ?
                    WHERE id = ? AND status = 'recording' AND title_locked = 0
                    AND title = ? AND notes = ? AND {VISIBLE}""",
                    (
                        title,
                        now_ms(),
                        meeting["id"],
                        meeting["title"],
                        meeting["notes"],
                    ),
                ).rowcount
                == 1
            )

    def store_generated(self, meeting, *, title=None, summary=None):
        """Publish only against the exact input revision and return the new one."""
        with closing(self.connect()) as db, db:
            updated = db.execute(
                f"""UPDATE meetings SET title = coalesce(?, title),
                    summary = coalesce(?, summary), updated_at = ?
                    WHERE id = ? AND content_version = ? AND {VISIBLE}
                    AND (? IS NULL OR title_locked = 0)""",
                (
                    title,
                    summary,
                    now_ms(),
                    meeting["id"],
                    meeting["content_version"],
                    title,
                ),
            )
            if not updated.rowcount:
                return None
            # The sync trigger increments the version after the update.
            return db.execute(
                "SELECT content_version FROM meetings WHERE id = ?", (meeting["id"],)
            ).fetchone()[0]

    def delete(self, meeting_id):
        with closing(self.connect()) as db, db:
            # A received copy of a signed-out account is not this user's to edit.
            db.execute(
                f"DELETE FROM meetings WHERE id = ? AND {VISIBLE}", (meeting_id,)
            )

    # Synchronization. The sync engine owns documents and network effects;
    # these statements keep local edits, remote copies and deletions atomic.

    def set_sync_account(self, owner):
        with closing(self.connect()) as db, db:
            saved = db.execute(
                "SELECT owner FROM meeting_sync_account WHERE id = 1"
            ).fetchone()
            if (saved["owner"] if saved else None) == owner:
                return False
            if owner:
                db.execute(
                    """INSERT INTO meeting_sync_account(id, owner) VALUES (1, ?)
                       ON CONFLICT(id) DO UPDATE SET owner = excluded.owner""",
                    (owner,),
                )
            else:
                db.execute("DELETE FROM meeting_sync_account")
            return True

    # A cursor row means that sync is on for this account on this device.

    def ensure_sync(self, owner, document_format):
        with closing(self.connect()) as db, db:
            db.execute(
                """INSERT OR IGNORE INTO meeting_sync_cursor(owner, format, cursor)
                   VALUES (?, ?, 0)""",
                (owner, document_format),
            )

    def adopt_local(self, owner):
        """Meetings recorded on this computer while signed out join the account."""
        with closing(self.connect()) as db, db:
            return db.execute(
                """UPDATE meetings SET sync_owner = ?, synced_version = NULL,
                   sync_digest = '' WHERE origin = 'local' AND sync_owner = ''""",
                (owner,),
            ).rowcount

    def sync_cursor(self, owner, document_format):
        """Return None when the account has no sync state on this computer.

        A newer document format reads the account again from the start, so
        records that an older version skipped become available.
        """
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT format, cursor FROM meeting_sync_cursor WHERE owner = ?",
                (owner,),
            ).fetchone()
        if row is None:
            return None
        return row["cursor"] if row["format"] == document_format else 0

    def set_sync_cursor(self, owner, document_format, cursor):
        # Update only: a round that ends after account removal must not
        # restore its sync state.
        with closing(self.connect()) as db, db:
            db.execute(
                "UPDATE meeting_sync_cursor SET format = ?, cursor = ? WHERE owner = ?",
                (document_format, cursor, owner),
            )

    def sync_candidates(self, owner, limit):
        with closing(self.connect()) as db:
            uploads = [
                row["id"]
                for row in db.execute(
                    f"""SELECT id FROM meetings WHERE sync_owner = ?
                        AND status NOT IN ({",".join("?" * len(ACTIVE))})
                        AND synced_version IS NOT content_version
                        ORDER BY updated_at LIMIT ?""",
                    (owner, *ACTIVE, limit),
                )
            ]
            deletes = [
                row["meeting_id"]
                for row in db.execute(
                    """SELECT meeting_id FROM meeting_sync_deletes WHERE owner = ?
                       ORDER BY meeting_id LIMIT 100""",
                    (owner,),
                )
            ]
        return uploads, deletes

    def sync_document(self, meeting_id, owner):
        """Read one consistent synchronized snapshot and its content version."""
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            row = db.execute(
                f"""SELECT * FROM meetings WHERE id = ? AND sync_owner = ?
                    AND status NOT IN ({",".join("?" * len(ACTIVE))})""",
                (meeting_id, owner, *ACTIVE),
            ).fetchone()
            if row is None:
                return None, None
            segments = db.execute(
                """SELECT start, end, text, speaker_turns FROM meeting_segments
                   WHERE meeting_id = ? ORDER BY start""",
                (meeting_id,),
            ).fetchall()
            speakers = db.execute(
                "SELECT speaker, name FROM meeting_speakers WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchall()
            overlap = db.execute(
                "SELECT view FROM meeting_overlap_recovery WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
        document = {
            "v": 1,
            "title": row["title"],
            "titleLocked": bool(row["title_locked"]),
            "notes": row["notes"],
            "summary": row["summary"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "startedAt": row["started_at"],
            "duration": row["duration"],
            "status": row["status"],
            "source": row["source"],
            "error": row["error"],
            "segments": [
                {
                    "start": item["start"],
                    "end": item["end"],
                    "text": item["text"],
                    "speakerTurns": item["speaker_turns"],
                }
                for item in segments
            ],
            "speakers": {str(item["speaker"]): item["name"] for item in speakers},
            "overlap": json.loads(overlap["view"]) if overlap else None,
        }
        return row["content_version"], document

    def sync_uploaded(self, meeting_id, owner, version, digest):
        # A later local edit keeps a newer content version and uploads again.
        with closing(self.connect()) as db, db:
            db.execute(
                """UPDATE meetings SET synced_version = ?, sync_digest = ?
                   WHERE id = ? AND sync_owner = ?""",
                (version, digest, meeting_id, owner),
            )

    def sync_deleted(self, owner, meeting_ids):
        with closing(self.connect()) as db, db:
            db.executemany(
                "DELETE FROM meeting_sync_deletes WHERE meeting_id = ? AND owner = ?",
                [(meeting_id, owner) for meeting_id in meeting_ids],
            )

    def apply_remote(self, owner, meeting_id, document, digest):
        """Store an account change unless a local edit or deletion is pending."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Account removal clears the signed-in account first. A page that
            # was already in flight cannot restore deleted copies.
            current = db.execute(
                "SELECT owner FROM meeting_sync_account WHERE id = 1"
            ).fetchone()
            if current is None or current["owner"] != owner:
                return False
            row = db.execute(
                """SELECT sync_owner, status, content_version, synced_version,
                   sync_digest FROM meetings WHERE id = ?""",
                (meeting_id,),
            ).fetchone()
            if row is not None and (
                row["sync_owner"] != owner
                or row["sync_digest"] == digest
                or row["synced_version"] != row["content_version"]
                or row["status"] in ACTIVE
            ):
                return False
            if db.execute(
                "SELECT 1 FROM meeting_sync_deletes WHERE meeting_id = ? AND owner = ?",
                (meeting_id, owner),
            ).fetchone():
                return False
            db.execute(
                """INSERT INTO meetings(id, title, title_locked, notes, summary, created_at,
                       updated_at, started_at, duration, status, source, error,
                       origin, sync_owner)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'remote', ?)
                   ON CONFLICT(id) DO UPDATE SET title = excluded.title,
                       title_locked = max(meetings.title_locked, excluded.title_locked),
                       notes = excluded.notes, summary = excluded.summary,
                       created_at = excluded.created_at,
                       updated_at = excluded.updated_at,
                       started_at = excluded.started_at,
                       duration = excluded.duration, status = excluded.status,
                       source = excluded.source, error = excluded.error""",
                (
                    meeting_id,
                    document["title"],
                    document["titleLocked"],
                    document["notes"],
                    document["summary"],
                    document["createdAt"],
                    document["updatedAt"],
                    document["startedAt"],
                    document["duration"],
                    document["status"],
                    document["source"],
                    document["error"],
                    owner,
                ),
            )
            for table in (
                "meeting_segments",
                "meeting_speakers",
                "meeting_overlap_recovery",
            ):
                db.execute(f"DELETE FROM {table} WHERE meeting_id = ?", (meeting_id,))
            db.executemany(
                """INSERT INTO meeting_segments(meeting_id, start, end, text, speaker_turns)
                   VALUES (?, ?, ?, ?, ?)""",
                [
                    (
                        meeting_id,
                        item["start"],
                        item["end"],
                        item["text"],
                        item["speakerTurns"],
                    )
                    for item in document["segments"]
                ],
            )
            db.executemany(
                "INSERT INTO meeting_speakers(meeting_id, speaker, name) VALUES (?, ?, ?)",
                [
                    (meeting_id, int(key), name)
                    for key, name in document["speakers"].items()
                ],
            )
            if document["overlap"] is not None:
                db.execute(
                    "INSERT INTO meeting_overlap_recovery(meeting_id, view) VALUES (?, ?)",
                    (meeting_id, json.dumps(document["overlap"], ensure_ascii=False)),
                )
            db.execute(
                """UPDATE meetings SET synced_version = content_version, sync_digest = ?
                   WHERE id = ?""",
                (digest, meeting_id),
            )
            return True

    def apply_remote_delete(self, owner, meeting_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # A received copy with a pending edit stays. Its upload restores
            # the account copy, as a pending edit wins in apply_remote.
            removed = db.execute(
                f"""DELETE FROM meetings WHERE id = ? AND sync_owner = ?
                    AND origin = 'remote'
                    AND synced_version IS content_version
                    AND status NOT IN ({",".join("?" * len(ACTIVE))})""",
                (meeting_id, owner, *ACTIVE),
            ).rowcount
            # The computer that recorded a meeting keeps it as a local meeting.
            # Only its account copy was deleted.
            removed += db.execute(
                """UPDATE meetings SET sync_owner = '', synced_version = NULL,
                   sync_digest = '' WHERE id = ? AND sync_owner = ?
                   AND origin = 'local'""",
                (meeting_id, owner),
            ).rowcount
            # The deletion trigger queued an echo. The account already has it.
            db.execute(
                "DELETE FROM meeting_sync_deletes WHERE meeting_id = ? AND owner = ?",
                (meeting_id, owner),
            )
            return removed == 1

    def forget_sync(self, owner):
        """Account deletion: remove received copies and keep local meetings."""
        with closing(self.connect()) as db, db:
            received = db.execute(
                "DELETE FROM meetings WHERE origin = 'remote' AND sync_owner = ?",
                (owner,),
            ).rowcount
            db.execute(
                """UPDATE meetings SET sync_owner = '', synced_version = NULL,
                   sync_digest = '' WHERE sync_owner = ?""",
                (owner,),
            )
            db.execute("DELETE FROM meeting_sync_deletes WHERE owner = ?", (owner,))
            db.execute("DELETE FROM meeting_sync_cursor WHERE owner = ?", (owner,))
            return received
