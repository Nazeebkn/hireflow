from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from company_app.models import Company
from subscription_app.models import AICreditTransaction, AICreditWallet
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)


class AICreditLimitExceeded(ValidationError):
    def __init__(self):
        super().__init__(
            "The available AI credits are exhausted.",
            code="ai_credits_exhausted",
        )


class AICreditService:
    class Operation:
        RESUME_SCREENING = "resume_screening"
        INTERVIEW_QUESTION_SET = "interview_question_set"
        THEORY_ANSWER_EVALUATION = "theory_answer_evaluation"

    @staticmethod
    def get_operation_cost(operation):
        costs = getattr(settings, "HIREFLOW_AI_CREDIT_COSTS", {})
        cost = costs.get(operation, 0)
        if isinstance(cost, bool) or not isinstance(cost, int) or cost < 0:
            raise ValidationError(
                f"The configured AI credit cost for {operation} is invalid."
            )
        return cost

    @staticmethod
    def _operation_keys(operation, resource_id):
        prefix = f"ai:{operation}:{resource_id}"
        return prefix, f"{prefix}:monthly", f"{prefix}:purchased"

    @staticmethod
    def _operation_is_charged(monthly_key, purchased_key):
        return AICreditTransaction.objects.filter(
            idempotency_key__in=(monthly_key, purchased_key)
        ).exists()

    @staticmethod
    @transaction.atomic
    def require_available(company_id, operation, resource_id=None):
        cost = AICreditService.get_operation_cost(operation)
        if cost == 0:
            return

        Company.objects.select_for_update().get(pk=company_id)
        subscription = (
            SubscriptionService.require_subscription_entitlement_for_update(
                company_id
            )
        )

        if resource_id is not None:
            _, monthly_key, purchased_key = (
                AICreditService._operation_keys(operation, resource_id)
            )
            if AICreditService._operation_is_charged(
                monthly_key,
                purchased_key,
            ):
                return

        from subscription_app.services.subscription.subscription_renewal_service import (
            SubscriptionRenewalService,
        )

        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            subscription,
            timezone.now(),
        )

        wallet = (
            AICreditWallet.objects
            .select_for_update()
            .filter(company_id=company_id)
            .first()
        )
        available = wallet.total_available_credits if wallet else 0
        if available < cost:
            raise AICreditLimitExceeded()

    @staticmethod
    @transaction.atomic
    def consume(company_id, operation, resource_id):
        cost = AICreditService.get_operation_cost(operation)
        if cost == 0:
            return False

        Company.objects.select_for_update().get(pk=company_id)
        subscription = (
            SubscriptionService.require_subscription_entitlement_for_update(
                company_id
            )
        )

        from subscription_app.services.subscription.subscription_renewal_service import (
            SubscriptionRenewalService,
        )

        SubscriptionRenewalService.ensure_current_monthly_credit_allowance(
            subscription,
            timezone.now(),
        )

        _, monthly_key, purchased_key = (
            AICreditService._operation_keys(operation, resource_id)
        )
        if AICreditService._operation_is_charged(
            monthly_key,
            purchased_key,
        ):
            return False

        wallet = (
            AICreditWallet.objects
            .select_for_update()
            .filter(company_id=company_id)
            .first()
        )
        if wallet is None or wallet.total_available_credits < cost:
            raise AICreditLimitExceeded()

        monthly_amount = min(wallet.monthly_credits_remaining, cost)
        purchased_amount = cost - monthly_amount
        if purchased_amount > wallet.purchased_credits_remaining:
            raise AICreditLimitExceeded()

        wallet.monthly_credits_remaining -= monthly_amount
        wallet.purchased_credits_remaining -= purchased_amount
        wallet.save(
            update_fields=[
                "monthly_credits_remaining",
                "purchased_credits_remaining",
                "updated_at",
            ]
        )

        if monthly_amount:
            AICreditTransaction.objects.create(
                company_id=company_id,
                subscription=subscription,
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
                amount=monthly_amount,
                description=f"AI operation: {operation}.",
                idempotency_key=monthly_key,
            )
        if purchased_amount:
            AICreditTransaction.objects.create(
                company_id=company_id,
                subscription=subscription,
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
                credit_source=AICreditTransaction.CreditSource.PURCHASED,
                amount=purchased_amount,
                description=f"AI operation: {operation}.",
                idempotency_key=purchased_key,
            )

        return True
