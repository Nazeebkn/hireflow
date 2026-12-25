from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from company_app.models import Company
from subscription_app.models import (
    AICreditTransaction,
    AICreditWallet,
    CompanySubscriptionUsage,
    Subscription,
    SubscriptionPlan,
)
from subscription_app.services.subscription.ai_credit_service import (
    AICreditLimitExceeded,
    AICreditService,
)
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalService,
)
from users.models import User


class AICreditFixtureMixin:
    def create_active_subscription(self, allowance=10, interval=None):
        user = User.objects.create_user(
            email="ai-credit-company@example.com",
            role=User.UserRole.COMPANY,
        )
        company = Company.objects.create(
            user=user,
            company_name="AI Credit Test Company",
            industry="Technology",
            company_size="1-10",
            description="AI credit service tests",
            contact_person="Hiring Manager",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        now = timezone.now()
        billing_interval = (
            interval or SubscriptionPlan.BillingInterval.MONTHLY
        )
        plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.STARTER,
            price="100.00",
            billing_interval=billing_interval,
            active_job_limit=10,
            monthly_publication_limit=20,
            monthly_ai_credit_allowance=allowance,
        )
        subscription = Subscription.objects.create(
            company=company,
            plan=plan,
            plan_name=plan.name,
            plan_price=plan.price,
            plan_currency=plan.currency,
            billing_interval=billing_interval,
            active_job_limit=plan.active_job_limit,
            monthly_publication_limit=plan.monthly_publication_limit,
            monthly_ai_credit_allowance=allowance,
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=now - timedelta(days=1),
            end_date=now + timedelta(days=29),
        )
        usage = CompanySubscriptionUsage.objects.create(
            company=company,
            subscription=subscription,
            period_start=subscription.start_date,
            period_end=subscription.end_date,
        )
        wallet = AICreditWallet.objects.create(
            company=company,
            monthly_credits_remaining=allowance,
            purchased_credits_remaining=8,
        )
        AICreditTransaction.objects.create(
            company=company,
            subscription=subscription,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=allowance,
            description="Monthly plan credits allocated.",
            idempotency_key=f"test-initial-credit-{company.pk}",
        )
        return company, subscription, usage, wallet


