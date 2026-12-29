"""Small bounded cleanup, invoked by the API worker and a manual command."""

from datetime import timedelta

from django.contrib.sessions.models import Session
from django.utils import timezone

from .ledger import expire_leases
from .models import Operation, RateBucket, UsageMinute, UsageTotals


def maintain():
    from .social import expire_attempts

    expire_attempts()
    expire_leases()
    now = timezone.now()
    Operation.objects.filter(result_expires_at__lt=now).exclude(result={}).update(
        result={}
    )
    # Keep idempotency and accounting metadata, without text, for 31 days.
    Operation.objects.exclude(state="running").filter(
        created_at__lt=now - timedelta(days=31)
    ).delete()
    RateBucket.objects.filter(expires_at__lt=now).delete()
    # Keep the current UTC month and two complete months for monthly totals.
    first = now.date().replace(day=1)
    for _ in range(2):
        first = (first - timedelta(days=1)).replace(day=1)
    UsageTotals.objects.filter(day__lt=first).delete()
    UsageMinute.objects.filter(minute__lt=now - timedelta(minutes=30)).delete()
    Session.objects.filter(expire_date__lt=now).delete()
