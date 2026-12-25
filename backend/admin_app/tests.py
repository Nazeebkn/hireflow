
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from company_app.models import Company
from subscription_app.models import (
    AICreditPack,
    Payment,
    PaymentOrderCreationRecovery,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionPlan,
    SubscriptionRenewal,
)
from users.models import User


class AdminPaymentHistoryAPITests(TestCase):
    endpoint = "/api/admin/payments/history/"

    def setUp(self):
        self.admin = User.objects.create_user(
            email="payment-admin@example.com",
            role=User.UserRole.ADMIN,
        )
        self.company_user = User.objects.create_user(
            email="payment-company-admin@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="Acme Payments",
            industry="Technology",
            company_size="11-50",
            description="Payment history test company",
            contact_person="Finance Manager",
            contact_phone="1234567890",
            country="Test",
            state="Test",
            city="Test",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.GROWTH,
            price=Decimal("250.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            active_job_limit=5,
            monthly_publication_limit=6,
            monthly_ai_credit_allowance=7,
        )
        self.subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            plan_name="GROWTH",
            plan_price=Decimal("250.00"),
            plan_currency="INR",
            billing_interval="MONTHLY",
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        self.payment = Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            subscription_version=self.subscription.selection_version,
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            amount=Decimal("250.00"),
            currency="INR",
            status=Payment.PaymentStatus.SUCCESS,
            razorpay_order_id="order_admin_history",
            razorpay_payment_id="pay_admin_history",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_admin_can_list_cross_company_payment_history(self):
        response = self.client.get(self.endpoint)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total_count"], 1)
        transaction = response.data["transactions"][0]
        self.assertEqual(transaction["company_name"], "Acme Payments")
        self.assertEqual(transaction["payment_id"], self.payment.pk)
        self.assertEqual(transaction["plan_name"], "GROWTH")
        self.assertEqual(transaction["billing_interval"], "MONTHLY")
        self.assertEqual(transaction["amount"], "250.00")
        self.assertEqual(transaction["status"], "SUCCESS")
        self.assertEqual(transaction["transaction_category"], "NEW_SUBSCRIPTION")
        self.assertFalse(transaction["invoice_available"])
        self.assertEqual(transaction["razorpay_order_id"], "order_admin_history")
        self.assertEqual(transaction["razorpay_payment_id"], "pay_admin_history")
        self.assertEqual(
            response.data["summary"],
            {
                "today_transactions": 1,
                "total_transactions": 1,
                "successful_payments": 1,
                "pending_failed_payments": 0,
            },
        )

    def test_admin_payment_history_supports_search_status_and_pagination(self):
        response = self.client.get(
            self.endpoint,
            {
                "search": "Acme",
                "status": "SUCCESS",
                "payment_type": "SUBSCRIPTION",
                "page": 1,
                "page_size": 10,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total_count"], 1)
        self.assertEqual(response.data["current_page"], 1)
        self.assertEqual(response.data["total_pages"], 1)

        missing_response = self.client.get(
            self.endpoint,
            {"search": "No Such Company"},
        )
        self.assertEqual(missing_response.status_code, 200)
        self.assertEqual(missing_response.data["transactions"], [])
        self.assertEqual(missing_response.data["total_count"], 0)

    def test_six_records_per_page_uses_backend_pagination(self):
        for index in range(6):
            Payment.objects.create(
                company=self.company,
                payment_type=Payment.PaymentType.AI_CREDIT_PACK,
                amount=Decimal("10.00"),
                currency="INR",
                status=Payment.PaymentStatus.SUCCESS,
                razorpay_order_id=f"order_admin_page_{index}",
            )

        first_page = self.client.get(
            self.endpoint,
            {"page": 1, "page_size": 6},
        )
        second_page = self.client.get(
            self.endpoint,
            {"page": 2, "page_size": 6},
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(len(first_page.data["transactions"]), 6)
        self.assertEqual(len(second_page.data["transactions"]), 1)
        self.assertEqual(first_page.data["total_pages"], 2)
        self.assertTrue(
            {
                row["payment_id"] for row in first_page.data["transactions"]
            }.isdisjoint(
                row["payment_id"] for row in second_page.data["transactions"]
            )
        )

    def test_admin_permission_is_required(self):
        unauthenticated = APIClient()
        self.assertIn(
            unauthenticated.get(self.endpoint).status_code,
            (401, 403),
        )

        candidate = User.objects.create_user(
            email="payment-candidate-admin@example.com",
            role=User.UserRole.CANDIDATE,
        )
        candidate_client = APIClient()
        candidate_client.force_authenticate(candidate)
        self.assertEqual(candidate_client.get(self.endpoint).status_code, 403)

    def test_summary_counts_are_filtered_by_status_and_local_date_range(self):
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        Payment.objects.create(
            company=self.company,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            amount=Decimal("10.00"),
            currency="INR",
            status=Payment.PaymentStatus.PENDING,
        )
        failed = Payment.objects.create(
            company=self.company,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            amount=Decimal("15.00"),
            currency="INR",
            status=Payment.PaymentStatus.FAILED,
        )
        historical = Payment.objects.create(
            company=self.company,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            amount=Decimal("20.00"),
            currency="INR",
            status=Payment.PaymentStatus.SUCCESS,
        )
        historical_date = timezone.make_aware(
            datetime.combine(yesterday, time(hour=12)),
            timezone.get_current_timezone(),
        )
        Payment.objects.filter(pk=historical.pk).update(
            created_at=historical_date,
            paid_at=historical_date,
        )

        response = self.client.get(
            self.endpoint,
            {"start_date": today.isoformat(), "end_date": today.isoformat()},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["summary"],
            {
                "today_transactions": 3,
                "total_transactions": 3,
                "successful_payments": 1,
                "pending_failed_payments": 2,
            },
        )
        filtered = self.client.get(
            self.endpoint,
            {
                "status": Payment.PaymentStatus.PENDING,
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
            },
        )
        self.assertEqual(
            filtered.data["summary"]["pending_failed_payments"],
            1,
        )
        self.assertEqual(filtered.data["summary"]["total_transactions"], 1)

        historical_response = self.client.get(
            self.endpoint,
            {
                "start_date": yesterday.isoformat(),
                "end_date": yesterday.isoformat(),
            },
        )
        self.assertEqual(
            historical_response.data["summary"]["total_transactions"],
            1,
        )
        self.assertEqual(
            historical_response.data["summary"]["today_transactions"],
            0,
        )

    def test_category_filters_transaction_id_search_and_ai_credit_snapshots(self):
        renewal_payment = Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            amount=Decimal("250.00"),
            currency="INR",
            status=Payment.PaymentStatus.SUCCESS,
        )
        SubscriptionRenewal.objects.create(
            payment=renewal_payment,
            subscription=self.subscription,
        )
        pack = AICreditPack.objects.create(
            name="Admin history credits",
            credits=150,
            price=Decimal("30.00"),
            currency="INR",
        )
        credit_payment = Payment.objects.create(
            company=self.company,
            ai_credit_pack=pack,
            ai_credit_pack_name_snapshot="Admin history credits",
            ai_credit_credits_snapshot=150,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            amount=Decimal("30.00"),
            currency="INR",
            status=Payment.PaymentStatus.SUCCESS,
        )

        renewal_response = self.client.get(
            self.endpoint,
            {"transaction_type": "RENEWAL"},
        )
        self.assertEqual(
            [
                row["payment_id"]
                for row in renewal_response.data["transactions"]
            ],
            [renewal_payment.pk],
        )

        credit_response = self.client.get(
            self.endpoint,
            {
                "transaction_type": "AI_CREDIT_PACK",
                "search": f"#{credit_payment.pk}",
            },
        )
        self.assertEqual(credit_response.status_code, 200)
        credit_transaction = credit_response.data["transactions"][0]
        self.assertEqual(credit_transaction["payment_id"], credit_payment.pk)
        self.assertEqual(
            credit_transaction["ai_credit_pack_name"],
            "Admin history credits",
        )
        self.assertEqual(credit_transaction["ai_credit_credits"], 150)
        self.assertEqual(
            credit_response.data["summary"]["total_transactions"],
            1,
        )

        invalid_range = self.client.get(
            self.endpoint,
            {
                "start_date": "2026-12-09",
                "end_date": "2026-12-08",
            },
        )
        self.assertEqual(invalid_range.status_code, 400)


class AdminAllCompanySubscriptionsAPITests(TestCase):
    endpoint = "/api/admin/subscriptions/all-company/"
    status_endpoint = "/api/admin/subscriptions/{}/status/"

    def setUp(self):
        self.admin = User.objects.create_user(
            email="subscription-admin@example.com",
            role=User.UserRole.ADMIN,
        )
        self.company_user = User.objects.create_user(
            email="subscription-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="Acme Subscriptions",
            industry="Technology",
            company_size="11-50",
            description="Subscription listing test company",
            contact_person="Finance Manager",
            contact_phone="1234567890",
            country="Test",
            state="Test",
            city="Test",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.GROWTH,
            price=Decimal("250.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            active_job_limit=5,
            monthly_publication_limit=6,
            monthly_ai_credit_allowance=7,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_admin_can_list_company_subscriptions_with_plan_fallbacks(self):
        period_start = timezone.now()
        period_end = period_start + timedelta(days=30)
        subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=period_start,
            end_date=period_end,
        )
        self.create_payment(
            subscription,
            amount=Decimal("250.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
        )

        response = self.client.get(self.endpoint)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total_count"], 1)
        self.assertEqual(
            response.data["summary"],
            {
                "total_subscriptions": 1,
                "active_subscriptions": 1,
                "expired_subscriptions": 0,
                "total_revenue": [
                    {"currency": "INR", "amount": "250.00"},
                ],
            },
        )
        self.assertEqual(response.data["current_page"], 1)
        self.assertEqual(response.data["page_size"], 20)
        row = response.data["subscriptions"][0]
        self.assertEqual(row["company_name"], "Acme Subscriptions")
        self.assertEqual(row["subscription_id"], subscription.pk)
        self.assertEqual(row["plan_name"], "GROWTH")
        self.assertEqual(row["billing_interval"], "MONTHLY")
        self.assertEqual(row["status"], "ACTIVE")
        self.assertEqual(row["amount"], "250.00")
        self.assertEqual(row["currency"], "INR")
        self.assertIsNotNone(row["start_date"])
        self.assertIsNotNone(row["current_period_start"])
        self.assertIsNotNone(row["current_period_end"])
        self.assertIsNotNone(row["next_billing_date"])

    def test_successful_payment_revenue_is_currency_separated_and_global(self):
        yearly_inr_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.STARTER,
            price=Decimal("1200.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
            active_job_limit=2,
            monthly_publication_limit=3,
            monthly_ai_credit_allowance=4,
        )
        yearly_usd_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.BUSINESS,
            price=Decimal("2400.00"),
            currency="USD",
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
            active_job_limit=8,
            monthly_publication_limit=9,
            monthly_ai_credit_allowance=10,
        )
        yearly_inr_company = self.create_company(
            "yearly-inr-company@example.com",
            "Yearly INR Company",
        )
        yearly_usd_company = self.create_company(
            "yearly-usd-company@example.com",
            "Yearly USD Company",
        )
        monthly_usd_company = self.create_company(
            "monthly-usd-company@example.com",
            "Monthly USD Company",
        )

        monthly_inr_subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        yearly_inr_subscription = Subscription.objects.create(
            company=yearly_inr_company,
            plan=yearly_inr_plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        yearly_usd_subscription = Subscription.objects.create(
            company=yearly_usd_company,
            plan=yearly_usd_plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        monthly_usd_subscription = Subscription.objects.create(
            company=monthly_usd_company,
            plan=yearly_usd_plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
            plan_price=Decimal("360.00"),
            plan_currency="USD",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
        )
        monthly_payment = self.create_payment(
            monthly_inr_subscription,
            amount=Decimal("250.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
        )
        self.create_payment(
            yearly_inr_subscription,
            amount=Decimal("1200.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
        )
        self.create_payment(
            yearly_usd_subscription,
            amount=Decimal("2400.00"),
            currency="USD",
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
        )
        self.create_payment(
            monthly_usd_subscription,
            amount=Decimal("360.00"),
            currency="USD",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
        )
        self.create_payment(
            monthly_inr_subscription,
            amount=Decimal("900.00"),
            currency="INR",
            status=Payment.PaymentStatus.FAILED,
        )
        self.create_payment(
            yearly_usd_subscription,
            amount=Decimal("800.00"),
            currency="USD",
            status=Payment.PaymentStatus.REFUNDED,
        )
        self.create_payment(
            monthly_usd_subscription,
            amount=Decimal("700.00"),
            currency="USD",
            status=Payment.PaymentStatus.PENDING,
        )
        self.create_payment(
            monthly_inr_subscription,
            amount=Decimal("500.00"),
            currency="INR",
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
        )
        self.create_payment(
            monthly_inr_subscription,
            amount=Decimal("100.00"),
            currency="INR",
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        self.create_payment(
            yearly_usd_subscription,
            amount=Decimal("200.00"),
            currency="USD",
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
        )

        for attempt_number in range(2):
            PaymentOrderCreationRecovery.objects.create(
                payment=monthly_payment,
                company=self.company,
                status=PaymentOrderCreationRecovery.RecoveryStatus.RESOLVED,
                recovery_reason=f"Resolved retry attempt {attempt_number + 1}.",
            )
        Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.EXPIRED,
            plan_price=Decimal("9000.00"),
            plan_currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
        )
        Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.PENDING,
            plan_price=Decimal("5000.00"),
            plan_currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
        )

        first_page = self.client.get(
            self.endpoint,
            {"page": 1, "page_size": 2},
        )
        second_page = self.client.get(
            self.endpoint,
            {"page": 2, "page_size": 2},
        )
        expected_summary = {
            "total_subscriptions": 6,
            "active_subscriptions": 4,
            "expired_subscriptions": 1,
            "total_revenue": [
                {"currency": "INR", "amount": "1550.00"},
                {"currency": "USD", "amount": "2960.00"},
            ],
        }

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(first_page.data["summary"], expected_summary)
        self.assertEqual(second_page.data["summary"], expected_summary)
        self.assertEqual(len(first_page.data["subscriptions"]), 2)
        self.assertEqual(len(second_page.data["subscriptions"]), 2)

    def test_summary_is_zeroed_when_no_subscriptions_exist(self):
        response = self.client.get(self.endpoint)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["summary"],
            {
                "total_subscriptions": 0,
                "active_subscriptions": 0,
                "expired_subscriptions": 0,
                "total_revenue": [],
            },
        )

    def test_admin_subscription_list_is_newest_first_and_paginated(self):
        created_subscriptions = [
            Subscription.objects.create(
                company=self.company,
                plan=self.plan,
                status=Subscription.SubscriptionStatus.EXPIRED,
            )
            for _ in range(21)
        ]

        first_page = self.client.get(
            self.endpoint,
            {"page": 1, "page_size": 20},
        )
        second_page = self.client.get(
            self.endpoint,
            {"page": 2, "page_size": 20},
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(len(first_page.data["subscriptions"]), 20)
        self.assertEqual(len(second_page.data["subscriptions"]), 1)
        self.assertEqual(first_page.data["total_pages"], 2)
        self.assertEqual(
            first_page.data["subscriptions"][0]["subscription_id"],
            created_subscriptions[-1].pk,
        )
        self.assertTrue(
            {
                row["subscription_id"]
                for row in first_page.data["subscriptions"]
            }.isdisjoint(
                row["subscription_id"]
                for row in second_page.data["subscriptions"]
            )
        )

    def test_admin_can_schedule_cancellation_until_period_end(self):
        start_date = timezone.now()
        end_date = start_date + timedelta(days=30)
        subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=start_date,
            end_date=end_date,
        )

        response = self.client.patch(
            self.status_endpoint.format(subscription.pk),
            {"action": "SCHEDULE_CANCELLATION"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["subscription_id"], subscription.pk)
        self.assertEqual(response.data["status"], "ACTIVE")
        self.assertTrue(response.data["cancellation_scheduled"])
        self.assertIsNotNone(response.data["cancellation_requested_at"])
        self.assertIsNotNone(response.data["effective_at"])

        subscription.refresh_from_db()
        self.assertEqual(
            subscription.status,
            Subscription.SubscriptionStatus.ACTIVE,
        )
        self.assertTrue(subscription.cancel_at_period_end)
        self.assertEqual(subscription.end_date, end_date)

        list_response = self.client.get(self.endpoint)
        self.assertTrue(
            list_response.data["subscriptions"][0]["cancel_at_period_end"]
        )
        self.assertIsNotNone(
            list_response.data["subscriptions"][0][
                "cancellation_requested_at"
            ]
        )

        repeated_response = self.client.patch(
            self.status_endpoint.format(subscription.pk),
            {"action": "SCHEDULE_CANCELLATION"},
            format="json",
        )
        self.assertEqual(repeated_response.status_code, 400)

    def test_admin_cancellation_action_rejects_invalid_transitions(self):
        pending_subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.PENDING,
        )
        active_without_end_date = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )

        invalid_action_response = self.client.patch(
            self.status_endpoint.format(active_without_end_date.pk),
            {"action": "CANCELLED"},
            format="json",
        )
        self.assertEqual(invalid_action_response.status_code, 400)

        pending_response = self.client.patch(
            self.status_endpoint.format(pending_subscription.pk),
            {"action": "SCHEDULE_CANCELLATION"},
            format="json",
        )
        self.assertEqual(pending_response.status_code, 400)

        missing_period_response = self.client.patch(
            self.status_endpoint.format(active_without_end_date.pk),
            {"action": "SCHEDULE_CANCELLATION"},
            format="json",
        )
        self.assertEqual(missing_period_response.status_code, 400)

        pending_subscription.refresh_from_db()
        active_without_end_date.refresh_from_db()
        self.assertEqual(
            pending_subscription.status,
            Subscription.SubscriptionStatus.PENDING,
        )
        self.assertEqual(
            active_without_end_date.status,
            Subscription.SubscriptionStatus.ACTIVE,
        )
        self.assertFalse(active_without_end_date.cancel_at_period_end)

    def test_admin_cancellation_respects_pending_downgrade_protection(self):
        start_date = timezone.now()
        end_date = start_date + timedelta(days=30)
        subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            plan_name=self.plan.name,
            plan_price=self.plan.price,
            plan_currency=self.plan.currency,
            billing_interval=self.plan.billing_interval,
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=start_date,
            end_date=end_date,
        )
        target_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.STARTER,
            price=Decimal("100.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            active_job_limit=2,
            monthly_publication_limit=3,
            monthly_ai_credit_allowance=4,
        )
        SubscriptionDowngrade.objects.create(
            subscription=subscription,
            source_plan=self.plan,
            target_plan=target_plan,
            requested_by=self.company_user,
            source_subscription_version=subscription.selection_version,
            source_plan_name=self.plan.name,
            source_plan_price=self.plan.price,
            source_plan_currency=self.plan.currency,
            source_billing_interval=self.plan.billing_interval,
            target_plan_name=target_plan.name,
            target_plan_price=target_plan.price,
            target_plan_currency=target_plan.currency,
            target_billing_interval=target_plan.billing_interval,
            target_active_job_limit=target_plan.active_job_limit,
            target_monthly_publication_limit=(
                target_plan.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                target_plan.monthly_ai_credit_allowance
            ),
            effective_at=end_date,
            status=SubscriptionDowngrade.DowngradeStatus.PENDING,
        )

        response = self.client.patch(
            self.status_endpoint.format(subscription.pk),
            {"action": "SCHEDULE_CANCELLATION"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        subscription.refresh_from_db()
        self.assertEqual(
            subscription.status,
            Subscription.SubscriptionStatus.ACTIVE,
        )
        self.assertFalse(subscription.cancel_at_period_end)

    def test_admin_status_action_requires_admin_permissions(self):
        subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
            end_date=timezone.now() + timedelta(days=30),
        )
        endpoint = self.status_endpoint.format(subscription.pk)

        unauthenticated = APIClient()
        self.assertIn(
            unauthenticated.patch(
                endpoint,
                {"action": "SCHEDULE_CANCELLATION"},
                format="json",
            ).status_code,
            (401, 403),
        )

        candidate = User.objects.create_user(
            email="subscription-status-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        candidate_client = APIClient()
        candidate_client.force_authenticate(candidate)
        self.assertEqual(
            candidate_client.patch(
                endpoint,
                {"action": "SCHEDULE_CANCELLATION"},
                format="json",
            ).status_code,
            403,
        )

    def test_subscription_list_rejects_page_sizes_above_limit(self):
        response = self.client.get(self.endpoint, {"page_size": 101})

        self.assertEqual(response.status_code, 400)

    def test_admin_permission_is_required(self):
        unauthenticated = APIClient()
        self.assertIn(
            unauthenticated.get(self.endpoint).status_code,
            (401, 403),
        )

        candidate = User.objects.create_user(
            email="subscription-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        candidate_client = APIClient()
        candidate_client.force_authenticate(candidate)
        self.assertEqual(candidate_client.get(self.endpoint).status_code, 403)

    def create_company(self, email, company_name):
        company_user = User.objects.create_user(
            email=email,
            role=User.UserRole.COMPANY,
        )
        return Company.objects.create(
            user=company_user,
            company_name=company_name,
            industry="Technology",
            company_size="11-50",
            description="Subscription summary test company",
            contact_person="Finance Manager",
            contact_phone="1234567890",
            country="Test",
            state="Test",
            city="Test",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )

    def create_payment(
        self,
        subscription,
        amount,
        currency,
        status=Payment.PaymentStatus.SUCCESS,
        payment_type=Payment.PaymentType.SUBSCRIPTION,
        billing_interval=None,
    ):
        return Payment.objects.create(
            company=subscription.company,
            subscription=subscription,
            subscription_version=subscription.selection_version,
            payment_type=payment_type,
            amount=amount,
            currency=currency,
            status=status,
            subscription_billing_interval_snapshot=billing_interval,
        )


class AdminSubscriptionAnalyticsAPITests(TestCase):
    endpoint = "/api/admin/subscriptions/analytics/"

    def setUp(self):
        self.admin = User.objects.create_user(
            email="subscription-analytics-admin@example.com",
            role=User.UserRole.ADMIN,
        )
        self.company_user = User.objects.create_user(
            email="subscription-analytics-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="Analytics Company",
            industry="Technology",
            company_size="11-50",
            description="Subscription analytics test company",
            contact_person="Finance Manager",
            contact_phone="1234567890",
            country="Test",
            state="Test",
            city="Test",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.monthly_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.GROWTH,
            price=Decimal("250.00"),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            active_job_limit=5,
            monthly_publication_limit=6,
            monthly_ai_credit_allowance=7,
        )
        self.yearly_plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.STARTER,
            price=Decimal("1200.00"),
            currency="USD",
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
            active_job_limit=2,
            monthly_publication_limit=3,
            monthly_ai_credit_allowance=4,
        )
        self.subscription = Subscription.objects.create(
            company=self.company,
            plan=self.monthly_plan,
            plan_name=SubscriptionPlan.PlanType.GROWTH,
            plan_price=Decimal("250.00"),
            plan_currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def create_payment(
        self,
        amount,
        currency="INR",
        status=Payment.PaymentStatus.SUCCESS,
        payment_type=Payment.PaymentType.SUBSCRIPTION,
        plan_name=SubscriptionPlan.PlanType.GROWTH,
        billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
    ):
        return Payment.objects.create(
            company=self.company,
            subscription=self.subscription,
            subscription_version=self.subscription.selection_version,
            subscription_plan_name_snapshot=plan_name,
            subscription_billing_interval_snapshot=billing_interval,
            payment_type=payment_type,
            amount=amount,
            currency=currency,
            status=status,
            paid_at=timezone.now(),
        )

    def test_revenue_uses_successful_payment_amounts_and_separates_currency(self):
        monthly = self.create_payment(Decimal("250.00"))
        yearly = self.create_payment(
            Decimal("1200.00"),
            currency="USD",
            plan_name=SubscriptionPlan.PlanType.STARTER,
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
        )
        self.create_payment(
            Decimal("50.00"),
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        self.create_payment(
            Decimal("100.00"),
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
        )
        self.create_payment(
            Decimal("500.00"),
            status=Payment.PaymentStatus.FAILED,
        )
        self.create_payment(
            Decimal("600.00"),
            status=Payment.PaymentStatus.PENDING,
        )
        self.create_payment(
            Decimal("700.00"),
            status=Payment.PaymentStatus.REFUNDED,
        )
        self.create_payment(
            Decimal("800.00"),
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
        )
        for reason in ("first retry recovery", "second retry recovery"):
            PaymentOrderCreationRecovery.objects.create(
                payment=monthly,
                company=self.company,
                status=PaymentOrderCreationRecovery.RecoveryStatus.RESOLVED,
                recovery_reason=reason,
            )

        response = self.client.get(self.endpoint)

        self.assertEqual(response.status_code, 200)
        for dataset_name in (
            "subscription_growth",
            "status_distribution",
            "revenue_trend",
            "plan_distribution",
        ):
            self.assertIsInstance(response.data[dataset_name], list)
        self.assertEqual(response.data["summary"]["total_subscriptions"], 1)
        self.assertEqual(
            response.data["summary"]["total_revenue"],
            [
                {"currency": "INR", "amount": "400.00"},
                {"currency": "USD", "amount": "1200.00"},
            ],
        )
        self.assertEqual(
            sum(point["count"] for point in response.data["status_distribution"]),
            1,
        )
        self.assertEqual(
            sum(point["count"] for point in response.data["plan_distribution"]),
            1,
        )
        self.assertEqual(yearly.subscription_billing_interval_snapshot, "YEARLY")

    def test_filters_apply_to_complete_analytics_dataset(self):
        self.create_payment(Decimal("250.00"))
        self.create_payment(
            Decimal("1200.00"),
            currency="USD",
            plan_name=SubscriptionPlan.PlanType.STARTER,
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
        )
        today = timezone.localdate()
        response = self.client.get(
            self.endpoint,
            {
                "start_date": (today - timedelta(days=1)).isoformat(),
                "end_date": today.isoformat(),
                "granularity": "YEARLY",
                "status": Subscription.SubscriptionStatus.ACTIVE,
                "plan": SubscriptionPlan.PlanType.GROWTH,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["filters"]["granularity"], "YEARLY")
        self.assertEqual(response.data["summary"]["total_subscriptions"], 1)
        self.assertEqual(
            response.data["summary"]["total_revenue"],
            [{"currency": "INR", "amount": "250.00"}],
        )

    def test_date_range_includes_local_start_and_excludes_next_day_boundary(self):
        today = timezone.localdate()
        start_date = today - timedelta(days=1)
        timezone_info = timezone.get_current_timezone()
        start_at = timezone.make_aware(
            datetime.combine(start_date, time.min),
            timezone_info,
        )
        end_before = timezone.make_aware(
            datetime.combine(today + timedelta(days=1), time.min),
            timezone_info,
        )
        included_payment = self.create_payment(Decimal("250.00"))
        excluded_payment = self.create_payment(Decimal("300.00"))
        Payment.objects.filter(pk=included_payment.pk).update(paid_at=start_at)
        Payment.objects.filter(pk=excluded_payment.pk).update(
            paid_at=end_before,
        )

        response = self.client.get(
            self.endpoint,
            {
                "start_date": start_date.isoformat(),
                "end_date": today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["summary"]["total_revenue"],
            [{"currency": "INR", "amount": "250.00"}],
        )

    def test_rejects_invalid_date_ranges_and_unknown_filters(self):
        today = timezone.localdate()
        reversed_dates = self.client.get(
            self.endpoint,
            {
                "start_date": today.isoformat(),
                "end_date": (today - timedelta(days=1)).isoformat(),
            },
        )
        unknown_status = self.client.get(
            self.endpoint,
            {"status": "NOT_A_SUBSCRIPTION_STATUS"},
        )

        self.assertEqual(reversed_dates.status_code, 400)
        self.assertEqual(unknown_status.status_code, 400)

    def test_analytics_endpoint_requires_admin_permissions(self):
        unauthenticated = APIClient()
        self.assertIn(
            unauthenticated.get(self.endpoint).status_code,
            (401, 403),
        )
        candidate = User.objects.create_user(
            email="subscription-analytics-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        candidate_client = APIClient()
        candidate_client.force_authenticate(candidate)

        self.assertEqual(candidate_client.get(self.endpoint).status_code, 403)
