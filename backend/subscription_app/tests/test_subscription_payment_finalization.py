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
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceIssuanceError,
    SubscriptionInvoiceService,
)
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentConflict,
    SubscriptionPaymentService,
)
from users.models import User


class InitialSubscriptionPaymentFinalizationTests(TransactionTestCase):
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
            company_name="Finalization Test Company",
            industry="Technology",
            company_size="1-10",
            description="Subscription finalization test",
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
            status=Subscription.SubscriptionStatus.PENDING,
        )
        self.payment = self.create_payment()
        self.razorpay_payment_id = f"pay_{uuid4().hex}"

    def create_payment(self, status=Payment.PaymentStatus.PENDING):
        return Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            subscription_version=self.subscription.selection_version,
            subscription_transaction_kind=(
                Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION
            ),
            subscription_plan_name_snapshot=self.subscription.plan_name,
            subscription_billing_interval_snapshot=(
                self.subscription.billing_interval
            ),
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            amount=self.subscription.plan_price,
            currency=self.subscription.plan_currency,
            status=status,
            razorpay_order_id=f"order_{uuid4().hex}",
        )

    def finalize(self, payment=None, subscription=None):
        payment = payment or self.payment
        subscription = subscription or self.subscription
        return SubscriptionPaymentService.finalize_captured_payment(
            payment=payment,
            subscription=subscription,
            razorpay_order_id=payment.razorpay_order_id,
            razorpay_payment_id=self.razorpay_payment_id,
            captured_at=timezone.now(),
        )

    def test_successful_finalization_creates_exactly_one_invoice(self):
        payment, subscription, processed = self.finalize()

        payment.refresh_from_db()
        subscription.refresh_from_db()
        self.assertTrue(processed)
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCESS)
        self.assertIsNotNone(payment.paid_at)
        self.assertEqual(
            subscription.status,
            Subscription.SubscriptionStatus.ACTIVE,
        )
        invoice = SubscriptionInvoice.objects.get(payment=payment)
        self.assertEqual(invoice.company_id, self.company.pk)
        self.assertEqual(invoice.amount_snapshot, payment.amount)
        self.assertEqual(invoice.currency_snapshot, payment.currency)
        self.assertEqual(
            invoice.transaction_description_snapshot,
            "New subscription: STARTER (MONTHLY)",
        )
        self.assertEqual(
            SubscriptionInvoice.objects.filter(payment=payment).count(),
            1,
        )
        notification = Notification.objects.get(user=self.admin)
        self.assertEqual(
            notification.notification_type,
            "SUBSCRIPTION_PURCHASED",
        )
        self.assertIn(self.company.company_name, notification.message)
        self.assertIn("INR 100.00", notification.message)
        self.assertNotIn("pay_", notification.message)
        self.assertEqual(
            notification.action_url,
            "/admin/subscriptions/all-company-subscriptions",
        )

    def test_repeated_finalization_reuses_the_existing_invoice(self):
        payment, subscription, processed = self.finalize()
        invoice = SubscriptionInvoice.objects.get(payment=payment)

        repeated_payment, _, repeated_processed = self.finalize(
            payment=payment,
            subscription=subscription,
        )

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

    def test_failed_payment_does_not_issue_an_invoice(self):
        self.payment.status = Payment.PaymentStatus.FAILED
        self.payment.save(update_fields=["status"])

        with patch.object(
            SubscriptionInvoiceService,
            "issue_invoice",
        ) as issue_invoice:
            with self.assertRaises(SubscriptionPaymentConflict):
                self.finalize()

        issue_invoice.assert_not_called()
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )
        self.assertFalse(
            Notification.objects.filter(user=self.admin).exists()
        )

    def test_unresolved_pending_payment_does_not_issue_an_invoice(self):
        self.subscription.status = Subscription.SubscriptionStatus.ACTIVE
        self.subscription.save(update_fields=["status"])

        with patch.object(
            SubscriptionInvoiceService,
            "issue_invoice",
        ) as issue_invoice:
            with self.assertRaises(SubscriptionPaymentConflict):
                self.finalize()

        issue_invoice.assert_not_called()
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.PaymentStatus.PENDING)
        self.assertFalse(
            Notification.objects.filter(user=self.admin).exists()
        )

    def test_invoice_issuance_failure_rolls_back_payment_and_activation(self):
        def fail_after_finalization(payment):
            self.assertEqual(payment.status, Payment.PaymentStatus.SUCCESS)
            self.assertEqual(
                self.subscription.status,
                Subscription.SubscriptionStatus.ACTIVE,
            )
            raise SubscriptionInvoiceIssuanceError(
                "Simulated invoice issuance failure."
            )

        with patch(
            "subscription_app.services.payment.subscription_payment_service."
            "SubscriptionInvoiceService.issue_invoice",
            side_effect=fail_after_finalization,
        ):
            with self.assertRaises(SubscriptionInvoiceIssuanceError):
                self.finalize()

        self.payment.refresh_from_db()
        self.subscription.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.PaymentStatus.PENDING)
        self.assertIsNone(self.payment.razorpay_payment_id)
        self.assertIsNone(self.payment.paid_at)
        self.assertEqual(
            self.subscription.status,
            Subscription.SubscriptionStatus.PENDING,
        )
        self.assertIsNone(self.subscription.start_date)
        self.assertIsNone(self.subscription.end_date)
        self.assertFalse(
            SubscriptionInvoice.objects.filter(payment=self.payment).exists()
        )
