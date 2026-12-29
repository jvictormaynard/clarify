import json

from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.db.models.functions import TruncMonth

from shared.dictation_counts import COUNTERS
from cloud.service.models import UsageTotals


class Command(BaseCommand):
    help = "Report opt-in dictations and estimated active installations in UTC."

    def handle(self, *args, **options):
        totals = UsageTotals.objects

        def period(rows, key, counter):
            return list(
                rows.values(key, "platform")
                .annotate(
                    dictations=Sum("dictations"), active_installations=Sum(counter)
                )
                .order_by(key, "platform")
            )

        return json.dumps(
            {
                "days": period(totals, "day", "first_today"),
                "months": period(
                    totals.annotate(month=TruncMonth("day")),
                    "month",
                    "first_this_month",
                ),
                "models": list(
                    totals.values("platform", "model")
                    .annotate(
                        dictations=Sum("dictations"),
                        **{k: Sum(k) for k in COUNTERS if k != "untimed"},
                    )
                    .order_by("-dictations", "platform", "model")
                ),
            },
            default=str,
        )
