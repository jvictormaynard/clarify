"""Increment shared counts without creating an event, session or visitor record."""

import json

from django.db import transaction
from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from shared.dictation_counts import (
    COMPLETIONS,
    COUNTERS,
    DESKTOP_MODELS,
    INSTALL_RESULTS,
    LOCAL_GROUPS,
    MAX_BATCH,
)

from .middleware import take_rate
from .models import UsageTotals, UsageMinute


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def _batch(data):
    if not isinstance(data, dict):
        raise ValueError
    # Earlier private builds reported a single successful, untimed result.
    required = {"platform", "model", "activity"}
    if data.keys() not in (required, required | {"counts"}) or not all(
        isinstance(data[k], str) for k in required
    ):
        raise ValueError
    platform, model = data["platform"], data["model"]
    if platform not in ("windows", "macos", "ios") or data["activity"] not in (
        "month",
        "day",
        "repeat",
    ):
        raise ValueError
    if model not in ({"computer", "remote"} if platform == "ios" else DESKTOP_MODELS):
        raise ValueError
    counts = data.get("counts", {"untimed": 1})
    if (
        not isinstance(counts, dict)
        or not counts
        or any(
            k not in COUNTERS or type(v) is not int or v < 1 for k, v in counts.items()
        )
        or sum(counts.values()) > MAX_BATCH
    ):
        raise ValueError
    if any(k in counts for k in INSTALL_RESULTS) and model not in LOCAL_GROUPS:
        raise ValueError
    completed = sum(counts.get(k, 0) for k in COMPLETIONS)
    if not completed and data["activity"] != "repeat":
        raise ValueError
    return {
        "dictations": completed,
        **{k: v for k, v in counts.items() if k != "untimed"},
    }


def increment(request):
    if request.method != "POST":
        return HttpResponse(status=405)
    if request.content_type != "application/json":
        return HttpResponse(status=415)
    if request.META.get("QUERY_STRING") or any(
        request.headers.get(name)
        for name in (
            "Cookie",
            "Authorization",
            "X-Session-Token",
            "Origin",
            "Content-Encoding",
        )
    ):
        return HttpResponse(status=400)
    try:
        length = int(request.headers.get("Content-Length", "0"))
        if not 0 < length <= 320:
            return HttpResponse(status=413)
        body = request.read(321)
        if len(body) != length:
            return HttpResponse(status=400)
        data = json.loads(body.decode("ascii"), object_pairs_hook=_unique_fields)
        counts = _batch(data)
    except (ValueError, RecursionError):
        return HttpResponse(status=400)
    if not take_rate("dictation_metrics", "global", 2400):
        return HttpResponse(status=429)
    now = timezone.now()
    increments = {field: F(field) + count for field, count in counts.items()}
    with transaction.atomic():
        totals, _ = UsageTotals.objects.get_or_create(
            day=now.date(), platform=data["platform"], model=data["model"]
        )
        UsageTotals.objects.filter(pk=totals.pk).update(
            **increments,
            first_today=F("first_today") + int(data["activity"] != "repeat"),
            first_this_month=F("first_this_month") + int(data["activity"] == "month"),
        )
        minute, _ = UsageMinute.objects.get_or_create(
            minute=now.replace(second=0, microsecond=0)
        )
        UsageMinute.objects.filter(pk=minute.pk).update(**increments)
    return HttpResponse(status=204)
