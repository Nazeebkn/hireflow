from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from company_app.models import Company
from company_app.models import Job
from company_app.services.job.job_service import JobService
from subscription_app.models import (
    AICreditTransaction,
    AICreditWallet,
    CompanySubscriptionUsage,
)
from subscription_app.models import Subscription, SubscriptionPlan
from subscription_app.repositories.subscription.subscription_repository import (
    SubscriptionRepository,
)
from users.models import User


class CompanySubscriptionAPITests(TestCase):
    def setUp(self):
        self.company_user = User.objects.create_user(
            email="subscription-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = self.create_company(
            self.company_user,
            "Subscription Company",
        )
        self.other_company_user = User.objects.create_user(
            email="other-subscription-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.other_company = self.create_company(
            self.other_company_user,
            "Other Subscription Company",
        )
        self.candidate_user = User.objects.create_user(
            email="subscription-candidate@example.com",
            role=User.UserRole.CANDIDATE,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.company_user)
        self.list_url = reverse("company-subscription-list-create")
        self.active_url = reverse("company-active-subscription")

        self.plan = self.create_plan(
            SubscriptionPlan.PlanType.STARTER,
            "100.00",
            active_job_limit=2,
            monthly_publication_limit=3,
            monthly_ai_credit_allowance=4,
        )
        self.other_plan = self.create_plan(
            SubscriptionPlan.PlanType.GROWTH,
            "250.00",
            active_job_limit=5,
            monthly_publication_limit=6,
            monthly_ai_credit_allowance=7,
        )

    @staticmethod
    def create_company(user, name):
        return Company.objects.create(
            user=user,
            company_name=name,
            industry="Technology",
            company_size="1-10",
            description="Subscription API test company",
            contact_person="Hiring Manager",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )

    @staticmethod
    def create_plan(name, price, **limits):
        return SubscriptionPlan.objects.create(
            name=name,
            price=price,
            active_job_limit=limits["active_job_limit"],
            monthly_publication_limit=limits[
                "monthly_publication_limit"
            ],
            monthly_ai_credit_allowance=limits[
                "monthly_ai_credit_allowance"
            ],
        )

    def create_subscription(
        self,
        company,
        plan,
        status=Subscription.SubscriptionStatus.PENDING,
    ):
        return Subscription.objects.create(
            company=company,
            plan=plan,
            status=status,
            plan_name=plan.name,
            plan_price=plan.price,
            plan_currency=plan.currency,
            billing_interval=plan.billing_interval,
            active_job_limit=plan.active_job_limit,
            monthly_publication_limit=plan.monthly_publication_limit,
            monthly_ai_credit_allowance=plan.monthly_ai_credit_allowance,
        )

    def test_company_can_list_only_its_subscriptions(self):
        own_subscription = self.create_subscription(self.company, self.plan)
        self.create_subscription(self.other_company, self.other_plan)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["id"] for row in response.data],
            [own_subscription.id],
        )

    def test_company_can_create_and_select_pending_subscription(self):
        first_response = self.client.post(
            self.list_url,
            {"plan_id": self.plan.id},
            format="json",
        )

        self.assertEqual(first_response.status_code, 201)
        first_id = first_response.data["id"]
        self.assertEqual(
            first_response.data["status"],
            Subscription.SubscriptionStatus.PENDING,
        )
        self.assertEqual(first_response.data["plan_name"], self.plan.name)
        self.assertEqual(
            first_response.data["monthly_publication_limit"],
            self.plan.monthly_publication_limit,
        )

        second_response = self.client.post(
            self.list_url,
            {"plan_id": self.other_plan.id},
            format="json",
        )

        self.assertEqual(second_response.status_code, 201)
        self.assertEqual(second_response.data["id"], first_id)
        self.assertEqual(
            second_response.data["plan_name"],
            self.other_plan.name,
        )
        self.assertEqual(
            second_response.data["plan_price"],
            str(self.other_plan.price),
        )
        self.assertEqual(
            second_response.data["active_job_limit"],
            self.other_plan.active_job_limit,
        )
        self.assertEqual(
            Subscription.objects.filter(
                company=self.company,
                status=Subscription.SubscriptionStatus.PENDING,
            ).count(),
            1,
        )

    def test_company_can_retrieve_its_subscription(self):
        subscription = self.create_subscription(self.company, self.plan)

        response = self.client.get(
            reverse(
                "company-subscription-detail",
                args=(subscription.id,),
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], subscription.id)
        self.assertEqual(response.data["status"], subscription.status)

    def test_company_cannot_retrieve_another_company_subscription(self):
        subscription = self.create_subscription(
            self.other_company,
            self.other_plan,
        )

        response = self.client.get(
            reverse(
                "company-subscription-detail",
                args=(subscription.id,),
            )
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            Subscription.objects.filter(pk=subscription.pk).count(),
            1,
        )

    def test_active_subscription_endpoint_returns_active_subscription(self):
        now = timezone.now()
        subscription = self.create_subscription(
            self.company,
            self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        subscription.start_date = now
        subscription.end_date = now + timedelta(days=30)
        subscription.save(update_fields=["start_date", "end_date"])

        response = self.client.get(self.active_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], subscription.id)
        self.assertEqual(
            response.data["status"],
            Subscription.SubscriptionStatus.ACTIVE,
        )

    def test_usage_counts_company_published_jobs_and_persisted_publications(
        self,
    ):
        now = timezone.now()
        subscription = self.create_subscription(
            self.company,
            self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        subscription.start_date = now - timedelta(days=1)
        subscription.end_date = now + timedelta(days=29)
        subscription.save(update_fields=["start_date", "end_date"])
        CompanySubscriptionUsage.objects.create(
            company=self.company,
            subscription=subscription,
            period_start=subscription.start_date,
            period_end=subscription.end_date,
            jobs_published=1,
        )
        for company, status_value in (
            (self.company, Job.JobStatus.PUBLISHED),
            (self.company, Job.JobStatus.PUBLISHED),
            (self.company, Job.JobStatus.DRAFT),
            (self.company, Job.JobStatus.CLOSED),
            (self.other_company, Job.JobStatus.PUBLISHED),
        ):
            Job.objects.create(
                company=company,
                title="Usage test job",
                description="Job for subscription usage verification.",
                location="Test City",
                employment_type=Job.EmploymentType.FULL_TIME,
                status=status_value,
            )

        response = self.client.get(self.active_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["usage"]["active_jobs"], 2)
        self.assertEqual(response.data["usage"]["publications_used"], 1)

    def test_publishing_and_closing_job_updates_active_and_publication_usage(
        self,
    ):
        now = timezone.now()
        subscription = self.create_subscription(
            self.company,
            self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        subscription.start_date = now - timedelta(days=1)
        subscription.end_date = now + timedelta(days=29)
        subscription.save(update_fields=["start_date", "end_date"])
        usage = CompanySubscriptionUsage.objects.create(
            company=self.company,
            subscription=subscription,
            period_start=subscription.start_date,
            period_end=subscription.end_date,
        )
        draft = Job.objects.create(
            company=self.company,
            title="Publish test job",
            description="Job for publication lifecycle verification.",
            location="Test City",
            employment_type=Job.EmploymentType.FULL_TIME,
        )

        published = JobService.publish_job(self.company_user, draft)

        self.assertEqual(published.status, Job.JobStatus.PUBLISHED)
        usage.refresh_from_db()
        self.assertEqual(usage.jobs_published, 1)
        self.assertEqual(
            Job.objects.filter(
                company=self.company,
                status=Job.JobStatus.PUBLISHED,
            ).count(),
            1,
        )

        JobService.close_job(self.company_user, published)

        self.assertEqual(
            Job.objects.filter(
                company=self.company,
                status=Job.JobStatus.PUBLISHED,
            ).count(),
            0,
        )
        usage.refresh_from_db()
        self.assertEqual(usage.jobs_published, 1)
        with self.assertRaises(ValidationError):
            JobService.publish_job(self.company_user, published)
        usage.refresh_from_db()
        self.assertEqual(usage.jobs_published, 1)

    def test_active_job_limit_rejection_does_not_consume_publication(
        self,
    ):
        now = timezone.now()
        subscription = self.create_subscription(
            self.company,
            self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        subscription.start_date = now - timedelta(days=1)
        subscription.end_date = now + timedelta(days=29)
        subscription.save(update_fields=["start_date", "end_date"])
        usage = CompanySubscriptionUsage.objects.create(
            company=self.company,
            subscription=subscription,
            period_start=subscription.start_date,
            period_end=subscription.end_date,
        )
        for index in range(subscription.active_job_limit):
            Job.objects.create(
                company=self.company,
                title=f"Published job {index}",
                description="Job for active limit verification.",
                location="Test City",
                employment_type=Job.EmploymentType.FULL_TIME,
                status=Job.JobStatus.PUBLISHED,
            )
        draft = Job.objects.create(
            company=self.company,
            title="Over-limit draft",
            description="Job that exceeds the active job limit.",
            location="Test City",
            employment_type=Job.EmploymentType.FULL_TIME,
        )

        with self.assertRaises(ValidationError):
            JobService.publish_job(self.company_user, draft)

        usage.refresh_from_db()
        self.assertEqual(usage.jobs_published, 0)
        self.assertEqual(
            Job.objects.filter(
                company=self.company,
                status=Job.JobStatus.PUBLISHED,
            ).count(),
            subscription.active_job_limit,
        )

    def test_active_subscription_returns_persisted_ai_credit_balances(self):
        now = timezone.now()
        subscription = self.create_subscription(
            self.company,
            self.plan,
            status=Subscription.SubscriptionStatus.ACTIVE,
        )
        subscription.start_date = now - timedelta(days=1)
        subscription.end_date = now + timedelta(days=29)
        subscription.save(update_fields=["start_date", "end_date"])
        usage = CompanySubscriptionUsage.objects.create(
            company=self.company,
            subscription=subscription,
            period_start=subscription.start_date,
            period_end=subscription.end_date,
        )
        wallet = AICreditWallet.objects.create(
            company=self.company,
            monthly_credits_remaining=2,
            purchased_credits_remaining=3,
        )
        AICreditTransaction.objects.create(
            company=self.company,
            subscription=subscription,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=self.plan.monthly_ai_credit_allowance,
            description="Test allowance",
            idempotency_key="api-test-monthly-credit",
        )
        AICreditTransaction.objects.create(
            company=self.company,
            subscription=subscription,
            transaction_type=AICreditTransaction.TransactionType.DEBIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=2,
            description="Test AI operation",
            idempotency_key="api-test-monthly-debit",
        )

        response = self.client.get(self.active_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["usage"]["monthly_ai_credits_used"],
            self.plan.monthly_ai_credit_allowance - 2,
        )
        self.assertEqual(
            response.data["monthly_ai_credit_allowance"],
            self.plan.monthly_ai_credit_allowance,
        )
        self.assertEqual(
            response.data["usage"]["monthly_ai_credits_remaining"],
            2,
        )
        self.assertEqual(
            response.data["usage"]["purchased_ai_credits_remaining"],
            3,
        )
        wallet.refresh_from_db()
        self.assertEqual(wallet.monthly_credits_remaining, 2)
        self.assertEqual(
            CompanySubscriptionUsage.objects.get(pk=usage.pk).company_id,
            self.company.pk,
        )

    def test_active_subscription_endpoint_returns_not_found_when_missing(self):
        response = self.client.get(self.active_url)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.data,
            {"detail": "No active subscription found."},
        )

    def test_pending_subscription_lookup_is_company_scoped(self):
        subscription = self.create_subscription(self.company, self.plan)
        other_subscription = self.create_subscription(
            self.other_company,
            self.other_plan,
        )

        result = SubscriptionRepository.get_pending_subscription(
            self.company.id,
            subscription.id,
        )
        other_company_result = (
            SubscriptionRepository.get_pending_subscription(
                self.company.id,
                other_subscription.id,
            )
        )

        self.assertEqual(result, subscription)
        self.assertIsNone(other_company_result)

    def test_invalid_plan_and_subscription_ids_are_rejected(self):
        invalid_plan_response = self.client.post(
            self.list_url,
            {"plan_id": 0},
            format="json",
        )
        missing_plan_response = self.client.post(
            self.list_url,
            {"plan_id": self.plan.id + self.other_plan.id + 100},
            format="json",
        )
        missing_subscription_response = self.client.get(
            reverse(
                "company-subscription-detail",
                args=(999999,),
            )
        )

        self.assertEqual(invalid_plan_response.status_code, 400)
        self.assertEqual(missing_plan_response.status_code, 400)
        self.assertEqual(missing_subscription_response.status_code, 400)

    def test_unauthenticated_and_non_company_users_are_rejected(self):
        candidate_client = APIClient()
        candidate_client.force_authenticate(self.candidate_user)
        requests = (
            ("get", self.list_url, None),
            ("post", self.list_url, {"plan_id": self.plan.id}),
            (
                "get",
                reverse("company-subscription-detail", args=(1,)),
                None,
            ),
            ("get", self.active_url, None),
        )

        for client, expected_status in (
            (APIClient(), 401),
            (candidate_client, 403),
        ):
            for method, url, data in requests:
                with self.subTest(
                    expected_status=expected_status,
                    method=method,
                    url=url,
                ):
                    response = getattr(client, method)(
                        url,
                        data,
                        format="json",
                    ) if method == "post" else getattr(client, method)(url)
                    self.assertEqual(
                        response.status_code,
                        expected_status,
                    )
