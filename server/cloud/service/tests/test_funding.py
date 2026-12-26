import io
import uuid
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from cloud.service import funding, ledger
from cloud.service.models import FundingEntry, Operation, Treasury, User, WeeklyQuota

from .test_api import client_for


@override_settings(
    CLARIFY_FUNDED_ENABLED=True,
    CLARIFY_GROQ_KEY="test-only",
    CLARIFY_MONTHLY_BUDGET_USD="10",
)
class FundingContractTests(TestCase):
    def setUp(self):
        self.user, self.client = client_for("funding@example.test")

    def test_an_environment_cap_is_not_received_cash(self):
        usage = ledger.usage(self.user)
        self.assertFalse(usage["hosted_available"])
        self.assertEqual(usage["allocation_status"], "unfunded")

    def test_usage_contains_only_weekly_percent_contract(self):
        usage = ledger.usage(self.user)
        self.assertEqual(
            set(usage),
            {
                "schema_version",
                "period_start",
                "reset_at",
                "used_percent",
                "remaining_percent",
                "reserved_percent",
                "allocation_status",
                "hosted_available",
            },
        )
        self.assertEqual(usage["schema_version"], 2)
        self.assertEqual(usage["used_percent"], 0)
        self.assertEqual(usage["remaining_percent"], 0)
        self.assertEqual(usage["reserved_percent"], 0)


NOW = datetime(2026, 10, 26, tzinfo=dt_timezone.utc)


