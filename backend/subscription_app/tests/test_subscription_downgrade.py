from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
import json
from threading import Barrier
from unittest.mock import Mock, patch

from django.db import DatabaseError, close_old_connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.urls import resolve
from company_app.views.subscription.company_subscription_views import (
    CompanySubscriptionReactivationAPIView,
)
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError as DRFValidationError

from company_app.models import Company, Job
from company_app.services.payment.company_subscription_payment_service import (
    CompanySubscriptionPaymentService,
)
from subscription_app.models import (
    Payment,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionPlan,
    SubscriptionRenewal,
    SubscriptionUpgradeRecovery,
)
from subscription_app.services.subscription.subscription_downgrade_service import (
    SubscriptionDowngradeService,
)
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalService,
)
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)
from subscription_app.services.payment.razorpay_webhook_service import (
    RazorpayWebhookService,
)
from subscription_app.tasks import process_subscription_downgrades
from users.models import User


class SubscriptionDowngradeAPITests(TestCase):

    def setUp(self):
        self.company_user = User.objects.create_user(
            email="downgrade-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = self.create_company(
            self.company_user,
            "Downgrade Company",
        )
        self.other_company_user = User.objects.create_user(
            email="downgrade-other@example.com",
            role=User.UserRole.COMPANY,
        )
        self.other_company = self.create_company(
            self.other_company_user,
            "Other Downgrade Company",
        )
        self.candidate_user = User.objects.create_user(
            email="downgrade-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        self.starter = self.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "100.00",
            active_job_limit=1,
        )
        self.growth = self.create_plan(
            SubscriptionPlan.PlanType.GROWTH,
            "250.00",
            active_job_limit=5,
        )
        self.business = self.create_plan(
            SubscriptionPlan.PlanType.BUSINESS,
            "500.00",
            active_job_limit=10,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.company_user)
        self.order_counter = 0
        self.provider_client = Mock()
        self.provider_client.order.create.side_effect = (
            self._create_provider_order
        )
        self.provider_client.order.all.return_value = {"items": []}
        self._credentials_patch = patch.object(
            CompanySubscriptionPaymentService,
            "_get_credentials",
            return_value=("test_key", "test_secret"),
        )
        self._client_patch = patch(
            "company_app.services.payment.company_subscription_payment_service.razorpay.Client",
            return_value=self.provider_client,
        )
        self._key_id_patch = patch(
            "django.conf.settings.RAZORPAY_KEY_ID",
            "test_key",
        )
        self._credentials_patch.start()
        self._client_patch.start()
        self._key_id_patch.start()
        self.addCleanup(self._credentials_patch.stop)
        self.addCleanup(self._client_patch.stop)
        self.addCleanup(self._key_id_patch.stop)

    def _create_provider_order(self, data):
        self.order_counter += 1
        return {
            "id": f"order_test_downgrade_{self.order_counter}",
            "receipt": data["receipt"],
            "amount": data["amount"],
            "currency": data["currency"],
        }

    @staticmethod
    def create_company(user, name):
        return Company.objects.create(
            user=user,
            company_name=name,
            industry="Technology",
            company_size="1-10",
            description="Subscription downgrade test company",
            contact_person="Hiring Manager",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )

    @staticmethod
    def create_plan(
        name,
        price,
        active_job_limit,
        billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
    ):
        return SubscriptionPlan.objects.create(
            name=name,
            price=Decimal(price),
            billing_interval=billing_interval,
            currency="INR",
            active_job_limit=active_job_limit,
            monthly_publication_limit=max(1, active_job_limit),
            monthly_ai_credit_allowance=active_job_limit * 10,
        )

    @staticmethod
    def create_active_subscription(company, plan):
        current_time = timezone.now()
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
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=current_time - timedelta(days=10),
            end_date=current_time + timedelta(days=20),
        )

    @staticmethod
    def downgrade_url(subscription):
        return reverse(
            "company-subscription-downgrade",
            args=(subscription.pk,),
        )

    @staticmethod
    def mark_downgrade_paid(downgrade, captured_at=None):
        payment = downgrade.payment
        payment.status = Payment.PaymentStatus.SUCCESS
        payment.razorpay_payment_id = f"pay_downgrade_{payment.pk}"
        payment.paid_at = captured_at or timezone.now()
        payment.save(
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "updated_at",
            ]
        )
        downgrade.status = SubscriptionDowngrade.DowngradeStatus.PENDING
        downgrade.save(update_fields=["status", "updated_at"])
        return payment

    def create_orphaned_pending_downgrade(
        self,
        subscription,
        target_plan,
    ):
        return SubscriptionDowngrade.objects.create(
            subscription=subscription,
            source_plan=subscription.plan,
            target_plan=target_plan,
            requested_by=self.company_user,
            source_subscription_version=subscription.selection_version,
            source_plan_name=subscription.plan_name,
            source_plan_price=subscription.plan_price,
            source_plan_currency=subscription.plan_currency,
            source_billing_interval=subscription.billing_interval,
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
            effective_at=subscription.end_date,
            status=SubscriptionDowngrade.DowngradeStatus.PENDING,
        )

    def set_provider_capture(self, payment, payment_id=None, amount=None):
        payment_id = payment_id or f"pay_verified_{payment.pk}"
        amount = (
            int(payment.amount * 100)
            if amount is None
            else amount
        )
        self.provider_client.order.fetch.return_value = {
            "id": payment.razorpay_order_id,
            "amount": amount,
            "currency": payment.currency,
        }
        self.provider_client.payment.fetch.return_value = {
            "id": payment_id,
            "order_id": payment.razorpay_order_id,
            "amount": amount,
            "currency": payment.currency,
            "status": "captured",
        }
        return payment_id

    def request_downgrade(self, subscription, plan):
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": plan.pk},
            format="json",
        )
        self.assertIn(response.status_code, (200, 201), response.data)
        downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        return response, downgrade

    def test_all_valid_tier_transitions_create_payment_attempts_at_period_end(self):
        transitions = (
            (self.company_user, self.company, self.business, self.growth),
            (
                User.objects.create_user(
                    email="business-starter@example.com",
                    role=User.UserRole.COMPANY,
                ),
                None,
                self.business,
                self.starter,
            ),
            (
                User.objects.create_user(
                    email="growth-starter@example.com",
                    role=User.UserRole.COMPANY,
                ),
                None,
                self.growth,
                self.starter,
            ),
        )
        for index, (user, company, source_plan, target_plan) in enumerate(
            transitions
        ):
            if company is None:
                company = self.create_company(
                    user,
                    f"Transition Company {index}",
                )
            subscription = self.create_active_subscription(
                company,
                source_plan,
            )
            current_end = subscription.end_date
            client = APIClient()
            client.force_authenticate(user)

            response = client.post(
                self.downgrade_url(subscription),
                {
                    "plan_id": target_plan.pk,
                    "effective_at": "2000-01-01T00:00:00Z",
                    "amount": "0.01",
                },
                format="json",
            )

            self.assertEqual(response.status_code, 201)
            downgrade = SubscriptionDowngrade.objects.get(
                pk=response.data["downgrade"]["id"]
            )
            subscription.refresh_from_db()
            self.assertEqual(downgrade.effective_at, current_end)
            self.assertEqual(
                downgrade.status,
                SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
            )
            self.assertEqual(
                downgrade.payment.amount,
                target_plan.price,
            )
            self.assertEqual(
                downgrade.payment.payment_type,
                Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            )
            self.assertEqual(
                response.data["order"]["amount"],
                int(target_plan.price * 100),
            )
            self.assertEqual(subscription.plan_id, source_plan.pk)
            self.assertEqual(subscription.plan_price, source_plan.price)
            self.assertEqual(
                Payment.objects.filter(
                    company=company,
                    payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
                ).count(),
                1,
            )

    def test_payment_is_not_scheduled_until_verified_capture(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        response, downgrade = self.request_downgrade(
            subscription,
            self.growth,
        )

        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
        )
        self.assertEqual(downgrade.payment.status, Payment.PaymentStatus.PENDING)
        subscription.refresh_from_db()
        self.assertEqual(subscription.plan_id, self.business.pk)
        self.assertEqual(
            response.data["downgrade"]["payment_amount"],
            "250.00",
        )

    def test_verified_payment_schedules_downgrade_and_is_idempotent(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        _, downgrade = self.request_downgrade(subscription, self.growth)
        payment = downgrade.payment
        payment_id = self.set_provider_capture(payment)
        payload = {
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": "a" * 64,
        }

        first = self.client.post(
            reverse("company-subscription-payment-verify"),
            payload,
            format="json",
        )
        repeated = self.client.post(
            reverse("company-subscription-payment-verify"),
            payload,
            format="json",
        )

        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(
            first.data["downgrade_status"],
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertEqual(repeated.status_code, 200, repeated.data)
        payment.refresh_from_db()
        downgrade.refresh_from_db()
        subscription.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCESS)
        self.assertEqual(payment.razorpay_payment_id, payment_id)
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertEqual(subscription.plan_id, self.business.pk)
        paid_retry = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.growth.pk},
            format="json",
        )
        self.assertEqual(paid_retry.status_code, 400)
        self.assertNotIn("order", paid_retry.data)
        self.assertEqual(self.order_counter, 1)

    def test_invalid_signature_and_provider_amount_mismatch_do_not_schedule(
        self,
    ):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        _, downgrade = self.request_downgrade(subscription, self.growth)
        payment = downgrade.payment
        payment_id = self.set_provider_capture(payment)
        payload = {
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": "b" * 64,
        }

        with patch.object(
            CompanySubscriptionPaymentService,
            "_verify_signature",
            side_effect=DRFValidationError("Invalid signature."),
        ):
            invalid_signature = self.client.post(
                reverse("company-subscription-payment-verify"),
                payload,
                format="json",
            )
        self.assertEqual(invalid_signature.status_code, 400)

        self.set_provider_capture(
            payment,
            payment_id=payment_id,
            amount=int(payment.amount * 100) + 1,
        )
        mismatched_amount = self.client.post(
            reverse("company-subscription-payment-verify"),
            payload,
            format="json",
        )
        self.assertEqual(mismatched_amount.status_code, 400)
        payment.refresh_from_db()
        downgrade.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.PENDING)
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
        )

    def test_authorized_payment_remains_pending(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        _, downgrade = self.request_downgrade(subscription, self.growth)
        payment = downgrade.payment
        payment_id = self.set_provider_capture(payment)
        self.provider_client.payment.fetch.return_value["status"] = "authorized"

        response = self.client.post(
            reverse("company-subscription-payment-verify"),
            {
                "razorpay_order_id": payment.razorpay_order_id,
                "razorpay_payment_id": payment_id,
                "razorpay_signature": "c" * 64,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 409)
        payment.refresh_from_db()
        downgrade.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.PENDING)
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
        )

    def test_failed_provider_attempt_is_not_scheduled(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        _, downgrade = self.request_downgrade(subscription, self.growth)
        self.provider_client.order.payments.return_value = {
            "items": [{"status": "failed"}],
        }

        result = CompanySubscriptionPaymentService.reconcile_pending_payment(
            self.company_user,
            payment_id=downgrade.payment_id,
        )

        downgrade.refresh_from_db()
        downgrade.payment.refresh_from_db()
        self.assertEqual(result["result"], "failed")
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PAYMENT_FAILED,
        )
        self.assertEqual(
            downgrade.payment.status,
            Payment.PaymentStatus.FAILED,
        )
        self.assertEqual(
            SubscriptionDowngrade.objects.filter(
                subscription=subscription,
                status__in=[
                    SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
                    SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                    SubscriptionDowngrade.DowngradeStatus.PENDING,
                ],
            ).count(),
            0,
        )

    def test_captured_payment_scheduling_failure_is_reconcilable(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        _, downgrade = self.request_downgrade(subscription, self.growth)
        payment = downgrade.payment
        payment_id = self.set_provider_capture(payment)

        with patch.object(
            SubscriptionDowngradeService,
            "schedule_captured_downgrade",
            side_effect=DatabaseError("temporary scheduling failure"),
        ):
            with self.assertRaises(DatabaseError):
                CompanySubscriptionPaymentService._verify_downgrade_payment(
                    self.company_user,
                    payment.razorpay_order_id,
                    payment_id,
                    "d" * 64,
                )

        payment.refresh_from_db()
        downgrade.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCESS)
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.CAPTURED,
        )
        result = CompanySubscriptionPaymentService.reconcile_pending_payment(
            self.company_user,
            payment_id=payment.pk,
        )
        downgrade.refresh_from_db()
        self.assertEqual(result["result"], "processed")
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )

    def test_duplicate_captured_webhook_does_not_schedule_twice(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        _, downgrade = self.request_downgrade(subscription, self.growth)
        payment = downgrade.payment
        payment_id = f"pay_webhook_{payment.pk}"
        payload = json.dumps(
            {
                "event": "payment.captured",
                "created_at": 1,
                "payload": {
                    "payment": {
                        "entity": {
                            "id": payment_id,
                            "order_id": payment.razorpay_order_id,
                            "amount": int(payment.amount * 100),
                            "currency": payment.currency,
                            "status": "captured",
                        }
                    }
                },
            }
        ).encode("utf-8")

        with patch.object(RazorpayWebhookService, "_verify_signature"):
            first = RazorpayWebhookService.process_event(payload, "e" * 64)
            repeated = RazorpayWebhookService.process_event(
                payload,
                "e" * 64,
            )

        payment.refresh_from_db()
        downgrade.refresh_from_db()
        self.assertEqual(first["result"], "processed")
        self.assertEqual(repeated["result"], "duplicate")
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertEqual(payment.razorpay_payment_id, payment_id)

    def test_mismatched_captured_webhook_is_retained_for_manual_review(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        _, downgrade = self.request_downgrade(subscription, self.growth)
        payment = downgrade.payment
        payment_id = f"pay_mismatched_downgrade_{payment.pk}"
        captured_amount = int(payment.amount * 100) + 1
        payload = json.dumps(
            {
                "event": "payment.captured",
                "created_at": 1,
                "payload": {
                    "payment": {
                        "entity": {
                            "id": payment_id,
                            "order_id": payment.razorpay_order_id,
                            "amount": captured_amount,
                            "currency": payment.currency,
                            "status": "captured",
                        }
                    }
                },
            }
        ).encode("utf-8")

        with patch.object(RazorpayWebhookService, "_verify_signature"):
            result = RazorpayWebhookService.process_event(
                payload,
                "f" * 64,
            )
            repeated = RazorpayWebhookService.process_event(
                payload,
                "f" * 64,
            )

        payment.refresh_from_db()
        downgrade.refresh_from_db()
        recovery = SubscriptionUpgradeRecovery.objects.get(
            razorpay_payment_id=payment_id
        )
        self.assertEqual(result["result"], "manual_review")
        self.assertEqual(repeated["result"], "manual_review")
        self.assertEqual(payment.status, Payment.PaymentStatus.PENDING)
        self.assertIsNone(payment.razorpay_payment_id)
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
        )
        self.assertEqual(recovery.captured_amount_minor, captured_amount)
        self.assertEqual(recovery.captured_currency, payment.currency)

    def test_same_and_higher_tiers_are_rejected(self):
        subscription = self.create_active_subscription(
            self.company,
            self.growth,
        )

        same_plan = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.growth.pk},
            format="json",
        )
        higher_plan = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.business.pk},
            format="json",
        )

        self.assertEqual(same_plan.status_code, 400)
        self.assertEqual(higher_plan.status_code, 400)
        self.assertFalse(
            SubscriptionDowngrade.objects.filter(
                subscription=subscription
            ).exists()
        )
        invalid_subscription_url = reverse(
            "company-subscription-downgrade",
            args=(0,),
        )
        invalid_subscription = self.client.post(
            invalid_subscription_url,
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.assertEqual(invalid_subscription.status_code, 400)

    def test_subscription_ownership_and_company_role_are_required(self):
        owned_by_other_company = self.create_active_subscription(
            self.other_company,
            self.business,
        )
        other_company_response = self.client.post(
            self.downgrade_url(owned_by_other_company),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.assertEqual(other_company_response.status_code, 404)

        candidate_client = APIClient()
        candidate_client.force_authenticate(self.candidate_user)
        candidate_response = candidate_client.post(
            self.downgrade_url(owned_by_other_company),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.assertEqual(candidate_response.status_code, 403)

        anonymous_response = APIClient().post(
            self.downgrade_url(owned_by_other_company),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.assertEqual(anonymous_response.status_code, 401)

    def test_duplicate_request_is_idempotent_and_conflicts_are_rejected(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        url = self.downgrade_url(subscription)

        first = self.client.post(
            url,
            {"plan_id": self.growth.pk},
            format="json",
        )
        repeated = self.client.post(
            url,
            {"plan_id": self.growth.pk},
            format="json",
        )
        conflicting = self.client.post(
            url,
            {"plan_id": self.starter.pk},
            format="json",
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(repeated.status_code, 200)
        self.assertTrue(repeated.data["idempotent"])
        self.assertIn("order", first.data)
        self.assertIn("order", repeated.data)
        self.assertEqual(
            repeated.data["order"]["razorpay_order_id"],
            first.data["order"]["razorpay_order_id"],
        )
        self.assertEqual(
            repeated.data["order"]["payment_id"],
            first.data["order"]["payment_id"],
        )
        self.assertEqual(repeated.data["order"]["amount"], 25000)
        self.assertEqual(self.order_counter, 1)
        self.assertEqual(
            first.data["downgrade"]["id"],
            repeated.data["downgrade"]["id"],
        )
        self.assertEqual(conflicting.status_code, 400)
        self.assertEqual(
            SubscriptionDowngrade.objects.filter(
                subscription=subscription,
                status=(
                    SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                ),
            ).count(),
            1,
        )

    def test_orphaned_unpaid_pending_downgrade_is_invalidated_and_retried(self):
        subscription = self.create_active_subscription(
            self.company,
            self.growth,
        )
        subscription_plan_id = subscription.plan_id
        subscription_price = subscription.plan_price
        subscription_end_date = subscription.end_date
        orphan = self.create_orphaned_pending_downgrade(
            subscription,
            self.starter,
        )

        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        orphan.refresh_from_db()
        self.assertEqual(
            orphan.status,
            SubscriptionDowngrade.DowngradeStatus.INVALIDATED,
        )
        self.assertIsNotNone(orphan.invalidated_at)
        self.assertIn("no linked payment", orphan.resolution_reason)
        self.assertIn(
            f"company user {self.company_user.pk}",
            orphan.resolution_reason,
        )
        new_downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        self.assertNotEqual(new_downgrade.pk, orphan.pk)
        self.assertEqual(
            new_downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
        )
        self.assertEqual(
            new_downgrade.payment.status,
            Payment.PaymentStatus.PENDING,
        )
        self.assertIn("order", response.data)
        self.assertEqual(self.order_counter, 1)

        subscription.refresh_from_db()
        self.assertEqual(subscription.status, Subscription.SubscriptionStatus.ACTIVE)
        self.assertEqual(subscription.plan_id, subscription_plan_id)
        self.assertEqual(subscription.plan_price, subscription_price)
        self.assertEqual(subscription.end_date, subscription_end_date)

    def test_valid_paid_pending_downgrade_blocks_duplicate_payment(self):
        subscription = self.create_active_subscription(
            self.company,
            self.growth,
        )
        _, downgrade = self.request_downgrade(subscription, self.starter)
        payment = self.mark_downgrade_paid(downgrade)

        retry = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )

        self.assertEqual(retry.status_code, 400)
        self.assertIn(
            "already scheduled",
            str(retry.data).lower(),
        )
        downgrade.refresh_from_db()
        payment.refresh_from_db()
        subscription.refresh_from_db()
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCESS)
        self.assertTrue(payment.razorpay_payment_id)
        self.assertIsNotNone(payment.paid_at)
        self.assertEqual(self.order_counter, 1)
        self.assertEqual(subscription.status, Subscription.SubscriptionStatus.ACTIVE)
        self.assertEqual(subscription.plan_id, self.growth.pk)
        self.assertEqual(
            Payment.objects.filter(
                subscription=subscription,
                payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            ).count(),
            1,
        )

    def test_orphan_with_matching_payment_evidence_requires_reconciliation(self):
        subscription = self.create_active_subscription(
            self.company,
            self.growth,
        )
        orphan = self.create_orphaned_pending_downgrade(
            subscription,
            self.starter,
        )
        payment = Payment.objects.create(
            company=self.company,
            subscription=subscription,
            subscription_version=subscription.selection_version,
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
            amount=self.starter.price,
            currency=self.starter.currency,
            status=Payment.PaymentStatus.PENDING,
            razorpay_order_id="order_orphaned_downgrade_evidence",
            order_creation_status=Payment.OrderCreationStatus.CREATED,
        )

        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("reconciliation", str(response.data).lower())
        orphan.refresh_from_db()
        payment.refresh_from_db()
        subscription.refresh_from_db()
        self.assertEqual(
            orphan.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertIsNone(orphan.invalidated_at)
        self.assertEqual(payment.status, Payment.PaymentStatus.PENDING)
        self.assertEqual(payment.razorpay_order_id, "order_orphaned_downgrade_evidence")
        self.assertEqual(self.order_counter, 0)
        self.assertEqual(subscription.status, Subscription.SubscriptionStatus.ACTIVE)
        self.assertEqual(subscription.plan_id, self.growth.pk)

    def test_unpaid_downgrade_cancellation_is_idempotent(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        cancel_url = reverse(
            "company-subscription-downgrade-cancel",
            args=(subscription.pk,),
        )

        first = self.client.post(cancel_url, {}, format="json")
        repeated = self.client.post(cancel_url, {}, format="json")
        status_response = self.client.get(self.downgrade_url(subscription))

        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.data["idempotent"])
        self.assertEqual(repeated.status_code, 200)
        self.assertTrue(repeated.data["idempotent"])
        self.assertEqual(
            status_response.data["downgrade"]["status"],
            SubscriptionDowngrade.DowngradeStatus.CANCELLED,
        )
        downgrade.refresh_from_db()
        self.assertEqual(
            downgrade.payment.status,
            Payment.PaymentStatus.FAILED,
        )
        subscription.refresh_from_db()
        self.assertEqual(subscription.plan_id, self.business.pk)
        self.assertEqual(
            subscription.status,
            Subscription.SubscriptionStatus.ACTIVE,
        )
        self.assertFalse(subscription.cancel_at_period_end)

    def test_paid_scheduled_downgrade_cannot_be_cancelled(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        self.mark_downgrade_paid(downgrade)

        cancel_response = self.client.post(
            reverse(
                "company-subscription-downgrade-cancel",
                args=(subscription.pk,),
            ),
            {},
            format="json",
        )

        self.assertEqual(cancel_response.status_code, 400)
        downgrade.refresh_from_db()
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        self.assertEqual(
            downgrade.payment.status,
            Payment.PaymentStatus.SUCCESS,
        )

    @staticmethod
    def reactivation_url(subscription):
        return reverse(
            "company-subscription-reactivation",
            args=(subscription.pk,),
        )

    @staticmethod
    def schedule_cancellation(subscription, requested_at=None):
        subscription.cancel_at_period_end = True
        subscription.cancellation_requested_at = (
            requested_at or timezone.now()
        )
        subscription.save(
            update_fields=[
                "cancel_at_period_end",
                "cancellation_requested_at",
            ]
        )

    def test_reactivation_url_resolves_to_reactivation_view(self):
        url = "/api/company/subscriptions/10/reactivation/"
        match = resolve(url)

        self.assertEqual(
            reverse("company-subscription-reactivation", args=(10,)),
            url,
        )
        self.assertEqual(
            match.func.view_class,
            CompanySubscriptionReactivationAPIView,
        )
        self.assertEqual(match.kwargs, {"subscription_id": 10})

    def test_reactivation_within_24_hours_preserves_subscription_and_payments(
        self,
    ):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        cancellation_time = timezone.now() - timedelta(hours=23, minutes=59)
        self.schedule_cancellation(subscription, cancellation_time)
        original_values = {
            "plan_id": subscription.plan_id,
            "plan_name": subscription.plan_name,
            "plan_price": subscription.plan_price,
            "plan_currency": subscription.plan_currency,
            "status": subscription.status,
            "selection_version": subscription.selection_version,
            "start_date": subscription.start_date,
            "end_date": subscription.end_date,
            "billing_interval": subscription.billing_interval,
        }
        payment_count = Payment.objects.filter(
            company=self.company
        ).count()
        order_count = self.order_counter

        response = self.client.post(
            self.reactivation_url(subscription),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["cancellation_scheduled"])
        self.assertIsNone(response.data["cancellation_requested_at"])
        self.assertIn("reactivated", response.data["message"].lower())
        subscription.refresh_from_db()
        for field, value in original_values.items():
            self.assertEqual(getattr(subscription, field), value)
        self.assertFalse(subscription.cancel_at_period_end)
        self.assertIsNone(subscription.cancellation_requested_at)
        self.assertEqual(
            Payment.objects.filter(company=self.company).count(),
            payment_count,
        )
        self.assertEqual(self.order_counter, order_count)

    def test_reactivation_at_24_hours_is_rejected(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        current_time = timezone.now()
        self.schedule_cancellation(
            subscription,
            current_time - timedelta(hours=24),
        )

        with patch(
            "company_app.services.subscription."
            "company_subscription_cancellation_service.timezone.now",
            return_value=current_time,
        ):
            response = self.client.post(
                self.reactivation_url(subscription),
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("24-hour", str(response.data).lower())
        subscription.refresh_from_db()
        self.assertTrue(subscription.cancel_at_period_end)
        self.assertEqual(
            subscription.cancellation_requested_at,
            current_time - timedelta(hours=24),
        )

    def test_reactivation_after_24_hours_is_rejected(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        current_time = timezone.now()
        self.schedule_cancellation(
            subscription,
            current_time - timedelta(hours=24, seconds=1),
        )

        with patch(
            "company_app.services.subscription."
            "company_subscription_cancellation_service.timezone.now",
            return_value=current_time,
        ):
            response = self.client.post(
                self.reactivation_url(subscription),
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("24-hour", str(response.data).lower())

    def test_reactivation_rejects_subscription_at_expiry(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        current_time = timezone.now()
        subscription.end_date = current_time
        subscription.save(update_fields=["end_date"])
        self.schedule_cancellation(
            subscription,
            current_time - timedelta(hours=1),
        )

        with patch(
            "company_app.services.subscription."
            "company_subscription_cancellation_service.timezone.now",
            return_value=current_time,
        ):
            response = self.client.post(
                self.reactivation_url(subscription),
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("expired", str(response.data).lower())
        subscription.refresh_from_db()
        self.assertTrue(subscription.cancel_at_period_end)

    def test_reactivation_rejects_subscription_without_expiry_date(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        subscription.end_date = None
        subscription.save(update_fields=["end_date"])
        self.schedule_cancellation(
            subscription,
            timezone.now() - timedelta(hours=1),
        )

        response = self.client.post(
            self.reactivation_url(subscription),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("expiry date is not set", str(response.data).lower())
        subscription.refresh_from_db()
        self.assertTrue(subscription.cancel_at_period_end)

    def test_reactivation_rejects_expired_subscription(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        self.schedule_cancellation(
            subscription,
            timezone.now() - timedelta(hours=1),
        )
        subscription.status = Subscription.SubscriptionStatus.EXPIRED
        subscription.save(update_fields=["status"])

        response = self.client.post(
            self.reactivation_url(subscription),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("active", str(response.data).lower())
        subscription.refresh_from_db()
        self.assertEqual(
            subscription.status,
            Subscription.SubscriptionStatus.EXPIRED,
        )
        self.assertTrue(subscription.cancel_at_period_end)

    def test_reactivation_rejects_non_company_user(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        self.schedule_cancellation(subscription)
        self.client.force_authenticate(self.candidate_user)

        response = self.client.post(
            self.reactivation_url(subscription),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("company users", str(response.data).lower())

    def test_reactivation_rejects_subscription_owned_by_another_company(self):
        subscription = self.create_active_subscription(
            self.other_company,
            self.business,
        )
        self.schedule_cancellation(subscription)

        response = self.client.post(
            self.reactivation_url(subscription),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("not found", str(response.data).lower())

    def test_reactivation_rejects_missing_cancellation_timestamp(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        subscription.cancel_at_period_end = True
        subscription.cancellation_requested_at = None
        subscription.save(
            update_fields=[
                "cancel_at_period_end",
                "cancellation_requested_at",
            ]
        )

        response = self.client.post(
            self.reactivation_url(subscription),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("timestamp", str(response.data).lower())
        subscription.refresh_from_db()
        self.assertTrue(subscription.cancel_at_period_end)

    def test_reactivation_rejects_subscription_without_scheduled_cancellation(
        self,
    ):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )

        response = self.client.post(
            self.reactivation_url(subscription),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("scheduled cancellation", str(response.data).lower())

    def test_subscription_cancellation_does_not_cancel_downgrade_payment(
        self,
    ):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.mark_downgrade_paid(
            SubscriptionDowngrade.objects.get(
                pk=response.data["downgrade"]["id"]
            )
        )

        cancellation_response = self.client.post(
            reverse(
                "company-subscription-cancellation",
                args=(subscription.pk,),
            ),
            {},
            format="json",
        )

        self.assertEqual(cancellation_response.status_code, 400)
        downgrade = SubscriptionDowngrade.objects.get(
            subscription=subscription
        )
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.PENDING,
        )
        subscription.refresh_from_db()
        self.assertFalse(subscription.cancel_at_period_end)

    def test_due_task_applies_once_and_updates_target_snapshot(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        original_start = subscription.start_date
        original_end = subscription.end_date
        original_version = subscription.selection_version
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        self.mark_downgrade_paid(downgrade)

        with patch(
            "django.utils.timezone.now",
            return_value=original_end - timedelta(seconds=1),
        ):
            self.assertEqual(process_subscription_downgrades.run(), 0)
        subscription.refresh_from_db()
        self.assertEqual(subscription.plan_id, self.business.pk)

        with patch("django.utils.timezone.now", return_value=original_end):
            self.assertEqual(process_subscription_downgrades.run(), 1)
            self.assertEqual(process_subscription_downgrades.run(), 0)

        subscription.refresh_from_db()
        downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.APPLIED,
        )
        self.assertEqual(subscription.plan_id, self.starter.pk)
        self.assertEqual(subscription.plan_price, self.starter.price)
        self.assertEqual(
            subscription.billing_interval,
            self.starter.billing_interval,
        )
        self.assertEqual(subscription.active_job_limit, 1)
        self.assertEqual(subscription.start_date, original_end)
        self.assertEqual(
            subscription.end_date,
            SubscriptionService._get_billing_period_end(
                original_end,
                self.starter.billing_interval,
            ),
        )
        self.assertEqual(
            subscription.selection_version,
            original_version + 1,
        )
        self.assertEqual(
            Payment.objects.filter(company=self.company).count(),
            1,
        )

    def test_expiry_applies_prepaid_downgrade_without_double_charging_period(
        self,
    ):
        yearly_starter = self.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "1000.00",
            active_job_limit=1,
            billing_interval=SubscriptionPlan.BillingInterval.YEARLY,
        )
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": yearly_starter.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        self.mark_downgrade_paid(downgrade)
        effective_at = subscription.end_date

        with patch("django.utils.timezone.now", return_value=effective_at):
            self.assertEqual(SubscriptionService.expire_due_subscriptions(), 0)
            self.assertEqual(process_subscription_downgrades.run(), 0)

        subscription.refresh_from_db()
        self.assertEqual(
            subscription.status,
            Subscription.SubscriptionStatus.ACTIVE,
        )
        self.assertEqual(subscription.plan_id, yearly_starter.pk)
        self.assertEqual(subscription.plan_price, yearly_starter.price)
        self.assertEqual(
            subscription.billing_interval,
            SubscriptionPlan.BillingInterval.YEARLY,
        )
        self.assertEqual(subscription.start_date, effective_at)
        prepaid_period_end = SubscriptionService._get_billing_period_end(
            effective_at,
            yearly_starter.billing_interval,
        )
        self.assertEqual(subscription.end_date, prepaid_period_end)
        self.assertTrue(
            SubscriptionRenewal.objects.filter(
                payment=downgrade.payment,
                applied_at__isnull=False,
                period_start=effective_at,
                period_end=prepaid_period_end,
            ).exists()
        )

        with patch(
            "django.utils.timezone.now",
            return_value=effective_at + timedelta(days=1),
        ):
            with self.assertRaises(DRFValidationError):
                CompanySubscriptionPaymentService._reserve_renewal_order_attempt(
                    self.company_user
                )

        yearly_starter.price = Decimal("1200.00")
        yearly_starter.save(update_fields=["price"])

        with patch(
            "django.utils.timezone.now",
            return_value=prepaid_period_end,
        ):
            (
                _,
                payment,
                renewal,
                _,
                amount_minor,
                currency,
            ) = (
                CompanySubscriptionPaymentService
                ._reserve_renewal_order_attempt(self.company_user)
            )
        self.assertEqual(payment.amount, Decimal("1200.00"))
        self.assertEqual(currency, "INR")
        self.assertEqual(
            amount_minor,
            120000,
        )
        self.assertIsInstance(renewal, SubscriptionRenewal)

        subscription.refresh_from_db()
        payment.razorpay_order_id = "order_test_downgrade_renewal"
        payment.save(update_fields=["razorpay_order_id", "updated_at"])
        captured_at = prepaid_period_end
        SubscriptionRenewalService.finalize_captured_renewal(
            payment=payment,
            subscription=subscription,
            razorpay_order_id=payment.razorpay_order_id,
            razorpay_payment_id="pay_test_downgrade_renewal",
            captured_at=captured_at,
        )
        subscription.refresh_from_db()
        self.assertEqual(subscription.start_date, captured_at)
        self.assertEqual(
            subscription.end_date,
            SubscriptionService._get_billing_period_end(
                captured_at,
                yearly_starter.billing_interval,
            ),
        )
        self.assertEqual(
            subscription.monthly_ai_credit_allowance,
            yearly_starter.monthly_ai_credit_allowance,
        )

    def test_downgrade_preserves_published_jobs_above_new_limit(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        jobs = [
            Job.objects.create(
                company=self.company,
                title=f"Published job {index}",
                description="Existing published job.",
                location="Test City",
                employment_type=Job.EmploymentType.FULL_TIME,
                status=Job.JobStatus.PUBLISHED,
            )
            for index in range(2)
        ]
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.mark_downgrade_paid(
            SubscriptionDowngrade.objects.get(
                pk=response.data["downgrade"]["id"]
            )
        )

        with patch(
            "django.utils.timezone.now",
            return_value=subscription.end_date,
        ):
            self.assertEqual(
                SubscriptionDowngradeService.process_due_downgrades(),
                1,
            )

        for job in jobs:
            job.refresh_from_db()
            self.assertEqual(job.status, Job.JobStatus.PUBLISHED)

    def test_cancel_after_downgrade_execution_is_rejected(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.mark_downgrade_paid(
            SubscriptionDowngrade.objects.get(
                pk=response.data["downgrade"]["id"]
            )
        )
        effective_at = subscription.end_date

        with patch(
            "django.utils.timezone.now",
            return_value=effective_at + timedelta(seconds=1),
        ):
            self.assertEqual(
                SubscriptionDowngradeService.process_due_downgrades(),
                1,
            )

        response = self.client.post(
            reverse(
                "company-subscription-downgrade-cancel",
                args=(subscription.pk,),
            ),
            {},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_ineligible_subscription_is_not_downgraded(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.mark_downgrade_paid(
            SubscriptionDowngrade.objects.get(
                pk=response.data["downgrade"]["id"]
            )
        )
        subscription.status = Subscription.SubscriptionStatus.CANCELLED
        subscription.save(update_fields=["status", "updated_at"])

        with patch(
            "django.utils.timezone.now",
            return_value=subscription.end_date,
        ):
            self.assertEqual(
                SubscriptionDowngradeService.process_due_downgrades(),
                1,
            )

        subscription.refresh_from_db()
        downgrade = SubscriptionDowngrade.objects.get(
            pk=response.data["downgrade"]["id"]
        )
        self.assertEqual(subscription.plan_id, self.business.pk)
        self.assertEqual(
            downgrade.status,
            SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
        )

    def test_current_subscription_and_latest_downgrade_status_are_returned(
        self,
    ):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )

        empty_response = self.client.get(self.downgrade_url(subscription))
        self.assertEqual(empty_response.status_code, 200)
        self.assertEqual(empty_response.data["subscription"]["id"], subscription.pk)
        self.assertIsNone(empty_response.data["downgrade"])

        self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.growth.pk},
            format="json",
        )
        response = self.client.get(self.downgrade_url(subscription))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["subscription"]["plan_name"],
            SubscriptionPlan.PlanType.BUSINESS,
        )
        self.assertEqual(
            response.data["downgrade"]["target_plan"]["price"],
            Decimal("250.00"),
        )

    def test_pending_downgrade_blocks_renewal_and_upgrade_checkout(self):
        subscription = self.create_active_subscription(
            self.company,
            self.growth,
        )
        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201)

        with self.assertRaises(DRFValidationError):
            CompanySubscriptionPaymentService._reserve_renewal_order_attempt(
                self.company_user
            )
        with self.assertRaises(DRFValidationError):
            CompanySubscriptionPaymentService.get_upgrade_quote(
                self.company_user,
                self.business.pk,
            )

    def test_pending_renewal_prevents_scheduling_downgrade(self):
        subscription = self.create_active_subscription(
            self.company,
            self.business,
        )
        payment = Payment.objects.create(
            company=self.company,
            subscription=subscription,
            subscription_version=subscription.selection_version,
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            amount=subscription.plan_price,
            currency=subscription.plan_currency,
            status=Payment.PaymentStatus.PENDING,
        )
        SubscriptionRenewal.objects.create(
            payment=payment,
            subscription=subscription,
        )

        response = self.client.post(
            self.downgrade_url(subscription),
            {"plan_id": self.starter.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            SubscriptionDowngrade.objects.filter(
                subscription=subscription
            ).exists()
        )


class SubscriptionDowngradeConcurrencyTests(TransactionTestCase):

    reset_sequences = True

    def setUp(self):
        self.user = User.objects.create_user(
            email="downgrade-concurrent@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = SubscriptionDowngradeAPITests.create_company(
            self.user,
            "Concurrent Downgrade Company",
        )
        self.starter = SubscriptionDowngradeAPITests.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "100.00",
            active_job_limit=1,
        )
        business = SubscriptionDowngradeAPITests.create_plan(
            SubscriptionPlan.PlanType.BUSINESS,
            "500.00",
            active_job_limit=10,
        )
        self.subscription = (
            SubscriptionDowngradeAPITests.create_active_subscription(
                self.company,
                business,
            )
        )

    def test_concurrent_duplicate_requests_create_one_pending_downgrade(self):
        barrier = Barrier(2)

        def request_downgrade():
            close_old_connections()
            try:
                user = User.objects.get(pk=self.user.pk)
                barrier.wait(timeout=10)
                downgrade, _ = (
                    SubscriptionDowngradeService.request_downgrade(
                        user=user,
                        subscription_id=self.subscription.pk,
                        target_plan_id=self.starter.pk,
                    )
                )
                return downgrade.pk
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(
                lambda _: request_downgrade(),
                range(2),
            ))

        self.assertEqual(results[0], results[1])
        self.assertEqual(
            SubscriptionDowngrade.objects.filter(
                subscription=self.subscription,
                status=SubscriptionDowngrade.DowngradeStatus.PENDING,
            ).count(),
            1,
        )
