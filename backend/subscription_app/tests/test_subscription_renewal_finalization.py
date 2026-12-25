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
    SubscriptionInvoice,
    SubscriptionInvoiceNumberCounter,
    SubscriptionPlan,
    SubscriptionRenewal,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceIssuanceError,
    SubscriptionInvoiceService,
)
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalConflict,
    SubscriptionRenewalService,
)
from users.models import User


class SubscriptionRenewalFinalizationInvoiceTests(TransactionTestCase):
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
        self.user = User.objects.create_user(
            email=f"{uuid4().hex}@example.com",
            role=User.UserRole.COMPANY,
        )
        self.admin = User.objects.create_user(
            email=f"{uuid4().hex}@example.com",
            role=User.UserRole.ADMIN,
            is_staff=True,
        )
        self.company = Company.objects.create(
            user=self.user,
            company_name="Renewal Invoice Test Company",
            industry="Technology",
            company_size="1-10",
            description="Subscription renewal invoice test",
            contact_person="Billing Contact",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.STARTER,
            price=Decimal("100.00"),
            currency="INR",
            billing_interval=(
                SubscriptionPlan.BillingInterval.MONTHLY
            ),
            active_job_limit=2,
            monthly_publication_limit=3,
            monthly_ai_credit_allowance=4,
        )
        now = timezone.now()
        self.subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            plan_name=self.plan.name,
            plan_price=self.plan.price,
            plan_currency=self.plan.currency,
            billing_interval=self.plan.billing_interval,
            active_job_limit=self.plan.active_job_limit,
            monthly_publication_limit=(
                self.plan.monthly_publication_limit
            ),
            monthly_ai_credit_allowance=(
                self.plan.monthly_ai_credit_allowance
            ),
            start_date=now - timedelta(days=30),
            end_date=now + timedelta(days=30),
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        self.payment = Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            subscription_version=self.subscription.selection_version,
            subscription_transaction_kind=(
                Payment.SubscriptionTransactionKind.RENEWAL
            ),
            subscription_plan_name_snapshot=(
                SubscriptionPlan.PlanType.STARTER
            ),
            subscription_billing_interval_snapshot=(
                SubscriptionPlan.BillingInterval.MONTHLY
            ),
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            amount=self.subscription.plan_price,
            currency=self.subscription.plan_currency,
            status=Payment.PaymentStatus.PENDING,
            razorpay_order_id=f"order_{uuid4().hex}",
        )
        self.renewal = SubscriptionRenewal.objects.create(
            payment=self.payment,
            subscription=self.subscription,
        )
        self.razorpay_payment_id = f"pay_{uuid4().hex}"

    def finalize(self):
        return SubscriptionRenewalService.finalize_captured_renewal(
            payment=self.payment,
            subscription=self.subscription,
            razorpay_order_id=self.payment.razorpay_order_id,
            razorpay_payment_id=self.razorpay_payment_id,
            captured_at=timezone.now(),
        )

    def test_successful_renewal_creates_exactly_one_invoice(self):
        payment, subscription, processed = self.finalize()

        payment.refresh_from_db()
        subscription.refresh_from_db()
        self.renewal.refresh_from_db()
        self.assertTrue(processed)
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCESS)
        self.assertIsNotNone(payment.paid_at)
        self.assertIsNotNone(self.renewal.applied_at)
        self.assertLess(
            self.renewal.period_start,
            self.renewal.period_end,
        )
        self.assertEqual(
            subscription.end_date,
            self.renewal.period_end,
        )
        self.assertEqual(
            SubscriptionInvoice.objects.filter(payment=payment).count(),
            1,
        )
        notification = Notification.objects.get(user=self.admin)
        self.assertEqual(
            notification.notification_type,
            "SUBSCRIPTION_UPDATED",
        )
        self.assertIn("renewed the STARTER subscription", notification.message)
        self.assertIn("INR 100.00", notification.message)

    def test_repeated_finalization_reuses_the_existing_invoice(self):
        payment, _, processed = self.finalize()
        invoice = SubscriptionInvoice.objects.get(payment=payment)

        repeated_payment, _, repeated_processed = self.finalize()

        self.assertTrue(processed)
        self.assertFalse(repeated_processed)
        self.assertEqual(repeated_payment.pk, payment.pk)
        self.assertEqual(
            SubscriptionInvoice.objects.get(payment=payment).pk,
            invoice.pk,
        )
        self.assertEqual(
            SubscriptionInvoiceNumberCounter.objects.get(
                year=timezone.localdate().year,
            ).last_issued_number,
            1,
        )
        self.assertEqual(
            Notification.objects.filter(user=self.admin).count(),
            1,
        )

    def test_invoice_description_uses_historical_payment_snapshots(self):
        Subscription.objects.filter(pk=self.subscription.pk).update(
            plan_name=SubscriptionPlan.PlanType.GROWTH,
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
        )

        payment, _, _ = self.finalize()

        invoice = SubscriptionInvoice.objects.get(payment=payment)
        self.renewal.refresh_from_db()
        self.assertEqual(
            invoice.transaction_description_snapshot,
            "Subscription renewal: STARTER (MONTHLY), "
            f"{self.renewal.period_start.isoformat()} to "
            f"{self.renewal.period_end.isoformat()}",
        )
        self.assertEqual(invoice.amount_snapshot, payment.amount)
        self.assertEqual(invoice.currency_snapshot, payment.currency)
        notification = Notification.objects.get(user=self.admin)
        self.assertIn("renewed the STARTER subscription", notification.message)

    def test_failed_or_unresolved_renewal_does_not_issue_invoice(self):
        self.payment.status = Payment.PaymentStatus.FAILED
        self.payment.save(update_fields=["status"])

        with patch.object(
            SubscriptionInvoiceService,
            "issue_invoice",
        ) as issue_invoice:
            with self.assertRaises(SubscriptionRenewalConflict):
                self.finalize()

        issue_invoice.assert_not_called()
        self.assertFalse(
            Notification.objects.filter(user=self.admin).exists()
        )
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )

        self.payment.status = Payment.PaymentStatus.PENDING
        self.payment.save(update_fields=["status"])
        self.subscription.status = Subscription.SubscriptionStatus.CANCELLED
        self.subscription.save(update_fields=["status"])
        with patch.object(
            SubscriptionInvoiceService,
            "issue_invoice",
        ) as issue_invoice:
            with self.assertRaises(SubscriptionRenewalConflict):
                self.finalize()

        issue_invoice.assert_not_called()
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )

    def test_unapplied_renewal_does_not_issue_invoice_on_retry(self):
        self.payment.status = Payment.PaymentStatus.SUCCESS
        self.payment.razorpay_payment_id = self.razorpay_payment_id
        self.payment.paid_at = timezone.now()
        self.payment.save(
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "updated_at",
            ]
        )

        with patch.object(
            SubscriptionInvoiceService,
            "issue_invoice",
        ) as issue_invoice:
            with self.assertRaises(SubscriptionRenewalConflict):
                self.finalize()

        issue_invoice.assert_not_called()
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )

    def test_missing_applied_period_does_not_issue_invoice_on_retry(self):
        self.payment.status = Payment.PaymentStatus.SUCCESS
        self.payment.razorpay_payment_id = self.razorpay_payment_id
        self.payment.paid_at = timezone.now()
        self.payment.save(
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "updated_at",
            ]
        )
        self.renewal.applied_at = timezone.now()
        self.renewal.save(update_fields=["applied_at"])

        with patch.object(
            SubscriptionInvoiceService,
            "issue_invoice",
        ) as issue_invoice:
            with self.assertRaises(SubscriptionRenewalConflict):
                self.finalize()

        issue_invoice.assert_not_called()
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )

    def test_invoice_failure_rolls_back_renewal_finalization(self):
        original_end_date = self.subscription.end_date

        def fail_after_renewal_is_applied(payment):
            self.assertEqual(payment.status, Payment.PaymentStatus.SUCCESS)
            self.renewal.refresh_from_db()
            self.assertIsNotNone(self.renewal.period_start)
            self.assertIsNotNone(self.renewal.period_end)
            self.assertIsNotNone(self.renewal.applied_at)
            raise SubscriptionInvoiceIssuanceError(
                "Simulated invoice issuance failure."
            )

        with patch(
            "subscription_app.services.subscription."
            "subscription_renewal_service."
            "SubscriptionInvoiceService.issue_invoice",
            side_effect=fail_after_renewal_is_applied,
        ):
            with self.assertRaises(SubscriptionInvoiceIssuanceError):
                self.finalize()

        self.payment.refresh_from_db()
        self.subscription.refresh_from_db()
        self.renewal.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.PaymentStatus.PENDING)
        self.assertIsNone(self.payment.razorpay_payment_id)
        self.assertIsNone(self.payment.paid_at)
        self.assertEqual(self.subscription.end_date, original_end_date)
        self.assertIsNone(self.renewal.period_start)
        self.assertIsNone(self.renewal.period_end)
        self.assertIsNone(self.renewal.applied_at)
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )
