import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import uuid4

from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from razorpay.errors import SignatureVerificationError
from rest_framework.test import APIClient

from company_app.models import Company
from subscription_app.models import (
    AICreditPack,
    AICreditTransaction,
    AICreditWallet,
    CompanySubscriptionUsage,
    Payment,
    Subscription,
    SubscriptionPlan,
)
from subscription_app.services.payment.razorpay_webhook_service import (
    RazorpayWebhookService,
)
from subscription_app.services.subscription.ai_credit_service import (
    AICreditService,
)
from users.models import User


@override_settings(
    RAZORPAY_KEY_ID="rzp_test_hireflow",
    RAZORPAY_KEY_SECRET="test-secret",
    RAZORPAY_WEBHOOK_SECRET="test-webhook-secret",
    HIREFLOW_AI_CREDIT_COSTS={"interview_question_set": 5},
)
class AICreditPurchaseIntegrationTests(TransactionTestCase):
    endpoint = "/api/company/ai-credit-packs/"
    payment_verify_endpoint = "/api/company/subscriptions/payments/verify/"
    webhook_endpoint = "/api/company/subscriptions/payments/webhook/"
    reset_sequences = True

    def setUp(self):
        self.user, self.company = self.create_company("purchase")
        self.other_user, self.other_company = self.create_company("other")
        now = timezone.now()
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.STARTER,
            price=Decimal("100.00"),
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
            active_job_limit=10,
            monthly_publication_limit=20,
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
            monthly_publication_limit=self.plan.monthly_publication_limit,
            monthly_ai_credit_allowance=4,
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=now,
            end_date=now + timedelta(days=30),
        )
        CompanySubscriptionUsage.objects.create(
            company=self.company,
            subscription=self.subscription,
            period_start=self.subscription.start_date,
            period_end=self.subscription.end_date,
        )
        self.wallet = AICreditWallet.objects.create(
            company=self.company,
            monthly_credits_remaining=4,
        )
        AICreditTransaction.objects.create(
            company=self.company,
            subscription=self.subscription,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=4,
            description="Monthly subscription allowance",
            idempotency_key=f"purchase-test-monthly-{self.company.pk}",
        )
        self.pack, _ = AICreditPack.objects.get_or_create(
            name="Starter",
            defaults={
                "credits": 100,
                "price": None,
                "currency": "INR",
                "is_active": False,
            },
        )
        self.pack.price = Decimal("50.00")
        self.pack.currency = "INR"
        self.pack.is_active = True
        self.pack.save(update_fields=["price", "currency", "is_active"])
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    @staticmethod
    def create_company(label):
        user = User.objects.create_user(
            email=f"{label}-{uuid4().hex}@example.com",
            role=User.UserRole.COMPANY,
        )
        company = Company.objects.create(
            user=user,
            company_name=f"{label.title()} AI Credit Company",
            industry="Technology",
            company_size="1-10",
            description="AI credit purchase integration test",
            contact_person="Billing Contact",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        return user, company

    def create_sdk_client(self, payment_status="captured"):
        sdk_client = Mock()

        def create_order(data):
            payment = Payment.objects.filter(
                company=self.company,
                payment_type=Payment.PaymentType.AI_CREDIT_PACK,
                status=Payment.PaymentStatus.PENDING,
                razorpay_order_id__isnull=True,
            ).order_by("-pk").first()
            self.assertIsNotNone(payment)
            self.assertIsNone(payment.razorpay_order_id)
            return {
                **data,
                "id": f"order_test_ai_credit_{payment.pk}",
            }

        sdk_client.order.create.side_effect = create_order
        sdk_client.order.fetch.side_effect = lambda order_id: {
            "id": order_id,
            "amount": 5000,
            "currency": "INR",
        }
        sdk_client.payment.fetch.return_value = {
            "id": "pay_test_ai_credit",
            "order_id": "order_test_ai_credit",
            "amount": 5000,
            "currency": "INR",
            "status": payment_status,
        }
        sdk_client.utility.verify_payment_signature.return_value = None
        sdk_client.utility.verify_webhook_signature.return_value = None
        return sdk_client

    def create_order(self, sdk_client=None):
        sdk_client = sdk_client or self.create_sdk_client()
        with patch(
            "company_app.services.payment."
            "company_subscription_payment_service.razorpay.Client",
            return_value=sdk_client,
        ):
            response = self.client.post(
                f"{self.endpoint}{self.pack.pk}/orders/",
                {},
                format="json",
            )
        return response, sdk_client

    def verify_order(self, order_id, sdk_client, payment_id="pay_test_ai_credit"):
        sdk_client.payment.fetch.return_value.update(
            {
                "id": payment_id,
                "order_id": order_id,
            }
        )
        with patch(
            "company_app.services.payment."
            "company_subscription_payment_service.razorpay.Client",
            return_value=sdk_client,
        ):
            return self.client.post(
                self.payment_verify_endpoint,
                {
                    "razorpay_order_id": order_id,
                    "razorpay_payment_id": payment_id,
                    "razorpay_signature": "a" * 64,
                },
                format="json",
            )

    def make_capture_event(self, order_id, payment_id):
        return json.dumps(
            {
                "event": "payment.captured",
                "created_at": int(timezone.now().timestamp()),
                "payload": {
                    "payment": {
                        "entity": {
                            "id": payment_id,
                            "order_id": order_id,
                            "amount": 5000,
                            "currency": "INR",
                            "status": "captured",
                        }
                    }
                },
            }
        ).encode("utf-8")

    def test_purchase_uses_admin_price_and_grants_after_server_verification(self):
        options_response = self.client.get(self.endpoint)
        self.assertEqual(options_response.status_code, 200)
        self.assertEqual(
            options_response.data["monthly_ai_credits_remaining"],
            4,
        )
        self.assertEqual(
            options_response.data["purchased_ai_credits_remaining"],
            0,
        )
        starter = next(
            row
            for row in options_response.data["packages"]
            if row["id"] == self.pack.pk
        )
        self.assertEqual(starter["price"], "50.00")
        self.assertEqual(starter["credits"], 100)

        order_response, sdk_client = self.create_order()
        self.assertEqual(order_response.status_code, 201)
        payment = Payment.objects.get(pk=order_response.data["payment_id"])
        self.assertEqual(payment.status, Payment.PaymentStatus.PENDING)
        self.assertEqual(payment.ai_credit_credits_snapshot, 100)
        self.assertEqual(payment.amount, Decimal("50.00"))

        verification_response = self.verify_order(
            order_response.data["razorpay_order_id"],
            sdk_client,
        )
        self.assertEqual(verification_response.status_code, 200)
        self.assertEqual(
            verification_response.data["payment_status"],
            Payment.PaymentStatus.SUCCESS,
        )
        self.assertEqual(
            verification_response.data["purchased_credits_remaining"],
            100,
        )
        self.assertEqual(
            AICreditTransaction.objects.filter(
                payment=payment,
                transaction_type=AICreditTransaction.TransactionType.CREDIT,
            ).count(),
            1,
        )
        history_response = self.client.get(
            "/api/company/subscriptions/payments/history/",
            {"page_size": 100},
        )
        self.assertEqual(history_response.status_code, 200)
        purchase_history = next(
            row
            for row in history_response.data["transactions"]
            if row["payment_id"] == payment.pk
        )
        self.assertEqual(purchase_history["ai_credit_pack_name"], "Starter")
        self.assertEqual(purchase_history["ai_credit_credits"], 100)

        repeated_response = self.verify_order(
            order_response.data["razorpay_order_id"],
            sdk_client,
        )
        self.assertEqual(repeated_response.status_code, 200)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 4)
        self.assertEqual(self.wallet.purchased_credits_remaining, 100)

        self.assertTrue(
            AICreditService.consume(
                self.company.pk,
                AICreditService.Operation.INTERVIEW_QUESTION_SET,
                7101,
            )
        )
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 0)
        self.assertEqual(self.wallet.purchased_credits_remaining, 99)

        options_after_purchase = self.client.get(self.endpoint)
        self.assertEqual(
            options_after_purchase.data["monthly_ai_credits_remaining"],
            0,
        )
        self.assertEqual(
            options_after_purchase.data["purchased_ai_credits_remaining"],
            99,
        )
        subscription_usage_response = self.client.get(
            reverse("company-active-subscription")
        )
        self.assertEqual(subscription_usage_response.status_code, 200)
        self.assertEqual(
            subscription_usage_response.data["usage"][
                "monthly_ai_credits_remaining"
            ],
            0,
        )
        self.assertEqual(
            subscription_usage_response.data["usage"][
                "purchased_ai_credits_remaining"
            ],
            99,
        )

    def test_failed_or_authorized_payment_never_grants_credits(self):
        for payment_status, expected_status in (
            ("failed", 400),
            ("authorized", 409),
        ):
            with self.subTest(payment_status=payment_status):
                sdk_client = self.create_sdk_client(payment_status)
                order_response, _ = self.create_order(sdk_client)
                response = self.verify_order(
                    order_response.data["razorpay_order_id"],
                    sdk_client,
                    payment_id=f"pay_{payment_status}_ai_credit",
                )
                self.assertEqual(response.status_code, expected_status)
                self.wallet.refresh_from_db()
                self.assertEqual(
                    self.wallet.purchased_credits_remaining,
                    0,
                )
                payment = Payment.objects.get(
                    pk=order_response.data["payment_id"]
                )
                self.assertEqual(payment.status, Payment.PaymentStatus.PENDING)
                self.assertFalse(
                    AICreditTransaction.objects.filter(
                        payment=payment,
                        credit_source=(
                            AICreditTransaction.CreditSource.PURCHASED
                        ),
                    ).exists()
                )

    def test_invalid_signature_and_wrong_company_cannot_grant_credits(self):
        order_response, sdk_client = self.create_order()
        sdk_client.utility.verify_payment_signature.side_effect = (
            SignatureVerificationError("invalid signature")
        )
        with patch(
            "company_app.services.payment."
            "company_subscription_payment_service.razorpay.Client",
            return_value=sdk_client,
        ):
            invalid_signature_response = self.client.post(
                self.payment_verify_endpoint,
                {
                    "razorpay_order_id": order_response.data[
                        "razorpay_order_id"
                    ],
                    "razorpay_payment_id": "pay_test_ai_credit",
                    "razorpay_signature": "b" * 64,
                },
                format="json",
            )
        self.assertEqual(invalid_signature_response.status_code, 400)

        self.client.force_authenticate(self.other_user)
        cross_company_response = self.client.post(
            self.payment_verify_endpoint,
            {
                "razorpay_order_id": order_response.data[
                    "razorpay_order_id"
                ],
                "razorpay_payment_id": "pay_test_ai_credit",
                "razorpay_signature": "a" * 64,
            },
            format="json",
        )
        self.assertEqual(cross_company_response.status_code, 404)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.purchased_credits_remaining, 0)

        self.client.force_authenticate(self.other_user)
        other_options = self.client.get(self.endpoint)
        self.assertEqual(
            other_options.data["purchased_ai_credits_remaining"],
            0,
        )
        self.assertFalse(
            AICreditTransaction.objects.filter(
                company=self.other_company,
                credit_source=AICreditTransaction.CreditSource.PURCHASED,
            ).exists()
        )

    def test_webhook_retries_are_idempotent_and_invalid_signature_is_rejected(
        self,
    ):
        order_response, sdk_client = self.create_order()
        raw_body = self.make_capture_event(
            order_response.data["razorpay_order_id"],
            "pay_test_ai_credit",
        )
        with patch(
            "subscription_app.services.payment."
            "razorpay_webhook_service.razorpay.Client",
            return_value=sdk_client,
        ):
            first_response = self.client.post(
                self.webhook_endpoint,
                raw_body,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE="c" * 64,
            )
            repeated_response = self.client.post(
                self.webhook_endpoint,
                raw_body,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE="c" * 64,
            )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(first_response.data["result"], "processed")
        self.assertEqual(repeated_response.status_code, 200)
        self.assertEqual(repeated_response.data["result"], "duplicate")
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.purchased_credits_remaining, 100)
        self.assertEqual(
            AICreditTransaction.objects.filter(
                idempotency_key=(
                    f"ai-credit-purchase-{order_response.data['payment_id']}"
                )
            ).count(),
            1,
        )

        second_order_response, second_sdk_client = self.create_order(
            self.create_sdk_client()
        )
        second_sdk_client.utility.verify_webhook_signature.side_effect = (
            SignatureVerificationError("invalid webhook signature")
        )
        with patch(
            "subscription_app.services.payment."
            "razorpay_webhook_service.razorpay.Client",
            return_value=second_sdk_client,
        ):
            invalid_signature_response = self.client.post(
                self.webhook_endpoint,
                self.make_capture_event(
                    second_order_response.data["razorpay_order_id"],
                    "pay_test_ai_credit",
                ),
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE="d" * 64,
            )
        self.assertEqual(invalid_signature_response.status_code, 400)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.purchased_credits_remaining, 100)

    def test_concurrent_capture_callbacks_create_one_credit_grant(self):
        payment = Payment.objects.create(
            company=self.company,
            ai_credit_pack=self.pack,
            ai_credit_pack_name_snapshot=self.pack.name,
            ai_credit_credits_snapshot=self.pack.credits,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            amount=self.pack.price,
            currency=self.pack.currency,
            status=Payment.PaymentStatus.PENDING,
            razorpay_order_id="order_concurrent_ai_credit",
            order_creation_status=Payment.OrderCreationStatus.CREATED,
        )
        raw_body = self.make_capture_event(
            payment.razorpay_order_id,
            "pay_concurrent_ai_credit",
        )
        barrier = Barrier(2)

        def process_callback():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return RazorpayWebhookService.process_event(
                    raw_body,
                    "e" * 64,
                )
            finally:
                close_old_connections()

        sdk_client = self.create_sdk_client()
        with patch(
            "subscription_app.services.payment."
            "razorpay_webhook_service.razorpay.Client",
            return_value=sdk_client,
        ), ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: process_callback(), range(2)))

        self.assertCountEqual(
            [result["result"] for result in results],
            ["processed", "duplicate"],
        )
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.purchased_credits_remaining, 100)
        self.assertEqual(
            AICreditTransaction.objects.filter(payment=payment).count(),
            1,
        )

    def test_custom_package_uses_purchase_snapshots_after_package_edit(self):
        self.pack.name = "Custom Research Credits"
        self.pack.credits = 240
        self.pack.save(update_fields=["name", "credits", "updated_at"])

        options = self.client.get(self.endpoint)
        custom_pack = next(
            row for row in options.data["packages"]
            if row["id"] == self.pack.pk
        )
        self.assertEqual(custom_pack["credits"], 240)
        self.assertEqual(custom_pack["name"], "Custom Research Credits")

        order_response, sdk_client = self.create_order()
        self.assertEqual(order_response.status_code, 201)
        payment = Payment.objects.get(pk=order_response.data["payment_id"])
        self.assertEqual(payment.ai_credit_credits_snapshot, 240)

        self.pack.credits = 500
        self.pack.price = Decimal("99.00")
        self.pack.is_active = False
        self.pack.save(
            update_fields=["credits", "price", "is_active", "updated_at"]
        )

        verified = self.verify_order(
            order_response.data["razorpay_order_id"],
            sdk_client,
        )
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.data["ai_credit_credits"], 240)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.purchased_credits_remaining, 240)