@override_settings(
    CLARIFY_FUNDED_ENABLED=True,
    CLARIFY_GROQ_KEY="test-only",
    CLARIFY_MONTHLY_BUDGET_USD="100",
)
class FundingTests(TestCase):
    def setUp(self):
        self.clock = patch("django.utils.timezone.now", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def contribute(self, amount="10", *, reference="receipt", at=NOW):
        return funding.record_contribution(
            amount_usd=Decimal(amount), reference=reference, occurred_at=at
        )

    def test_only_confirmed_cash_is_recorded_once_without_publishing_private_reference(
        self,
    ):
        entry, created = self.contribute(reference="private-payer@example.test")
        self.assertTrue(created)
        again, created = self.contribute(reference="private-payer@example.test")
        self.assertFalse(created)
        self.assertEqual(again.pk, entry.pk)
        with self.assertRaises(ValueError):
            self.contribute("11", reference="private-payer@example.test")
        summary = funding.public_summary()
        self.assertEqual(summary["received_usd"], "10.000000000")
        self.assertEqual(summary["allocated_usd"], "0.000000000")
        self.assertNotIn("private-payer", str(summary))
        self.assertEqual(summary["movements"][0]["label"], "Contribution")
        self.assertEqual(FundingEntry.objects.count(), 1)

    def test_maintenance_leaves_reviewed_cash_available_after_processing_retirement(
        self,
    ):
        from cloud.service.maintenance import maintain
        from cloud.service.models import FundingPeriod

        receipt, _ = funding.record_contribution(
            amount_usd=Decimal("100"),
            reference="previously-reviewed",
            occurred_at=NOW - timedelta(days=45),
        )
        FundingEntry.objects.filter(pk=receipt.pk).update(
            processing_ready_at=NOW - timedelta(days=42)
        )
        maintain()
        maintain()
        self.assertFalse(FundingPeriod.objects.exists())
        self.assertFalse(WeeklyQuota.objects.exists())
        funding.record_operating(
            kind="expense",
            amount_usd=Decimal("90"),
            reference="hosting",
            occurred_at=NOW,
        )
        self.assertEqual(funding.public_summary()["available_usd"], "10.000000000")

    def test_operating_release_and_payment_do_not_charge_processing_twice(self):
        self.contribute()
        reserve = dict(
            kind="reserve",
            amount_usd=Decimal("4"),
            reference="hosting",
            occurred_at=NOW,
        )
        funding.record_operating(**reserve)
        funding.record_operating(**reserve)
        funding.record_operating(
            kind="expense",
            amount_usd=Decimal("2"),
            reference="paid",
            occurred_at=NOW,
        )
        release = dict(
            kind="release",
            amount_usd=Decimal("1"),
            reference="unused",
            occurred_at=NOW,
        )
        funding.record_operating(**release)
        funding.record_operating(**release)
        summary = funding.public_summary()
        self.assertEqual(summary["operating_spent_usd"], "2.000000000")
        self.assertEqual(summary["operating_reserved_usd"], "1.000000000")
        self.assertEqual(summary["available_usd"], "7.000000000")
        with self.assertRaises(ValueError):
            funding.record_operating(
                kind="reserve",
                amount_usd=Decimal("8"),
                reference="extra",
                occurred_at=NOW,
            )

    def test_monday_boundary_is_utc_even_across_month_and_timezone(self):
        now = datetime(2026, 11, 2, 2, tzinfo=dt_timezone(timedelta(hours=2)))
        start, reset = funding.week_bounds(now)
        self.assertEqual(start.isoformat(), "2026-11-02T00:00:00+00:00")
        self.assertEqual(reset.isoformat(), "2026-11-09T00:00:00+00:00")

    def test_manual_finance_command_is_idempotent_and_releases_unspent_provision(self):
        out = io.StringIO()
        args = [
            "contribution",
            "10",
            "--reference",
            "cli-receipt",
            "--occurred-at",
            NOW.isoformat(),
        ]
        call_command("record_finance", *args, stdout=out)
        call_command("record_finance", *args, stdout=out)
        self.assertIn("Already recorded", out.getvalue())
        funding.record_operating(
            kind="reserve",
            amount_usd=Decimal("2"),
            reference="cli-reserve",
            occurred_at=NOW,
        )
        funding.record_operating(
            kind="release",
            amount_usd=Decimal("1"),
            reference="cli-release",
            occurred_at=NOW,
        )
        self.assertEqual(
            funding.public_summary()["operating_reserved_usd"], "1.000000000"
        )


class FundingMigrationTests(TransactionTestCase):
    def test_cost_review_upgrade_preserves_net_cash_and_requires_confirmation(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("service")
        previous = [("service", "0005_public_finance_snapshot")]
        try:
            executor.migrate(previous)
            apps = executor.loader.project_state(previous).apps
            Entry = apps.get_model("service", "FundingEntry")
            for reference, at in (("old", NOW - timedelta(days=40)), ("new", NOW)):
                Entry.objects.create(
                    kind="contribution",
                    amount_usd=Decimal("10"),
                    source="manual",
                    reference=reference,
                    occurred_at=at,
                    release_until=at + timedelta(days=31),
                )
            for kind, amount, consumed in (
                ("expense", "4", "0"),
                ("reserve", "4", "0"),
                ("expense", "1", "1"),
                ("release", "1", "0"),
            ):
                Entry.objects.create(
                    kind="operating_" + kind,
                    amount_usd=Decimal(amount),
                    source="manual",
                    reference=kind + amount,
                    occurred_at=NOW,
                    reserve_consumed_usd=Decimal(consumed),
                )
            apps.get_model("service", "Treasury").objects.create(
                pk=1, processing_spent=Decimal("2")
            )
            MigrationExecutor(connection).migrate(latest)
            receipts = FundingEntry.objects.filter(kind="contribution").order_by(
                "occurred_at"
            )
            self.assertEqual(
                list(receipts.values_list("processing_basis_usd", flat=True)),
                [Decimal("3"), Decimal("10")],
            )
            self.assertFalse(receipts.exclude(processing_ready_at=None).exists())
            self.assertEqual(Treasury.objects.get().processing_spent, Decimal("2"))
        finally:
            MigrationExecutor(connection).migrate(latest)

    def test_upgrade_preserves_historical_costs_and_uncertain_inflight_charges(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("service")
        previous = [("service", "0003_snippetlibrary")]
        try:
            executor.migrate(previous)
            apps = executor.loader.project_state(previous).apps
            old_user = apps.get_model("service", "User").objects.create(
                email="historical@example.test", last_login=timezone.now()
            )
            old_budget = apps.get_model("service", "Budget")
            old_budget.objects.create(
                month="2026-09-01", spent=Decimal("1.25"), reserved=Decimal("0.02")
            )
            old_budget.objects.create(month="1970-01-01", spent=Decimal("999"))
            apps.get_model("service", "Operation").objects.create(
                user=old_user,
                operation_id=uuid.uuid4(),
                month="2026-09-01",
                fingerprint="old",
                audio_ms=1000,
                reserved_cost=Decimal("0.02"),
                lease_until=timezone.now() - timedelta(days=1),
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            treasury = Treasury.objects.get()
            self.assertEqual(treasury.processing_spent, Decimal("1.25"))
            self.assertEqual(treasury.processing_reserved, Decimal("0.02"))
            self.assertEqual(funding.public_summary()["received_usd"], "0.000000000")
            historical = [
                entry
                for entry in funding.public_summary()["movements"]
                if entry["kind"] == "historical_processing_cost"
            ]
            self.assertEqual(len(historical), 1)
            self.assertIsNone(historical[0]["occurred_at"])
            self.assertEqual(historical[0]["amount_usd"], "1.250000000")
            self.assertIsNotNone(User.objects.get(pk=old_user.pk).hosted_requested_at)
            ledger.expire_leases()
            ledger.expire_leases()
            treasury.refresh_from_db()
            self.assertEqual(treasury.processing_spent, Decimal("1.27"))
            self.assertEqual(treasury.processing_reserved, 0)
            Operation.objects.all().delete()
            self.assertEqual(
                funding.public_summary()["processing_spent_usd"], "1.270000000"
            )
        finally:
            MigrationExecutor(connection).migrate(latest)