class AICreditServiceTests(AICreditFixtureMixin, TestCase):
    def setUp(self):
        (
            self.company,
            self.subscription,
            self.usage,
            self.wallet,
        ) = self.create_active_subscription()

    def test_configured_operation_costs_and_unlisted_default(self):
        self.assertEqual(
            AICreditService.get_operation_cost(
                AICreditService.Operation.RESUME_SCREENING
            ),
            2,
        )
        self.assertEqual(
            AICreditService.get_operation_cost(
                AICreditService.Operation.INTERVIEW_QUESTION_SET
            ),
            5,
        )
        self.assertEqual(
            AICreditService.get_operation_cost(
                AICreditService.Operation.THEORY_ANSWER_EVALUATION
            ),
            1,
        )
        self.assertEqual(
            AICreditService.get_operation_cost("unconfigured_operation"),
            0,
        )

    @override_settings(
        HIREFLOW_AI_CREDIT_COSTS={
            "interview_question_set": 5,
        }
    )
    def test_monthly_credits_are_spent_before_purchased_credits_once(self):
        self.wallet.monthly_credits_remaining = 1
        self.wallet.save(update_fields=["monthly_credits_remaining"])
        AICreditTransaction.objects.create(
            company=self.company,
            subscription=self.subscription,
            transaction_type=AICreditTransaction.TransactionType.DEBIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=9,
            description="Previously consumed monthly credits.",
            idempotency_key="test-prior-monthly-debit",
        )

        consumed = AICreditService.consume(
            self.company.pk,
            AICreditService.Operation.INTERVIEW_QUESTION_SET,
            71,
        )
        repeated = AICreditService.consume(
            self.company.pk,
            AICreditService.Operation.INTERVIEW_QUESTION_SET,
            71,
        )

        self.assertTrue(consumed)
        self.assertFalse(repeated)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 0)
        self.assertEqual(self.wallet.purchased_credits_remaining, 4)
        self.assertTrue(
            AICreditTransaction.objects.filter(
                idempotency_key="ai:interview_question_set:71:monthly",
                amount=1,
            ).exists()
        )
        self.assertTrue(
            AICreditTransaction.objects.filter(
                idempotency_key="ai:interview_question_set:71:purchased",
                amount=4,
            ).exists()
        )
        self.assertEqual(
            AICreditTransaction.objects.filter(
                idempotency_key__startswith=(
                    "ai:interview_question_set:71:"
                )
            ).count(),
            2,
        )

    @override_settings(
        HIREFLOW_AI_CREDIT_COSTS={
            "interview_question_set": 5,
        }
    )
    def test_insufficient_credits_block_operation_without_debit(self):
        self.wallet.monthly_credits_remaining = 0
        self.wallet.purchased_credits_remaining = 3
        self.wallet.save(
            update_fields=[
                "monthly_credits_remaining",
                "purchased_credits_remaining",
            ]
        )
        AICreditTransaction.objects.create(
            company=self.company,
            subscription=self.subscription,
            transaction_type=AICreditTransaction.TransactionType.DEBIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=10,
            description="Previously consumed monthly credits.",
            idempotency_key="test-exhausted-monthly-debit",
        )
        AICreditTransaction.objects.create(
            company=self.company,
            subscription=self.subscription,
            transaction_type=AICreditTransaction.TransactionType.DEBIT,
            credit_source=AICreditTransaction.CreditSource.PURCHASED,
            amount=5,
            description="Previously consumed purchased credits.",
            idempotency_key="test-purchased-credit-debit",
        )

        with self.assertRaises(AICreditLimitExceeded):
            AICreditService.require_available(
                self.company.pk,
                AICreditService.Operation.INTERVIEW_QUESTION_SET,
                72,
            )
        with self.assertRaises(AICreditLimitExceeded):
            AICreditService.consume(
                self.company.pk,
                AICreditService.Operation.INTERVIEW_QUESTION_SET,
                72,
            )

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 0)
        self.assertEqual(self.wallet.purchased_credits_remaining, 3)
        self.assertFalse(
            AICreditTransaction.objects.filter(
                idempotency_key__startswith="ai:interview_question_set:72:"
            ).exists()
        )

    def test_yearly_subscription_replenishes_allowance_monthly(self):
        now = timezone.now()
        self.subscription.monthly_ai_credit_allowance = 600
        self.subscription.billing_interval = (
            SubscriptionPlan.BillingInterval.YEARLY
        )
        self.subscription.end_date = now + timedelta(days=364)
        self.subscription.save(
            update_fields=[
                "billing_interval",
                "monthly_ai_credit_allowance",
                "end_date",
            ]
        )
        self.usage.period_end = self.subscription.end_date
        self.usage.save(update_fields=["period_end"])
        self.wallet.monthly_credits_remaining = 3
        self.wallet.save(update_fields=["monthly_credits_remaining"])
        next_month = (
            SubscriptionRenewalService._add_months_from_anchor(
                self.subscription.start_date,
                1,
            )
            + timedelta(seconds=1)
        )

        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            self.subscription,
            next_month,
        )
        transaction_count = AICreditTransaction.objects.count()
        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            self.subscription,
            next_month,
        )

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 600)
        self.assertEqual(self.wallet.purchased_credits_remaining, 8)
        self.assertEqual(AICreditTransaction.objects.count(), transaction_count)

    def test_monthly_subscription_renews_allowance_at_billing_boundary(self):
        now = timezone.now()
        previous_period_end = now - timedelta(days=2)
        self.subscription.start_date = now - timedelta(days=32)
        self.subscription.end_date = now + timedelta(days=28)
        self.subscription.save(
            update_fields=["start_date", "end_date"]
        )
        self.usage.period_start = self.subscription.start_date
        self.usage.period_end = previous_period_end
        self.usage.save(update_fields=["period_start", "period_end"])
        AICreditTransaction.objects.filter(
            company=self.company,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
        ).update(created_at=previous_period_end - timedelta(days=1))
        self.wallet.monthly_credits_remaining = 2
        self.wallet.save(update_fields=["monthly_credits_remaining"])

        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            self.subscription,
            now,
        )

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 10)
        self.assertEqual(self.wallet.purchased_credits_remaining, 8)
        self.assertTrue(
            CompanySubscriptionUsage.objects.filter(
                subscription=self.subscription,
                period_start=previous_period_end,
            ).exists()
        )

    def test_active_subscription_without_wallet_is_initialized_once(self):
        AICreditWallet.objects.filter(company=self.company).delete()
        CompanySubscriptionUsage.objects.filter(
            subscription=self.subscription
        ).delete()
        AICreditTransaction.objects.filter(company=self.company).delete()

        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            self.subscription,
            timezone.now(),
        )
        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            self.subscription,
            timezone.now(),
        )

        wallet = AICreditWallet.objects.get(company=self.company)
        self.assertEqual(wallet.monthly_credits_remaining, 10)
        self.assertEqual(wallet.purchased_credits_remaining, 0)
        self.assertEqual(
            AICreditTransaction.objects.filter(
                transaction_type=AICreditTransaction.TransactionType.CREDIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
            ).count(),
            1,
        )


class AICreditConcurrencyTests(AICreditFixtureMixin, TransactionTestCase):
    reset_sequences = True

    @override_settings(
        HIREFLOW_AI_CREDIT_COSTS={
            "interview_question_set": 5,
        }
    )
    def test_concurrent_operations_cannot_overdraw_credit_wallet(self):
        company, _, _, wallet = self.create_active_subscription(
            allowance=5
        )
        wallet.purchased_credits_remaining = 0
        wallet.save(update_fields=["purchased_credits_remaining"])
        barrier = Barrier(2)

        def consume(resource_id):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return AICreditService.consume(
                    company.pk,
                    AICreditService.Operation.INTERVIEW_QUESTION_SET,
                    resource_id,
                )
            except AICreditLimitExceeded:
                return "insufficient"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(consume, (101, 102)))

        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count("insufficient"), 1)
        wallet.refresh_from_db()
        self.assertEqual(wallet.monthly_credits_remaining, 0)
        self.assertEqual(wallet.purchased_credits_remaining, 0)
        self.assertEqual(
            AICreditTransaction.objects.filter(
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
            ).count(),
            1,
        )
