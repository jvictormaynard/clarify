"""Account meeting sync. No provider, audio or credential access.

The desktop sends each meeting as zlib-compressed JSON in base64. The service
checks the document before it stores it. Do not log or echo meeting content.
"""

import base64
import binascii
import json
import uuid
import zlib

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Sum
from rest_framework import exceptions
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .api import ServiceView
from .models import MeetingRecord, MeetingSyncState

MAX_UPSERTS = 20
MAX_DELETES = 100
MAX_PAGE = 20
MAX_JSON_BYTES = 480 * 1024
MAX_COMPRESSED = 327680
MAX_DOCUMENT = 16 * 1024 * 1024
MAX_ACCOUNT_BYTES = 200 * 1024 * 1024
MAX_ACCOUNT_IDS = 20000
# Tombstones tell stale devices about deletions. Bound them separately so a
# loop of uploads and deletions cannot grow an account without limit.
MAX_ACCOUNT_ROWS = 100000
_INVALID = (
    KeyError,
    TypeError,
    ValueError,
    UnicodeError,
    OverflowError,
    binascii.Error,
    zlib.error,
    RecursionError,
)


class Capacity(Exception):
    pass


class Reset(Exception):
    pass


def _render(value):
    return JSONRenderer().render(value)


def _uuid(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError()
    return value


def _document(value):
    """Accept one canonical, bounded meeting document of a known version."""
    if not isinstance(value, str) or not value.isascii():
        raise ValueError()
    compressed = base64.b64decode(value, validate=True)
    if base64.b64encode(compressed).decode() != value:
        raise ValueError()
    if not 0 < len(compressed) <= MAX_COMPRESSED:
        raise ValueError()
    inflater = zlib.decompressobj()
    raw = inflater.decompress(compressed, MAX_DOCUMENT)
    if inflater.unconsumed_tail or not inflater.eof or inflater.unused_data:
        raise ValueError()
    document = json.loads(raw.decode("utf-8"))
    if not isinstance(document, dict) or document.get("v") != 1:
        raise ValueError()
    return value


def _lock_owner(user):
    # Account deletion takes this parent lock before collecting children.
    # Do not insert rows for an account that is being or has been deleted.
    if (
        not get_user_model()
        .objects.select_for_update()
        .filter(pk=user.pk, is_active=True)
        .exists()
    ):
        raise exceptions.PermissionDenied()


def validate(payload):
    if not isinstance(payload, dict) or set(payload) != {
        "generation",
        "cursor",
        "upserts",
        "deletes",
    }:
        raise ValueError()
    generation, cursor, upserts, deletes = (
        payload[k] for k in ("generation", "cursor", "upserts", "deletes")
    )
    if type(cursor) is not int or not 0 <= cursor <= 2**63 - 1:
        raise ValueError()
    # A device that has not synced yet sends null and adopts the generation.
    if generation is not None and (
        type(generation) is not int or not 0 <= generation <= 2**63 - 1
    ):
        raise ValueError()
    if generation is None and cursor:
        raise ValueError()
    if not isinstance(upserts, list) or len(upserts) > MAX_UPSERTS:
        raise ValueError()
    if not isinstance(deletes, list) or len(deletes) > MAX_DELETES:
        raise ValueError()
    if len(_render(payload)) > MAX_JSON_BYTES:
        raise ValueError()
    items = []
    for item in upserts:
        if not isinstance(item, dict) or set(item) != {"id", "document"}:
            raise ValueError()
        items.append({"id": _uuid(item["id"]), "document": _document(item["document"])})
    deletes = [_uuid(value) for value in deletes]
    upsert_ids = {item["id"] for item in items}
    if (
        len(upsert_ids) != len(items)
        or len(set(deletes)) != len(deletes)
        or upsert_ids.intersection(deletes)
    ):
        raise ValueError()
    return generation, cursor, items, deletes


def synchronize(user, payload):
    # Validate before the transaction. Never log or echo invalid content.
    try:
        generation, cursor, upserts, deletes = validate(payload)
    except _INVALID:
        raise exceptions.ValidationError() from None
    with transaction.atomic():
        _lock_owner(user)
        state, _ = MeetingSyncState.objects.get_or_create(user=user)
        # After Delete synced data, a device with older pending uploads must
        # not restore the deleted meetings.
        if generation is not None and generation != state.generation:
            raise Reset()
        if cursor > state.revision:
            raise exceptions.ValidationError()
        ids = [item["id"] for item in upserts] + deletes
        existing = {
            str(row.record_id): row
            for row in MeetingRecord.objects.filter(user=user, record_id__in=ids)
        }
        grew = False
        for item in upserts:
            row = existing.get(item["id"])
            if row is not None and row.document == item["document"]:
                continue  # An identical retry does not allocate a revision.
            state.revision += 1
            size = len(item["document"])
            if row is None:
                MeetingRecord.objects.create(
                    user=user,
                    record_id=item["id"],
                    revision=state.revision,
                    document=item["document"],
                    byte_size=size,
                )
            else:
                row.document, row.revision, row.byte_size = (
                    item["document"],
                    state.revision,
                    size,
                )
                row.save(update_fields=["document", "revision", "byte_size"])
            grew = True
        for record_id in deletes:
            row = existing.get(record_id)
            # A record that was never uploaded has no copies to remove.
            if row is not None and row.document is not None:
                state.revision += 1
                row.document, row.revision, row.byte_size = None, state.revision, 0
                row.save(update_fields=["document", "revision", "byte_size"])
        if grew:
            # Tombstones do not count against the live limit, so removing
            # meetings always frees space. A separate row limit bounds them.
            rows = MeetingRecord.objects.filter(user=user)
            totals = rows.filter(document__isnull=False).aggregate(
                size=Sum("byte_size"), count=Count("pk")
            )
            if (
                (totals["size"] or 0) > MAX_ACCOUNT_BYTES
                or totals["count"] > MAX_ACCOUNT_IDS
                or rows.count() > MAX_ACCOUNT_ROWS
            ):
                raise Capacity()  # Roll back the whole batch.
        state.save(update_fields=["revision"])
        rows = list(
            MeetingRecord.objects.filter(user=user, revision__gt=cursor).order_by(
                "revision"
            )[: MAX_PAGE + 1]
        )
    result = {
        "generation": state.generation,
        "cursor": cursor,
        "hasMore": False,
        "entries": [],
        "deleted": [],
    }
    # Upper bound of the rendered page: the largest cursor plus one separator
    # per item. One valid maximum-sized entry always fits the budget.
    used = len(
        _render(
            {**result, "generation": 2**63 - 1, "cursor": 2**63 - 1, "hasMore": True}
        )
    )
    consumed = 0
    for row in rows[:MAX_PAGE]:
        record_id = str(row.record_id)
        item = (
            {"id": record_id, "document": row.document}
            if row.document is not None
            else None
        )
        size = len(_render(item if item is not None else record_id)) + 1
        if used + size > MAX_JSON_BYTES:
            break  # Never advance the cursor over an unreturned row.
        used += size
        if item is not None:
            result["entries"].append(item)
        else:
            result["deleted"].append(record_id)
        result["cursor"] = row.revision
        consumed += 1
    result["hasMore"] = consumed < len(rows)
    return result


def delete_all(user):
    """Erase every synced meeting and start a new generation.

    Devices that synced the old generation receive 409 meeting_sync_reset,
    remove their received copies and turn sync off.
    """
    with transaction.atomic():
        _lock_owner(user)
        state, _ = MeetingSyncState.objects.get_or_create(user=user)
        MeetingRecord.objects.filter(user=user).delete()
        state.generation += 1
        state.revision = 0
        state.save(update_fields=["generation", "revision"])


class MeetingSyncView(ServiceView):
    def post(self, request):
        try:
            return Response(synchronize(request.user, request.data))
        except Capacity:
            return Response({"code": "meeting_sync_full"}, status=507)
        except Reset:
            return Response({"code": "meeting_sync_reset"}, status=409)

    def delete(self, request):
        data = request.data
        if not (
            isinstance(data, dict)
            and set(data) == {"confirm"}
            and data["confirm"] is True
        ):
            return Response({"code": "confirmation_required"}, status=400)
        delete_all(request.user)
        return Response(status=204)
