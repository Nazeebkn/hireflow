from datetime import datetime, timezone as datetime_timezone
from calendar import monthrange
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException

from company_app.models import Company
from subscription_app.models import (
    AICreditTransaction,
    AICreditWallet,
    CompanySubscriptionUsage,
    Payment,
    Subscription,
    SubscriptionPlan,
    SubscriptionRenewal,
)
from subscription_app.repositories.subscription.subscription_renewal_repository import (
    SubscriptionRenewalRepository,
)
from subscription_app.repositories.subscription.subscription_repository import (
    SubscriptionRepository,
)
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)
from admin_app.services.notification.subscription_notification_service import (
    AdminSubscriptionNotificationService,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceService,
)


class SubscriptionRenewalConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The renewal payment cannot be applied."
    default_code = "subscription_renewal_conflict"


class SubscriptionRenewalService:

    @staticmethod
    def _has_valid_applied_billing_period(renewal):
        return (
            renewal.applied_at is not None
            and renewal.period_start is not None
            and renewal.period_end is not None
            and renewal.period_end > renewal.period_start
        )

    @staticmethod
    def parse_provider_capture_timestamp(value):
        if isinstance(value, bool):
            return None

        if isinstance(value, (int, float)):
            try:
                return datetime.fromtimestamp(
                    value,
                    tz=datetime_timezone.utc,
                )
            except (OverflowError, OSError, ValueError):
                return None

        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(
                    value.strip().replace("Z", "+00:00")
                )
            except ValueError:
                return None
            return parsed if timezone.is_aware(parsed) else None

        if isinstance(value, datetime) and timezone.is_aware(value):
            return value

        return None

    @staticmethod
    def _create_usage_period(subscription, period_start, period_end):
        return CompanySubscriptionUsage.objects.get_or_create(
            subscription=subscription,
            period_start=period_start,
            period_end=period_end,
            defaults={
                "company_id": subscription.company_id,
                "jobs_published": 0,
                "ai_credits_used": 0,
            },
        )

    @staticmethod
    def _reset_monthly_credits(
        subscription,
        usage_period,
        period_start=None,
        period_end=None,
        idempotency_prefix=None,
    ):
        period_start = period_start or usage_period.period_start
        period_end = period_end or usage_period.period_end
        idempotency_prefix = idempotency_prefix or (
            f"subscription-period-{usage_period.pk}"
        )

        wallet = (
            AICreditWallet.objects
            .select_for_update()
            .filter(company_id=subscription.company_id)
            .first()
        )
        if wallet is None:
            wallet = AICreditWallet.objects.create(
                company_id=subscription.company_id,
            )

            for credit_source, wallet_field in (
                (
                    AICreditTransaction.CreditSource.MONTHLY,
                    "monthly_credits_remaining",
                ),
                (
                    AICreditTransaction.CreditSource.PURCHASED,
                    "purchased_credits_remaining",
                ),
            ):
                transactions = AICreditTransaction.objects.filter(
                    company_id=subscription.company_id,
                    credit_source=credit_source,
                )
                totals = transactions.aggregate(
                    credited=Sum(
                        "amount",
                        filter=Q(
                            transaction_type=(
                                AICreditTransaction.TransactionType.CREDIT
                            )
                        ),
                    ),
                    debited=Sum(
                        "amount",
                        filter=Q(
                            transaction_type=(
                                AICreditTransaction.TransactionType.DEBIT
                            )
                        ),
                    ),
                )
                balance = (totals["credited"] or 0) - (
                    totals["debited"] or 0
                )
                if balance < 0:
                    raise DjangoValidationError(
                        "The AI credit transaction history has a negative "
                        "balance."
                    )
                setattr(wallet, wallet_field, balance)
            wallet.save(
                update_fields=[
                    "monthly_credits_remaining",
                    "purchased_credits_remaining",
                    "updated_at",
                ]
            )

        already_allocated = AICreditTransaction.objects.filter(
            company_id=subscription.company_id,
            subscription=subscription,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            created_at__gte=period_start,
            created_at__lt=period_end,
        ).exists()
        monthly_credit_key = (
            f"{idempotency_prefix}-monthly-credit"
        )
        if already_allocated or AICreditTransaction.objects.filter(
            idempotency_key=monthly_credit_key
        ).exists():
            return wallet

        old_credits = wallet.monthly_credits_remaining
        new_credits = subscription.monthly_ai_credit_allowance or 0

        if old_credits == 0 and new_credits == 0:
            return wallet

        if old_credits > 0:
            AICreditTransaction.objects.create(
                company_id=subscription.company_id,
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
                amount=old_credits,
                description="Unused monthly plan credits expired.",
                subscription=subscription,
                idempotency_key=(
                    f"{idempotency_prefix}-monthly-debit"
                ),
            )

        wallet.monthly_credits_remaining = new_credits
        wallet.save(update_fields=["monthly_credits_remaining", "updated_at"])

        if new_credits > 0:
            AICreditTransaction.objects.create(
                company_id=subscription.company_id,
                transaction_type=AICreditTransaction.TransactionType.CREDIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
                amount=new_credits,
                description="Monthly plan credits allocated.",
                subscription=subscription,
                idempotency_key=(
                    monthly_credit_key
                ),
            )

    @staticmethod
    def _add_months_from_anchor(anchor, months):
        month_index = anchor.month - 1 + months
        year = anchor.year + month_index // 12
        month = month_index % 12 + 1
        day = min(anchor.day, monthrange(year, month)[1])
        return anchor.replace(year=year, month=month, day=day)

    @staticmethod
    def _get_monthly_allowance_period(subscription, current_time):
        period_anchor = subscription.start_date
        if period_anchor is None:
            raise DjangoValidationError(
                "The subscription allowance period could not be verified."
            )

        month_offset = (
            (current_time.year - period_anchor.year) * 12
            + current_time.month
            - period_anchor.month
        )
        period_start = (
            SubscriptionRenewalService._add_months_from_anchor(
                period_anchor,
                month_offset,
            )
        )
        if period_start > current_time:
            month_offset -= 1
            period_start = (
                SubscriptionRenewalService._add_months_from_anchor(
                    period_anchor,
                    month_offset,
                )
            )
        period_end = (
            SubscriptionRenewalService._add_months_from_anchor(
                period_anchor,
                month_offset + 1,
            )
        )
        if subscription.end_date and period_end > subscription.end_date:
            period_end = subscription.end_date
        return period_start, period_end

    @staticmethod
    @transaction.atomic
    def ensure_current_monthly_credit_allowance(
        subscription,
        current_time,
    ):
        Company.objects.select_for_update().get(
            pk=subscription.company_id
        )
        subscription = (
            SubscriptionService.require_subscription_entitlement_for_update(
                subscription.company_id
            )
        )
        usage_period = (
            SubscriptionRenewalService.ensure_current_billing_period(
                subscription,
                current_time,
            )
        )

        if (
            subscription.billing_interval
            == SubscriptionPlan.BillingInterval.YEARLY
        ):
            period_start, period_end = (
                SubscriptionRenewalService._get_monthly_allowance_period(
                    subscription,
                    current_time,
                )
            )
            if period_start > subscription.start_date:
                cycle_key = (
                    f"subscription-{subscription.pk}-monthly-"
                    f"{period_start.isoformat()}"
                )
                SubscriptionRenewalService._reset_monthly_credits(
                    subscription,
                    usage_period,
                    period_start=period_start,
                    period_end=period_end,
                    idempotency_prefix=cycle_key,
                )
                return usage_period

        SubscriptionRenewalService._reset_monthly_credits(
            subscription,
            usage_period,
        )
        return usage_period

    @staticmethod
    def ensure_current_billing_period(subscription, current_time):
        current_period = (
            SubscriptionRenewalRepository.get_current_usage_period(
                subscription.pk,
                current_time,
            )
        )
        if current_period is not None:
            return current_period

        latest_period = (
            SubscriptionRenewalRepository
            .get_latest_usage_period_for_update(subscription.pk)
        )
        if latest_period is None:
            if (
                subscription.start_date is None
                or subscription.end_date is None
                or subscription.end_date <= subscription.start_date
            ):
                raise DjangoValidationError(
                    "The subscription billing period could not be verified."
                )
            period, created = (
                SubscriptionRenewalService._create_usage_period(
                    subscription,
                    subscription.start_date,
                    subscription.end_date,
                )
            )
            if created:
                SubscriptionRenewalService._reset_monthly_credits(
                    subscription,
                    period,
                )
            return period

        if (
            latest_period.period_end <= current_time
            and latest_period.period_end < subscription.end_date
        ):
            period_start = latest_period.period_end
            period_end = SubscriptionService._get_billing_period_end(
                period_start,
                subscription.billing_interval,
            )
            if period_end > subscription.end_date:
                period_end = subscription.end_date
            if period_end <= period_start:
                raise DjangoValidationError(
                    "The next subscription billing period is invalid."
                )
            period, created = (
                SubscriptionRenewalService._create_usage_period(
                    subscription,
                    period_start,
                    period_end,
                )
            )
            if created:
                SubscriptionRenewalService._reset_monthly_credits(
                    subscription,
                    period,
                )
            return period

        if (
            latest_period.period_start <= current_time
            and latest_period.period_end > current_time
        ):
            return latest_period

        return latest_period

    @staticmethod
    @transaction.atomic
    def finalize_captured_renewal(
        payment,
        subscription,
        razorpay_order_id,
        razorpay_payment_id,
        captured_at=None,
    ):
        renewal = SubscriptionRenewalRepository.get_for_payment(
            payment.pk,
            for_update=True,
        )
        if (
            renewal is None
            or renewal.subscription_id != subscription.pk
            or payment.payment_type != Payment.PaymentType.SUBSCRIPTION
            or payment.subscription_id != subscription.pk
            or payment.company_id != subscription.company_id
            or payment.razorpay_order_id != razorpay_order_id
            or payment.subscription_version != subscription.selection_version
            or payment.amount != subscription.plan_price
            or (payment.currency or "").strip().upper()
            != (subscription.plan_currency or "").strip().upper()
        ):
            raise SubscriptionRenewalConflict()

        if payment.status == Payment.PaymentStatus.SUCCESS:
            if (
                payment.razorpay_payment_id == razorpay_payment_id
                and (
                    SubscriptionRenewalService
                    ._has_valid_applied_billing_period(renewal)
                )
            ):
                SubscriptionInvoiceService.issue_invoice(payment)
                return payment, subscription, False
            raise SubscriptionRenewalConflict()

        if (
            payment.status != Payment.PaymentStatus.PENDING
            or payment.razorpay_payment_id is not None
            or renewal.applied_at is not None
            or subscription.status
            not in (
                Subscription.SubscriptionStatus.ACTIVE,
                Subscription.SubscriptionStatus.EXPIRED,
            )
        ):
            raise SubscriptionRenewalConflict()

        captured_at = (
            SubscriptionRenewalService.parse_provider_capture_timestamp(
                captured_at
            )
            or timezone.now()
        )
        is_expired = (
            subscription.status == Subscription.SubscriptionStatus.EXPIRED
            or subscription.end_date is None
            or subscription.end_date <= captured_at
        )

        if is_expired:
            period_start = captured_at
            period_end = SubscriptionService._get_billing_period_end(
                period_start,
                subscription.billing_interval,
            )
            subscription.status = Subscription.SubscriptionStatus.ACTIVE
            subscription.start_date = period_start
            subscription.end_date = period_end
            subscription.cancel_at_period_end = False
            subscription.cancellation_requested_at = None
            subscription.save(
                update_fields=[
                    "status",
                    "start_date",
                    "end_date",
                    "cancel_at_period_end",
                    "cancellation_requested_at",
                    "updated_at",
                ]
            )
            usage_period, _ = (
                SubscriptionRenewalService._create_usage_period(
                    subscription,
                    period_start,
                    period_end,
                )
            )
            SubscriptionRenewalService._reset_monthly_credits(
                subscription,
                usage_period,
            )
        else:
            if subscription.start_date is None or subscription.end_date is None:
                raise SubscriptionRenewalConflict()

            current_period = (
                SubscriptionRenewalRepository.get_current_usage_period(
                    subscription.pk,
                    captured_at,
                )
            )
            if current_period is None:
                SubscriptionRenewalService._create_usage_period(
                    subscription,
                    subscription.start_date,
                    subscription.end_date,
                )

            period_start = subscription.end_date
            period_end = SubscriptionService._get_billing_period_end(
                period_start,
                subscription.billing_interval,
            )
            subscription.end_date = period_end
            subscription.cancel_at_period_end = False
            subscription.cancellation_requested_at = None
            subscription.save(
                update_fields=[
                    "end_date",
                    "cancel_at_period_end",
                    "cancellation_requested_at",
                    "updated_at",
                ]
            )

        payment.status = Payment.PaymentStatus.SUCCESS
        payment.razorpay_payment_id = razorpay_payment_id
        payment.paid_at = captured_at
        payment.save(
            update_fields=[
                "status",
                "razorpay_payment_id",
                "paid_at",
                "updated_at",
            ]
        )

        renewal.period_start = period_start
        renewal.period_end = period_end
        renewal.applied_at = captured_at
        renewal.save(
            update_fields=[
                "period_start",
                "period_end",
                "applied_at",
            ]
        )
        if not SubscriptionRenewalService._has_valid_applied_billing_period(
            renewal
        ):
            raise SubscriptionRenewalConflict(
                "The applied renewal billing period is invalid."
            )
        SubscriptionInvoiceService.issue_invoice(payment)
        AdminSubscriptionNotificationService.updated(
            subscription=subscription,
            payment=payment,
            renewal=renewal,
        )
        return payment, subscription, True

    @staticmethod
    def process_due_billing_period_rollovers():
        current_time = timezone.now()
        subscription_ids = (
            SubscriptionRenewalRepository
            .get_due_period_rollover_subscription_ids(current_time)
        )
        processed_count = 0

        for subscription_id in subscription_ids:
            with transaction.atomic():
                company_id = (
                    Subscription.objects
                    .filter(pk=subscription_id)
                    .values_list("company_id", flat=True)
                    .first()
                )
                if company_id is None:
                    continue
                Company.objects.select_for_update().filter(
                    pk=company_id
                ).first()
                subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=subscription_id,
                        company_id=company_id,
                    )
                )
                if (
                    subscription is None
                    or subscription.status
                    != Subscription.SubscriptionStatus.ACTIVE
                    or subscription.end_date is None
                    or subscription.end_date <= current_time
                ):
                    continue

                period = (
                    SubscriptionRenewalRepository
                    .get_latest_usage_period_for_update(subscription.pk)
                )
                changed = False
                while (
                    period is not None
                    and period.period_end <= current_time
                    and period.period_end < subscription.end_date
                ):
                    period_start = period.period_end
                    period_end = SubscriptionService._get_billing_period_end(
                        period_start,
                        subscription.billing_interval,
                    )
                    if period_end > subscription.end_date:
                        period_end = subscription.end_date
                    if period_end <= period_start:
                        raise DjangoValidationError(
                            "The next subscription billing period is invalid."
                        )

                    period, created = (
                        SubscriptionRenewalService._create_usage_period(
                            subscription,
                            period_start,
                            period_end,
                        )
                    )
                    if created:
                        SubscriptionRenewalService._reset_monthly_credits(
                            subscription,
                            period,
                        )
                        changed = True

                if changed:
                    processed_count += 1

        yearly_subscription_ids = (
            Subscription.objects.filter(
                status=Subscription.SubscriptionStatus.ACTIVE,
                billing_interval=(
                    SubscriptionPlan.BillingInterval.YEARLY
                ),
                start_date__lte=current_time,
                end_date__gt=current_time,
            )
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        for subscription_id in yearly_subscription_ids:
            with transaction.atomic():
                company_id = (
                    Subscription.objects
                    .filter(pk=subscription_id)
                    .values_list("company_id", flat=True)
                    .first()
                )
                if company_id is None:
                    continue
                Company.objects.select_for_update().get(pk=company_id)
                subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=subscription_id,
                        company_id=company_id,
                    )
                )
                if (
                    subscription is None
                    or subscription.status
                    != Subscription.SubscriptionStatus.ACTIVE
                    or subscription.start_date is None
                    or subscription.end_date is None
                    or subscription.end_date <= current_time
                ):
                    continue

                period_start, period_end = (
                    SubscriptionRenewalService
                    ._get_monthly_allowance_period(
                        subscription,
                        current_time,
                    )
                )
                if period_start <= subscription.start_date:
                    SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
                        subscription,
                        current_time,
                    )
                    continue

                credit_key = (
                    f"subscription-{subscription.pk}-monthly-"
                    f"{period_start.isoformat()}-monthly-credit"
                )
                was_allocated = AICreditTransaction.objects.filter(
                    idempotency_key=credit_key
                ).exists()

                SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
                    subscription,
                    current_time,
                )
                if not was_allocated:
                    processed_count += 1

        subscriptions_missing_wallets = (
            Subscription.objects.filter(
                status=Subscription.SubscriptionStatus.ACTIVE,
                start_date__lte=current_time,
                end_date__gt=current_time,
            )
            .exclude(
                company_id__in=AICreditWallet.objects.values("company_id")
            )
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        for subscription_id in subscriptions_missing_wallets:
            with transaction.atomic():
                company_id = (
                    Subscription.objects
                    .filter(pk=subscription_id)
                    .values_list("company_id", flat=True)
                    .first()
                )
                if company_id is None:
                    continue
                Company.objects.select_for_update().get(pk=company_id)
                subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=subscription_id,
                        company_id=company_id,
                    )
                )
                if (
                    subscription is None
                    or subscription.status
                    != Subscription.SubscriptionStatus.ACTIVE
                    or subscription.end_date is None
                    or subscription.end_date <= current_time
                ):
                    continue

                SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
                    subscription,
                    current_time,
                )
                processed_count += 1

        return processed_count
