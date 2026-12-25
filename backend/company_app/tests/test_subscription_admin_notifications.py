from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from admin_app.services.admin.all_company_subscriptions_service import (
    AdminAllCompanySubscriptionsService,
)
from candidate_app.models import Notification
from company_app.models import Company
from subscription_app.models import Subscription, SubscriptionPlan
from users.models import User


class CompanySubscriptionAdminNotificationTests(TestCase):
    def setUp(self):
        self.company_user = User.objects.create_user(
            email="subscription-notification-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.admin = User.objects.create_user(
            email="subscription-notification-admin@example.com",
            role=User.UserRole.ADMIN,
            is_staff=True,
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="Subscription Notification Company",
            industry="Technology",
            company_size="1-10",
            description="Subscription notification test",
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
            billing_interval=SubscriptionPlan.BillingInterval.MONTHLY,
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
            monthly_publication_limit=self.plan.monthly_publication_limit,
            monthly_ai_credit_allowance=(
                self.plan.monthly_ai_credit_allowance
            ),
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=now - timedelta(days=10),
            end_date=now + timedelta(days=20),
        )
        self.client = APIClient()

    def test_company_cancellation_is_persisted_once_with_subscription_context(
        self,
    ):
        self.client.force_authenticate(self.company_user)
        url = reverse(
            "company-subscription-cancellation",
            args=(self.subscription.pk,),
        )

        response = self.client.post(url)
        repeated_response = self.client.post(url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(repeated_response.status_code, 400)
        self.subscription.refresh_from_db()
        self.assertTrue(self.subscription.cancel_at_period_end)
        notification = Notification.objects.get(user=self.admin)
        self.assertEqual(
            notification.notification_type,
            "SUBSCRIPTION_CANCELLATION_SCHEDULED",
        )
        self.assertIn(self.company.company_name, notification.message)
        self.assertIn("STARTER", notification.message)
        self.assertEqual(
            Notification.objects.filter(user=self.admin).count(),
            1,
        )
        self.assertEqual(
            notification.action_url,
            "/admin/subscriptions/all-company-subscriptions",
        )

    def test_admin_initiated_cancellation_does_not_report_company_activity(
        self,
    ):
        AdminAllCompanySubscriptionsService.schedule_cancellation(
            self.subscription.pk
        )

        self.assertFalse(
            Notification.objects.filter(user=self.admin).exists()
        )
