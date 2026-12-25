from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase

from company_app.models import Company
from company_app.services.payment.company_subscription_payment_service import (
    CompanySubscriptionPaymentService,
    SubscriptionPaymentSnapshotConflict,
)
from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionPlan,
    SubscriptionRenewal,
)
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)
from users.models import User


class CompanySubscriptionPaymentSnapshotTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email=f"{uuid4().hex}@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = Company.objects.create(
            user=self.user,
            company_name="Snapshot Test Company",
            industry="Technology",
            company_size="1-10",
            description="Subscription payment snapshot test",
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

    def reserve_initial_payment(self):
        with (
            patch.object(
                CompanySubscriptionPaymentService,
                "_get_company_for_user_for_update",
                return_value=self.company,
            ),
            patch.object(
                SubscriptionService,
                "create_subscription",
                return_value=self.subscription,
            ),
        ):
            return (
                CompanySubscriptionPaymentService
                ._reserve_order_attempt(self.user, self.plan.pk)
            )

    def reserve_renewal_payment(self):
        self.subscription.status = Subscription.SubscriptionStatus.ACTIVE
        self.subscription.save(update_fields=["status"])
        with (
            patch.object(
                CompanySubscriptionPaymentService,
                "_get_company_for_user_for_update",
                return_value=self.company,
            ),
            patch.object(
                CompanySubscriptionPaymentService,
                "_ensure_no_unresolved_upgrade_for_company",
            ),
            patch.object(
                CompanySubscriptionPaymentService,
                "_ensure_no_pending_downgrade",
            ),
        ):
            return (
                CompanySubscriptionPaymentService
                ._reserve_renewal_order_attempt(self.user)
            )

    def create_pending_payment(
        self,
        transaction_kind=Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION,
        plan_name_snapshot=SubscriptionPlan.PlanType.STARTER,
        billing_interval_snapshot=(
            SubscriptionPlan.BillingInterval.MONTHLY
        ),
        amount=Decimal("100.00"),
    ):
        return Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            subscription_version=self.subscription.selection_version,
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            amount=amount,
            currency="INR",
            status=Payment.PaymentStatus.PENDING,
            subscription_transaction_kind=transaction_kind,
            subscription_plan_name_snapshot=plan_name_snapshot,
            subscription_billing_interval_snapshot=(
                billing_interval_snapshot
            ),
        )

    def test_initial_subscription_attempt_persists_plan_snapshot(self):
        subscription, payment, created, amount, currency = (
            self.reserve_initial_payment()
        )

        self.assertIs(subscription, self.subscription)
        self.assertTrue(created)
        self.assertEqual(payment.amount, self.plan.price)
        self.assertEqual(payment.currency, self.plan.currency)
        self.assertEqual(
            payment.subscription_transaction_kind,
            Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION,
        )
        self.assertEqual(
            payment.subscription_plan_name_snapshot,
            self.subscription.plan_name,
        )
        self.assertEqual(
            payment.subscription_billing_interval_snapshot,
            self.subscription.billing_interval,
        )
        self.assertEqual(currency, "INR")
        self.assertGreater(amount, 0)

    def test_renewal_attempt_persists_snapshot_and_relationship(self):
        (
            subscription,
            payment,
            renewal,
            created,
            amount,
            currency,
        ) = self.reserve_renewal_payment()

        self.assertIs(subscription, self.subscription)
        self.assertTrue(created)
        self.assertGreater(amount, 0)
        self.assertEqual(currency, "INR")
        self.assertEqual(
            payment.subscription_transaction_kind,
            Payment.SubscriptionTransactionKind.RENEWAL,
        )
        self.assertEqual(
            payment.subscription_plan_name_snapshot,
            self.subscription.plan_name,
        )
        self.assertEqual(
            payment.subscription_billing_interval_snapshot,
            self.subscription.billing_interval,
        )
        self.assertEqual(renewal.payment_id, payment.pk)
        self.assertEqual(
            SubscriptionRenewal.objects.get(payment=payment).subscription_id,
            subscription.pk,
        )

    def test_initial_retry_reuses_matching_snapshots_without_overwriting(self):
        payment = self.create_pending_payment()

        _, reused_payment, created, _, _ = self.reserve_initial_payment()

        self.assertFalse(created)
        self.assertEqual(reused_payment.pk, payment.pk)
        self.assertEqual(
            reused_payment.subscription_transaction_kind,
            Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION,
        )
        self.assertEqual(
            reused_payment.subscription_plan_name_snapshot,
            SubscriptionPlan.PlanType.STARTER,
        )
        self.assertEqual(
            reused_payment.subscription_billing_interval_snapshot,
            SubscriptionPlan.BillingInterval.MONTHLY,
        )
        self.assertEqual(Payment.objects.count(), 1)

    def test_initial_retry_rejects_mismatched_snapshot_without_overwriting(self):
        payment = self.create_pending_payment(
            plan_name_snapshot=SubscriptionPlan.PlanType.GROWTH,
        )

        with self.assertRaises(SubscriptionPaymentSnapshotConflict):
            self.reserve_initial_payment()

        payment.refresh_from_db()
        self.assertEqual(
            payment.subscription_plan_name_snapshot,
            SubscriptionPlan.PlanType.GROWTH,
        )
        self.assertEqual(Payment.objects.count(), 1)

    def test_renewal_retry_rejects_missing_snapshot_without_overwriting(self):
        payment = self.create_pending_payment(
            transaction_kind=None,
            plan_name_snapshot=None,
            billing_interval_snapshot=None,
        )
        SubscriptionRenewal.objects.create(
            payment=payment,
            subscription=self.subscription,
        )

        with self.assertRaises(SubscriptionPaymentSnapshotConflict):
            self.reserve_renewal_payment()

        payment.refresh_from_db()
        self.assertIsNone(payment.subscription_transaction_kind)
        self.assertIsNone(payment.subscription_plan_name_snapshot)
        self.assertIsNone(payment.subscription_billing_interval_snapshot)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(SubscriptionRenewal.objects.count(), 1)

    def test_retry_rejects_payment_amount_inconsistent_with_plan_snapshot(self):
        payment = self.create_pending_payment(amount=Decimal("101.00"))

        with self.assertRaises(SubscriptionPaymentSnapshotConflict):
            self.reserve_initial_payment()

        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal("101.00"))
        self.assertEqual(Payment.objects.count(), 1)
