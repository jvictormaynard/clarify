import base64
import json
import os
import uuid
import zlib
from unittest import mock

from django.apps import apps
from django.test import TestCase

from .test_api import client_for


def document(size=64, **values):
    # Level 0 keeps random padding near its stored size for budget tests.
    raw = json.dumps({"v": 1, "pad": os.urandom(size).hex()[:size], **values})
    return base64.b64encode(
        zlib.compress(raw.encode(), 0 if size > 1000 else 6)
    ).decode()


def record(record_id=None, size=64):
    return {"id": record_id or str(uuid.uuid4()), "document": document(size)}


class MeetingSyncTests(TestCase):
    def setUp(self):
        self.a, self.ca = client_for("meeting-a@example.test")
        self.b, self.cb = client_for("meeting-b@example.test")

    def sync(self, *, client=None, generation=0, cursor=0, upserts=(), deletes=()):
        body = {
            "generation": generation,
            "cursor": cursor,
            "upserts": list(upserts),
            "deletes": list(deletes),
        }
        return (client or self.ca).post("/v1/meetings/sync", body, format="json")

    def ok(self, **kwargs):
        response = self.sync(**kwargs)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response["Cache-Control"], "no-store")
        return response.json()

    def drain(self, cursor=0, client=None):
        entries, deleted, result = [], [], {"cursor": cursor, "hasMore": True}
        while result["hasMore"]:
            result = self.ok(cursor=result["cursor"], client=client)
            entries.extend(result["entries"])
            deleted.extend(result["deleted"])
        return entries, deleted, result["cursor"]

    def test_paging_never_skips_and_identical_echo_allocates_no_revision(self):
        records = [record() for _ in range(45)]
        for start in range(0, 45, 20):
            self.ok(upserts=records[start : start + 20])
        first = self.ok()
        self.assertEqual(len(first["entries"]), 20)
        self.assertTrue(first["hasMore"])
        # Another device deletes a seen record, adds one, and echoes one.
        late = record()
        self.ok(upserts=[late, records[1]], deletes=[records[0]["id"]])
        entries, deleted, cursor = self.drain(first["cursor"])
        seen = {item["id"] for item in first["entries"] + entries}
        self.assertEqual(seen, {item["id"] for item in records + [late]})
        self.assertEqual(deleted, [records[0]["id"]])
        self.assertEqual(cursor, 47)
        self.assertEqual(self.ok(cursor=cursor)["cursor"], cursor)
        self.assertEqual(self.sync(cursor=48).status_code, 400)

    def test_tombstone_unknown_delete_and_revive(self):
        item = record()
        created = self.ok(upserts=[item])
        self.assertEqual(created["entries"], [item])
        removed = self.ok(cursor=created["cursor"], deletes=[item["id"]])
        self.assertEqual((removed["entries"], removed["deleted"]), ([], [item["id"]]))
        model = apps.get_model("service", "MeetingRecord")
        self.assertIsNone(model.objects.get(record_id=item["id"]).document)
        # Repeated deletes and records that were never uploaded change nothing.
        self.assertEqual(
            self.ok(cursor=removed["cursor"], deletes=[item["id"], str(uuid.uuid4())]),
            {
                "generation": 0,
                "cursor": removed["cursor"],
                "hasMore": False,
                "entries": [],
                "deleted": [],
            },
        )
        revived = record(item["id"])
        result = self.ok(cursor=removed["cursor"], upserts=[revived])
        self.assertEqual(result["entries"], [revived])

    def test_page_stays_within_byte_budget_with_maximum_records(self):
        large = [record(size=300000) for _ in range(3)]
        for item in large:
            self.ok(upserts=[item])
        response = self.sync()
        self.assertLessEqual(len(response.content), 480 * 1024)
        page = response.json()
        self.assertEqual(
            (page["entries"], page["cursor"], page["hasMore"]), ([large[0]], 1, True)
        )
        self.assertEqual(self.drain()[0], large)

    def test_strict_validation_rejects_without_partial_save(self):
        valid = record()
        packed = lambda raw: base64.b64encode(zlib.compress(raw)).decode()  # noqa: E731
        invalid_records = [
            {**valid, "extra": 1},
            {"id": valid["id"]},
            {**valid, "id": valid["id"].upper()},
            {**valid, "document": valid["document"][:-4]},
            {**valid, "document": " " + valid["document"]},
            {**valid, "document": 1},
            {**valid, "document": base64.b64encode(b"not zlib").decode()},
            {**valid, "document": packed(b'{"v": 2}')},
            {**valid, "document": packed(b"[1]")},
            {**valid, "document": packed(b"\xff")},
            {**valid, "document": packed(b" " * (16 * 1024 * 1024 + 1))},
            {**valid, "document": packed(b'{"v": 1}') + "AAAA"},
            {
                **valid,
                "document": packed(
                    b'{"v":1,"x":' + b"[" * 200000 + b"]" * 200000 + b"}"
                ),
            },
        ]
        for invalid in invalid_records:
            with self.subTest(record=repr(invalid)[:80]):
                response = self.sync(upserts=[record(), invalid])
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"code": "invalid_request"})
        same = str(uuid.uuid4())
        for invalid in (
            {"cursor": True},
            {"cursor": -1},
            {"generation": "0"},
            {"generation": None, "cursor": 1},
            {"upserts": [record() for _ in range(21)]},
            {"deletes": [str(uuid.uuid4()) for _ in range(101)]},
            {"deletes": ["not-a-uuid"]},
            {"upserts": [record(same), record(same)]},
            {"upserts": [record(same)], "deletes": [same]},
            {"extra": []},
        ):
            with self.subTest(request=repr(invalid)[:80]):
                body = {
                    "generation": 0,
                    "cursor": 0,
                    "upserts": [],
                    "deletes": [],
                    **invalid,
                }
                response = self.ca.post("/v1/meetings/sync", body, format="json")
                self.assertEqual(response.status_code, 400)
        # Inside the HTTP limit but above the sync request budget.
        response = self.sync(upserts=[record(size=190000), record(size=190000)])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(apps.get_model("service", "MeetingRecord").objects.exists())

    def test_capacity_counts_live_records_and_rolls_back(self):
        from cloud.service import meeting_sync

        kept, removed = record(), record()
        first = self.ok(upserts=[kept, removed])
        with mock.patch.object(meeting_sync, "MAX_ACCOUNT_IDS", 2):
            response = self.sync(upserts=[record(), record()], deletes=[removed["id"]])
            self.assertEqual(response.status_code, 507)
            self.assertEqual(response.json(), {"code": "meeting_sync_full"})
            self.assertEqual(self.ok(), first)
            # Deleting a meeting frees its place; tombstones do not count.
            self.ok(cursor=first["cursor"], deletes=[removed["id"]])
            self.ok(cursor=first["cursor"], upserts=[record()])
            self.assertEqual(self.sync(upserts=[record()]).status_code, 507)

    def test_delete_all_erases_and_rejects_older_devices(self):
        from cloud.service import meeting_sync

        items = [record(), record()]
        self.ok(upserts=items)
        for body in (
            {},
            {"confirm": 1},
            {"confirm": "true"},
            {"confirm": True, "x": 1},
        ):
            with self.subTest(body=body):
                response = self.ca.delete("/v1/meetings/sync", body, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"code": "confirmation_required"})
        response = self.ca.delete("/v1/meetings/sync", {"confirm": True}, format="json")
        self.assertEqual(response.status_code, 204)
        model = apps.get_model("service", "MeetingRecord")
        self.assertFalse(model.objects.filter(user=self.a).exists())
        # A device with a pending upload from before cannot restore the data.
        response = self.sync(upserts=[items[0]])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"code": "meeting_sync_reset"})
        self.assertFalse(model.objects.filter(user=self.a).exists())
        # A device that turns sync on again adopts the new generation.
        fresh = self.ok(generation=None, upserts=[record()])
        self.assertEqual((fresh["generation"], fresh["cursor"]), (1, 1))
        self.assertEqual(self.sync(generation=None, cursor=1).status_code, 400)
        # Tombstones have a separate bound.
        with mock.patch.object(meeting_sync, "MAX_ACCOUNT_ROWS", 2):
            gone = record()
            self.ok(generation=1, upserts=[gone], deletes=[])
            self.ok(generation=1, deletes=[gone["id"]])
            self.assertEqual(
                self.sync(generation=1, upserts=[record()]).status_code, 507
            )

    def test_accounts_are_isolated_and_account_deletion_cascades(self):
        item, other = record(), record()
        self.ok(upserts=[item])
        self.assertEqual(self.ok(client=self.cb)["entries"], [])
        self.ok(client=self.cb, upserts=[other], deletes=[item["id"]])
        self.assertEqual(self.ok()["entries"], [item])
        response = self.ca.delete("/v1/account", {"confirm": True}, format="json")
        self.assertEqual(response.status_code, 204, response.content)
        for name in ("MeetingSyncState", "MeetingRecord"):
            model = apps.get_model("service", name)
            self.assertFalse(model.objects.filter(user_id=self.a.pk).exists())
        self.assertEqual(self.ok(client=self.cb)["entries"], [other])
