from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient

from company_app.models import Company
from company_app.services.payment.company_subscription_payment_service import (
    CompanySubscriptionPaymentService,
)
from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionPlan,
    SubscriptionRenewal,
    SubscriptionUpgrade,
)
from users.models import User


class CompanyPaymentHistoryAPITests(TestCase):
    endpoint = "/api/company/subscriptions/payments/history/"

    def setUp(self):
        self.company_user = User.objects.create_user(
            email="payment-history-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = self.create_company(
            self.company_user,
            "Payment History Company",
        )
        self.other_company_user = User.objects.create_user(
            email="payment-history-other@example.com",
            role=User.UserRole.COMPANY,
        )
        self.other_company = self.create_company(
            self.other_company_user,
            "Other Payment History Company",
        )
        self.candidate_user = User.objects.create_user(
            email="payment-history-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.company_user)
        self.starter = self.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "100.00",
        )
        self.growth = self.create_plan(
            SubscriptionPlan.PlanType.GROWTH,
            "250.00",
        )

    @staticmethod
    def create_company(user, name):
        return Company.objects.create(
            user=user,
            company_name=name,
            industry="Technology",
            company_size="1-10",
            description="Payment history API test company",
            contact_person="Hiring Manager",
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
            price=Decimal(price),
            currency="INR",
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            active_job_limit=2,
            monthly_publication_limit=3,
            monthly_ai_credit_allowance=4,
        )

    def create_subscription(self, company=None, plan=None):
        plan = plan or self.starter
        return Subscription.objects.create(
            company=company or self.company,
            plan=plan,
            plan_name=plan.name,
            plan_price=plan.price,
            plan_currency=plan.currency,
            billing_interval=plan.billing_interval,
            active_job_limit=plan.active_job_limit,
            monthly_publication_limit=plan.monthly_publication_limit,
            monthly_ai_credit_allowance=plan.monthly_ai_credit_allowance,
            status=Subscription.SubscriptionStatus.EXPIRED,
        )

    def create_payment(
        self,
        company=None,
        payment_type=Payment.PaymentType.SUBSCRIPTION,
        payment_status=Payment.PaymentStatus.PENDING,
        subscription=None,
        subscription_version=None,
        razorpay_order_id=None,
        razorpay_payment_id=None,
    ):
        return Payment.objects.create(
            company=company or self.company,
            subscription=subscription,
            subscription_version=subscription_version,
            payment_type=payment_type,
            amount=Decimal("100.00"),
            currency="INR",
            status=payment_status,
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
        )

    @staticmethod
    def set_created_at(payment, created_at):
        Payment.objects.filter(pk=payment.pk).update(created_at=created_at)
        payment.refresh_from_db()

    def test_company_scope_ignores_client_supplied_company_id(self):
        own_payment = self.create_payment()
        self.create_payment(company=self.other_company)

        response = self.client.get(
            self.endpoint,
            {"company_id": self.other_company.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["payment_id"] for row in response.data["transactions"]],
            [own_payment.pk],
        )
        self.assertEqual(response.data["total_count"], 1)

    def test_company_history_filters_and_summary_are_company_scoped(self):
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        successful_payment = self.create_payment(
            payment_status=Payment.PaymentStatus.SUCCESS,
        )
        failed_credit_payment = self.create_payment(
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            payment_status=Payment.PaymentStatus.FAILED,
        )
        historical_payment = self.create_payment()
        historical_date = timezone.make_aware(
            datetime.combine(yesterday, time(hour=12)),
            timezone.get_current_timezone(),
        )
        Payment.objects.filter(pk=historical_payment.pk).update(
            created_at=historical_date,
            paid_at=historical_date,
        )
        self.create_payment(
            company=self.other_company,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            razorpay_payment_id="pay-other-company-history",
        )

        today_response = self.client.get(
            self.endpoint,
            {
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
            },
        )
        self.assertEqual(today_response.status_code, 200)
        self.assertEqual(
            {
                row["payment_id"]
                for row in today_response.data["transactions"]
            },
            {successful_payment.pk, failed_credit_payment.pk},
        )
        self.assertEqual(
            today_response.data["summary"],
            {
                "today_transactions": 2,
                "total_transactions": 2,
                "successful_payments": 1,
                "pending_failed_payments": 1,
            },
        )

        filtered_response = self.client.get(
            self.endpoint,
            {
                "transaction_type": "AI_CREDIT_PACK",
                "status": Payment.PaymentStatus.FAILED,
                "search": f"#{failed_credit_payment.pk}",
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
            },
        )
        self.assertEqual(filtered_response.status_code, 200)
        self.assertEqual(
            [
                row["payment_id"]
                for row in filtered_response.data["transactions"]
            ],
            [failed_credit_payment.pk],
        )
        self.assertEqual(
            filtered_response.data["summary"]["total_transactions"],
            1,
        )

        other_company_search = self.client.get(
            self.endpoint,
            {"search": "pay-other-company-history"},
        )
        self.assertEqual(other_company_search.status_code, 200)
        self.assertEqual(
            other_company_search.data["transactions"],
            [],
        )
        self.assertEqual(
            other_company_search.data["summary"]["total_transactions"],
            0,
        )

        historical_response = self.client.get(
            self.endpoint,
            {
                "start_date": yesterday.isoformat(),
                "end_date": yesterday.isoformat(),
            },
        )
        self.assertEqual(historical_response.status_code, 200)
        self.assertEqual(
            [
                row["payment_id"]
                for row in historical_response.data["transactions"]
            ],
            [historical_payment.pk],
        )

    def test_results_are_newest_first_and_paginated_with_total_count(self):
        now = timezone.now()
        older = self.create_payment()
        self.set_created_at(older, now - timedelta(days=3))
        older.paid_at = now - timedelta(hours=30)
        older.save(update_fields=["paid_at"])

        middle = self.create_payment()
        self.set_created_at(middle, now - timedelta(days=2))
        middle.paid_at = now - timedelta(hours=10)
        middle.save(update_fields=["paid_at"])

        newest = self.create_payment()
        self.set_created_at(newest, now - timedelta(hours=4))

        first_page = self.client.get(
            self.endpoint,
            {"page": 1, "page_size": 2},
        )
        second_page = self.client.get(
            self.endpoint,
            {"page": 2, "page_size": 2},
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(
            [row["payment_id"] for row in first_page.data["transactions"]],
            [newest.pk, middle.pk],
        )
        self.assertEqual(
            [row["payment_id"] for row in second_page.data["transactions"]],
            [older.pk],
        )
        self.assertEqual(first_page.data["total_count"], 3)
        self.assertEqual(first_page.data["current_page"], 1)
        self.assertEqual(first_page.data["page_size"], 2)
        self.assertEqual(first_page.data["total_pages"], 2)
        self.assertEqual(
            parse_datetime(
                first_page.data["transactions"][0]["payment_date"]
            ),
            newest.created_at,
        )
        self.assertEqual(
            parse_datetime(
                first_page.data["transactions"][1]["payment_date"]
            ),
            middle.paid_at,
        )

    def test_subscription_payments_distinguish_new_subscription_and_renewal(
        self,
    ):
        subscription = self.create_subscription()
        new_payment = self.create_payment(
            subscription=subscription,
            subscription_version=subscription.selection_version,
        )
        renewal_payment = self.create_payment(
            subscription=subscription,
            subscription_version=subscription.selection_version,
        )
        SubscriptionRenewal.objects.create(
            payment=renewal_payment,
            subscription=subscription,
        )

        response = self.client.get(self.endpoint)
        transactions = {
            row["payment_id"]: row for row in response.data["transactions"]
        }

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            transactions[new_payment.pk]["transaction_category"],
            "NEW_SUBSCRIPTION",
        )
        self.assertEqual(
            transactions[new_payment.pk]["plan_name"],
            SubscriptionPlan.PlanType.STARTER,
        )
        self.assertEqual(
            transactions[renewal_payment.pk]["transaction_category"],
            "RENEWAL",
        )
        self.assertEqual(
            transactions[renewal_payment.pk]["plan_name"],
            SubscriptionPlan.PlanType.STARTER,
        )

    def test_upgrade_and_downgrade_categories_use_related_plan_snapshots(self):
        subscription = self.create_subscription()
        now = timezone.now()
        upgrade_payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
            subscription=subscription,
            subscription_version=subscription.selection_version,
        )
        SubscriptionUpgrade.objects.create(
            subscription=subscription,
            source_plan=self.starter,
            target_plan=self.growth,
            payment=upgrade_payment,
            source_subscription_version=subscription.selection_version,
            source_plan_name="STARTER",
            source_plan_price=Decimal("100.00"),
            source_plan_currency="INR",
            source_billing_interval="MONTHLY",
            source_start_date=now - timedelta(days=10),
            source_end_date=now + timedelta(days=20),
            target_plan_name="GROWTH",
            target_plan_price=Decimal("250.00"),
            target_plan_currency="INR",
            target_billing_interval="MONTHLY",
            target_active_job_limit=5,
            target_monthly_publication_limit=6,
            target_monthly_ai_credit_allowance=7,
            unused_value_credit=Decimal("0.00"),
            upgrade_amount=Decimal("150.00"),
            quoted_at=now,
        )

        downgrade_payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            subscription=subscription,
            subscription_version=subscription.selection_version,
        )
        SubscriptionDowngrade.objects.create(
            subscription=subscription,
            source_plan=self.growth,
            target_plan=self.starter,
            payment=downgrade_payment,
            source_subscription_version=subscription.selection_version,
            source_plan_name="GROWTH",
            source_plan_price=Decimal("250.00"),
            source_plan_currency="INR",
            source_billing_interval="MONTHLY",
            target_plan_name="STARTER",
            target_plan_price=Decimal("100.00"),
            target_plan_currency="INR",
            target_billing_interval="MONTHLY",
            target_active_job_limit=2,
            target_monthly_publication_limit=3,
            target_monthly_ai_credit_allowance=4,
            effective_at=now + timedelta(days=1),
        )

        response = self.client.get(self.endpoint)
        transactions = {
            row["payment_id"]: row for row in response.data["transactions"]
        }

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            transactions[upgrade_payment.pk]["transaction_category"],
            "UPGRADE",
        )
        self.assertEqual(
            transactions[upgrade_payment.pk]["source_plan_name"],
            "STARTER",
        )
        self.assertEqual(
            transactions[upgrade_payment.pk]["target_plan_name"],
            "GROWTH",
        )
        self.assertEqual(
            transactions[downgrade_payment.pk]["transaction_category"],
            "DOWNGRADE",
        )
        self.assertEqual(
            transactions[downgrade_payment.pk]["source_plan_name"],
            "GROWTH",
        )
        self.assertEqual(
            transactions[downgrade_payment.pk]["target_plan_name"],
            "STARTER",
        )
        self.assertEqual(response.data["total_count"], 2)

    def test_statuses_and_missing_razorpay_references_are_preserved(self):
        expected_statuses = (
            Payment.PaymentStatus.PENDING,
            Payment.PaymentStatus.SUCCESS,
            Payment.PaymentStatus.FAILED,
            Payment.PaymentStatus.REFUNDED,
        )
        payments = {
            status: self.create_payment(
                payment_type=Payment.PaymentType.AI_CREDIT_PACK,
                payment_status=status,
                razorpay_order_id=(
                    "order_history_success"
                    if status == Payment.PaymentStatus.SUCCESS
                    else None
                ),
                razorpay_payment_id=(
                    "pay_history_success"
                    if status == Payment.PaymentStatus.SUCCESS
                    else None
                ),
            )
            for status in expected_statuses
        }

        response = self.client.get(self.endpoint)
        transactions = {
            row["payment_id"]: row for row in response.data["transactions"]
        }

        self.assertEqual(response.status_code, 200)
        for expected_status, payment in payments.items():
            transaction = transactions[payment.pk]
            self.assertEqual(transaction["status"], expected_status)
            self.assertEqual(
                transaction["transaction_category"],
                "AI_CREDIT_PACK",
            )
            self.assertEqual(transaction["payment_type"], "AI_CREDIT_PACK")
            self.assertEqual(transaction["amount"], "100.00")
            self.assertEqual(transaction["currency"], "INR")
            if expected_status == Payment.PaymentStatus.SUCCESS:
                self.assertEqual(
                    transaction["razorpay_order_id"],
                    "order_history_success",
                )
                self.assertEqual(
                    transaction["razorpay_payment_id"],
                    "pay_history_success",
                )
            else:
                self.assertIsNone(transaction["razorpay_order_id"])
                self.assertIsNone(transaction["razorpay_payment_id"])
            self.assertIsNone(transaction["plan_name"])

    def test_missing_subscription_relation_does_not_invent_plan_category(self):
        payment = self.create_payment()

        response = self.client.get(self.endpoint)

        self.assertEqual(response.status_code, 200)
        transaction = response.data["transactions"][0]
        self.assertEqual(transaction["payment_id"], payment.pk)
        self.assertIsNone(transaction["transaction_category"])
        self.assertIsNone(transaction["plan_name"])

    def test_outdated_subscription_version_does_not_expose_plan_name(self):
        subscription = self.create_subscription()
        payment = self.create_payment(
            subscription=subscription,
            subscription_version=subscription.selection_version,
        )
        Subscription.objects.filter(pk=subscription.pk).update(
            selection_version=subscription.selection_version + 1
        )

        response = self.client.get(self.endpoint)
        transaction = response.data["transactions"][0]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(transaction["payment_id"], payment.pk)
        self.assertEqual(
            transaction["transaction_category"],
            "NEW_SUBSCRIPTION",
        )
        self.assertIsNone(transaction["plan_name"])

    def test_empty_history_and_invalid_pagination(self):
        response = self.client.get(self.endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["transactions"], [])
        self.assertEqual(response.data["total_count"], 0)
        self.assertEqual(response.data["current_page"], 1)
        self.assertEqual(response.data["page_size"], 20)
        self.assertEqual(response.data["total_pages"], 0)
        self.assertEqual(
            response.data["summary"],
            {
                "today_transactions": 0,
                "total_transactions": 0,
                "successful_payments": 0,
                "pending_failed_payments": 0,
            },
        )

        for query in (
            {"page": "0"},
            {"page": "invalid"},
            {"page_size": "0"},
            {"page_size": "101"},
            {"transaction_type": "UNSUPPORTED"},
            {
                "start_date": "2026-12-09",
                "end_date": "2026-12-08",
            },
        ):
            with self.subTest(query=query):
                invalid_response = self.client.get(self.endpoint, query)
                self.assertEqual(invalid_response.status_code, 400)

    def test_excessively_large_page_is_rejected(self):
        response = self.client.get(
            self.endpoint,
            {"page": "2147483648"},
        )

        self.assertEqual(response.status_code, 400)

    def test_normal_page_numbers_are_accepted(self):
        self.create_payment()
        self.create_payment()

        for page in (1, 2):
            with self.subTest(page=page):
                response = self.client.get(
                    self.endpoint,
                    {"page": page, "page_size": 1},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["current_page"], page)
                self.assertEqual(len(response.data["transactions"]), 1)

    def test_authentication_and_company_role_are_required(self):
        unauthenticated_client = APIClient()
        self.assertIn(
            unauthenticated_client.get(self.endpoint).status_code,
            (401, 403),
        )

        candidate_client = APIClient()
        candidate_client.force_authenticate(self.candidate_user)
        self.assertEqual(candidate_client.get(self.endpoint).status_code, 403)

    def test_get_history_does_not_mutate_or_start_payment_operations(self):
        payment = self.create_payment(
            payment_status=Payment.PaymentStatus.PENDING,
        )
        original_updated_at = payment.updated_at
        original_count = Payment.objects.count()

        with (
            patch.object(
                CompanySubscriptionPaymentService,
                "create_order",
            ) as create_order,
            patch.object(
                CompanySubscriptionPaymentService,
                "create_renewal_order",
            ) as create_renewal_order,
            patch.object(
                CompanySubscriptionPaymentService,
                "reconcile_pending_payment",
            ) as reconcile,
            patch.object(
                CompanySubscriptionPaymentService,
                "verify_payment",
            ) as verify,
        ):
            response = self.client.get(self.endpoint)

        payment.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Payment.objects.count(), original_count)
        self.assertEqual(payment.status, Payment.PaymentStatus.PENDING)
        self.assertEqual(payment.updated_at, original_updated_at)
        create_order.assert_not_called()
        create_renewal_order.assert_not_called()
        reconcile.assert_not_called()
        verify.assert_not_called()
