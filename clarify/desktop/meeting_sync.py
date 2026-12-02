"""Account synchronization for meetings.

One worker thread owns every network request. The Qt thread only queues
commands and reads a small state snapshot. The account service stores each
synced meeting as compressed JSON, like account history. Audio is never sent.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import queue
import threading
import time
import uuid
import zlib

from clarify_account import AccountError

SYNC_SECONDS = 60
# Edits autosave often. Wait briefly so one round sends the settled meeting.
EDIT_SECONDS = 15
# Raise this when the meeting document gains a version. Devices then read the
# account again, including records that an older version could not open.
DOCUMENT_FORMAT = 1
MAX_BURST = 10
MAX_BATCH = 20
MAX_BATCH_BYTES = 440 * 1024
# The service accepts up to 320 KiB of compressed document per meeting.
MAX_COMPRESSED = 320 * 1024
MAX_DOCUMENT = 16 * 1024 * 1024
STATUSES = ("draft", "completed", "interrupted")
COMMANDS = {"enable", "disable", "reset", "syncNow"}


class SyncFailure(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class MeetingTooLarge(ValueError):
    pass


def encode_document(document):
    compressed = zlib.compress(
        json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        9,
    )
    if len(compressed) > MAX_COMPRESSED:
        raise MeetingTooLarge("meeting_too_large")
    return base64.b64encode(compressed).decode("ascii")


def decode_document(value):
    try:
        compressed = base64.b64decode(value, validate=True)
        inflater = zlib.decompressobj()
        raw = inflater.decompress(compressed, MAX_DOCUMENT)
        if inflater.unconsumed_tail or not inflater.eof:
            raise ValueError("Invalid meeting document")
        return json.loads(raw.decode("utf-8"))
    except (binascii.Error, zlib.error, UnicodeDecodeError, TypeError) as error:
        raise ValueError("Invalid meeting document") from error


def digest(value):
    """Identify an uploaded document so its echo is not applied again."""
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def owner_key(identity):
    if identity is None:
        return None
    return hashlib.sha256(
        (identity.endpoint + "\n" + identity.user_id).encode("utf-8")
    ).hexdigest()


def _text(value, limit):
    if (
        not isinstance(value, str)
        or len(value.encode("utf-8")) > limit
        or "\x00" in value
    ):
        raise ValueError("Invalid meeting text")
    return value


def _number(value, *, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Invalid meeting number")
    if not math.isfinite(value) or value < 0:
        raise ValueError("Invalid meeting number")
    return value


def validate_document(value):
    """Accept only the version 1 meeting shape before it reaches SQLite."""
    if not isinstance(value, dict) or value.get("v") != 1:
        raise ValueError("Unsupported meeting document")
    status = value.get("status")
    if not isinstance(status, str):
        raise ValueError("Invalid meeting status")
    segments = value.get("segments")
    speakers = value.get("speakers")
    overlap = value.get("overlap")
    if not isinstance(segments, list) or len(segments) > 100_000:
        raise ValueError("Invalid meeting transcript")
    if not isinstance(speakers, dict) or len(speakers) > 64:
        raise ValueError("Invalid meeting speakers")
    if overlap is not None and not (
        isinstance(overlap, dict)
        and isinstance(overlap.get("turns"), list)
        and isinstance(overlap.get("blocks"), dict)
    ):
        raise ValueError("Invalid meeting overlap")
    starts = set()
    clean_segments = []
    for item in segments:
        if not isinstance(item, dict):
            raise ValueError("Invalid meeting segment")
        start = _number(item.get("start"))
        if start in starts:
            raise ValueError("Duplicate meeting segment")
        starts.add(start)
        turns = _text(item.get("speakerTurns"), 4 * 1024 * 1024)
        if turns:
            json.loads(turns)
        clean_segments.append(
            {
                "start": start,
                "end": _number(item.get("end")),
                "text": _text(item.get("text"), 1024 * 1024),
                "speakerTurns": turns,
            }
        )
    clean_speakers = {}
    for key, name in speakers.items():
        if not isinstance(key, str) or not key.isdigit() or int(key) > 1000:
            raise ValueError("Invalid meeting speaker")
        clean_speakers[key] = _text(name, 800)
    return {
        "title": _text(value.get("title"), 800),
        "notes": _text(value.get("notes"), 1024 * 1024),
        "summary": _text(value.get("summary"), 1024 * 1024),
        "createdAt": int(_number(value.get("createdAt"))),
        "updatedAt": int(_number(value.get("updatedAt"))),
        "startedAt": _number(value.get("startedAt"), optional=True),
        "duration": _number(value.get("duration")),
        # A capture never continues on another device; show it as interrupted.
        "status": status if status in STATUSES else "interrupted",
        "source": _text(value.get("source"), 32),
        "error": _text(value.get("error"), 128),
        "segments": clean_segments,
        "speakers": clean_speakers,
        "overlap": overlap,
    }


class MeetingSync:
    def __init__(self, store, account, *, changed=None, clock=time.time):
        self._store = store
        self.account = account
        self.changed = changed or (lambda: None)
        self.clock = clock
        self._lock = threading.RLock()
        self._commands = queue.Queue()
        self._wake = threading.Event()
        self._stopped = threading.Event()
        self._thread = None
        self._owner = None
        self._observed = False
        self._identity = None
        self._status = "signedOut"
        self._busy = None
        self._error = ""
        self._last_sync = None
        self._next_sync = 0.0
        self._too_large = set()
        self._result = None

    # Qt thread API -----------------------------------------------------

    def start(self):
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="MeetingSync", daemon=True
                )
                self._thread.start()

    def stop(self):
        self._stopped.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)

    def state(self):
        with self._lock:
            return {
                "status": self._status,
                "busy": self._busy,
                "error": self._error,
                "lastSync": self._last_sync,
                "tooLarge": len(self._too_large),
                "result": self._result,
            }

    def command(self, name):
        if name not in COMMANDS:
            raise ValueError("Invalid sync command")
        with self._lock:
            if self._busy:
                raise SyncFailure("sync_busy")
            self._busy = name
            self._error = ""
        self._commands.put(name)
        self._wake.set()

    def owner(self):
        """The account that receives new meetings, only while sync is on."""
        with self._lock:
            return self._owner if self._status == "on" else ""

    def select(self, meeting_id, enabled):
        with self._lock:
            owner = self._owner if self._status == "on" else None
        if owner is None:
            raise SyncFailure("sync_off")
        changed = self._store().select_for_sync(meeting_id, owner, enabled)
        self.kick()
        return changed

    def kick(self):
        """Schedule a sync soon after a local change, at most every 15 seconds."""
        with self._lock:
            if self._status != "on":
                return
            self._next_sync = min(self._next_sync, self.clock() + EDIT_SECONDS)

    def remove_account(self, identity):
        """Account deletion removes this device's account copies."""
        owner = owner_key(identity)
        if owner:
            store = self._store()
            # Clear the account first so an in-flight page cannot add copies.
            store.set_sync_account(None)
            store.forget_sync(owner)

    # Worker ------------------------------------------------------------

    def _run(self):
        while not self._stopped.is_set():
            self._wake.clear()
            try:
                self._tick()
            except Exception:
                # A sync problem must not stop meetings or the desktop.
                with self._lock:
                    self._error = self._error or "sync_failed"
                    self._busy = None
            if not self._commands.empty():
                continue
            self._wake.wait(5)

    def _tick(self):
        self._observe_account()
        try:
            name = self._commands.get_nowait()
        except queue.Empty:
            name = None
        if name is not None:
            self._run_command(name)
            return
        with self._lock:
            due = self._status == "on" and self.clock() >= self._next_sync
        if due:
            self._guard(self._refresh)

    def _observe_account(self):
        identity = self.account.history_identity()
        owner = owner_key(identity)
        with self._lock:
            previous = self._owner
            first = not self._observed
            self._observed = True
            self._identity = identity
            self._owner = owner
        if owner == previous and not first:
            return
        store = self._store()
        # The first observation also clears an account left by an earlier run.
        changed = store.set_sync_account(owner)
        enabled = False
        if owner:
            # Sync is on by default, like account dictation history. Earlier
            # local meetings still upload only when the user selects them.
            enabled = store.sync_choice(owner)
            if enabled is None:
                store.enable_sync(owner, DOCUMENT_FORMAT)
                enabled = True
        with self._lock:
            self._error = ""
            self._next_sync = 0.0
            self._too_large.clear()
            self._status = "on" if enabled else "off" if owner else "signedOut"
        if changed:
            self.changed()

    def _run_command(self, name):
        handlers = {
            "enable": self._enable,
            "disable": self._disable,
            "reset": self._reset,
            "syncNow": self._refresh,
        }
        try:
            self._guard(handlers[name])
        finally:
            with self._lock:
                if self._busy == name:
                    self._busy = None
                # The renderer reports a command outcome once per serial.
                serial = self._result["serial"] + 1 if self._result else 1
                self._result = {"command": name, "error": self._error, "serial": serial}

    def _guard(self, action):
        try:
            action()
        except SyncFailure as failure:
            with self._lock:
                self._error = failure.code
                self._next_sync = self.clock() + SYNC_SECONDS
        except AccountError:
            with self._lock:
                self._error = "sync_offline"
                self._next_sync = self.clock() + SYNC_SECONDS
        except (OSError, ValueError):
            with self._lock:
                self._error = "sync_failed"
                self._next_sync = self.clock() + SYNC_SECONDS

    def _call(self, method, path, body):
        with self._lock:
            identity = self._identity
        if identity is None:
            raise SyncFailure("signed_out")
        code, result = self.account._request(
            method, path, expected_identity=identity, json=body
        )
        if code in (401, 403):
            raise SyncFailure("signed_out")
        return code, result

    def _require_owner(self):
        with self._lock:
            owner = self._owner
        if not owner:
            raise SyncFailure("signed_out")
        return owner

    # Commands ----------------------------------------------------------

    def _enable(self):
        owner = self._require_owner()
        self._store().enable_sync(owner, DOCUMENT_FORMAT)
        with self._lock:
            self._status = "on"
            self._next_sync = 0.0
        self.changed()
        self._refresh()

    def _disable(self):
        """Stop syncing here. Received copies leave; the account keeps them."""
        owner = self._require_owner()
        store = self._store()
        store.forget_sync(owner, keep_selection=True)
        store.disable_sync(owner, DOCUMENT_FORMAT)
        with self._lock:
            self._status = "off"
            self._too_large.clear()
        self.changed()

    def _reset(self):
        owner = self._require_owner()
        code, _ = self._call("DELETE", "/v1/meetings/sync", {"confirm": True})
        if code != 204:
            raise SyncFailure("sync_failed")
        self._stop_after_reset(owner)

    def _stop_after_reset(self, owner):
        """The account data was deleted. Keep recorded meetings as local ones.

        Other devices learn of the new generation on their next round and
        stop in the same way, so no pending upload restores deleted data.
        """
        store = self._store()
        store.forget_sync(owner)
        # Stay off until the user turns sync on again after deleting data.
        store.disable_sync(owner, DOCUMENT_FORMAT)
        with self._lock:
            self._status = "off"
            self._too_large.clear()
        self.changed()

    # Synchronization ---------------------------------------------------

    def _refresh(self):
        owner = self._require_owner()
        with self._lock:
            if self._status != "on":
                raise SyncFailure("sync_off")
            self._next_sync = self.clock() + SYNC_SECONDS
        if self._synchronize(owner):
            with self._lock:
                self._last_sync = int(self.clock() * 1000)
                if self._error in ("sync_offline", "sync_failed"):
                    self._error = ""

    def _batch(self, store, owner, generation, cursor):
        limit = MAX_BATCH + len(self._too_large)
        uploads, deletes = store.sync_candidates(owner, limit)
        batch = {
            "generation": generation,
            "cursor": cursor,
            "upserts": [],
            "deletes": deletes,
        }
        sent = []
        too_large = set()
        size = len(json.dumps(batch))
        for meeting_id in uploads:
            version, document = store.sync_document(meeting_id, owner)
            if document is None:
                continue
            if (meeting_id, version) in self._too_large:
                too_large.add((meeting_id, version))
                continue
            try:
                encoded = encode_document(document)
            except MeetingTooLarge:
                too_large.add((meeting_id, version))
                continue
            item = {"id": meeting_id, "document": encoded}
            item_size = len(json.dumps(item)) + 2
            if batch["upserts"] and size + item_size > MAX_BATCH_BYTES:
                break
            batch["upserts"].append(item)
            sent.append((meeting_id, version, digest(encoded)))
            size += item_size
            if len(batch["upserts"]) == MAX_BATCH:
                break
        else:
            if len(uploads) < limit:
                # Every candidate was read: forget versions that changed or left.
                with self._lock:
                    self._too_large = too_large
                return batch, sent
        with self._lock:
            self._too_large |= too_large
        return batch, sent

    def _synchronize(self, owner):
        store = self._store()
        for _ in range(MAX_BURST):
            position = store.sync_cursor(owner, DOCUMENT_FORMAT)
            if position is None:
                return False  # Sync was turned off during this round.
            generation, cursor = position
            batch, sent = self._batch(store, owner, generation, cursor)
            code, result = self._call("POST", "/v1/meetings/sync", batch)
            if code == 409 and result.get("code") == "meeting_sync_reset":
                self._stop_after_reset(owner)
                raise SyncFailure("sync_reset")
            if code == 507:
                raise SyncFailure("sync_full")
            if code != 200:
                raise SyncFailure("sync_failed")
            new_generation, new_cursor, entries, deleted, more = self._page(
                result, generation, cursor
            )
            with self._lock:
                if self._owner != owner or self._status != "on":
                    return False
            changed = False
            for meeting_id, version, uploaded in sent:
                store.sync_uploaded(meeting_id, owner, version, uploaded)
            store.sync_deleted(owner, batch["deletes"])
            for entry in entries:
                try:
                    document = validate_document(decode_document(entry["document"]))
                except (ValueError, TypeError):
                    # A newer document version. DOCUMENT_FORMAT makes a later
                    # version read it again; the other records are independent.
                    continue
                changed |= store.apply_remote(
                    owner, entry["id"], document, digest(entry["document"])
                )
            for meeting_id in deleted:
                changed |= store.apply_remote_delete(owner, meeting_id)
            store.set_sync_cursor(owner, DOCUMENT_FORMAT, new_generation, new_cursor)
            if changed:
                self.changed()
            pending, removals = store.sync_candidates(owner, 1)
            if not more and not removals and (not pending or not batch["upserts"]):
                return True
        return True

    @staticmethod
    def _page(result, generation, cursor):
        new_generation, new_cursor = result.get("generation"), result.get("cursor")
        if (
            isinstance(new_generation, bool)
            or not isinstance(new_generation, int)
            or (generation is not None and new_generation != generation)
        ):
            raise SyncFailure("sync_failed")
        entries, deleted, more = (
            result.get("entries"),
            result.get("deleted"),
            result.get("hasMore"),
        )
        if (
            isinstance(new_cursor, bool)
            or not isinstance(new_cursor, int)
            or new_cursor < cursor
            or not isinstance(more, bool)
            or not isinstance(entries, list)
            or not isinstance(deleted, list)
            or (more and new_cursor <= cursor)
        ):
            raise SyncFailure("sync_failed")
        for item in entries:
            if (
                not isinstance(item, dict)
                or set(item) != {"id", "document"}
                or not isinstance(item["id"], str)
                or str(uuid.UUID(item["id"])) != item["id"]
                or not isinstance(item["document"], str)
            ):
                raise SyncFailure("sync_failed")
        for item in deleted:
            if not isinstance(item, str) or str(uuid.UUID(item)) != item:
                raise SyncFailure("sync_failed")
        return new_generation, new_cursor, entries, deleted, more
