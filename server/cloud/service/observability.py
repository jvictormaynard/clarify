"""Closed one-minute UTC buckets, combined across platforms and models."""

from datetime import timedelta

from django.db.models import Sum
from shared.dictation_counts import LATENCIES

from .models import UsageMinute


def quality_rates(now):
    now = now.replace(second=0, microsecond=0)
    rows = UsageMinute.objects.filter(
        minute__gte=now - timedelta(minutes=15), minute__lt=now
    )
    keys = (
        *LATENCIES,
        "dictations",
        "failed",
        "installed",
        "install_failed",
    )
    counts = rows.aggregate(**{key: Sum(key, default=0) for key in keys})
    values = {}
    timed = sum(counts[key] for key in LATENCIES)
    attempts = counts["dictations"] + counts["failed"]
    installs = counts["installed"] + counts["install_failed"]
    if timed >= 20:
        values["dictation.slow_pct"] = 100 * (counts["lt10"] + counts["ge10"]) / timed
    if attempts >= 20:
        values["dictation.failure_pct"] = 100 * counts["failed"] / attempts
    if installs >= 10:
        values["install.failure_pct"] = 100 * counts["install_failed"] / installs
    return values
