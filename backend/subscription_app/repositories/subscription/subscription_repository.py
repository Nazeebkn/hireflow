
from django.db import transaction
from django.db.models import Q, QuerySet
from company_app.models import Company
from subscription_app.models import (
    Subscription,
    SubscriptionExpiryJobClosure,
    SubscriptionPlan,
)


class SubscriptionRepository:


    @staticmethod
    def get_by_id(subscription_id: int) -> Subscription | None:
        return (
            Subscription.objects
            .select_related("company", "plan")
            .filter(id=subscription_id)
            .first()
        )


    @staticmethod
    def get_company_by_user_id(user_id):
        return (
            Company.objects
            .filter(user_id=user_id)
            .first()
        )

    @staticmethod
    def get_by_id_for_company(
        subscription_id: int,
        company_id: int,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_related("plan")
            .filter(
                id=subscription_id,
                company_id=company_id,
            )
            .first()
        )

    @staticmethod
    def get_company_subscriptions(
        company_id: int,
    ) -> QuerySet:
        return (
            Subscription.objects
            .filter(company_id=company_id)
            .select_related("plan")
            .order_by("-created_at", "-id")
        )

    @staticmethod
    def get_active_subscription(
        company_id: int,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_related("plan")
            .filter(
                company_id=company_id,
                status=Subscription.SubscriptionStatus.ACTIVE,
            )
            .first()
        )

    @staticmethod
    def get_entitled_subscription(
        company_id: int,
        current_time,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_related("plan")
            .filter(
                company_id=company_id,
                status=Subscription.SubscriptionStatus.ACTIVE,
            )
            .filter(
                Q(end_date__isnull=True)
                | Q(end_date__gt=current_time)
            )
            .first()
        )

    @staticmethod
    def get_entitled_subscription_for_update(
        company_id: int,
        current_time,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_for_update()
            .filter(
                company_id=company_id,
                status=Subscription.SubscriptionStatus.ACTIVE,
            )
            .filter(
                Q(end_date__isnull=True)
                | Q(end_date__gt=current_time)
            )
            .first()
        )

    @staticmethod
    @transaction.atomic
    def get_pending_subscription_for_company_for_update(
        company_id: int,
    ) -> Subscription | None:
        Company.objects.select_for_update().filter(pk=company_id).first()
        return (
            Subscription.objects
            .select_for_update()
            .filter(
                company_id=company_id,
                status=Subscription.SubscriptionStatus.PENDING,
            )
            .first()
        )

    @staticmethod
    def get_pending_subscription_for_company(
        company_id: int,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_related("plan")
            .filter(
                company_id=company_id,
                status=Subscription.SubscriptionStatus.PENDING,
            )
            .first()
        )

    @staticmethod
    @transaction.atomic
    def get_subscription_for_update(
        subscription_id: int,
        company_id: int,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_for_update()
            .filter(
                id=subscription_id,
                company_id=company_id,
            )
            .first()
        )

    @staticmethod
    @transaction.atomic
    def get_active_subscription_for_update(
        company_id: int,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_for_update()
            .filter(
                company_id=company_id,
                status=Subscription.SubscriptionStatus.ACTIVE,
            )
            .first()
        )

    @staticmethod
    @transaction.atomic
    def activate_subscription(
        subscription: Subscription,
        start_date,
        end_date,
    ) -> Subscription:
        subscription.status = Subscription.SubscriptionStatus.ACTIVE
        subscription.start_date = start_date
        subscription.end_date = end_date
        subscription.save(
            update_fields=[
                "status",
                "start_date",
                "end_date",
                "updated_at",
            ]
        )
        return subscription

    @staticmethod
    @transaction.atomic
    def get_pending_subscription(
        company_id: int,
        subscription_id: int,
    ) -> Subscription | None:
        return (
            Subscription.objects
            .select_for_update()
            .filter(
                id=subscription_id,
                company_id=company_id,
                status=Subscription.SubscriptionStatus.PENDING,
            )
            .first()
        )


    @staticmethod
    @transaction.atomic
    def get_or_create_pending_subscription(company, plan_id):


        # Lock company row to prevent concurrent pending creations.
        locked_company = (
            Company.objects
            .select_for_update()
            .get(pk=company.pk)
        )

        # Lock and retrieve the selected active plan.
        plan = (
            SubscriptionPlan.objects
            .select_for_update()
            .filter(
                id=plan_id,
                is_active=True,
            )
            .first()
        )

        if plan is None:
            return None

        # Find and lock the existing pending subscription.
        subscription = (
            Subscription.objects
            .select_for_update()
            .filter(
                company=locked_company,
                status="PENDING",
            )
            .first()
        )

        if subscription is None:
            # No pending subscription: create a new one.
            return Subscription.objects.create(
                company=locked_company,
                plan=plan,
                status="PENDING",
                plan_name=plan.name,
                plan_price=plan.price,
                plan_currency=plan.currency,
                billing_interval=plan.billing_interval,
                active_job_limit=plan.active_job_limit,
                monthly_publication_limit=plan.monthly_publication_limit,
                monthly_ai_credit_allowance=plan.monthly_ai_credit_allowance,
            )

        # Existing pending subscription: update its selected plan.
        if subscription.plan_id != plan.pk:
            subscription.selection_version += 1

        subscription.plan = plan
        subscription.plan_name = plan.name
        subscription.plan_price = plan.price
        subscription.plan_currency = plan.currency
        subscription.billing_interval = plan.billing_interval
        subscription.active_job_limit = plan.active_job_limit
        subscription.monthly_publication_limit = plan.monthly_publication_limit
        subscription.monthly_ai_credit_allowance = plan.monthly_ai_credit_allowance

        subscription.save(
            update_fields=[
                "plan",
                "plan_name",
                "plan_price",
                "plan_currency",
                "billing_interval",
                "active_job_limit",
                "monthly_publication_limit",
                "monthly_ai_credit_allowance",
                "selection_version",
                "updated_at",
            ]
        )

        return subscription


    @staticmethod
    @transaction.atomic
    def update_subscription_status(
        subscription_id: int,
        status: str,
        company_id: int | None = None,
    ) -> Subscription | None:
        queryset = Subscription.objects.select_for_update().filter(
            id=subscription_id,
        )

        if company_id is not None:
            queryset = queryset.filter(company_id=company_id)

        subscription = queryset.first()

        if subscription is None:
            return None

        subscription.status = status
        subscription.save(update_fields=["status", "updated_at"])

        return subscription

    @staticmethod
    def get_due_active_subscription_ids(current_time):
        return list(
            Subscription.objects.filter(
                status=Subscription.SubscriptionStatus.ACTIVE,
                end_date__isnull=False,
                end_date__lte=current_time,
            )
            .order_by("pk")
            .values_list("pk", flat=True)
        )

    @staticmethod
    def get_due_active_subscription_for_update(
        subscription_id,
        current_time,
    ):
        return (
            Subscription.objects
            .select_for_update()
            .filter(
                pk=subscription_id,
                status=Subscription.SubscriptionStatus.ACTIVE,
                end_date__isnull=False,
                end_date__lte=current_time,
            )
            .first()
        )

    @staticmethod
    def mark_subscription_expired(subscription):
        subscription.status = Subscription.SubscriptionStatus.EXPIRED
        subscription.save(update_fields=["status", "updated_at"])

    @staticmethod
    def create_expiry_job_closure(
        subscription_id,
        job_titles,
        closed_at,
        email_status,
    ):
        return SubscriptionExpiryJobClosure.objects.create(
            subscription_id=subscription_id,
            job_titles=job_titles,
            closed_at=closed_at,
            email_status=email_status,
        )

    @staticmethod
    def get_expiry_job_closure(subscription_id):
        return (
            SubscriptionExpiryJobClosure.objects
            .filter(subscription_id=subscription_id)
            .first()
        )

    @staticmethod
    def get_expiry_job_closure_email_candidate_ids(max_attempts):
        return list(
            SubscriptionExpiryJobClosure.objects.filter(
                email_status__in=[
                    SubscriptionExpiryJobClosure.EmailDeliveryStatus.PENDING,
                    SubscriptionExpiryJobClosure.EmailDeliveryStatus.FAILED,
                ],
                email_attempt_count__lt=max_attempts,
            )
            .order_by("pk")
            .values_list("pk", flat=True)
        )

    @staticmethod
    def recover_stale_expiry_job_closure_email_deliveries(
        stale_before,
        current_time,
    ):
        deliveries = SubscriptionExpiryJobClosure.objects
        deliveries.filter(
            email_status=(
                SubscriptionExpiryJobClosure.EmailDeliveryStatus.PREPARING
            ),
            updated_at__lt=stale_before,
        ).update(
            email_status=(
                SubscriptionExpiryJobClosure.EmailDeliveryStatus.FAILED
            ),
            email_failure_message=(
                "Email preparation did not finish. It is safe to retry."
            ),
            updated_at=current_time,
        )
        deliveries.filter(
            email_status=(
                SubscriptionExpiryJobClosure.EmailDeliveryStatus.SENDING
            ),
            updated_at__lt=stale_before,
        ).update(
            email_status=(
                SubscriptionExpiryJobClosure.EmailDeliveryStatus.UNKNOWN
            ),
            email_failure_message=(
                "Email delivery could not be confirmed. Verify receipt "
                "before retrying."
            ),
            updated_at=current_time,
        )

    @staticmethod
    @transaction.atomic
    def get_expiry_job_closure_email_for_update(delivery_id):
        return (
            SubscriptionExpiryJobClosure.objects
            .select_for_update()
            .select_related("subscription__company__user")
            .filter(pk=delivery_id)
            .first()
        )

    @staticmethod
    def mark_expiry_job_closure_email_preparing(
        delivery,
        attempted_at,
    ):
        delivery.email_status = (
            SubscriptionExpiryJobClosure.EmailDeliveryStatus.PREPARING
        )
        delivery.email_attempt_count += 1
        delivery.email_last_attempt_at = attempted_at
        delivery.email_failure_message = ""
        delivery.save(
            update_fields=[
                "email_status",
                "email_attempt_count",
                "email_last_attempt_at",
                "email_failure_message",
                "updated_at",
            ]
        )

    @staticmethod
    def mark_expiry_job_closure_email_sending(delivery):
        delivery.email_status = (
            SubscriptionExpiryJobClosure.EmailDeliveryStatus.SENDING
        )
        delivery.save(update_fields=["email_status", "updated_at"])

    @staticmethod
    def finish_expiry_job_closure_email(
        delivery,
        status,
        failure_message="",
        delivered_at=None,
    ):
        delivery.email_status = status
        delivery.email_failure_message = failure_message
        delivery.email_delivered_at = delivered_at
        delivery.save(
            update_fields=[
                "email_status",
                "email_failure_message",
                "email_delivered_at",
                "updated_at",
            ]
        )

    @staticmethod
    def get_expiry_notification_candidate_ids(
        current_time,
        reminder_cutoff,
    ):
        active_reminders = (
            Q(
                status=Subscription.SubscriptionStatus.ACTIVE,
                end_date__gt=current_time,
                end_date__lte=reminder_cutoff,
                cancel_at_period_end=False,
            )
            & (
                Q(expiry_reminder_7d_sent_at__isnull=True)
                | Q(expiry_reminder_3d_sent_at__isnull=True)
                | Q(expiry_reminder_1d_sent_at__isnull=True)
            )
        )
        expired_notifications = Q(
            status=Subscription.SubscriptionStatus.EXPIRED,
            expired_notification_sent_at__isnull=True,
        )
        return list(
            Subscription.objects
            .filter(active_reminders | expired_notifications)
            .order_by("pk")
            .values_list("pk", flat=True)
        )

    @staticmethod
    @transaction.atomic
    def get_expiry_notification_subscription_for_update(
        subscription_id,
    ):
        return (
            Subscription.objects
            .select_for_update()
            .select_related("company__user")
            .filter(pk=subscription_id)
            .first()
        )

    @staticmethod
    def mark_expiry_notification_sent(
        subscription,
        milestone,
        sent_at,
    ):
        milestone_fields = {
            "7_days": "expiry_reminder_7d_sent_at",
            "3_days": "expiry_reminder_3d_sent_at",
            "1_day": "expiry_reminder_1d_sent_at",
            "expired": "expired_notification_sent_at",
        }
        field_name = milestone_fields.get(milestone)
        if field_name is None:
            raise ValueError(
                "Unknown subscription expiry notification milestone."
            )

        setattr(subscription, field_name, sent_at)
        subscription.save(
            update_fields=[field_name, "updated_at"]
        )
