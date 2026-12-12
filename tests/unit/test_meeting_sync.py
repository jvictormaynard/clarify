"""Meeting synchronization between two isolated desktop profiles."""

import copy
from pathlib import Path
import tempfile
import unittest

from clarify.desktop.meeting_store import MeetingReader, MeetingStore
from clarify.desktop.meeting_sync import MeetingSync, decode_document
from clarify_account import HistoryIdentity


class FakeService:
    """The account service sync contract with an inspectable database."""

    def __init__(self):
        self.users = {}

    def handle(self, user, method, path, body):
        assert (method, path) == ("POST", "/v1/meetings/sync")
        data = self.users.setdefault(user, {"revision": 0, "records": {}})
        records = data["records"]
        for item in body["upserts"]:
            decode_document(item["document"])
            if records.get(item["id"], {}).get("document") != item["document"]:
                data["revision"] += 1
                records[item["id"]] = {
                    "document": item["document"],
                    "revision": data["revision"],
                }
        for meeting_id in body["deletes"]:
            if records.get(meeting_id, {}).get("document") is not None:
                data["revision"] += 1
                records[meeting_id] = {"document": None, "revision": data["revision"]}
        rows = sorted(
            (row["revision"], key, row["document"])
            for key, row in records.items()
            if row["revision"] > body["cursor"]
        )
        page = rows[:20]
        return 200, {
            "cursor": page[-1][0] if page else body["cursor"],
            "hasMore": len(rows) > len(page),
            "entries": [{"id": key, "document": doc} for _, key, doc in page if doc],
            "deleted": [key for _, key, doc in page if doc is None],
        }


class FakeAccount:
    def __init__(self, service, user):
        self.service, self.user = service, user

    def history_identity(self):
        if self.user is None:
            return None
        return HistoryIdentity("https://cloud.test", self.user, 1)

    def _request(self, method, path, *, expected_identity=None, json=None):
        assert expected_identity == self.history_identity()
        return self.service.handle(self.user, method, path, copy.deepcopy(json))


class Device:
    def __init__(self, test, service, user):
        directory = tempfile.TemporaryDirectory(prefix="clarify-meeting-sync-")
        test.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "meetings.sqlite3"
        self.store = MeetingStore(self.path)
        self.account = FakeAccount(service, user)
        self.reader = MeetingReader(self.path)
        self.sync = self.start()

    def start(self):
        """A new worker models an app launch on the same profile."""
        sync = MeetingSync(lambda: self.store, self.account)
        sync._tick()
        return sync

    def run(self):
        """One background round, as after an edit or the sync interval."""
        self.sync._next_sync = 0.0
        self.sync._tick()

    def record(self, title, text, speaker="Ana"):
        meeting = self.store.create(self.sync.owner())
        self.store.save(meeting["id"], {"title": title, "notes": "Private notes"})
        turns = [{"start": 0.0, "end": 4.0, "text": text, "speaker": 1}]
        self.store.checkpoint(meeting["id"], 0.0, 4.0, text, turns)
        self.store.name_speaker(meeting["id"], 1, speaker)
        self.store.capture_state(meeting["id"], "completed")
        return meeting["id"]

    def ids(self):
        return {row["id"] for row in self.reader.list("", 0)}


class MeetingSyncTests(unittest.TestCase):
    def setUp(self):
        self.service = FakeService()

    def records(self):
        return self.service.users["user-a"]["records"]

    def test_cleared_title_stays_manual_on_another_device(self):
        first = Device(self, self.service, "user-a")
        meeting_id = first.store.create(first.sync.owner())["id"]
        first.store.save(meeting_id, {"title": "My meeting"})
        first.store.save(meeting_id, {"title": ""})
        first.run()
        second = Device(self, self.service, "user-a")
        saved = second.store.get(meeting_id, with_version=True)
        self.assertEqual(saved["title"], "")
        self.assertTrue(saved["title_locked"])

    def test_signed_in_devices_share_meetings_edits_and_deletions(self):
        # No setting: signing in syncs, like account dictation history.
        first = Device(self, self.service, "user-a")
        meeting_id = first.record("Roadmap review", "We ship on Friday")
        first.run()

        second = Device(self, self.service, "user-a")
        copy_ = second.store.get(meeting_id)
        self.assertEqual(copy_["title"], "Roadmap review")
        self.assertEqual(copy_["speakers"], {1: "Ana"})
        self.assertEqual(copy_["segments"][0]["text"], "We ship on Friday")
        self.assertTrue(copy_["remote"] and copy_["synced"])

        second.store.save(meeting_id, {"title": "Roadmap decisions"})
        second.run()
        first.run()
        self.assertEqual(first.store.get(meeting_id)["title"], "Roadmap decisions")
        self.assertFalse(first.store.get(meeting_id)["remote"])

        # A received copy with a pending edit outlives a deletion; its upload
        # wins, as the last accepted upload does for edits.
        first.store.delete(meeting_id)
        first.run()
        second.store.save(meeting_id, {"title": "Kept by a pending edit"})
        second.sync._synchronize(second.sync.owner())
        self.assertEqual(
            second.store.get(meeting_id)["title"], "Kept by a pending edit"
        )
        first.run()
        restored = first.store.get(meeting_id)
        self.assertEqual(restored["title"], "Kept by a pending edit")
        self.assertTrue(restored["remote"])

        # Deleting a received copy removes it from the account. The computer
        # that recorded a meeting keeps it as a local meeting.
        other = first.record("Hiring sync", "Offer goes out Monday")
        first.run()
        second.run()
        second.store.delete(other)
        second.run()
        first.run()
        kept = first.store.get(other)
        self.assertEqual((kept["title"], kept["synced"]), ("Hiring sync", False))
        self.assertIsNone(self.records()[other]["document"])

    def test_signed_out_meetings_join_the_account_and_copies_follow_it(self):
        first = Device(self, self.service, "user-a")
        meeting_id = first.record("Board prep", "Numbers are final")
        first.run()

        second = Device(self, self.service, None)
        local = second.record("Recorded while signed out", "Stays here")
        self.assertEqual(second.ids(), {local})
        second.account.user = "user-a"
        second.run()
        self.assertEqual(second.ids(), {local, meeting_id})
        self.assertIn(local, self.records())

        second.account.user = None
        second.run()
        self.assertEqual(second.ids(), {local})
        self.assertIsNone(second.reader.get(meeting_id))

        # A launch while signed out hides the account that a quit left behind.
        second.account.user = "user-a"
        second.run()
        second.account.user = None
        second.sync = second.start()
        self.assertEqual(second.ids(), {local})
        second.account.user = "user-a"
        second.sync = second.start()
        self.assertEqual(second.ids(), {local, meeting_id})

        # Account deletion removes received copies and keeps local meetings.
        identity = second.account.history_identity()
        second.account.user = None
        second.sync.remove_account(identity)
        self.assertEqual(second.ids(), {local})
        self.assertFalse(second.store.get(local)["synced"])


if __name__ == "__main__":
    unittest.main()
