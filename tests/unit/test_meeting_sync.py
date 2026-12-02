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
        assert path == "/v1/meetings/sync"
        data = self.users.setdefault(
            user, {"generation": 0, "revision": 0, "records": {}}
        )
        records = data["records"]
        if method == "DELETE":
            data.update(generation=data["generation"] + 1, revision=0, records={})
            return 204, {}
        if body["generation"] not in (None, data["generation"]):
            return 409, {"code": "meeting_sync_reset"}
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
            "generation": data["generation"],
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

    def run(self, command=None):
        if command:
            self.sync.command(command)
        self.sync._tick()
        return self.sync.state()

    def record(self, title, text, speaker="Ana", *, earlier=False):
        # An earlier meeting predates sign-in or this version.
        meeting = self.store.create("" if earlier else self.sync.owner())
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

    def test_devices_share_meetings_edits_and_deletions(self):
        # Signing in turns sync on, like account dictation history.
        first = Device(self, self.service, "user-a")
        self.assertEqual(first.sync.state()["status"], "on")
        meeting_id = first.record("Roadmap review", "We ship on Friday")
        first.run("syncNow")

        second = Device(self, self.service, "user-a")
        self.assertEqual(second.sync.state()["status"], "on")
        copy_ = second.store.get(meeting_id)
        self.assertEqual(copy_["title"], "Roadmap review")
        self.assertEqual(copy_["speakers"], {1: "Ana"})
        self.assertEqual(copy_["segments"][0]["text"], "We ship on Friday")
        self.assertTrue(copy_["remote"] and copy_["synced"])

        second.store.save(meeting_id, {"title": "Roadmap decisions"})
        second.run("syncNow")
        first.run("syncNow")
        self.assertEqual(first.store.get(meeting_id)["title"], "Roadmap decisions")
        self.assertFalse(first.store.get(meeting_id)["remote"])

        # Deleting a received copy removes it from the account. The computer
        # that recorded the meeting keeps it as a local meeting.
        second.store.delete(meeting_id)
        second.run("syncNow")
        first.run("syncNow")
        kept = first.store.get(meeting_id)
        self.assertEqual((kept["title"], kept["synced"]), ("Roadmap decisions", False))
        self.assertIsNone(self.records()[meeting_id]["document"])

        # Deleting synced data erases the account copies. A device with a
        # pending edit stops syncing instead of restoring the data.
        other = first.record("Hiring sync", "Offer goes out Monday")
        first.run("syncNow")
        second.run("syncNow")
        second.store.save(other, {"title": "Pending edit"})
        first.run("reset")
        self.assertEqual(first.sync.state()["status"], "off")
        state = second.run("syncNow")
        self.assertEqual((state["status"], state["error"]), ("off", "sync_reset"))
        self.assertNotIn(other, second.ids())
        self.assertIn(other, first.ids())
        self.assertFalse(first.store.get(other)["synced"])
        self.assertEqual(self.records(), {})
        # Turning sync on again starts with the new, empty account data.
        second.run("enable")
        self.assertEqual(self.records(), {})

    def test_old_meetings_sync_only_when_selected(self):
        first = Device(self, self.service, "user-a")
        old = first.record("Before sync", "Legacy content", earlier=True)
        first.run("syncNow")
        self.assertEqual(self.records(), {})
        self.assertFalse(first.store.get(old)["synced"])

        first.sync.select(old, True)
        first.run("syncNow")
        second = Device(self, self.service, "user-a")
        self.assertEqual(second.store.get(old)["title"], "Before sync")

        # Turning sync off here persists and keeps the selection that the
        # account still has.
        first.run("disable")
        first.sync = first.start()
        self.assertEqual(first.sync.state()["status"], "off")
        self.assertFalse(first.store.get(old)["synced"])
        first.store.save(old, {"title": "Edited while off"})
        first.run("enable")
        self.assertTrue(first.store.get(old)["synced"])
        second.run("syncNow")
        self.assertEqual(second.store.get(old)["title"], "Edited while off")

        # A received copy with a pending edit outlives a deletion; its upload
        # wins, as the last accepted upload does for edits.
        first.sync.select(old, False)
        first.run("syncNow")
        second.store.save(old, {"title": "Kept by a pending edit"})
        second.sync._synchronize(second.sync.owner())
        self.assertEqual(second.store.get(old)["title"], "Kept by a pending edit")
        second.store.delete(old)
        second.run("syncNow")

        # Removing a meeting from the account keeps the original on its device.
        self.assertIsNone(second.store.get(old))
        self.assertEqual(first.store.get(old)["title"], "Edited while off")
        self.assertFalse(first.store.get(old)["synced"])

    def test_received_copies_are_visible_only_to_their_account(self):
        first = Device(self, self.service, "user-a")
        meeting_id = first.record("Board prep", "Numbers are final")
        first.run("syncNow")
        second = Device(self, self.service, "user-a")
        local = second.record("Local only", "Stays here", earlier=True)
        self.assertEqual(second.ids(), {local, meeting_id})

        second.account.user = None
        self.assertEqual(second.run()["status"], "signedOut")
        self.assertEqual(second.ids(), {local})
        self.assertIsNone(second.reader.get(meeting_id))

        second.account.user = "user-a"
        self.assertEqual(second.run()["status"], "on")
        self.assertEqual(second.reader.get(meeting_id)["title"], "Board prep")

        # A launch while signed out hides the account that a quit left behind.
        second.account.user = None
        second.sync = second.start()
        self.assertEqual(second.ids(), {local})
        second.account.user = "user-a"
        second.sync = second.start()
        self.assertEqual(second.ids(), {local, meeting_id})

        # This device stops syncing and removes copies it received.
        second.run("disable")
        self.assertEqual(second.sync.state()["status"], "off")
        self.assertEqual(second.ids(), {local})


if __name__ == "__main__":
    unittest.main()
