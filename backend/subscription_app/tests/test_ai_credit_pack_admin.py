from decimal import Decimal
from uuid import uuid4

from django.test import TestCase
from rest_framework.test import APIClient
from unittest.mock import patch

from company_app.models import Company
from subscription_app.models import AICreditPack, Payment
from users.models import User


class AICreditPackAdminAPITests(TestCase):
    admin_endpoint = "/api/subscription/admin/ai-credit-packs/"
    company_endpoint = "/api/company/ai-credit-packs/"

    def setUp(self):
        self.admin = User.objects.create_user(
            email=f"admin-{uuid4().hex}@example.com",
            role=User.UserRole.ADMIN,
        )
        self.company_user = User.objects.create_user(
            email=f"company-{uuid4().hex}@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="AI Credit Package Tests",
            industry="Technology",
            company_size="1-10",
            description="Package management test company",
            contact_person="Test Contact",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.admin_client = APIClient()
        self.admin_client.force_authenticate(self.admin)
        self.company_client = APIClient()
        self.company_client.force_authenticate(self.company_user)
        self.payload = {
            "name": "Custom Research Pack",
            "description": "Credits for research workflows.",
            "credits": 240,
            "price": "79.50",
            "currency": "INR",
            "is_active": True,
        }

    def test_admin_can_create_update_and_toggle_package(self):
        created = self.admin_client.post(
            self.admin_endpoint,
            self.payload,
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data["credits"], 240)
        self.assertEqual(created.data["description"], self.payload["description"])
        pack_id = created.data["id"]

        updated = self.admin_client.patch(
            f"{self.admin_endpoint}{pack_id}/",
            {"credits": 320, "price": "99.00"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data["credits"], 320)
        self.assertEqual(updated.data["price"], "99.00")

        deactivated = self.admin_client.patch(
            f"{self.admin_endpoint}{pack_id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(deactivated.status_code, 200)
        self.assertFalse(deactivated.data["is_active"])
        self.assertEqual(
            self.company_client.get(self.company_endpoint).data["packages"],
            [],
        )

        activated = self.admin_client.patch(
            f"{self.admin_endpoint}{pack_id}/",
            {"is_active": True},
            format="json",
        )
        self.assertEqual(activated.status_code, 200)
        company_packages = self.company_client.get(
            self.company_endpoint
        ).data["packages"]
        self.assertEqual([row["id"] for row in company_packages], [pack_id])
        self.assertEqual(company_packages[0]["description"], self.payload["description"])

    def test_invalid_and_duplicate_package_data_are_rejected(self):
        for field, value in (
            ("credits", 0),
            ("price", "0.00"),
            ("currency", "inr"),
            ("name", "   "),
        ):
            with self.subTest(field=field):
                response = self.admin_client.post(
                    self.admin_endpoint,
                    {**self.payload, field: value},
                    format="json",
                )
                self.assertEqual(response.status_code, 400)

        self.assertEqual(
            self.admin_client.post(
                self.admin_endpoint,
                self.payload,
                format="json",
            ).status_code,
            201,
        )
        duplicate = self.admin_client.post(
            self.admin_endpoint,
            {**self.payload, "name": self.payload["name"].lower()},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)

    def test_non_admin_cannot_manage_packages(self):
        response = self.company_client.get(self.admin_endpoint)
        self.assertEqual(response.status_code, 403)
        response = self.company_client.post(
            self.admin_endpoint,
            self.payload,
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_only_safe_unpurchased_package_can_be_deleted(self):
        pack = AICreditPack.objects.create(
            name="Unpurchased Pack",
            credits=100,
            price=Decimal("10.00"),
            currency="INR",
        )
        deleted = self.admin_client.delete(
            f"{self.admin_endpoint}{pack.pk}/"
        )
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(AICreditPack.objects.filter(pk=pack.pk).exists())

        purchased_pack = AICreditPack.objects.create(
            name="Purchased Pack",
            credits=200,
            price=Decimal("20.00"),
            currency="INR",
        )
        payment = Payment.objects.create(
            company=self.company,
            ai_credit_pack=purchased_pack,
            ai_credit_pack_name_snapshot=purchased_pack.name,
            ai_credit_credits_snapshot=purchased_pack.credits,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            amount=purchased_pack.price,
            currency=purchased_pack.currency,
            status=Payment.PaymentStatus.SUCCESS,
            razorpay_payment_id="pay_ai_pack_history",
        )
        rejected = self.admin_client.delete(
            f"{self.admin_endpoint}{purchased_pack.pk}/"
        )
        self.assertEqual(rejected.status_code, 409)
        self.assertTrue(AICreditPack.objects.filter(pk=purchased_pack.pk).exists())
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())

    def test_inactive_package_order_is_rejected(self):
        pack = AICreditPack.objects.create(
            name="Inactive Pack",
            credits=100,
            price=Decimal("10.00"),
            currency="INR",
            is_active=False,
        )
        with patch(
            "company_app.services.payment."
            "company_subscription_payment_service."
            "CompanySubscriptionPaymentService._get_credentials",
            return_value=("rzp_test", "test-secret"),
        ):
            response = self.company_client.post(
                f"{self.company_endpoint}{pack.pk}/orders/",
                {},
                format="json",
            )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            Payment.objects.filter(ai_credit_pack=pack).exists()
        )
