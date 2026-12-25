from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from candidate_app.models import Notification
from company_app.models import Company
from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionInvoice,
    SubscriptionInvoiceNumberCounter,
    SubscriptionPlan,
    SubscriptionRenewal,
    SubscriptionUpgradeRecovery,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceIssuanceError,
)
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentService,
)
from subscription_app.services.subscription.subscription_downgrade_service import (
    SubscriptionDowngradeService,
)
from users.models import User


class SubscriptionDowngradeInvoiceFinalizationTests(TransactionTestCase):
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
        user = User.objects.create_user(
            email=f"{uuid4().hex}@example.com",
            role=User.UserRole.COMPANY,
        )
        self.admin = User.objects.create_user(
            email=f"{uuid4().hex}@example.com",
            role=User.UserRole.ADMIN,
            is_staff=True,
        )
        self.company = Company.objects.create(
            user=user,
            company_name="Downgrade Invoice Company",
            industry="Technology",
            company_size="1-10",
            description="Downgrade invoice finalization test",
            contact_person="Billing Contact",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.source_plan = self.create_plan(
            SubscriptionPlan.PlanType.BUSINESS,
            "500.00",
            active_job_limit=10,
        )
        self.target_plan = self.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "100.00",
            active_job_limit=1,
        )
        now = timezone.now()
        self.start_date = now - timedelta(days=10)
        self.effective_at = now + timedelta(days=10)
        self.subscription = Subscription.objects.create(
            company=self.company,
            plan=self.source_plan,
            plan_name=self.source_plan.name,
            plan_price=self.source_plan.price,
            plan_currency=self.source_plan.currency,
            billing_interval=self.source_plan.billing_interval,
            active_job_limit=self.source_plan.active_job_limit,
            monthly_publication_limit=(
                self.source_plan.monthly_publication_limit
            ),
            monthly_ai_credit_allowance=(
                self.source_plan.monthly_ai_credit_allowance
            ),
            status=Subscription.SubscriptionStatus.ACTIVE,
            selection_version=4,
            start_date=self.start_date,
            end_date=self.effective_at,
        )

    @staticmethod
    def create_plan(name, price, active_job_limit):
        return SubscriptionPlan.objects.create(
            name=name,
            price=Decimal(price),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            active_job_limit=active_job_limit,
            monthly_publication_limit=active_job_limit,
            monthly_ai_credit_allowance=active_job_limit * 10,
        )

    def create_downgrade(
        self,
        status=SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
        payment_status=None,
    ):
        token = uuid4().hex
        if payment_status is None:
            payment_status = (
                Payment.PaymentStatus.PENDING
                if status
                == SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                else Payment.PaymentStatus.SUCCESS
            )
        payment = Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            subscription_version=self.subscription.selection_version,
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            amount=self.target_plan.price,
            currency=self.target_plan.currency,
            status=payment_status,
            razorpay_order_id=f"order_{token}",
            razorpay_payment_id=(
                f"pay_{token}"
                if payment_status == Payment.PaymentStatus.SUCCESS
                else None
            ),
            paid_at=(
                timezone.now()
                if payment_status == Payment.PaymentStatus.SUCCESS
                else None
            ),
        )
        downgrade = SubscriptionDowngrade.objects.create(
            payment=payment,
            subscription=self.subscription,
            source_plan=self.source_plan,
            target_plan=self.target_plan,
            source_subscription_version=self.subscription.selection_version,
            source_plan_name=self.source_plan.name,
            source_plan_price=self.source_plan.price,
            source_plan_currency=self.source_plan.currency,
            source_billing_interval=self.source_plan.billing_interval,
            target_plan_name=self.target_plan.name,
            target_plan_price=self.target_plan.price,
            target_plan_currency=self.target_plan.currency,
            target_billing_interval=self.target_plan.billing_interval,
            target_active_job_limit=self.target_plan.active_job_limit,
            target_monthly_publication_limit=(
                self.target_plan.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                self.target_plan.monthly_ai_credit_allowance
            ),
            effective_at=self.effective_at,
            status=status,
        )
        return payment, downgrade

    def capture_downgrade(self, payment, downgrade):
        return SubscriptionPaymentService.record_captured_downgrade_payment(
            payment=payment,
            subscription=self.subscription,
            downgrade=downgrade,
            razorpay_order_id=payment.razorpay_order_id,
            razorpay_payment_id=f"pay_capture_{uuid4().hex}",
        )

    def schedule_downgrade(self, downgrade_id):
        return SubscriptionDowngradeService.schedule_captured_downgrade(
            downgrade_id
        )

    def apply_at_effective_time(self, downgrade_id):
        with patch(
            "subscription_app.services.subscription.subscription_downgrade_service."
            "timezone.now",
            return_value=self.effective_at,
        ):
            return SubscriptionDowngradeService.apply_due_downgrade(
                downgrade_id
            )

    def test_applied_downgrade_issues_one_invoice_and_retry_reuses_it(self):
        payment, downgrade = self.create_downgrade()
        self.capture_downgrade(payment, downgrade)
        scheduled = self.schedule_downgrade(downgrade.pk)
        self.assertEqual(
            scheduled.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        notification = Notification.objects.get(user=self.admin)
        self.assertEqual(
            notification.notification_type,
            "SUBSCRIPTION_DOWNGRADE_SCHEDULED",
        )
        self.assertIn("from BUSINESS to STARTER", notification.message)
        self.assertIn("INR 100.00", notification.message)

        applied = self.apply_at_effective_time(downgrade.pk)
        invoice = SubscriptionInvoice.objects.get(payment=payment)

        self.assertEqual(
            applied.status,
            SubscriptionDowngrade.DowngradeStatus.APPLIED,
        )
        self.assertEqual(
            invoice.transaction_description_snapshot,
            "Subscription downgrade: BUSINESS (MONTHLY) to STARTER (MONTHLY)",
        )
        self.assertEqual(invoice.payment_id, payment.pk)
        self.assertEqual(SubscriptionInvoice.objects.count(), 1)

        retried = self.apply_at_effective_time(downgrade.pk)

        self.assertEqual(
            retried.status,
            SubscriptionDowngrade.DowngradeStatus.APPLIED,
        )
        self.assertEqual(SubscriptionInvoice.objects.count(), 1)
        self.assertEqual(
            Subscription.objects.get(pk=self.subscription.pk).plan_id,
            self.target_plan.pk,
        )
        self.assertEqual(
            Notification.objects.filter(user=self.admin).count(),
            1,
        )
        updated_subscription = Subscription.objects.get(
            pk=self.subscription.pk
        )
        renewal = SubscriptionRenewal.objects.get(payment=payment)
        self.assertEqual(
            updated_subscription.start_date,
            self.effective_at,
        )
        self.assertEqual(
            updated_subscription.end_date,
            renewal.period_end,
        )
        self.assertEqual(renewal.period_start, self.effective_at)

    def test_payment_pending_and_scheduled_downgrade_do_not_issue_invoice(
        self,
    ):
        payment, downgrade = self.create_downgrade()

        unapplied = SubscriptionDowngradeService.apply_due_downgrade(
            downgrade.pk
        )
        self.assertEqual(
            unapplied.status,
            SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
        self.assertFalse(
            Notification.objects.filter(user=self.admin).exists()
        )

        self.capture_downgrade(payment, downgrade)
        scheduled = self.schedule_downgrade(downgrade.pk)
        still_unapplied = SubscriptionDowngradeService.apply_due_downgrade(
            downgrade.pk
        )

        self.assertEqual(
            scheduled.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertEqual(
            still_unapplied.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )

    def test_manual_review_downgrade_does_not_issue_invoice(self):
        payment, downgrade = self.create_downgrade(
            status=SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
        )

        result = self.apply_at_effective_time(downgrade.pk)

        self.assertEqual(
            result.status,
            SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )

    def test_failed_payment_does_not_issue_invoice(self):
        payment, downgrade = self.create_downgrade(
            status=SubscriptionDowngrade.DowngradeStatus.PENDING,
            payment_status=Payment.PaymentStatus.FAILED,
        )

        result = self.apply_at_effective_time(downgrade.pk)

        self.assertEqual(
            result.status,
            SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )

    def test_unresolved_recovery_prevents_invoice_and_application(self):
        payment, downgrade = self.create_downgrade()
        self.capture_downgrade(payment, downgrade)
        self.schedule_downgrade(downgrade.pk)
        SubscriptionUpgradeRecovery.objects.create(
            payment=payment,
            company=self.company,
            subscription=self.subscription,
            capture_key=uuid4().hex,
            recovery_reason="Downgrade capture requires support review.",
        )

        with self.assertRaises(SubscriptionInvoiceIssuanceError):
            self.apply_at_effective_time(downgrade.pk)

        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
        self.assertFalse(
            SubscriptionRenewal.objects.filter(payment=payment).exists()
        )
        self.assertEqual(
            Subscription.objects.get(pk=self.subscription.pk).plan_id,
            self.source_plan.pk,
        )
        downgrade.refresh_from_db()
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )

    def test_invoice_failure_rolls_back_downgrade_application(self):
        payment, downgrade = self.create_downgrade()
        self.capture_downgrade(payment, downgrade)
        self.schedule_downgrade(downgrade.pk)

        with patch(
            "subscription_app.services.subscription.subscription_downgrade_service."
            "SubscriptionInvoiceService.issue_invoice",
            side_effect=RuntimeError("invoice store unavailable"),
        ):
            with self.assertRaises(RuntimeError):
                self.apply_at_effective_time(downgrade.pk)

        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
        self.assertFalse(
            SubscriptionRenewal.objects.filter(payment=payment).exists()
        )
        current_subscription = Subscription.objects.get(
            pk=self.subscription.pk
        )
        self.assertEqual(current_subscription.plan_id, self.source_plan.pk)
        self.assertEqual(current_subscription.start_date, self.start_date)
        self.assertEqual(current_subscription.end_date, self.effective_at)
        self.assertEqual(current_subscription.selection_version, 4)
        downgrade.refresh_from_db()
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
