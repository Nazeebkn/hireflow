from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone

from company_app.models import Company
from subscription_app.models import (
    Payment,
    PaymentOrderCreationRecovery,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionInvoice,
    SubscriptionInvoiceNumberCounter,
    SubscriptionPlan,
    SubscriptionRenewal,
    SubscriptionUpgrade,
    SubscriptionUpgradeRecovery,
)
from subscription_app.repositories.payment.subscription_invoice_repository import (
    SubscriptionInvoiceRepository,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceIssuanceError,
    SubscriptionInvoiceService,
)
from users.models import User


_UNSET = object()


class SubscriptionInvoiceServiceTests(TransactionTestCase):
    reset_sequences = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        existing_tables = set(connection.introspection.table_names())
        cls.created_invoice_tables = []
        for model in (
            SubscriptionInvoiceNumberCounter,
            SubscriptionInvoice,
        ):
            if model._meta.db_table not in existing_tables:
                with connection.schema_editor() as schema_editor:
                    schema_editor.create_model(model)
                cls.created_invoice_tables.append(model)
                existing_tables.add(model._meta.db_table)

    @classmethod
    def tearDownClass(cls):
        for model in reversed(cls.created_invoice_tables):
            with connection.schema_editor() as schema_editor:
                schema_editor.delete_model(model)
        super().tearDownClass()

    def setUp(self):
        self.company = self.create_company("Invoice Test Company")
        self.other_company = self.create_company("Other Invoice Company")
        self.starter = self.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "100.00",
        )
        self.growth = self.create_plan(
            SubscriptionPlan.PlanType.GROWTH,
            "250.00",
        )
        self.business = self.create_plan(
            SubscriptionPlan.PlanType.BUSINESS,
            "500.00",
        )
        self.subscription = self.create_subscription(
            self.company,
            self.starter,
        )

    def create_company(self, name):
        user = User.objects.create_user(
            email=f"{uuid4().hex}@example.com",
            role=User.UserRole.COMPANY,
        )
        return Company.objects.create(
            user=user,
            company_name=name,
            industry="Technology",
            company_size="1-10",
            description="Invoice service test company",
            contact_person="Billing Contact",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )

    @staticmethod
    def create_plan(name, price):
        return SubscriptionPlan.objects.create(
            name=name,
            price=price,
            active_job_limit=2,
            monthly_publication_limit=3,
            monthly_ai_credit_allowance=4,
        )

    @staticmethod
    def create_subscription(company, plan):
        return Subscription.objects.create(
            company=company,
            plan=plan,
            plan_name=plan.name,
            plan_price=plan.price,
            plan_currency=plan.currency,
            billing_interval=plan.billing_interval,
            active_job_limit=plan.active_job_limit,
            monthly_publication_limit=plan.monthly_publication_limit,
            monthly_ai_credit_allowance=plan.monthly_ai_credit_allowance,
            start_date=timezone.now() - timedelta(days=1),
            end_date=timezone.now() + timedelta(days=29),
            status=Subscription.SubscriptionStatus.ACTIVE,
        )

    def create_payment(
        self,
        payment_type=Payment.PaymentType.SUBSCRIPTION,
        status=Payment.PaymentStatus.SUCCESS,
        company=None,
        subscription=None,
        amount=None,
        currency=None,
        paid_at=None,
        subscription_transaction_kind=_UNSET,
        subscription_plan_name_snapshot=_UNSET,
        subscription_billing_interval_snapshot=_UNSET,
    ):
        subscription = (
            self.subscription if subscription is None else subscription
        )
        company = company or self.company
        payment_snapshot_fields = {}
        if payment_type == Payment.PaymentType.SUBSCRIPTION:
            payment_snapshot_fields = {
                "subscription_transaction_kind": (
                    Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION
                    if subscription_transaction_kind is _UNSET
                    else subscription_transaction_kind
                ),
                "subscription_plan_name_snapshot": (
                    subscription.plan_name
                    if subscription_plan_name_snapshot is _UNSET
                    else subscription_plan_name_snapshot
                ),
                "subscription_billing_interval_snapshot": (
                    subscription.billing_interval
                    if subscription_billing_interval_snapshot is _UNSET
                    else subscription_billing_interval_snapshot
                ),
            }
        return Payment.objects.create(
            company=company,
            subscription=subscription,
            subscription_version=(
                subscription.selection_version
                if subscription is not None
                else None
            ),
            payment_type=payment_type,
            amount=amount or (
                subscription.plan_price
                if subscription is not None
                else Decimal("10.00")
            ),
            currency=currency or (
                subscription.plan_currency
                if subscription is not None
                else "INR"
            ),
            status=status,
            razorpay_order_id=(
                f"order_{uuid4().hex}"
                if status == Payment.PaymentStatus.SUCCESS
                else None
            ),
            razorpay_payment_id=(
                f"pay_{uuid4().hex}"
                if status == Payment.PaymentStatus.SUCCESS
                else None
            ),
            paid_at=timezone.now() if paid_at is None else paid_at,
            **payment_snapshot_fields,
        )

    def create_applied_renewal(self, payment, subscription=None):
        subscription = subscription or self.subscription
        period_start = timezone.now() - timedelta(days=30)
        period_end = period_start + timedelta(days=30)
        return SubscriptionRenewal.objects.create(
            payment=payment,
            subscription=subscription,
            period_start=period_start,
            period_end=period_end,
            applied_at=period_end,
        )

    def create_upgrade_payment(
        self,
        status=SubscriptionUpgrade.UpgradeStatus.APPLIED,
    ):
        payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
            amount=Decimal("75.00"),
        )
        now = timezone.now()
        SubscriptionUpgrade.objects.create(
            subscription=self.subscription,
            source_plan=self.starter,
            target_plan=self.growth,
            payment=payment,
            source_subscription_version=self.subscription.selection_version,
            source_plan_name=self.starter.name,
            source_plan_price=self.starter.price,
            source_plan_currency=self.starter.currency,
            source_billing_interval=self.starter.billing_interval,
            source_start_date=now - timedelta(days=30),
            source_end_date=now + timedelta(days=30),
            target_plan_name=self.growth.name,
            target_plan_price=self.growth.price,
            target_plan_currency=self.growth.currency,
            target_billing_interval=self.growth.billing_interval,
            target_active_job_limit=self.growth.active_job_limit,
            target_monthly_publication_limit=(
                self.growth.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                self.growth.monthly_ai_credit_allowance
            ),
            unused_value_credit=Decimal("25.00"),
            upgrade_amount=payment.amount,
            status=status,
            quoted_at=now,
        )
        return payment

    def create_downgrade_payment(
        self,
        status=SubscriptionDowngrade.DowngradeStatus.APPLIED,
    ):
        subscription = self.create_subscription(
            self.other_company,
            self.business,
        )
        payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            company=self.other_company,
            subscription=subscription,
            amount=self.growth.price,
            currency=self.growth.currency,
        )
        SubscriptionDowngrade.objects.create(
            payment=payment,
            subscription=subscription,
            source_plan=self.business,
            target_plan=self.growth,
            source_subscription_version=subscription.selection_version,
            source_plan_name=self.business.name,
            source_plan_price=self.business.price,
            source_plan_currency=self.business.currency,
            source_billing_interval=self.business.billing_interval,
            target_plan_name=self.growth.name,
            target_plan_price=self.growth.price,
            target_plan_currency=self.growth.currency,
            target_billing_interval=self.growth.billing_interval,
            target_active_job_limit=self.growth.active_job_limit,
            target_monthly_publication_limit=(
                self.growth.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                self.growth.monthly_ai_credit_allowance
            ),
            effective_at=timezone.now() + timedelta(days=30),
            status=status,
        )
        return payment

    def test_creates_subscription_invoice_from_payment_and_company_snapshots(
        self,
    ):
        payment = self.create_payment(
            subscription_plan_name_snapshot=(
                SubscriptionPlan.PlanType.GROWTH
            ),
            subscription_billing_interval_snapshot=(
                SubscriptionPlan.BillingInterval.YEARLY
            ),
        )

        invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(invoice.payment_id, payment.pk)
        self.assertEqual(invoice.company_id, payment.company_id)
        self.assertEqual(invoice.payment_type_snapshot, payment.payment_type)
        self.assertEqual(invoice.amount_snapshot, Decimal(payment.amount))
        self.assertEqual(invoice.currency_snapshot, payment.currency)
        self.assertEqual(invoice.payment_date_snapshot, payment.paid_at)
        self.assertEqual(
            invoice.company_name_snapshot,
            self.company.company_name,
        )
        self.assertEqual(
            invoice.contact_person_snapshot,
            self.company.contact_person,
        )
        self.assertEqual(invoice.address_snapshot, self.company.address)
        self.assertEqual(
            invoice.razorpay_order_id_snapshot,
            payment.razorpay_order_id,
        )
        self.assertEqual(
            invoice.razorpay_payment_id_snapshot,
            payment.razorpay_payment_id,
        )
        self.assertEqual(
            invoice.transaction_description_snapshot,
            "New subscription: GROWTH (YEARLY)",
        )
        self.assertRegex(invoice.invoice_number, r"^HF-INV-\d{4}-\d{6}$")

    def test_creates_renewal_invoice_from_payment_snapshots(self):
        payment = self.create_payment(
            subscription_transaction_kind=(
                Payment.SubscriptionTransactionKind.RENEWAL
            ),
            subscription_plan_name_snapshot=(
                SubscriptionPlan.PlanType.GROWTH
            ),
            subscription_billing_interval_snapshot=(
                SubscriptionPlan.BillingInterval.YEARLY
            ),
        )
        renewal = self.create_applied_renewal(payment)

        invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(
            invoice.transaction_description_snapshot,
            "Subscription renewal: GROWTH (YEARLY), "
            f"{renewal.period_start.isoformat()} to "
            f"{renewal.period_end.isoformat()}",
        )
        self.assertEqual(invoice.amount_snapshot, Decimal(payment.amount))
        self.assertEqual(invoice.currency_snapshot, payment.currency)

    def test_historical_renewal_ignores_changed_subscription_plan_and_version(
        self,
    ):
        payment = self.create_payment(
            subscription_transaction_kind=(
                Payment.SubscriptionTransactionKind.RENEWAL
            ),
            subscription_plan_name_snapshot=(
                SubscriptionPlan.PlanType.STARTER
            ),
            subscription_billing_interval_snapshot=(
                SubscriptionPlan.BillingInterval.MONTHLY
            ),
        )
        renewal = self.create_applied_renewal(payment)
        Subscription.objects.filter(pk=self.subscription.pk).update(
            plan_id=self.growth.pk,
            plan_name=self.growth.name,
            plan_price=self.growth.price,
            plan_currency="USD",
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
            selection_version=self.subscription.selection_version + 1,
        )

        invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(
            invoice.transaction_description_snapshot,
            "Subscription renewal: STARTER (MONTHLY), "
            f"{renewal.period_start.isoformat()} to "
            f"{renewal.period_end.isoformat()}",
        )
        self.assertEqual(invoice.amount_snapshot, Decimal(payment.amount))
        self.assertEqual(invoice.currency_snapshot, payment.currency)

    def test_historical_subscription_uses_payment_amount_and_currency(self):
        payment = self.create_payment(
            subscription_transaction_kind=(
                Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION
            ),
        )
        Subscription.objects.filter(pk=self.subscription.pk).update(
            plan_price=Decimal("900.00"),
            plan_currency="USD",
            selection_version=self.subscription.selection_version + 1,
        )

        invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(
            invoice.transaction_description_snapshot,
            "New subscription: STARTER (MONTHLY)",
        )
        self.assertEqual(invoice.amount_snapshot, Decimal(payment.amount))
        self.assertEqual(invoice.currency_snapshot, payment.currency)

    def test_explicit_new_subscription_does_not_require_renewal_record(self):
        payment = self.create_payment(
            subscription_transaction_kind=(
                Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION
            ),
        )

        invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(
            invoice.transaction_description_snapshot,
            "New subscription: STARTER (MONTHLY)",
        )
        self.assertFalse(
            SubscriptionRenewal.objects.filter(payment=payment).exists()
        )

    def test_renewal_without_renewal_record_is_rejected(self):
        payment = self.create_payment(
            subscription_transaction_kind=(
                Payment.SubscriptionTransactionKind.RENEWAL
            ),
        )

        with self.assertRaises(SubscriptionInvoiceIssuanceError):
            SubscriptionInvoiceService.issue_invoice(payment)

    def test_rejects_missing_subscription_payment_snapshots(self):
        missing_snapshots = (
            ("subscription_transaction_kind", None),
            ("subscription_plan_name_snapshot", None),
            ("subscription_billing_interval_snapshot", None),
        )
        for field_name, missing_value in missing_snapshots:
            with self.subTest(field=field_name):
                payment = self.create_payment()
                Payment.objects.filter(pk=payment.pk).update(
                    **{field_name: missing_value}
                )
                payment.refresh_from_db()

                with self.assertRaises(SubscriptionInvoiceIssuanceError):
                    SubscriptionInvoiceService.issue_invoice(payment)

    def test_rejects_invalid_subscription_payment_snapshots(self):
        for field_name, invalid_value in (
            ("subscription_plan_name_snapshot", "NO_SUCH_PLAN"),
            ("subscription_billing_interval_snapshot", "WEEKLY"),
            ("subscription_transaction_kind", "INITIAL"),
        ):
            with self.subTest(field=field_name):
                payment = self.create_payment()
                Payment.objects.filter(pk=payment.pk).update(
                    **{field_name: invalid_value}
                )
                payment.refresh_from_db()

                with self.assertRaises(SubscriptionInvoiceIssuanceError):
                    SubscriptionInvoiceService.issue_invoice(payment)

    def test_creates_upgrade_invoice_from_persisted_upgrade_snapshots(self):
        payment = self.create_upgrade_payment()

        invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(
            invoice.transaction_description_snapshot,
            "Subscription upgrade: STARTER (MONTHLY) to GROWTH (MONTHLY)",
        )
        self.assertEqual(invoice.amount_snapshot, Decimal(payment.amount))

    def test_creates_downgrade_invoice_from_persisted_downgrade_snapshots(self):
        payment = self.create_downgrade_payment()

        invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(
            invoice.transaction_description_snapshot,
            "Subscription downgrade: BUSINESS (MONTHLY) to GROWTH (MONTHLY)",
        )
        self.assertEqual(invoice.amount_snapshot, Decimal(payment.amount))

    def test_rejects_unapplied_upgrade_states(self):
        for state in (
            SubscriptionUpgrade.UpgradeStatus.CAPTURED,
            SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        ):
            with self.subTest(state=state):
                payment = self.create_upgrade_payment(status=state)
                with self.assertRaises(SubscriptionInvoiceIssuanceError):
                    SubscriptionInvoiceService.issue_invoice(payment)
                SubscriptionUpgrade.objects.filter(
                    payment=payment
                ).update(status=SubscriptionUpgrade.UpgradeStatus.APPLIED)

    def test_rejects_unapplied_downgrade_states(self):
        for state in (
            SubscriptionDowngrade.DowngradeStatus.CAPTURED,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
            SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
        ):
            with self.subTest(state=state):
                payment = self.create_downgrade_payment(status=state)
                with self.assertRaises(SubscriptionInvoiceIssuanceError):
                    SubscriptionInvoiceService.issue_invoice(payment)
                SubscriptionDowngrade.objects.filter(
                    payment=payment
                ).update(status=SubscriptionDowngrade.DowngradeStatus.APPLIED)
                Subscription.objects.filter(
                    pk=payment.subscription_id
                ).update(status=Subscription.SubscriptionStatus.EXPIRED)

    def test_rejects_non_success_payment_statuses(self):
        for status in (
            Payment.PaymentStatus.PENDING,
            Payment.PaymentStatus.FAILED,
            Payment.PaymentStatus.REFUNDED,
        ):
            with self.subTest(status=status):
                payment = self.create_payment(status=status)
                with self.assertRaises(SubscriptionInvoiceIssuanceError):
                    SubscriptionInvoiceService.issue_invoice(payment)

    def test_rejects_ai_credit_pack_payment(self):
        payment = self.create_payment(
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            subscription=None,
        )

        with self.assertRaises(SubscriptionInvoiceIssuanceError):
            SubscriptionInvoiceService.issue_invoice(payment)

    def test_rejects_missing_payment_date(self):
        payment = self.create_payment(paid_at=None)
        Payment.objects.filter(pk=payment.pk).update(paid_at=None)
        payment.refresh_from_db()

        with self.assertRaises(SubscriptionInvoiceIssuanceError):
            SubscriptionInvoiceService.issue_invoice(payment)

    def test_rejects_future_payment_date(self):
        payment = self.create_payment(paid_at=timezone.now() + timedelta(days=1))

        with self.assertRaises(SubscriptionInvoiceIssuanceError):
            SubscriptionInvoiceService.issue_invoice(payment)

    def test_invoice_number_cannot_be_changed_after_creation(self):
        invoice = SubscriptionInvoiceService.issue_invoice(
            self.create_payment()
        )
        invoice.invoice_number = "HF-INV-2099-000001"

        with self.assertRaises(ValidationError):
            invoice.save()

    def test_rejects_open_recovery_and_manual_review_records(self):
        payment_with_upgrade_recovery = self.create_upgrade_payment()
        SubscriptionUpgradeRecovery.objects.create(
            payment=payment_with_upgrade_recovery,
            company=self.company,
            capture_key=uuid4().hex,
            recovery_reason="Captured payment needs review.",
        )

        payment_with_manual_review = self.create_upgrade_payment(
            status=SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        )

        payment_with_downgrade_manual_review = self.create_downgrade_payment(
            status=SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
        )

        payment_with_order_recovery = self.create_payment()
        PaymentOrderCreationRecovery.objects.create(
            payment=payment_with_order_recovery,
            company=self.company,
            recovery_reason="Order creation needs review.",
        )

        for payment in (
            payment_with_upgrade_recovery,
            payment_with_manual_review,
            payment_with_downgrade_manual_review,
            payment_with_order_recovery,
        ):
            with self.subTest(payment_id=payment.pk):
                with self.assertRaises(SubscriptionInvoiceIssuanceError):
                    SubscriptionInvoiceService.issue_invoice(payment)

    def test_duplicate_issuance_returns_existing_invoice_without_allocating_again(
        self,
    ):
        payment = self.create_payment()

        first_invoice = SubscriptionInvoiceService.issue_invoice(payment)
        second_invoice = SubscriptionInvoiceService.issue_invoice(payment)

        self.assertEqual(second_invoice.pk, first_invoice.pk)
        counter = SubscriptionInvoiceNumberCounter.objects.get(
            year=timezone.localdate().year
        )
        self.assertEqual(counter.last_issued_number, 1)

    def test_concurrent_duplicate_issuance_creates_one_invoice(self):
        if not connection.features.has_select_for_update:
            self.skipTest("Concurrent issuance requires row-level locking.")

        payment = self.create_payment()
        barrier = Barrier(2)

        def issue_invoice():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return SubscriptionInvoiceService.issue_invoice(payment)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            invoices = list(executor.map(lambda _: issue_invoice(), range(2)))

        self.assertEqual(invoices[0].pk, invoices[1].pk)
        self.assertEqual(
            SubscriptionInvoice.objects.filter(payment=payment).count(),
            1,
        )
        counter = SubscriptionInvoiceNumberCounter.objects.get(
            year=timezone.localdate().year
        )
        self.assertEqual(counter.last_issued_number, 1)

    def test_invoice_creation_failure_rolls_back_number_allocation(self):
        payment = self.create_payment()

        with patch.object(
            SubscriptionInvoiceRepository,
            "create_invoice",
            side_effect=IntegrityError("Simulated invoice write failure."),
        ):
            with self.assertRaises(IntegrityError):
                SubscriptionInvoiceService.issue_invoice(payment)

        self.assertFalse(
            SubscriptionInvoiceNumberCounter.objects.filter(
                year=timezone.localdate().year
            ).exists()
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )

    def test_rejects_payment_company_mismatch_with_subscription_company(self):
        other_subscription = self.create_subscription(
            self.other_company,
            self.starter,
        )
        payment = self.create_payment(
            company=self.company,
            subscription=other_subscription,
        )

        with self.assertRaises(SubscriptionInvoiceIssuanceError):
            SubscriptionInvoiceService.issue_invoice(payment)

        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
