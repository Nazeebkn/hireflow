from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from company_app.models import Company
from subscription_app.models import (
    Payment,
    PaymentOrderCreationRecovery,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionInvoice,
    SubscriptionPlan,
    SubscriptionUpgrade,
    SubscriptionUpgradeRecovery,
)
from users.models import User


class SubscriptionInvoiceDownloadAPITests(TestCase):
    endpoint = "/api/company/subscriptions/payments/{}/invoice/"
    history_endpoint = "/api/company/subscriptions/payments/history/"

    def setUp(self):
        self.company_user = User.objects.create_user(
            email="invoice-download-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = self.create_company(
            self.company_user,
            "Invoice Download Company",
        )
        self.other_company_user = User.objects.create_user(
            email="invoice-download-other@example.com",
            role=User.UserRole.COMPANY,
        )
        self.other_company = self.create_company(
            self.other_company_user,
            "Other Invoice Company",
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
        self.subscription = self.create_subscription(self.company, self.starter)
        self.invoice_sequence = 1

    @staticmethod
    def create_company(user, name):
        return Company.objects.create(
            user=user,
            company_name=name,
            industry="Technology",
            company_size="1-10",
            description="Invoice download test company",
            contact_person="Billing Contact",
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

    @staticmethod
    def create_subscription(company, plan):
        now = timezone.now()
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
            start_date=now - timedelta(days=30),
            end_date=now + timedelta(days=30),
            status=Subscription.SubscriptionStatus.ACTIVE,
        )

    def create_payment(
        self,
        payment_type=Payment.PaymentType.SUBSCRIPTION,
        status=Payment.PaymentStatus.SUCCESS,
        company=None,
        subscription=None,
        transaction_kind=Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION,
    ):
        company = company or self.company
        subscription = (
            self.subscription if subscription is None else subscription
        )
        is_subscription_payment = (
            payment_type == Payment.PaymentType.SUBSCRIPTION
        )
        return Payment.objects.create(
            company=company,
            subscription=subscription,
            subscription_version=(
                subscription.selection_version
                if subscription is not None
                else None
            ),
            payment_type=payment_type,
            amount=Decimal("100.00"),
            currency="INR",
            status=status,
            paid_at=timezone.now(),
            subscription_transaction_kind=(
                transaction_kind if is_subscription_payment else None
            ),
            subscription_plan_name_snapshot=(
                SubscriptionPlan.PlanType.STARTER
                if is_subscription_payment
                else None
            ),
            subscription_billing_interval_snapshot=(
                SubscriptionPlan.BillingInterval.MONTHLY
                if is_subscription_payment
                else None
            ),
        )

    def create_invoice(self, payment, company=None):
        company = company or payment.company
        invoice = SubscriptionInvoice.objects.create(
            payment=payment,
            company=company,
            invoice_number=(
                f"HF-INV-2026-{self.invoice_sequence:06d}"
            ),
            issue_date=timezone.localdate(),
            company_name_snapshot="Invoice Snapshot Company",
            contact_person_snapshot="Snapshot Contact",
            address_snapshot="Snapshot Address",
            payment_type_snapshot=payment.payment_type,
            transaction_description_snapshot="Historical plan purchase",
            amount_snapshot=Decimal("123.45"),
            currency_snapshot="USD",
            payment_date_snapshot=payment.paid_at,
            razorpay_order_id_snapshot="order_snapshot",
            razorpay_payment_id_snapshot="payment_snapshot",
        )
        self.invoice_sequence += 1
        return invoice

    def create_upgrade(self, payment, status):
        now = timezone.now()
        return SubscriptionUpgrade.objects.create(
            subscription=self.subscription,
            source_plan=self.starter,
            target_plan=self.growth,
            payment=payment,
            source_subscription_version=self.subscription.selection_version,
            source_plan_name=self.starter.name,
            source_plan_price=self.starter.price,
            source_plan_currency=self.starter.currency,
            source_billing_interval=self.starter.billing_interval,
            source_start_date=now - timedelta(days=30),
            source_end_date=now + timedelta(days=30),
            target_plan_name=self.growth.name,
            target_plan_price=self.growth.price,
            target_plan_currency=self.growth.currency,
            target_billing_interval=self.growth.billing_interval,
            target_active_job_limit=self.growth.active_job_limit,
            target_monthly_publication_limit=(
                self.growth.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                self.growth.monthly_ai_credit_allowance
            ),
            unused_value_credit=Decimal("10.00"),
            upgrade_amount=Decimal("90.00"),
            status=status,
            quoted_at=now,
        )

    def test_company_downloads_existing_invoice_pdf(self):
        payment = self.create_payment()
        invoice = self.create_invoice(payment)

        response = self.client.get(self.endpoint.format(payment.pk))
        pdf_content = b"".join(response.streaming_content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn(invoice.invoice_number, response["Content-Disposition"])
        self.assertTrue(pdf_content.startswith(b"%PDF-"))

    def test_missing_invoice_returns_not_found(self):
        payment = self.create_payment()

        response = self.client.get(self.endpoint.format(payment.pk))

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["detail"], "The invoice is not available.")

    def test_invoice_for_another_company_is_not_disclosed(self):
        other_subscription = self.create_subscription(
            self.other_company,
            self.starter,
        )
        payment = self.create_payment(
            company=self.other_company,
            subscription=other_subscription,
        )
        self.create_invoice(payment)

        response = self.client.get(self.endpoint.format(payment.pk))

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["detail"], "The invoice is not available.")

    def test_non_company_user_cannot_download_an_invoice(self):
        payment = self.create_payment()
        self.create_invoice(payment)
        candidate = User.objects.create_user(
            email="invoice-download-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        client = APIClient()
        client.force_authenticate(candidate)

        response = client.get(self.endpoint.format(payment.pk))

        self.assertEqual(response.status_code, 403)

    def test_unsupported_type_and_non_success_status_are_not_available(self):
        payments = (
            self.create_payment(
                payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            ),
            self.create_payment(status=Payment.PaymentStatus.PENDING),
            self.create_payment(status=Payment.PaymentStatus.FAILED),
            self.create_payment(status=Payment.PaymentStatus.REFUNDED),
        )
        for payment in payments:
            self.create_invoice(payment)

        for payment in payments:
            with self.subTest(
                payment_type=payment.payment_type,
                status=payment.status,
            ):
                response = self.client.get(self.endpoint.format(payment.pk))
                self.assertEqual(response.status_code, 404)

    def test_upgrade_must_be_applied_and_not_in_manual_review(self):
        captured_payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        self.create_upgrade(
            captured_payment,
            SubscriptionUpgrade.UpgradeStatus.CAPTURED,
        )
        self.create_invoice(captured_payment)

        response = self.client.get(
            self.endpoint.format(captured_payment.pk)
        )

        self.assertEqual(response.status_code, 404)

    def test_applied_upgrade_and_downgrade_invoices_are_downloadable(self):
        upgrade_payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        self.create_upgrade(
            upgrade_payment,
            SubscriptionUpgrade.UpgradeStatus.APPLIED,
        )
        self.create_invoice(upgrade_payment)

        upgrade_response = self.client.get(
            self.endpoint.format(upgrade_payment.pk)
        )

        self.assertEqual(upgrade_response.status_code, 200)

        downgrade_payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
        )
        SubscriptionDowngrade.objects.create(
            payment=downgrade_payment,
            subscription=self.subscription,
            source_plan=self.growth,
            target_plan=self.starter,
            source_subscription_version=self.subscription.selection_version,
            source_plan_name=self.growth.name,
            source_plan_price=self.growth.price,
            source_plan_currency=self.growth.currency,
            source_billing_interval=self.growth.billing_interval,
            target_plan_name=self.starter.name,
            target_plan_price=self.starter.price,
            target_plan_currency=self.starter.currency,
            target_billing_interval=self.starter.billing_interval,
            target_active_job_limit=self.starter.active_job_limit,
            target_monthly_publication_limit=(
                self.starter.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                self.starter.monthly_ai_credit_allowance
            ),
            effective_at=timezone.now() + timedelta(days=1),
            status=SubscriptionDowngrade.DowngradeStatus.APPLIED,
        )
        self.create_invoice(downgrade_payment)

        downgrade_response = self.client.get(
            self.endpoint.format(downgrade_payment.pk)
        )

        self.assertEqual(downgrade_response.status_code, 200)

    def test_manual_review_upgrade_is_not_downloadable(self):
        payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        self.create_upgrade(
            payment,
            SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
        )
        self.create_invoice(payment)

        response = self.client.get(self.endpoint.format(payment.pk))

        self.assertEqual(response.status_code, 404)

    def test_downgrade_must_be_applied(self):
        payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
        )
        SubscriptionDowngrade.objects.create(
            payment=payment,
            subscription=self.subscription,
            source_plan=self.growth,
            target_plan=self.starter,
            source_subscription_version=self.subscription.selection_version,
            source_plan_name=self.growth.name,
            source_plan_price=self.growth.price,
            source_plan_currency=self.growth.currency,
            source_billing_interval=self.growth.billing_interval,
            target_plan_name=self.starter.name,
            target_plan_price=self.starter.price,
            target_plan_currency=self.starter.currency,
            target_billing_interval=self.starter.billing_interval,
            target_active_job_limit=self.starter.active_job_limit,
            target_monthly_publication_limit=(
                self.starter.monthly_publication_limit
            ),
            target_monthly_ai_credit_allowance=(
                self.starter.monthly_ai_credit_allowance
            ),
            effective_at=timezone.now() + timedelta(days=1),
            status=SubscriptionDowngrade.DowngradeStatus.CAPTURED,
        )
        self.create_invoice(payment)

        response = self.client.get(self.endpoint.format(payment.pk))

        self.assertEqual(response.status_code, 404)

    def test_unresolved_recovery_blocks_invoice_download(self):
        payment = self.create_payment()
        self.create_invoice(payment)
        PaymentOrderCreationRecovery.objects.create(
            payment=payment,
            company=self.company,
            recovery_reason="Order creation requires review.",
        )

        response = self.client.get(self.endpoint.format(payment.pk))

        self.assertEqual(response.status_code, 404)

    def test_unresolved_upgrade_recovery_blocks_invoice_download(self):
        payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        self.create_upgrade(
            payment,
            SubscriptionUpgrade.UpgradeStatus.APPLIED,
        )
        self.create_invoice(payment)
        SubscriptionUpgradeRecovery.objects.create(
            payment=payment,
            company=self.company,
            subscription=self.subscription,
            capture_key="invoice-download-unresolved-recovery",
            recovery_reason="Captured payment requires review.",
        )

        response = self.client.get(self.endpoint.format(payment.pk))

        self.assertEqual(response.status_code, 404)

    def test_payment_history_reports_authoritative_invoice_availability(self):
        available_payment = self.create_payment()
        self.create_invoice(available_payment)
        unavailable_payment = self.create_payment(
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
        )
        self.create_invoice(unavailable_payment)
        unapplied_upgrade_payment = self.create_payment(
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        self.create_upgrade(
            unapplied_upgrade_payment,
            SubscriptionUpgrade.UpgradeStatus.CAPTURED,
        )
        self.create_invoice(unapplied_upgrade_payment)

        response = self.client.get(self.history_endpoint)
        transactions = {
            row["payment_id"]: row for row in response.data["transactions"]
        }

        self.assertEqual(response.status_code, 200)
        self.assertIs(
            transactions[available_payment.pk]["invoice_available"],
            True,
        )
        self.assertIs(
            transactions[unavailable_payment.pk]["invoice_available"],
            False,
        )
        self.assertIs(
            transactions[unapplied_upgrade_payment.pk]["invoice_available"],
            False,
        )
