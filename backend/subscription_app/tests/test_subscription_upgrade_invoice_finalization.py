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
    AICreditWallet,
    Payment,
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceNumberCounter,
    SubscriptionPlan,
    SubscriptionUpgrade,
    SubscriptionUpgradeRecovery,
)
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentService,
)
from subscription_app.services.subscription.subscription_upgrade_service import (
    SubscriptionUpgradeService,
)
from users.models import User


class SubscriptionUpgradeInvoiceFinalizationTests(TransactionTestCase):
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
            company_name="Upgrade Invoice Company",
            industry="Technology",
            company_size="1-10",
            description="Upgrade invoice finalization test",
            contact_person="Billing Contact",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.source_plan = self.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "100.00",
            active_job_limit=1,
        )
        self.target_plan = self.create_plan(
            SubscriptionPlan.PlanType.GROWTH,
            "250.00",
            active_job_limit=5,
        )
        self.start_date = timezone.now() - timedelta(days=10)
        self.end_date = timezone.now() + timedelta(days=20)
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
            selection_version=3,
            start_date=self.start_date,
            end_date=self.end_date,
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

    def create_upgrade(
        self,
        status=SubscriptionUpgrade.UpgradeStatus.PENDING,
    ):
        token = uuid4().hex
        payment_status = (
            Payment.PaymentStatus.SUCCESS
            if status
            in (
                SubscriptionUpgrade.UpgradeStatus.CAPTURED,
                SubscriptionUpgrade.UpgradeStatus.APPLIED,
                SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
            )
            else Payment.PaymentStatus.PENDING
        )
        payment = Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            subscription_version=self.subscription.selection_version,
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
            amount=Decimal("150.00"),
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
        upgrade = SubscriptionUpgrade.objects.create(
            subscription=self.subscription,
            source_plan=self.source_plan,
            target_plan=self.target_plan,
            payment=payment,
            source_subscription_version=self.subscription.selection_version,
            source_plan_name=self.source_plan.name,
            source_plan_price=self.source_plan.price,
            source_plan_currency=self.source_plan.currency,
            source_billing_interval=self.source_plan.billing_interval,
            source_start_date=self.start_date,
            source_end_date=self.end_date,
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
            unused_value_credit=Decimal("0.00"),
            upgrade_amount=payment.amount,
            status=status,
            quoted_at=timezone.now(),
        )
        return payment, upgrade

    def capture_upgrade(self, payment, upgrade):
        return SubscriptionPaymentService.record_captured_upgrade_payment(
            payment=payment,
            subscription=self.subscription,
            upgrade=upgrade,
            razorpay_order_id=payment.razorpay_order_id,
            razorpay_payment_id=payment.razorpay_payment_id or (
                f"pay_{uuid4().hex}"
            ),
        )

    def test_applied_upgrade_issues_one_invoice_and_retry_reuses_it(self):
        payment, upgrade = self.create_upgrade()
        self.capture_upgrade(payment, upgrade)

        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
        applied = SubscriptionUpgradeService.apply_captured_upgrade(
            upgrade.pk
        )
        invoice = SubscriptionInvoice.objects.get(payment=payment)

        self.assertEqual(
            applied.status,
            SubscriptionUpgrade.UpgradeStatus.APPLIED,
        )
        self.assertEqual(
            invoice.transaction_description_snapshot,
            "Subscription upgrade: STARTER (MONTHLY) to GROWTH (MONTHLY)",
        )
        self.assertEqual(invoice.payment_id, payment.pk)
        self.assertEqual(SubscriptionInvoice.objects.count(), 1)
        notification = Notification.objects.get(user=self.admin)
        self.assertEqual(
            notification.notification_type,
            "SUBSCRIPTION_UPGRADED",
        )
        self.assertIn("upgraded from STARTER to GROWTH", notification.message)
        self.assertIn("INR 150.00", notification.message)

        retried = SubscriptionUpgradeService.apply_captured_upgrade(
            upgrade.pk
        )

        self.assertEqual(
            retried.status,
            SubscriptionUpgrade.UpgradeStatus.APPLIED,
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

    def test_captured_unapplied_upgrade_does_not_issue_invoice(self):
        payment, upgrade = self.create_upgrade()
        _, captured, created = (
            SubscriptionPaymentService.record_captured_upgrade_payment(
                payment=payment,
                subscription=self.subscription,
                upgrade=upgrade,
                razorpay_order_id=payment.razorpay_order_id,
                razorpay_payment_id=f"pay_{uuid4().hex}",
            )
        )

        self.assertTrue(created)
        self.assertEqual(
            captured.status,
            SubscriptionUpgrade.UpgradeStatus.CAPTURED,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
        self.assertFalse(
            Notification.objects.filter(user=self.admin).exists()
        )

    def test_manual_review_upgrade_does_not_issue_invoice(self):
        payment, upgrade = self.create_upgrade(
            status=SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        )

        result = SubscriptionUpgradeService.apply_captured_upgrade(upgrade.pk)

        self.assertEqual(
            result.status,
            SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )

    def test_unresolved_recovery_prevents_invoice_and_application(self):
        payment, upgrade = self.create_upgrade()
        self.capture_upgrade(payment, upgrade)
        SubscriptionUpgradeRecovery.objects.create(
            payment=payment,
            company=self.company,
            subscription=self.subscription,
            capture_key=uuid4().hex,
            recovery_reason="Capture requires support review.",
        )

        result = SubscriptionUpgradeService.apply_captured_upgrade(upgrade.pk)

        self.assertEqual(
            result.status,
            SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
        self.assertEqual(
            Subscription.objects.get(pk=self.subscription.pk).plan_id,
            self.source_plan.pk,
        )

    def test_invoice_failure_rolls_back_upgrade_application(self):
        payment, upgrade = self.create_upgrade()
        self.capture_upgrade(payment, upgrade)

        with patch(
            "subscription_app.services.subscription.subscription_upgrade_service."
            "SubscriptionInvoiceService.issue_invoice",
            side_effect=RuntimeError("invoice store unavailable"),
        ):
            result = SubscriptionUpgradeService.apply_captured_upgrade(
                upgrade.pk
            )

        self.assertEqual(
            result.status,
            SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=payment).exists()
        )
        current_subscription = Subscription.objects.get(
            pk=self.subscription.pk
        )
        self.assertEqual(current_subscription.plan_id, self.source_plan.pk)
        self.assertEqual(current_subscription.start_date, self.start_date)
        self.assertEqual(current_subscription.end_date, self.end_date)
        self.assertEqual(
            AICreditWallet.objects.filter(company=self.company).count(),
            0,
        )
        self.assertFalse(
            Notification.objects.filter(user=self.admin).exists()
        )
