import json
import logging
from uuid import uuid4

import razorpay
import requests
from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from razorpay.errors import (
    BadRequestError,
    GatewayError,
    ServerError,
    SignatureVerificationError,
)
from rest_framework import status
from rest_framework.exceptions import (
    APIException,
    NotFound,
    PermissionDenied,
    ValidationError,
)

from company_app.models import Company
from company_app.repositories.payment.company_subscription_payment_repository import (
    CompanySubscriptionPaymentRepository,
)
from subscription_app.models import (
    AICreditPack,
    Payment,
    PaymentOrderCreationRecovery,
    Subscription,
    SubscriptionDowngrade,
    SubscriptionPlan,
    SubscriptionRenewal,
    SubscriptionUpgrade,
)
from subscription_app.repositories.payment.subscription_payment_repository import (
    SubscriptionPaymentRepository,
)
from subscription_app.repositories.subscription.subscription_repository import (
    SubscriptionRepository,
)
from subscription_app.repositories.subscription.subscription_downgrade_repository import (
    SubscriptionDowngradeRepository,
)
from subscription_app.repositories.subscription.subscription_upgrade_repository import (
    SubscriptionUpgradeRepository,
)
from subscription_app.services.payment.subscription_payment_service import (
    SubscriptionPaymentService,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceService,
)
from subscription_app.services.subscription.subscription_renewal_service import (
    SubscriptionRenewalService,
)
from subscription_app.repositories.subscription.subscription_renewal_repository import (
    SubscriptionRenewalRepository,
)
from subscription_app.services.subscription.subscription_service import (
    SubscriptionService,
)
from subscription_app.services.subscription.subscription_downgrade_service import (
    SubscriptionDowngradeService,
)
from subscription_app.services.subscription.subscription_upgrade_service import (
    SubscriptionUpgradeApplicationPending,
    SubscriptionUpgradeService,
)

logger = logging.getLogger(__name__)

class RazorpayConfigurationError(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = (
        "Razorpay is not configured. Set RAZORPAY_KEY_ID and "
        "RAZORPAY_KEY_SECRET in the backend environment."
    )
    default_code = "razorpay_not_configured"


class RazorpayOrderUnresolved(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = {
        "code": "order_creation_unresolved",
        "detail": (
            "The payment order could not be safely confirmed. "
            "Check payment status before trying again."
        ),
    }
    default_code = "order_creation_unresolved"


class RazorpayPaymentVerificationError(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = (
        "Unable to verify the Razorpay payment. Please try again."
    )
    default_code = "razorpay_payment_verification_failed"


class UpgradeQuoteExpired(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "The upgrade quote expired or is no longer valid. Recalculate and "
        "review the amount before continuing."
    )
    default_code = "upgrade_quote_expired"


class PaymentVerificationConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The payment is not in a verifiable state."
    default_code = "payment_verification_conflict"


class PaymentCapturePending(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "Razorpay has authorized this payment, but capture is pending. "
        "Retry verification after the payment is captured."
    )
    default_code = "payment_capture_pending"


class SubscriptionPaymentSnapshotConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "The pending subscription payment has missing or inconsistent "
        "plan, billing interval, amount, or currency details and cannot "
        "be reused."
    )
    default_code = "subscription_payment_snapshot_conflict"


class CompanySubscriptionPaymentService:

    @staticmethod
    def _get_credentials():
        key_id = settings.RAZORPAY_KEY_ID
        key_secret = settings.RAZORPAY_KEY_SECRET
        if not key_id or not key_secret:
            raise RazorpayConfigurationError()
        return key_id, key_secret

    @staticmethod
    def _get_minor_amount(amount, currency, field_name):
        return SubscriptionPaymentService.get_minor_amount(
            amount=amount,
            currency=currency,
            field_name=field_name,
        )

    @staticmethod
    def _get_amount_and_currency(subscription):
        return CompanySubscriptionPaymentService._get_minor_amount(
            amount=subscription.plan_price,
            currency=subscription.plan_currency,
            field_name="plan_id",
        )

    @staticmethod
    def _get_company_for_user_for_update(user):
        if user is None or not getattr(user, "is_authenticated", False):
            raise PermissionDenied("Authentication is required.")
        if getattr(user, "role", None) != "COMPANY":
            raise PermissionDenied("Only company users can verify payments.")
        if not getattr(user, "pk", None):
            raise PermissionDenied("Invalid authenticated user.")

        company = (
            CompanySubscriptionPaymentRepository
            .get_company_for_user_for_update(user.pk)
        )
        if company is None:
            raise NotFound("Company profile not found.")
        return company

    @staticmethod
    @transaction.atomic
    def _reserve_renewal_order_attempt(user):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        CompanySubscriptionPaymentService._ensure_no_unresolved_upgrade_for_company(
            company.pk
        )

        subscription = (
            Subscription.objects
            .select_for_update()
            .filter(
                company_id=company.pk,
                status__in=[
                    Subscription.SubscriptionStatus.ACTIVE,
                    Subscription.SubscriptionStatus.EXPIRED,
                ],
            )
            .order_by("-created_at", "-id")
            .first()
        )
        if subscription is None:
            raise ValidationError(
                "An active or expired subscription is required to renew."
            )
        CompanySubscriptionPaymentService._ensure_no_pending_downgrade(
            subscription.pk
        )
        pending_subscription = (
            SubscriptionRepository
            .get_pending_subscription_for_company_for_update(company.pk)
        )
        if pending_subscription is not None:
            raise ValidationError(
                "Resolve the pending subscription payment before renewing."
            )
        if (
            subscription.plan_price is None
            or subscription.billing_interval
            not in SubscriptionPlan.BillingInterval.values
        ):
            raise ValidationError(
                "The current subscription plan cannot be renewed."
            )
        payment_snapshot = (
            CompanySubscriptionPaymentService
            ._get_subscription_payment_snapshot(
                subscription,
                Payment.SubscriptionTransactionKind.RENEWAL,
            )
        )

        applied_downgrade = (
            SubscriptionDowngradeRepository.get_latest_for_subscription(
                subscription.pk
            )
        )
        if (
            applied_downgrade is not None
            and applied_downgrade.status
            == SubscriptionDowngrade.DowngradeStatus.APPLIED
            and applied_downgrade.target_plan_id == subscription.plan_id
        ):
            prepaid_period = SubscriptionRenewal.objects.filter(
                payment_id=applied_downgrade.payment_id,
                subscription_id=subscription.pk,
                applied_at__isnull=False,
                period_end__gt=timezone.now(),
            ).first()
            if prepaid_period is not None:
                raise ValidationError(
                    "The current target-plan billing period has already "
                    "been prepaid."
                )

        pending_renewals = list(
            SubscriptionRenewalRepository
            .get_pending_for_subscription(
                subscription.pk,
                for_update=True,
            )[:2]
        )
        if len(pending_renewals) > 1:
            raise RazorpayOrderUnresolved()
        if pending_renewals:
            renewal = pending_renewals[0]
            payment = renewal.payment
            if (
                payment.status != Payment.PaymentStatus.PENDING
                or payment.subscription_id != subscription.pk
                or payment.subscription_version != subscription.selection_version
            ):
                raise RazorpayOrderUnresolved()
            (
                CompanySubscriptionPaymentService
                ._validate_reused_subscription_payment(
                    payment,
                    subscription,
                    payment_snapshot,
                )
            )
            amount, currency = (
                CompanySubscriptionPaymentService._get_minor_amount(
                    payment.amount,
                    payment.currency,
                    "renewal_amount",
                )
            )
            return subscription, payment, renewal, False, amount, currency

        if (
            applied_downgrade is not None
            and applied_downgrade.status
            == SubscriptionDowngrade.DowngradeStatus.APPLIED
            and applied_downgrade.target_plan_id == subscription.plan_id
        ):
            current_plan = (
                SubscriptionPlan.objects.select_for_update()
                .filter(pk=subscription.plan_id, is_active=True)
                .first()
            )
            if current_plan is not None and (
                subscription.plan_price != current_plan.price
                or (subscription.plan_currency or "").strip().upper()
                != (current_plan.currency or "").strip().upper()
                or subscription.billing_interval
                != current_plan.billing_interval
            ):
                subscription.plan_price = current_plan.price
                subscription.plan_currency = (
                    current_plan.currency or ""
                ).strip().upper()
                subscription.billing_interval = (
                    current_plan.billing_interval
                )
                subscription.selection_version += 1
                subscription.save(
                    update_fields=[
                        "plan_price",
                        "plan_currency",
                        "billing_interval",
                        "selection_version",
                        "updated_at",
                    ]
                )

        payment_snapshot = (
            CompanySubscriptionPaymentService
            ._get_subscription_payment_snapshot(
                subscription,
                Payment.SubscriptionTransactionKind.RENEWAL,
            )
        )
        amount = subscription.plan_price
        currency = (subscription.plan_currency or "").strip().upper()
        payment = CompanySubscriptionPaymentRepository.create_pending_payment(
            company_id=company.pk,
            subscription_id=subscription.pk,
            subscription_version=subscription.selection_version,
            amount=amount,
            currency=currency,
            razorpay_order_id=None,
            **payment_snapshot,
        )
        renewal = SubscriptionRenewal.objects.create(
            payment=payment,
            subscription=subscription,
        )
        minor_amount, currency = (
            CompanySubscriptionPaymentService._get_minor_amount(
                amount,
                currency,
                "renewal_amount",
            )
        )
        return subscription, payment, renewal, True, minor_amount, currency

    @staticmethod
    def _get_company_for_user(user):
        if user is None or not getattr(user, "is_authenticated", False):
            raise PermissionDenied("Authentication is required.")
        if getattr(user, "role", None) != "COMPANY":
            raise PermissionDenied("Only company users can access payments.")
        if not getattr(user, "pk", None):
            raise PermissionDenied("Invalid authenticated user.")

        company = CompanySubscriptionPaymentRepository.get_company_for_user(
            user.pk
        )
        if company is None:
            raise NotFound("Company profile not found.")
        return company

    @staticmethod
    def get_payment_history(
        user,
        page=1,
        page_size=20,
        search=None,
        status=None,
        transaction_type=None,
        start_date=None,
        end_date=None,
    ):
        company = CompanySubscriptionPaymentService._get_company_for_user(
            user
        )
        offset = (page - 1) * page_size
        payments, total_count, summary = (
            CompanySubscriptionPaymentRepository
            .get_payment_history_for_company(
                company_id=company.pk,
                limit=page_size,
                offset=offset,
                search=search,
                status=status,
                transaction_type=transaction_type,
                start_date=start_date,
                end_date=end_date,
            )
        )
        unresolved_invoice_recovery_payment_ids = (
            CompanySubscriptionPaymentRepository
            .get_unresolved_invoice_recovery_payment_ids(
                payment_ids=[payment.pk for payment in payments],
            )
        )

        transactions = []
        for payment in payments:
            category = None
            plan_name = None
            source_plan_name = None
            target_plan_name = None

            if payment.payment_type == Payment.PaymentType.SUBSCRIPTION:
                renewal = getattr(payment, "subscription_renewal", None)
                if renewal is not None:
                    category = "RENEWAL"
                    subscription = renewal.subscription
                elif (
                    payment.subscription_id is not None
                    and payment.subscription.company_id == company.pk
                ):
                    category = "NEW_SUBSCRIPTION"
                    subscription = payment.subscription
                else:
                    subscription = None

                if (
                    subscription is not None
                    and subscription.company_id == company.pk
                    and payment.subscription_version is not None
                    and payment.subscription_version
                    == subscription.selection_version
                ):
                    plan_name = subscription.plan_name or None
            elif (
                payment.payment_type
                == Payment.PaymentType.SUBSCRIPTION_UPGRADE
            ):
                category = "UPGRADE"
                upgrade = getattr(payment, "subscription_upgrade", None)
                if (
                    upgrade is not None
                    and upgrade.subscription.company_id == company.pk
                ):
                    source_plan_name = upgrade.source_plan_name or None
                    target_plan_name = upgrade.target_plan_name or None
                    plan_name = target_plan_name
            elif (
                payment.payment_type
                == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
            ):
                category = "DOWNGRADE"
                downgrade = getattr(payment, "subscription_downgrade", None)
                if (
                    downgrade is not None
                    and downgrade.subscription.company_id == company.pk
                ):
                    source_plan_name = downgrade.source_plan_name or None
                    target_plan_name = downgrade.target_plan_name or None
                    plan_name = target_plan_name
            elif payment.payment_type == Payment.PaymentType.AI_CREDIT_PACK:
                category = "AI_CREDIT_PACK"

            transactions.append(
                {
                    "payment_id": payment.pk,
                    "payment_date": payment.paid_at or payment.created_at,
                    "payment_type": payment.payment_type,
                    "transaction_category": category,
                    "plan_name": plan_name,
                    "source_plan_name": source_plan_name,
                    "target_plan_name": target_plan_name,
                    "ai_credit_pack_name": (
                        payment.ai_credit_pack_name_snapshot
                        if payment.payment_type
                        == Payment.PaymentType.AI_CREDIT_PACK
                        else None
                    ),
                    "ai_credit_credits": (
                        payment.ai_credit_credits_snapshot
                        if payment.payment_type
                        == Payment.PaymentType.AI_CREDIT_PACK
                        else None
                    ),
                    "amount": payment.amount,
                    "currency": payment.currency,
                    "status": payment.status,
                    "razorpay_order_id": payment.razorpay_order_id or None,
                    "razorpay_payment_id": payment.razorpay_payment_id or None,
                    "invoice_available": (
                        SubscriptionInvoiceService.is_invoice_available(
                            payment,
                            company_id=company.pk,
                            has_unresolved_recovery=(
                                payment.pk
                                in unresolved_invoice_recovery_payment_ids
                            ),
                        )
                    ),
                }
            )

        return {
            "transactions": transactions,
            "total_count": total_count,
            "current_page": page,
            "page_size": page_size,
            "total_pages": (
                (total_count + page_size - 1) // page_size
                if total_count
                else 0
            ),
            "summary": summary,
        }

    @staticmethod
    def _subscription_recovery_data(subscription):
        return {
            "id": subscription.pk,
            "plan_id": subscription.plan_id,
            "plan_name": subscription.plan_name,
            "plan_price": subscription.plan_price,
            "plan_currency": subscription.plan_currency,
            "billing_interval": subscription.billing_interval,
            "status": subscription.status,
        }

    @staticmethod
    def _order_response(payment, subscription, key_id):
        upgrade_quote = None
        if payment.payment_type == Payment.PaymentType.SUBSCRIPTION_UPGRADE:
            upgrade = SubscriptionUpgradeRepository.get_for_payment(
                payment.pk
            )
            if upgrade is None:
                raise PaymentVerificationConflict(
                    "The upgrade quote for this order is unavailable."
                )
            amount, currency = (
                CompanySubscriptionPaymentService._get_minor_amount(
                    payment.amount,
                    payment.currency,
                    "upgrade_amount",
                )
            )
            upgrade_quote = SubscriptionUpgradeService.quote_payload(
                upgrade
            )
        elif payment.payment_type == Payment.PaymentType.AI_CREDIT_PACK:
            amount, currency = (
                CompanySubscriptionPaymentService._get_minor_amount(
                    payment.amount,
                    payment.currency,
                    "payment",
                )
            )
        elif (
            payment.payment_type
            == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
        ):
            amount, currency = (
                CompanySubscriptionPaymentService._get_minor_amount(
                    payment.amount,
                    payment.currency,
                    "downgrade_amount",
                )
            )
        else:
            amount, currency = (
                CompanySubscriptionPaymentService._get_amount_and_currency(
                    subscription
                )
            )
        return {
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_key_id": key_id,
            "amount": amount,
            "currency": currency,
            "payment_id": payment.pk,
            "subscription_id": (
                subscription.pk if subscription is not None else None
            ),
            "ai_credit_pack_name": payment.ai_credit_pack_name_snapshot,
            "ai_credit_credits": payment.ai_credit_credits_snapshot,
            "upgrade_quote": upgrade_quote,
        }

    @staticmethod
    def _attempt_matches_subscription(payment, subscription, currency):
        return (
            payment.payment_type == Payment.PaymentType.SUBSCRIPTION
            and payment.subscription_version == subscription.selection_version
            and payment.amount == subscription.plan_price
            and (payment.currency or "").strip().upper() == currency
        )

    @staticmethod
    def _get_subscription_payment_snapshot(
        subscription,
        transaction_kind,
    ):
        if (
            subscription.plan_name
            not in SubscriptionPlan.PlanType.values
            or subscription.billing_interval
            not in SubscriptionPlan.BillingInterval.values
            or subscription.plan_price is None
            or not (subscription.plan_currency or "").strip()
        ):
            raise SubscriptionPaymentSnapshotConflict()

        return {
            "subscription_transaction_kind": transaction_kind,
            "subscription_plan_name_snapshot": subscription.plan_name,
            "subscription_billing_interval_snapshot": (
                subscription.billing_interval
            ),
        }

    @staticmethod
    def _validate_reused_subscription_payment(
        payment,
        subscription,
        payment_snapshot,
    ):
        if (
            payment.status != Payment.PaymentStatus.PENDING
            or payment.payment_type != Payment.PaymentType.SUBSCRIPTION
            or payment.subscription_id != subscription.pk
            or payment.subscription_version != subscription.selection_version
        ):
            raise RazorpayOrderUnresolved()

        if (
            payment.amount != subscription.plan_price
            or (payment.currency or "").strip().upper()
            != (subscription.plan_currency or "").strip().upper()
            or any(
                getattr(payment, field_name) != expected_value
                for field_name, expected_value in payment_snapshot.items()
            )
        ):
            raise SubscriptionPaymentSnapshotConflict()

    @staticmethod
    def _attempt_matches_upgrade(payment, upgrade):
        return (
            payment.payment_type
            == Payment.PaymentType.SUBSCRIPTION_UPGRADE
            and payment.subscription_id == upgrade.subscription_id
            and payment.subscription_version
            == upgrade.source_subscription_version
            and payment.amount == upgrade.upgrade_amount
            and (payment.currency or "").strip().upper()
            == upgrade.target_plan_currency
        )

    @staticmethod
    def _attempt_matches_downgrade(payment, downgrade):
        return (
            payment.payment_type
            == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
            and payment.subscription_id == downgrade.subscription_id
            and payment.subscription_version
            == downgrade.source_subscription_version
            and payment.amount == downgrade.target_plan_price
            and (payment.currency or "").strip().upper()
            == downgrade.target_plan_currency
            and downgrade.payment_id == payment.pk
        )

    @staticmethod
    def _company_checkout_block_reason(
        company_id,
        exclude_subscription_id=None,
    ):
        return SubscriptionService.get_company_checkout_block_reason(
            company_id,
            exclude_subscription_id=exclude_subscription_id,
        )

    @staticmethod
    def _ensure_no_unresolved_upgrade_for_company(
        company_id,
        exclude_subscription_id=None,
    ):
        reason = (
            SubscriptionService.get_company_checkout_block_reason(
                company_id,
                exclude_subscription_id=exclude_subscription_id,
            )
        )
        if reason:
            raise ValidationError(f"{reason} Resolve it before checkout.")

    @staticmethod
    def _ensure_no_pending_downgrade(subscription_id):
        downgrade = (
            SubscriptionDowngradeRepository.get_pending_for_subscription(
                subscription_id,
                for_update=True,
            )
        )
        if downgrade is not None:
            raise ValidationError(
                "A downgrade is scheduled for the end of this period. "
                "Cancel it or wait for it to take effect before checkout."
            )

    @staticmethod
    def _validate_provider_order(order, receipt, amount, currency):
        if (
            not isinstance(order, dict)
            or not isinstance(order.get("id"), str)
            or not order.get("id")
            or order.get("receipt") != receipt
            or order.get("amount") != amount
            or str(order.get("currency", "")).upper() != currency
        ):
            raise RazorpayOrderUnresolved()
        return order

    @staticmethod
    def _find_provider_order_by_receipt(
        client,
        receipt,
        amount,
        currency,
        allow_missing=False,
    ):
        try:
            result = client.order.all(
                {"receipt": receipt, "count": 100}
            )
        except (
            BadRequestError,
            GatewayError,
            ServerError,
            requests.exceptions.RequestException,
        ) as error:
            logger.warning(
                "Razorpay order reconciliation failed for receipt %s (%s).",
                receipt,
                type(error).__name__,
            )
            raise RazorpayOrderUnresolved() from error

        orders = result.get("items") if isinstance(result, dict) else None
        if not isinstance(orders, list):
            raise RazorpayOrderUnresolved()
        matching_orders = [
            order
            for order in orders
            if isinstance(order, dict) and order.get("receipt") == receipt
        ]
        if not matching_orders and allow_missing:
            return None
        if len(matching_orders) != 1:
            raise RazorpayOrderUnresolved()
        return CompanySubscriptionPaymentService._validate_provider_order(
            matching_orders[0],
            receipt,
            amount,
            currency,
        )

    @staticmethod
    def _fetch_provider_order_for_support_resolution(
        order_id,
        receipt,
        amount,
        currency,
    ):
        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        client = razorpay.Client(auth=(key_id, key_secret))
        try:
            order = client.order.fetch(order_id)
        except (
            BadRequestError,
            GatewayError,
            ServerError,
            requests.exceptions.RequestException,
        ) as error:
            raise DjangoValidationError(
                "The provider order could not be verified. The recovery "
                "record remains open."
            ) from error
        try:
            return CompanySubscriptionPaymentService._validate_provider_order(
                order,
                receipt,
                amount,
                currency,
            )
        except RazorpayOrderUnresolved as error:
            raise DjangoValidationError(
                "The provider order does not match the stored receipt, "
                "amount, and currency. The recovery record remains open."
            ) from error

    @staticmethod
    @transaction.atomic
    def _reserve_order_attempt(user, plan_id):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        subscription = SubscriptionService.create_subscription(
            user=user,
            plan_id=plan_id,
        )
        amount, currency = (
            CompanySubscriptionPaymentService._get_amount_and_currency(
                subscription
            )
        )
        payment_snapshot = (
            CompanySubscriptionPaymentService
            ._get_subscription_payment_snapshot(
                subscription,
                Payment.SubscriptionTransactionKind.NEW_SUBSCRIPTION,
            )
        )
        attempts = list(
            SubscriptionPaymentRepository
            .get_pending_subscription_payment_attempts(
                subscription_id=subscription.pk,
                company_id=subscription.company_id,
                for_update=True,
            )
        )
        if len(attempts) > 1:
            raise RazorpayOrderUnresolved()
        if attempts:
            payment = attempts[0]
            (
                CompanySubscriptionPaymentService
                ._validate_reused_subscription_payment(
                    payment,
                    subscription,
                    payment_snapshot,
                )
            )
            return subscription, payment, False, amount, currency

        payment = CompanySubscriptionPaymentRepository.create_pending_payment(
            company_id=subscription.company_id,
            subscription_id=subscription.pk,
            subscription_version=subscription.selection_version,
            amount=subscription.plan_price,
            currency=currency,
            razorpay_order_id=None,
            **payment_snapshot,
        )
        return subscription, payment, True, amount, currency

    UPGRADE_QUOTE_SIGNING_SALT = "company-subscription-upgrade-quote"
    UPGRADE_QUOTE_MAX_AGE_SECONDS = 600

    @staticmethod
    def _load_upgrade_quote_token(token):
        try:
            payload = signing.loads(
                token,
                salt=CompanySubscriptionPaymentService
                .UPGRADE_QUOTE_SIGNING_SALT,
                max_age=CompanySubscriptionPaymentService
                .UPGRADE_QUOTE_MAX_AGE_SECONDS,
            )
        except signing.SignatureExpired as error:
            raise UpgradeQuoteExpired() from error
        except signing.BadSignature as error:
            raise UpgradeQuoteExpired() from error

        quoted_at = (
            parse_datetime(payload.get("quoted_at"))
            if isinstance(payload, dict)
            and isinstance(payload.get("quoted_at"), str)
            else None
        )
        if (
            not isinstance(payload, dict)
            or quoted_at is None
            or not timezone.is_aware(quoted_at)
            or quoted_at > timezone.now()
        ):
            raise UpgradeQuoteExpired()
        return payload, quoted_at

    @staticmethod
    def _upgrade_quote_matches_request(
        payload,
        company,
        subscription,
        target_plan_id,
    ):
        return (
            payload.get("company_id") == company.pk
            and payload.get("subscription_id") == subscription.pk
            and payload.get("subscription_version")
            == subscription.selection_version
            and payload.get("target_plan_id") == target_plan_id
            and payload.get("source_plan_id") == subscription.plan_id
            and payload.get("source_plan_name")
            == (subscription.plan_name or subscription.plan.name)
            and payload.get("source_plan_price")
            == str(subscription.plan_price)
            and payload.get("source_plan_currency")
            == (subscription.plan_currency or "").strip().upper()
            and payload.get("source_billing_interval")
            == subscription.billing_interval
            and payload.get("source_start_date")
            == (
                subscription.start_date.isoformat()
                if subscription.start_date is not None
                else None
            )
            and payload.get("source_end_date")
            == (
                subscription.end_date.isoformat()
                if subscription.end_date is not None
                else None
            )
        )

    @staticmethod
    @transaction.atomic
    def get_upgrade_quote(user, plan_id):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        subscription = (
            SubscriptionRepository.get_active_subscription_for_update(
                company.pk
            )
        )
        if subscription is None:
            raise ValidationError(
                "An active subscription is required to upgrade."
            )
        CompanySubscriptionPaymentService._ensure_no_pending_downgrade(
            subscription.pk
        )

        pending_subscription = (
            SubscriptionRepository
            .get_pending_subscription_for_company_for_update(company.pk)
        )
        if pending_subscription is not None:
            raise ValidationError(
                "Resolve the pending subscription payment before upgrading."
            )

        CompanySubscriptionPaymentService._ensure_no_unresolved_upgrade_for_company(
            company.pk,
            exclude_subscription_id=subscription.pk,
        )
        existing_upgrade = (
            SubscriptionUpgradeRepository.get_for_subscription(
                subscription.pk,
                for_update=True,
            )
        )
        if existing_upgrade is not None:
            raise ValidationError(
                "A pending upgrade already exists. Recover its payment "
                "before requesting another quote."
            )

        target_plan = (
            SubscriptionPlan.objects
            .select_for_update()
            .filter(pk=plan_id, is_active=True)
            .first()
        )
        if target_plan is None:
            raise ValidationError("The selected plan is unavailable.")

        quote = SubscriptionUpgradeService.build_quote(
            subscription=subscription,
            target_plan=target_plan,
            quoted_at=timezone.now(),
        )
        quote_token = signing.dumps(
            {
                "company_id": company.pk,
                "subscription_id": subscription.pk,
                "subscription_version": subscription.selection_version,
                "target_plan_id": target_plan.pk,
                "source_plan_id": subscription.plan_id,
                "source_plan_name": quote["source_plan_name"],
                "source_plan_price": str(quote["source_plan_price"]),
                "source_plan_currency": quote["source_plan_currency"],
                "source_billing_interval": (
                    quote["source_billing_interval"]
                ),
                "source_start_date": quote["source_start_date"].isoformat(),
                "source_end_date": quote["source_end_date"].isoformat(),
                "target_plan_name": quote["target_plan_name"],
                "target_plan_price": str(quote["target_plan_price"]),
                "target_plan_currency": quote["target_plan_currency"],
                "target_billing_interval": quote["target_billing_interval"],
                "target_active_job_limit": quote["target_active_job_limit"],
                "target_monthly_publication_limit": (
                    quote["target_monthly_publication_limit"]
                ),
                "target_monthly_ai_credit_allowance": (
                    quote["target_monthly_ai_credit_allowance"]
                ),
                "unused_value_credit": str(quote["unused_value_credit"]),
                "upgrade_amount": str(quote["upgrade_amount"]),
                "quoted_at": quote["quoted_at"].isoformat(),
            },
            salt=CompanySubscriptionPaymentService
            .UPGRADE_QUOTE_SIGNING_SALT,
        )
        return {
            "subscription_id": subscription.pk,
            "source_plan": {
                "name": quote["source_plan_name"],
                "price": quote["source_plan_price"],
                "currency": quote["source_plan_currency"],
                "billing_interval": quote["source_billing_interval"],
            },
            "target_plan": {
                "id": target_plan.pk,
                "name": quote["target_plan_name"],
                "price": quote["target_plan_price"],
                "currency": quote["target_plan_currency"],
                "billing_interval": quote["target_billing_interval"],
                "active_job_limit": quote["target_active_job_limit"],
                "monthly_publication_limit": (
                    quote["target_monthly_publication_limit"]
                ),
                "monthly_ai_credit_allowance": (
                    quote["target_monthly_ai_credit_allowance"]
                ),
            },
            "unused_value_credit": quote["unused_value_credit"],
            "upgrade_amount": quote["upgrade_amount"],
            "currency": quote["target_plan_currency"],
            "quoted_at": quote["quoted_at"],
            "quote_token": quote_token,
        }

    @staticmethod
    @transaction.atomic
    def _reserve_upgrade_order_attempt(
        user,
        plan_id,
        upgrade_quote_token=None,
    ):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        subscription = (
            SubscriptionRepository.get_active_subscription_for_update(
                company.pk
            )
        )
        if subscription is None:
            raise ValidationError(
                "An active subscription is required to upgrade."
            )
        CompanySubscriptionPaymentService._ensure_no_pending_downgrade(
            subscription.pk
        )

        quote_token_payload = None
        quote_timestamp = None
        if upgrade_quote_token:
            quote_token_payload, quote_timestamp = (
                CompanySubscriptionPaymentService
                ._load_upgrade_quote_token(upgrade_quote_token)
            )
            if not CompanySubscriptionPaymentService._upgrade_quote_matches_request(
                quote_token_payload,
                company,
                subscription,
                plan_id,
            ):
                raise UpgradeQuoteExpired()

        pending_subscription = (
            SubscriptionRepository
            .get_pending_subscription_for_company_for_update(company.pk)
        )
        if pending_subscription is not None:
            raise ValidationError(
                "Resolve the pending subscription payment before upgrading."
            )

        CompanySubscriptionPaymentService._ensure_no_unresolved_upgrade_for_company(
            company.pk,
            exclude_subscription_id=subscription.pk,
        )

        upgrade = SubscriptionUpgradeRepository.get_for_subscription(
            subscription.pk,
            for_update=True,
        )
        if upgrade is not None:
            if upgrade.target_plan_id != plan_id:
                raise ValidationError(
                    "Resolve the existing upgrade payment before choosing "
                    "another plan."
                )
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW:
                raise ValidationError(
                    "This captured upgrade requires support review. "
                    "Do not create another upgrade payment."
                )
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.CAPTURED:
                raise SubscriptionUpgradeApplicationPending()
            payment = Payment.objects.select_for_update().get(
                pk=upgrade.payment_id
            )
            if (
                upgrade.status != SubscriptionUpgrade.UpgradeStatus.PENDING
                or payment.status != Payment.PaymentStatus.PENDING
                or not CompanySubscriptionPaymentService
                ._attempt_matches_upgrade(payment, upgrade)
                or not SubscriptionUpgradeService._source_matches(
                    subscription,
                    upgrade,
                )
            ):
                raise RazorpayOrderUnresolved()
            if quote_token_payload and (
                str(upgrade.upgrade_amount)
                != quote_token_payload.get("upgrade_amount")
                or str(upgrade.unused_value_credit)
                != quote_token_payload.get("unused_value_credit")
                or upgrade.quoted_at != quote_timestamp
                or upgrade.target_plan_name
                != quote_token_payload.get("target_plan_name")
                or str(upgrade.target_plan_price)
                != quote_token_payload.get("target_plan_price")
                or upgrade.target_plan_currency
                != quote_token_payload.get("target_plan_currency")
                or upgrade.target_billing_interval
                != quote_token_payload.get("target_billing_interval")
                or upgrade.target_active_job_limit
                != quote_token_payload.get("target_active_job_limit")
                or upgrade.target_monthly_publication_limit
                != quote_token_payload.get(
                    "target_monthly_publication_limit"
                )
                or upgrade.target_monthly_ai_credit_allowance
                != quote_token_payload.get(
                    "target_monthly_ai_credit_allowance"
                )
            ):
                raise UpgradeQuoteExpired()
            amount, currency = (
                CompanySubscriptionPaymentService._get_minor_amount(
                    payment.amount,
                    payment.currency,
                    "upgrade_amount",
                )
            )
            return subscription, payment, upgrade, False, amount, currency

        target_plan = (
            SubscriptionPlan.objects
            .select_for_update()
            .filter(pk=plan_id, is_active=True)
            .first()
        )
        if target_plan is None:
            raise ValidationError("The selected plan is unavailable.")

        quote = SubscriptionUpgradeService.build_quote(
            subscription=subscription,
            target_plan=target_plan,
            quoted_at=quote_timestamp or timezone.now(),
        )
        if quote_token_payload and (
            str(quote["upgrade_amount"])
            != quote_token_payload.get("upgrade_amount")
            or str(quote["unused_value_credit"])
            != quote_token_payload.get("unused_value_credit")
            or quote["target_plan_name"]
            != quote_token_payload.get("target_plan_name")
            or str(quote["target_plan_price"])
            != quote_token_payload.get("target_plan_price")
            or quote["target_plan_currency"]
            != quote_token_payload.get("target_plan_currency")
            or quote["target_billing_interval"]
            != quote_token_payload.get("target_billing_interval")
            or quote["target_active_job_limit"]
            != quote_token_payload.get("target_active_job_limit")
            or quote["target_monthly_publication_limit"]
            != quote_token_payload.get("target_monthly_publication_limit")
            or quote["target_monthly_ai_credit_allowance"]
            != quote_token_payload.get(
                "target_monthly_ai_credit_allowance"
            )
        ):
            raise UpgradeQuoteExpired()
        payment = CompanySubscriptionPaymentRepository.create_pending_payment(
            company_id=company.pk,
            subscription_id=subscription.pk,
            subscription_version=subscription.selection_version,
            amount=quote["upgrade_amount"],
            currency=quote["target_plan_currency"],
            razorpay_order_id=None,
            payment_type=Payment.PaymentType.SUBSCRIPTION_UPGRADE,
        )
        upgrade = SubscriptionUpgradeService.create_attempt(
            payment=payment,
            quote=quote,
        )
        amount, currency = (
            CompanySubscriptionPaymentService._get_minor_amount(
                payment.amount,
                payment.currency,
                "upgrade_amount",
            )
        )
        return subscription, payment, upgrade, True, amount, currency

    @staticmethod
    @transaction.atomic
    def _reserve_downgrade_order_attempt(user, subscription_id, plan_id):
        downgrade, is_new_payment = (
            SubscriptionDowngradeService.request_downgrade(
                user=user,
                subscription_id=subscription_id,
                target_plan_id=plan_id,
            )
        )
        if (
            downgrade.status
            != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
            or downgrade.payment_id is None
        ):
            raise ValidationError(
                "This downgrade payment attempt is no longer available."
            )

        subscription = SubscriptionRepository.get_subscription_for_update(
            subscription_id=downgrade.subscription_id,
            company_id=downgrade.subscription.company_id,
        )
        payment = Payment.objects.select_for_update().filter(
            pk=downgrade.payment_id,
            company_id=downgrade.subscription.company_id,
        ).first()
        if (
            subscription is None
            or payment is None
            or payment.status != Payment.PaymentStatus.PENDING
            or not CompanySubscriptionPaymentService
            ._attempt_matches_downgrade(payment, downgrade)
        ):
            raise RazorpayOrderUnresolved()

        amount, currency = (
            CompanySubscriptionPaymentService._get_minor_amount(
                payment.amount,
                payment.currency,
                "downgrade_amount",
            )
        )
        return (
            subscription,
            payment,
            downgrade,
            is_new_payment,
            amount,
            currency,
        )

    @staticmethod
    def _apply_checkout_recovery_barrier(response, reason):
        response["checkout_blocked"] = bool(reason)
        response["checkout_block_reason"] = reason
        if not reason:
            return response

        payment = response.get("payment")
        if payment is not None and payment.get("order_state") == "READY":
            payment["order_state"] = "UNRESOLVED"
            payment["order"] = None
            payment["recovery_reason"] = reason

        for attempt in response.get("payment_attempts", []):
            if attempt.get("order_state") == "READY":
                attempt["order_state"] = "UNRESOLVED"
                attempt["recovery_reason"] = reason
        return response

    @staticmethod
    @transaction.atomic
    def get_pending_checkout_recovery(user):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        upgrade = SubscriptionUpgradeRepository.get_for_company(company.pk)
        exclude_subscription_id = (
            upgrade.subscription_id
            if (
                upgrade is not None
                and upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.PENDING
            )
            else None
        )
        checkout_block_reason = (
            CompanySubscriptionPaymentService
            ._company_checkout_block_reason(
                company.pk,
                exclude_subscription_id=exclude_subscription_id,
            )
        )
        orphaned_recovery = (
            SubscriptionUpgradeRepository.get_recovery_for_company(
                company.pk
            )
        )
        captured_payment_needing_recovery = (
            SubscriptionUpgradeRepository
            .get_captured_payments_needing_recovery_for_company(company.pk)
            .first()
        )
        payment_attempts = (
            CompanySubscriptionPaymentService
            ._get_company_payment_attempts(company.pk)
        )

        open_downgrade = (
            SubscriptionDowngradeRepository.get_open_for_company(
                company.pk
            )
        )
        if (
            open_downgrade is not None
            and open_downgrade.status
            in (
                SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
                SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
            )
        ):
            payment = open_downgrade.payment
            subscription = SubscriptionRepository.get_by_id(
                open_downgrade.subscription_id
            )
            if (
                open_downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.CAPTURED
            ):
                order_state = "CAPTURED"
                order = None
            elif (
                open_downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
            ):
                order_state = "MANUAL_REVIEW"
                order = None
            elif (
                payment is not None
                and payment.razorpay_order_id
                and getattr(settings, "RAZORPAY_KEY_ID", None)
            ):
                order_state = "READY"
                order = (
                    CompanySubscriptionPaymentService._order_response(
                        payment,
                        subscription,
                        getattr(settings, "RAZORPAY_KEY_ID", None),
                    )
                )
            else:
                order_state = "UNRESOLVED"
                order = None
            response = {
                "subscription": (
                    CompanySubscriptionPaymentService
                    ._subscription_recovery_data(subscription)
                    if subscription is not None
                    else None
                ),
                "payment": {
                    "id": payment.pk if payment is not None else None,
                    "status": payment.status if payment is not None else None,
                    "order_state": order_state,
                    "order": order,
                    "recovery_reason": (
                        open_downgrade.resolution_reason
                    ),
                    "razorpay_order_id": (
                        payment.razorpay_order_id
                        if payment is not None
                        else None
                    ),
                    "razorpay_payment_id": (
                        payment.razorpay_payment_id
                        if payment is not None
                        else None
                    ),
                },
                "upgrade_quote": None,
                "downgrade_status": open_downgrade.status,
                "payment_attempts": payment_attempts,
            }
            return (
                CompanySubscriptionPaymentService
                ._apply_checkout_recovery_barrier(
                    response,
                    checkout_block_reason,
                )
            )

        pending_subscription = (
            SubscriptionRepository.get_pending_subscription_for_company(
                company.pk
            )
        )
        if pending_subscription is not None:
            response = (
                CompanySubscriptionPaymentService
                ._get_pending_subscription_recovery_data(
                    company.pk,
                    pending_subscription,
                )
            )
            response["payment_attempts"] = payment_attempts
            return (
                CompanySubscriptionPaymentService
                ._apply_checkout_recovery_barrier(
                    response,
                    checkout_block_reason,
                )
            )

        if upgrade is None:
            if orphaned_recovery is not None:
                payment = orphaned_recovery.payment
                response = {
                    "subscription": None,
                    "payment": {
                        "id": payment.pk,
                        "status": payment.status,
                        "order_state": "MANUAL_REVIEW",
                        "order": None,
                        "recovery_reason": (
                            orphaned_recovery.recovery_reason
                        ),
                        "razorpay_order_id": (
                            orphaned_recovery.razorpay_order_id
                        ),
                        "razorpay_payment_id": (
                            orphaned_recovery.razorpay_payment_id
                        ),
                    },
                    "upgrade_quote": None,
                    "payment_attempts": payment_attempts,
                }
                return (
                    CompanySubscriptionPaymentService
                    ._apply_checkout_recovery_barrier(
                        response,
                        checkout_block_reason,
                    )
                )
            if captured_payment_needing_recovery is not None:
                payment = captured_payment_needing_recovery
                response = {
                    "subscription": None,
                    "payment": {
                        "id": payment.pk,
                        "status": payment.status,
                        "order_state": "MANUAL_REVIEW",
                        "order": None,
                        "recovery_reason": (
                            "A captured upgrade payment is missing a linked "
                            "recovery record or required provider "
                            "identifiers. Support review is required."
                        ),
                        "razorpay_order_id": payment.razorpay_order_id,
                        "razorpay_payment_id": payment.razorpay_payment_id,
                    },
                    "upgrade_quote": None,
                    "payment_attempts": payment_attempts,
                }
                return (
                    CompanySubscriptionPaymentService
                    ._apply_checkout_recovery_barrier(
                        response,
                        checkout_block_reason,
                    )
                )
        if upgrade is not None:
            payment = Payment.objects.filter(pk=upgrade.payment_id).first()
            subscription = SubscriptionRepository.get_by_id(
                upgrade.subscription_id
            )
            key_id = getattr(settings, "RAZORPAY_KEY_ID", None)
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.CAPTURED:
                order_state = "CAPTURED"
                order = None
            elif (
                upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
            ):
                order_state = "MANUAL_REVIEW"
                order = None
            elif (
                upgrade.status == SubscriptionUpgrade.UpgradeStatus.PENDING
                and payment is not None
                and payment.razorpay_order_id
                and key_id
            ):
                order_state = "READY"
                order = (
                    CompanySubscriptionPaymentService._order_response(
                        payment,
                        subscription,
                        key_id,
                    )
                )
            else:
                order_state = "UNRESOLVED"
                order = None

            response = {
                "subscription": None,
                "payment": {
                    "id": payment.pk if payment is not None else None,
                    "status": payment.status if payment is not None else None,
                    "order_state": order_state,
                    "order": order,
                    "recovery_reason": upgrade.recovery_reason,
                    "razorpay_order_id": (
                        payment.razorpay_order_id
                        if payment is not None
                        else None
                    ),
                    "razorpay_payment_id": (
                        payment.razorpay_payment_id
                        if payment is not None
                        else None
                    ),
                },
                "upgrade_quote": (
                    SubscriptionUpgradeService.quote_payload(upgrade)
                ),
                "payment_attempts": payment_attempts,
            }
            return (
                CompanySubscriptionPaymentService
                ._apply_checkout_recovery_barrier(
                    response,
                    checkout_block_reason,
                )
            )

        response = {
            "subscription": None,
            "payment": None,
            "upgrade_quote": None,
            "payment_attempts": payment_attempts,
        }
        return (
            CompanySubscriptionPaymentService
            ._apply_checkout_recovery_barrier(
                response,
                checkout_block_reason,
            )
        )

    @staticmethod
    def _get_pending_subscription_recovery_data(company_id, subscription):
        result = {
            "subscription": (
                CompanySubscriptionPaymentService
                ._subscription_recovery_data(subscription)
            ),
            "payment": None,
            "upgrade_quote": None,
        }
        currency = (subscription.plan_currency or "").strip().upper()
        attempts = list(
            SubscriptionPaymentRepository
            .get_pending_subscription_payment_attempts(
                subscription_id=subscription.pk,
                company_id=company_id,
            )
        )
        if not attempts:
            return result

        if len(attempts) != 1:
            result["payment"] = {
                "id": None,
                "status": Payment.PaymentStatus.PENDING,
                "order_state": "UNRESOLVED",
                "order": None,
            }
            return result

        payment = attempts[0]
        matching = (
            CompanySubscriptionPaymentService
            ._attempt_matches_subscription(payment, subscription, currency)
        )
        key_id = getattr(settings, "RAZORPAY_KEY_ID", None)
        order_ready = (
            matching
            and bool(payment.razorpay_order_id)
            and bool(key_id)
        )
        result["payment"] = {
            "id": payment.pk,
            "status": payment.status,
            "order_state": "READY" if order_ready else "UNRESOLVED",
            "order": (
                CompanySubscriptionPaymentService._order_response(
                    payment,
                    subscription,
                    key_id,
                )
                if order_ready
                else None
            ),
        }
        return result

    @staticmethod
    def _get_company_payment_attempts(company_id):
        key_id = getattr(settings, "RAZORPAY_KEY_ID", None)
        attempts_by_capture = {}
        pending_subscription = (
            SubscriptionRepository.get_pending_subscription_for_company(
                company_id
            )
        )
        if pending_subscription is not None:
            normal_payments = (
                SubscriptionPaymentRepository
                .get_pending_subscription_payment_attempts(
                    subscription_id=pending_subscription.pk,
                    company_id=company_id,
                )
            )
            for payment in normal_payments:
                attempts_by_capture[(payment.pk, payment.razorpay_payment_id)] = {
                    "payment_id": payment.pk,
                    "payment_type": payment.payment_type,
                    "payment_status": payment.status,
                    "order_state": (
                        "READY"
                        if payment.razorpay_order_id and key_id
                        else "UNRESOLVED"
                    ),
                    "razorpay_order_id": payment.razorpay_order_id,
                    "razorpay_payment_id": payment.razorpay_payment_id,
                    "recovery_reason": payment.failure_reason,
                }

        open_upgrades = (
            SubscriptionUpgradeRepository
            .get_open_upgrades_for_company(company_id)
        )
        for upgrade in open_upgrades:
            payment = upgrade.payment
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.CAPTURED:
                order_state = "CAPTURED"
            elif (
                upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
            ):
                order_state = "MANUAL_REVIEW"
            else:
                order_state = (
                    "READY"
                    if payment.razorpay_order_id and key_id
                    else "UNRESOLVED"
                )
            attempts_by_capture[
                (payment.pk, payment.razorpay_payment_id)
            ] = {
                "payment_id": payment.pk,
                "payment_type": payment.payment_type,
                "payment_status": payment.status,
                "order_state": order_state,
                "razorpay_order_id": payment.razorpay_order_id,
                "razorpay_payment_id": payment.razorpay_payment_id,
                "recovery_reason": upgrade.recovery_reason,
            }

        open_downgrade = (
            SubscriptionDowngradeRepository.get_open_for_company(
                company_id
            )
        )
        if (
            open_downgrade is not None
            and open_downgrade.status
            in (
                SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING,
                SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
            )
            and open_downgrade.payment_id is not None
        ):
            payment = open_downgrade.payment
            if (
                open_downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.CAPTURED
            ):
                order_state = "CAPTURED"
            elif (
                open_downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
            ):
                order_state = "MANUAL_REVIEW"
            else:
                order_state = (
                    "READY"
                    if payment.razorpay_order_id and key_id
                    else "UNRESOLVED"
                )
            attempts_by_capture[
                (payment.pk, payment.razorpay_payment_id)
            ] = {
                "payment_id": payment.pk,
                "payment_type": payment.payment_type,
                "payment_status": payment.status,
                "order_state": order_state,
                "razorpay_order_id": payment.razorpay_order_id,
                "razorpay_payment_id": payment.razorpay_payment_id,
                "recovery_reason": open_downgrade.resolution_reason,
            }

        open_recoveries = (
            SubscriptionUpgradeRepository
            .get_open_recoveries_for_company(company_id)
        )
        for recovery in open_recoveries:
            payment = recovery.payment
            attempts_by_capture[
                (payment.pk, "recovery", recovery.capture_key)
            ] = {
                "recovery_id": recovery.pk,
                "payment_id": payment.pk,
                "payment_type": payment.payment_type,
                "payment_status": payment.status,
                "order_state": "MANUAL_REVIEW",
                "razorpay_order_id": recovery.razorpay_order_id,
                "razorpay_payment_id": recovery.razorpay_payment_id,
                "recovery_reason": recovery.recovery_reason,
            }

        captured_payments_needing_recovery = (
            SubscriptionUpgradeRepository
            .get_captured_payments_needing_recovery_for_company(company_id)
        )
        for payment in captured_payments_needing_recovery:
            attempts_by_capture[
                (payment.pk, payment.razorpay_payment_id)
            ] = {
                "payment_id": payment.pk,
                "payment_type": payment.payment_type,
                "payment_status": payment.status,
                "order_state": "MANUAL_REVIEW",
                "razorpay_order_id": payment.razorpay_order_id,
                "razorpay_payment_id": payment.razorpay_payment_id,
                "recovery_reason": (
                    "A captured upgrade payment is missing a linked recovery "
                    "record or required provider identifiers. Support review "
                    "is required."
                ),
            }

        return list(attempts_by_capture.values())

    @staticmethod
    def _record_multiple_captured_payments_for_review(
        payment,
        captures,
        reason,
    ):
        records = []
        with transaction.atomic():
            company = Company.objects.select_for_update().get(
                pk=payment.company_id
            )
            current_payment = (
                Payment.objects.select_for_update()
                .filter(pk=payment.pk, company_id=company.pk)
                .first()
            )
            if current_payment is None:
                raise NotFound("Payment attempt not found.")
            if current_payment.subscription_id:
                (
                    SubscriptionRepository
                    .get_subscription_for_update(
                        subscription_id=current_payment.subscription_id,
                        company_id=company.pk,
                    )
                )

            current_upgrade = (
                SubscriptionUpgradeRepository.get_for_payment(
                    current_payment.pk,
                    for_update=True,
                )
                if current_payment.payment_type
                == Payment.PaymentType.SUBSCRIPTION_UPGRADE
                else None
            )
            if current_upgrade is not None:
                SubscriptionUpgradeService.mark_manual_review(
                    current_upgrade,
                    reason,
                )

            for capture in captures:
                capture_id = capture.get("id")
                capture_order_id = capture.get("order_id")
                capture_amount = capture.get("amount")
                capture_currency = capture.get("currency")
                if (
                    isinstance(capture_amount, bool)
                    or not isinstance(capture_amount, int)
                    or capture_amount <= 0
                ):
                    capture_amount = None
                if not isinstance(capture_currency, str):
                    capture_currency = ""
                if (
                    not isinstance(capture_order_id, str)
                    or not capture_order_id.strip()
                ):
                    capture_order_id = None
                fingerprint = json.dumps(
                    capture,
                    sort_keys=True,
                    separators=(",", ":"),
                    default=str,
                )
                recovery = (
                    SubscriptionUpgradeService
                    .record_unmatched_captured_payment(
                        payment=current_payment,
                        razorpay_order_id=capture_order_id,
                        razorpay_payment_id=capture_id,
                        captured_amount=capture_amount,
                        captured_currency=capture_currency,
                        reason=reason,
                        capture_fingerprint=fingerprint,
                    )
                )
                records.append(recovery)

            if (
                current_payment.status == Payment.PaymentStatus.PENDING
                and records
            ):
                current_payment.refresh_from_db()
        return records

    @staticmethod
    def reconcile_pending_payment(
        user,
        payment_id=None,
        razorpay_order_id=None,
        recovery_id=None,
    ):
        company = CompanySubscriptionPaymentService._get_company_for_user(
            user
        )
        if recovery_id is not None:
            recovery = (
                SubscriptionUpgradeRepository
                .get_recovery_by_id_for_company(
                    recovery_id=recovery_id,
                    company_id=company.pk,
                )
            )
            if recovery is None:
                raise NotFound("Payment recovery attempt not found.")
            if (
                payment_id is not None
                and payment_id != recovery.payment_id
            ) or (
                razorpay_order_id
                and razorpay_order_id != recovery.razorpay_order_id
            ):
                raise ValidationError(
                    "The selected payment recovery identity does not match."
                )
            return CompanySubscriptionPaymentService._reconciliation_result(
                "manual_review",
                subscription=(
                    SubscriptionRepository.get_by_id(
                        recovery.payment.subscription_id
                    )
                    if recovery.payment.subscription_id
                    else None
                ),
                payment=recovery.payment,
                recovery_id=recovery.pk,
                recovery_reason=recovery.recovery_reason,
            )
        if payment_id is not None or razorpay_order_id:
            payment_query = Payment.objects.filter(company_id=company.pk)
            if payment_id is not None:
                payment_query = payment_query.filter(pk=payment_id)
            if razorpay_order_id:
                payment_query = payment_query.filter(
                    razorpay_order_id=razorpay_order_id
                )
            payment = payment_query.first()
            if payment is None:
                raise NotFound("Payment attempt not found.")
            recovery = (
                SubscriptionUpgradeRepository.get_recovery_for_payment(
                    payment.pk
                )
            )
            if recovery is not None:
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "manual_review",
                    subscription=(
                        SubscriptionRepository.get_by_id(
                            payment.subscription_id
                        )
                        if payment.subscription_id
                        else None
                    ),
                    payment=payment,
                    recovery_reason=recovery.recovery_reason,
                )
            if payment.payment_type == Payment.PaymentType.SUBSCRIPTION_UPGRADE:
                return CompanySubscriptionPaymentService._reconcile_upgrade_payment(
                    user,
                    payment_id=payment.pk,
                )
            if (
                payment.payment_type
                == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
            ):
                return (
                    CompanySubscriptionPaymentService
                    ._reconcile_downgrade_payment(
                        user,
                        payment_id=payment.pk,
                    )
                )
            if payment.payment_type == Payment.PaymentType.SUBSCRIPTION:
                if payment.status == Payment.PaymentStatus.SUCCESS:
                    subscription = SubscriptionRepository.get_by_id(
                        payment.subscription_id
                    )
                    return CompanySubscriptionPaymentService._reconciliation_result(
                        "processed"
                        if (
                            subscription is not None
                            and subscription.status
                            == Subscription.SubscriptionStatus.ACTIVE
                        )
                        else "activation_pending",
                        subscription=subscription,
                        payment=payment,
                    )
                return CompanySubscriptionPaymentService._reconcile_pending_subscription_payment(
                    user,
                    payment_id=payment.pk,
                )
            raise ValidationError(
                "The selected payment is not a subscription payment."
            )

        upgrade = SubscriptionUpgradeRepository.get_for_company(company.pk)
        downgrade = (
            SubscriptionDowngradeRepository.get_open_for_company(
                company.pk
            )
        )
        if downgrade is not None:
            return (
                CompanySubscriptionPaymentService
                ._reconcile_downgrade_payment(
                    user,
                    payment_id=downgrade.payment_id,
                )
            )
        recovery = SubscriptionUpgradeRepository.get_recovery_for_company(
            company.pk
        )
        pending_subscription_payments = Payment.objects.filter(
            company_id=company.pk,
            payment_type=Payment.PaymentType.SUBSCRIPTION,
            status=Payment.PaymentStatus.PENDING,
        )
        has_normal_attempt = pending_subscription_payments.exists()
        if (upgrade is not None or recovery is not None) and has_normal_attempt:
            raise ValidationError(
                "More than one payment attempt needs reconciliation. "
                "Specify payment_id or razorpay_order_id to select the "
                "attempt."
            )
        if recovery is not None:
            return CompanySubscriptionPaymentService._reconciliation_result(
                "manual_review",
                payment=recovery.payment,
                recovery_reason=recovery.recovery_reason,
            )
        if upgrade is not None:
            return CompanySubscriptionPaymentService._reconcile_upgrade_payment(
                user,
                payment_id=upgrade.payment_id,
            )
        return CompanySubscriptionPaymentService._reconcile_pending_subscription_payment(
            user
        )

    @staticmethod
    def _reconcile_downgrade_payment(user, payment_id=None):
        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            downgrade = (
                SubscriptionDowngradeRepository.get_for_payment(
                    payment_id,
                    for_update=True,
                )
                if payment_id is not None
                else SubscriptionDowngradeRepository
                .get_open_for_company(company.pk)
            )
            if (
                downgrade is None
                or downgrade.subscription.company_id != company.pk
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "none",
                    downgrade_status=None,
                )
            payment = Payment.objects.select_for_update().get(
                pk=downgrade.payment_id
            )
            subscription = SubscriptionRepository.get_subscription_for_update(
                subscription_id=downgrade.subscription_id,
                company_id=company.pk,
            )
            if subscription is None:
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "manual_review",
                    payment=payment,
                    downgrade_status=downgrade.status,
                    recovery_reason=(
                        "The subscription associated with this downgrade "
                        "payment is unavailable."
                    ),
                )
            if downgrade.status == SubscriptionDowngrade.DowngradeStatus.APPLIED:
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "processed",
                    subscription=subscription,
                    payment=payment,
                    downgrade_status=downgrade.status,
                )
            if downgrade.status == SubscriptionDowngrade.DowngradeStatus.PENDING:
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "processed",
                    subscription=subscription,
                    payment=payment,
                    downgrade_status=downgrade.status,
                )
            if (
                downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "manual_review",
                    subscription=subscription,
                    payment=payment,
                    downgrade_status=downgrade.status,
                    recovery_reason=downgrade.resolution_reason,
                )
            if (
                downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.PAYMENT_FAILED
                or payment.status == Payment.PaymentStatus.FAILED
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "failed",
                    subscription=subscription,
                    payment=payment,
                    downgrade_status=downgrade.status,
                )
            if (
                downgrade.status
                == SubscriptionDowngrade.DowngradeStatus.CAPTURED
                and payment.status == Payment.PaymentStatus.SUCCESS
            ):
                captured_id = downgrade.pk
                payment_result = payment
                subscription_result = subscription
                order_response = None
            elif (
                downgrade.status
                != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                or payment.status != Payment.PaymentStatus.PENDING
                or not CompanySubscriptionPaymentService
                ._attempt_matches_downgrade(payment, downgrade)
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "unresolved",
                    subscription=subscription,
                    payment=payment,
                    downgrade_status=downgrade.status,
                )
            else:
                captured_id = None
                payment_result = payment
                subscription_result = subscription
                key_id, key_secret = (
                    CompanySubscriptionPaymentService._get_credentials()
                )
                amount, currency = (
                    CompanySubscriptionPaymentService._get_minor_amount(
                        payment.amount,
                        payment.currency,
                        "downgrade_amount",
                    )
                )
                downgrade_id = downgrade.pk
                subscription_id = subscription.pk
                local_payment_id = payment.pk

        if captured_id is not None:
            downgrade = (
                SubscriptionDowngradeService.schedule_captured_downgrade(
                    captured_id
                )
            )
            return CompanySubscriptionPaymentService._reconciliation_result(
                (
                    "manual_review"
                    if downgrade.status
                    == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
                    else "processed"
                ),
                subscription=SubscriptionRepository.get_by_id(
                    subscription_result.pk
                ),
                payment=payment_result,
                downgrade_status=downgrade.status,
                recovery_reason=downgrade.resolution_reason,
            )

        order_response, _ = (
            CompanySubscriptionPaymentService._create_or_recover_order(
                user=user,
                payment=payment_result,
                is_upgrade=False,
                is_new_payment=False,
                key_id=key_id,
                key_secret=key_secret,
                is_downgrade=True,
            )
        )
        payment_result.refresh_from_db()
        client = razorpay.Client(auth=(key_id, key_secret))
        try:
            provider_payments = client.order.payments(
                payment_result.razorpay_order_id,
                {"count": 100},
            )
        except (
            BadRequestError,
            GatewayError,
            ServerError,
            requests.exceptions.RequestException,
        ) as error:
            logger.warning(
                "Razorpay downgrade reconciliation failed for order %s (%s).",
                payment_result.razorpay_order_id,
                type(error).__name__,
            )
            raise RazorpayPaymentVerificationError() from error

        provider_items = (
            provider_payments.get("items")
            if isinstance(provider_payments, dict)
            else None
        )
        provider_items = (
            provider_items if isinstance(provider_items, list) else []
        )
        captured = [
            item
            for item in provider_items
            if isinstance(item, dict) and item.get("status") == "captured"
        ]
        if len(captured) > 1:
            reason = (
                "Razorpay reported multiple captured payments for this "
                "downgrade order. No plan change was applied; support review "
                "is required."
            )
            with transaction.atomic():
                company = (
                    CompanySubscriptionPaymentService
                    ._get_company_for_user_for_update(user)
                )
                current = (
                    SubscriptionDowngradeRepository.get_by_id(
                        downgrade_id,
                        for_update=True,
                    )
                )
                if current is not None:
                    SubscriptionDowngradeService._mark_manual_review(
                        current,
                        reason,
                    )
            return CompanySubscriptionPaymentService._reconciliation_result(
                "manual_review",
                subscription=subscription_result,
                payment=payment_result,
                downgrade_status=(
                    SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
                ),
                recovery_reason=reason,
            )
        if not captured:
            statuses = [
                item.get("status")
                for item in provider_items
                if isinstance(item, dict)
            ]
            if statuses and all(item == "failed" for item in statuses):
                with transaction.atomic():
                    company = (
                        CompanySubscriptionPaymentService
                        ._get_company_for_user_for_update(user)
                    )
                    current_payment = (
                        Payment.objects.select_for_update()
                        .filter(
                            pk=local_payment_id,
                            company_id=company.pk,
                        )
                        .first()
                    )
                    current_downgrade = (
                        SubscriptionDowngradeRepository.get_by_id(
                            downgrade_id,
                            for_update=True,
                        )
                    )
                    if (
                        current_payment is not None
                        and current_downgrade is not None
                        and current_payment.status
                        == Payment.PaymentStatus.PENDING
                        and current_downgrade.status
                        == SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                    ):
                        current_payment.status = Payment.PaymentStatus.FAILED
                        current_payment.failure_reason = (
                            "Razorpay confirmed that all attempts for this "
                            "downgrade order failed."
                        )
                        current_payment.save(
                            update_fields=[
                                "status",
                                "failure_reason",
                                "updated_at",
                            ]
                        )
                        current_downgrade.status = (
                            SubscriptionDowngrade.DowngradeStatus.PAYMENT_FAILED
                        )
                        current_downgrade.save(
                            update_fields=["status", "updated_at"]
                        )
                payment_result.refresh_from_db()
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "failed",
                    subscription=subscription_result,
                    payment=payment_result,
                    downgrade_status=(
                        SubscriptionDowngrade.DowngradeStatus.PAYMENT_FAILED
                    ),
                    order=order_response,
                )
            result = (
                "authorized"
                if any(
                    isinstance(item, dict)
                    and item.get("status") == "authorized"
                    for item in provider_items
                )
                else "pending"
            )
            return CompanySubscriptionPaymentService._reconciliation_result(
                result,
                subscription=subscription_result,
                payment=payment_result,
                downgrade_status=(
                    SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                ),
                order=order_response,
            )

        captured_payment = captured[0]
        captured_payment_id = captured_payment.get("id")
        if (
            not isinstance(captured_payment_id, str)
            or not captured_payment_id
            or captured_payment.get("order_id")
            != payment_result.razorpay_order_id
            or captured_payment.get("amount") != amount
            or str(captured_payment.get("currency", "")).upper() != currency
        ):
            reason = (
                "Razorpay reported a captured payment whose identifiers, "
                "amount, or currency do not match the stored downgrade "
                "payment. Support review is required."
            )
            with transaction.atomic():
                current = SubscriptionDowngradeRepository.get_by_id(
                    downgrade_id,
                    for_update=True,
                )
                if current is not None:
                    SubscriptionDowngradeService._mark_manual_review(
                        current,
                        reason,
                    )
            return CompanySubscriptionPaymentService._reconciliation_result(
                "manual_review",
                subscription=subscription_result,
                payment=payment_result,
                downgrade_status=(
                    SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
                ),
                recovery_reason=reason,
            )

        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            current_payment = (
                Payment.objects.select_for_update()
                .filter(pk=local_payment_id, company_id=company.pk)
                .first()
            )
            current_subscription = (
                SubscriptionRepository.get_subscription_for_update(
                    subscription_id=subscription_id,
                    company_id=company.pk,
                )
            )
            current_downgrade = (
                SubscriptionDowngradeRepository.get_by_id(
                    downgrade_id,
                    for_update=True,
                )
            )
            if (
                current_payment is None
                or current_subscription is None
                or current_downgrade is None
            ):
                raise PaymentVerificationConflict()
            _, current_downgrade, _ = (
                SubscriptionPaymentService
                .record_captured_downgrade_payment(
                    payment=current_payment,
                    subscription=current_subscription,
                    downgrade=current_downgrade,
                    razorpay_order_id=current_payment.razorpay_order_id,
                    razorpay_payment_id=captured_payment_id,
                    captured_at=(
                        SubscriptionRenewalService
                        .parse_provider_capture_timestamp(
                            captured_payment.get("captured_at")
                        )
                    ),
                )
            )

        current_downgrade = (
            SubscriptionDowngradeService.schedule_captured_downgrade(
                downgrade_id
            )
        )
        current_payment = Payment.objects.get(pk=local_payment_id)
        current_subscription = SubscriptionRepository.get_by_id(
            subscription_id
        )
        if (
            current_downgrade.status
            == SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW
        ):
            return CompanySubscriptionPaymentService._reconciliation_result(
                "manual_review",
                subscription=current_subscription,
                payment=current_payment,
                downgrade_status=current_downgrade.status,
                recovery_reason=current_downgrade.resolution_reason,
            )
        return CompanySubscriptionPaymentService._reconciliation_result(
            "processed",
            subscription=current_subscription,
            payment=current_payment,
            downgrade_status=current_downgrade.status,
            order=order_response,
        )

    @staticmethod
    def _reconcile_pending_subscription_payment(user, payment_id=None):
        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            if payment_id is not None:
                payment = (
                    Payment.objects.select_for_update()
                    .filter(
                        pk=payment_id,
                        company_id=company.pk,
                        payment_type=Payment.PaymentType.SUBSCRIPTION,
                        status=Payment.PaymentStatus.PENDING,
                    )
                    .first()
                )
                subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=payment.subscription_id,
                        company_id=company.pk,
                    )
                    if payment is not None and payment.subscription_id
                    else None
                )
            else:
                subscription = (
                    SubscriptionRepository
                    .get_pending_subscription_for_company_for_update(
                        company.pk
                    )
                )
                payment = None
            if subscription is None:
                return {
                    "result": "none",
                    "payment_id": None,
                    "payment_status": None,
                    "subscription_id": None,
                    "subscription_status": None,
                    "order": None,
                }

            attempts = (
                [payment]
                if payment is not None
                else list(
                    SubscriptionPaymentRepository
                    .get_pending_subscription_payment_attempts(
                        subscription_id=subscription.pk,
                        company_id=company.pk,
                        for_update=True,
                    )
                )
            )
            if not attempts:
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "none",
                    subscription=subscription,
                )
            if len(attempts) != 1:
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "unresolved",
                    subscription=subscription,
                )

            payment = attempts[0]
            key_id, key_secret = (
                CompanySubscriptionPaymentService._get_credentials()
            )
            currency = (subscription.plan_currency or "").strip().upper()
            if (
                not CompanySubscriptionPaymentService
                ._attempt_matches_subscription(payment, subscription, currency)
                or payment.razorpay_payment_id
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "unresolved",
                    subscription=subscription,
                    payment=payment,
                )
            payment_id = payment.pk
            subscription_id = subscription.pk
            amount, currency = (
                CompanySubscriptionPaymentService
                ._get_amount_and_currency(subscription)
            )

        order_response, _ = (
            CompanySubscriptionPaymentService._create_or_recover_order(
                user=user,
                payment=payment,
                is_upgrade=False,
                is_new_payment=False,
                key_id=key_id,
                key_secret=key_secret,
            )
        )
        payment.refresh_from_db()
        client = razorpay.Client(auth=(key_id, key_secret))
        try:
            provider_payments = client.order.payments(
                payment.razorpay_order_id,
                {"count": 100},
            )
        except (
            BadRequestError,
            GatewayError,
            ServerError,
            requests.exceptions.RequestException,
        ) as error:
            logger.warning(
                "Razorpay payment reconciliation failed for order %s (%s).",
                payment.razorpay_order_id,
                type(error).__name__,
            )
            raise RazorpayPaymentVerificationError() from error

        provider_items = (
            provider_payments.get("items")
            if isinstance(provider_payments, dict)
            else None
        )
        provider_items = (
            provider_items if isinstance(provider_items, list) else []
        )
        captured = [
            item
            for item in provider_items
            if isinstance(item, dict) and item.get("status") == "captured"
        ]
        if len(captured) > 1:
            recovery_reason = (
                "Razorpay reported multiple captured payments for this "
                "order. Each capture has been recorded for support review; "
                "the subscription has not been activated."
            )
            (
                CompanySubscriptionPaymentService
                ._record_multiple_captured_payments_for_review(
                    payment=payment,
                    captures=captured,
                    reason=recovery_reason,
                )
            )
            return CompanySubscriptionPaymentService._reconciliation_result(
                "manual_review",
                subscription=subscription,
                payment=payment,
                recovery_reason=recovery_reason,
            )
        if not captured:
            result = (
                "authorized"
                if any(
                    isinstance(item, dict)
                    and item.get("status") == "authorized"
                    for item in provider_items
                )
                else "pending"
            )
            return CompanySubscriptionPaymentService._reconciliation_result(
                result,
                subscription=subscription,
                payment=payment,
                order=order_response,
            )

        captured_payment = captured[0]
        captured_payment_id = captured_payment.get("id")
        if (
            not isinstance(captured_payment_id, str)
            or not captured_payment_id
            or captured_payment.get("order_id") != payment.razorpay_order_id
            or captured_payment.get("amount") != amount
            or str(captured_payment.get("currency", "")).upper() != currency
        ):
            recovery_reason = (
                "Razorpay reported a captured payment whose identifiers, "
                "amount, or currency do not match the stored subscription "
                "payment. The capture was recorded for support review."
            )
            (
                CompanySubscriptionPaymentService
                ._record_multiple_captured_payments_for_review(
                    payment=payment,
                    captures=[captured_payment],
                    reason=recovery_reason,
                )
            )
            return CompanySubscriptionPaymentService._reconciliation_result(
                "manual_review",
                subscription=subscription,
                payment=payment,
                recovery_reason=recovery_reason,
            )

        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            current_payment = (
                Payment.objects.select_for_update()
                .filter(
                    pk=payment_id,
                    company_id=company.pk,
                    payment_type=Payment.PaymentType.SUBSCRIPTION,
                )
                .first()
            )
            current_subscription = (
                SubscriptionRepository.get_subscription_for_update(
                    subscription_id=subscription_id,
                    company_id=company.pk,
                )
            )
            renewal = (
                SubscriptionRenewal.objects.filter(
                    payment_id=current_payment.pk,
                    subscription_id=subscription_id,
                ).first()
                if current_payment is not None
                else None
            )
            if (
                current_payment is None
                or current_subscription is None
                or current_payment.status != Payment.PaymentStatus.PENDING
                or current_payment.razorpay_order_id
                != payment.razorpay_order_id
                or current_payment.razorpay_payment_id is not None
                or (
                    renewal is None
                    and current_subscription.status
                    != Subscription.SubscriptionStatus.PENDING
                )
                or (
                    renewal is not None
                    and current_subscription.status
                    not in (
                        Subscription.SubscriptionStatus.ACTIVE,
                        Subscription.SubscriptionStatus.EXPIRED,
                    )
                )
                or not CompanySubscriptionPaymentService
                ._attempt_matches_subscription(
                    current_payment,
                    current_subscription,
                    currency,
                )
            ):
                if (
                    current_payment is not None
                    and current_subscription is not None
                    and current_payment.status
                    == Payment.PaymentStatus.SUCCESS
                    and current_payment.razorpay_payment_id
                    == captured_payment_id
                    and current_subscription.status
                    == Subscription.SubscriptionStatus.ACTIVE
                ):
                    return CompanySubscriptionPaymentService._reconciliation_result(
                        "processed",
                        subscription=current_subscription,
                        payment=current_payment,
                        order=order_response,
                    )
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "unresolved",
                    subscription=current_subscription,
                    payment=current_payment,
                    order=order_response,
                )

            if renewal is not None:
                current_payment, current_subscription, _ = (
                    SubscriptionRenewalService.finalize_captured_renewal(
                        payment=current_payment,
                        subscription=current_subscription,
                        razorpay_order_id=current_payment.razorpay_order_id,
                        razorpay_payment_id=captured_payment_id,
                        captured_at=(
                            SubscriptionRenewalService
                            .parse_provider_capture_timestamp(
                                captured_payment.get("captured_at")
                            )
                        ),
                    )
                )
            else:
                current_payment, current_subscription, _ = (
                    SubscriptionPaymentService.finalize_captured_payment(
                        payment=current_payment,
                        subscription=current_subscription,
                        razorpay_order_id=current_payment.razorpay_order_id,
                        razorpay_payment_id=captured_payment_id,
                    )
                )

        return CompanySubscriptionPaymentService._reconciliation_result(
            "processed",
            subscription=current_subscription,
            payment=current_payment,
            order=order_response,
        )

    @staticmethod
    def _reconcile_upgrade_payment(user, payment_id=None):
        upgrade_id = None
        payment_result = None
        subscription_result = None
        order_response = None
        payment = None
        subscription = None
        upgrade = None

        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            if payment_id is not None:
                upgrade = SubscriptionUpgradeRepository.get_for_payment(
                    payment_id,
                    for_update=True,
                )
                if (
                    upgrade is not None
                    and upgrade.subscription.company_id != company.pk
                ):
                    upgrade = None
            else:
                upgrade = SubscriptionUpgradeRepository.get_for_company(
                    company.pk,
                    for_update=True,
                )
            if upgrade is None:
                return {
                    "result": "none",
                    "payment_id": None,
                    "payment_status": None,
                    "subscription_id": None,
                    "subscription_status": None,
                    "upgrade_status": None,
                    "order": None,
                }

            subscription = SubscriptionRepository.get_subscription_for_update(
                subscription_id=upgrade.subscription_id,
                company_id=company.pk,
            )
            payment = Payment.objects.select_for_update().get(
                pk=upgrade.payment_id
            )
            if (
                upgrade.status == SubscriptionUpgrade.UpgradeStatus.CAPTURED
                and payment.status == Payment.PaymentStatus.SUCCESS
            ):
                upgrade_id = upgrade.pk
                payment_result = payment
                subscription_result = subscription
            elif (
                upgrade.status == SubscriptionUpgrade.UpgradeStatus.APPLIED
                and payment.status == Payment.PaymentStatus.SUCCESS
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "processed",
                    subscription=subscription,
                    payment=payment,
                    upgrade_status=upgrade.status,
                )
            elif (
                upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "manual_review",
                    subscription=subscription,
                    payment=payment,
                    upgrade_status=upgrade.status,
                    recovery_reason=upgrade.recovery_reason,
                )
            elif (
                payment.status == Payment.PaymentStatus.SUCCESS
                and upgrade.status
                != SubscriptionUpgrade.UpgradeStatus.CAPTURED
            ):
                upgrade = SubscriptionUpgradeService.mark_manual_review(
                    upgrade,
                    "Payment is marked captured, but the upgrade record is "
                    "not in a captured state. Support must investigate and "
                    "decide whether to grant the upgrade.",
                )
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "manual_review",
                    subscription=subscription,
                    payment=payment,
                    upgrade_status=upgrade.status,
                    recovery_reason=upgrade.recovery_reason,
                )
            elif (
                upgrade.status != SubscriptionUpgrade.UpgradeStatus.PENDING
                or payment.status != Payment.PaymentStatus.PENDING
                or not CompanySubscriptionPaymentService
                ._attempt_matches_upgrade(payment, upgrade)
            ):
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "unresolved",
                    subscription=subscription,
                    payment=payment,
                    upgrade_status=upgrade.status,
                )
            else:
                key_id, key_secret = (
                    CompanySubscriptionPaymentService._get_credentials()
                )
                amount, currency = (
                    CompanySubscriptionPaymentService._get_minor_amount(
                        payment.amount,
                        payment.currency,
                        "upgrade_amount",
                    )
                )
                payment_id = payment.pk
                subscription_id = subscription.pk

        if upgrade_id is None:
            order_response, _ = (
                CompanySubscriptionPaymentService._create_or_recover_order(
                    user=user,
                    payment=payment,
                    is_upgrade=True,
                    is_new_payment=False,
                    key_id=key_id,
                    key_secret=key_secret,
                )
            )
            payment.refresh_from_db()
            client = razorpay.Client(auth=(key_id, key_secret))
            try:
                provider_payments = client.order.payments(
                    payment.razorpay_order_id,
                    {"count": 100},
                )
            except (
                BadRequestError,
                GatewayError,
                ServerError,
                requests.exceptions.RequestException,
            ) as error:
                logger.warning(
                    "Razorpay upgrade reconciliation failed for order "
                    "%s (%s).",
                    payment.razorpay_order_id,
                    type(error).__name__,
                )
                raise RazorpayPaymentVerificationError() from error

            provider_items = (
                provider_payments.get("items")
                if isinstance(provider_payments, dict)
                else None
            )
            provider_items = (
                provider_items
                if isinstance(provider_items, list)
                else []
            )
            captured = [
                item
                for item in provider_items
                if isinstance(item, dict)
                and item.get("status") == "captured"
            ]
            if len(captured) > 1:
                recovery_reason = (
                    "Razorpay reported multiple captured payments for this "
                    "upgrade order. Each capture has been recorded for "
                    "support review; no upgrade was applied."
                )
                (
                    CompanySubscriptionPaymentService
                    ._record_multiple_captured_payments_for_review(
                        payment=payment,
                        captures=captured,
                        reason=recovery_reason,
                    )
                )
                current_upgrade = (
                    SubscriptionUpgradeRepository.get_for_payment(
                        payment.pk
                    )
                )
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "manual_review",
                    subscription=subscription,
                    payment=payment,
                    upgrade_status=(
                        current_upgrade.status
                        if current_upgrade is not None
                        else None
                    ),
                    recovery_reason=recovery_reason,
                )

            if not captured:
                provider_statuses = [
                    item.get("status")
                    for item in provider_items
                    if isinstance(item, dict)
                ]
                if (
                    provider_statuses
                    and all(status == "failed" for status in provider_statuses)
                ):
                    with transaction.atomic():
                        company = (
                            CompanySubscriptionPaymentService
                            ._get_company_for_user_for_update(user)
                        )
                        current_upgrade = (
                            SubscriptionUpgradeRepository.get_for_payment(
                                payment_id,
                                for_update=True,
                            )
                        )
                        current_payment = (
                            Payment.objects.select_for_update()
                            .filter(
                                pk=payment_id,
                                company_id=company.pk,
                            )
                            .first()
                        )
                        current_subscription = (
                            SubscriptionRepository
                            .get_subscription_for_update(
                                subscription_id=subscription_id,
                                company_id=company.pk,
                            )
                        )
                        if (
                            current_upgrade is None
                            or current_payment is None
                            or current_upgrade.status
                            != SubscriptionUpgrade.UpgradeStatus.PENDING
                            or current_payment.status
                            != Payment.PaymentStatus.PENDING
                            or current_payment.razorpay_order_id
                            != payment.razorpay_order_id
                        ):
                            return CompanySubscriptionPaymentService._reconciliation_result(
                                "unresolved",
                                subscription=current_subscription,
                                payment=current_payment,
                                upgrade_status=(
                                    current_upgrade.status
                                    if current_upgrade is not None
                                    else None
                                ),
                                order=order_response,
                            )
                        current_payment.status = Payment.PaymentStatus.FAILED
                        current_payment.failure_reason = (
                            "Razorpay confirmed that all payments for this "
                            "upgrade order failed."
                        )
                        CompanySubscriptionPaymentRepository.save_payment(
                            current_payment,
                            update_fields=[
                                "status",
                                "failure_reason",
                                "updated_at",
                            ],
                        )
                        current_upgrade.status = (
                            SubscriptionUpgrade.UpgradeStatus.FAILED
                        )
                        SubscriptionUpgradeRepository.save_upgrade(
                            current_upgrade,
                            update_fields=["status", "updated_at"],
                        )
                        return CompanySubscriptionPaymentService._reconciliation_result(
                            "failed",
                            subscription=current_subscription,
                            payment=current_payment,
                            upgrade_status=current_upgrade.status,
                            order=order_response,
                        )

                result = (
                    "authorized"
                    if any(
                        isinstance(item, dict)
                        and item.get("status") == "authorized"
                        for item in provider_items
                    )
                    else "pending"
                )
                return CompanySubscriptionPaymentService._reconciliation_result(
                    result,
                    subscription=subscription,
                    payment=payment,
                    upgrade_status=upgrade.status,
                    order=order_response,
                )

            captured_payment = captured[0]
            captured_payment_id = captured_payment.get("id")
            if (
                not isinstance(captured_payment_id, str)
                or not captured_payment_id
                or captured_payment.get("order_id")
                != payment.razorpay_order_id
                or captured_payment.get("amount") != amount
                or str(captured_payment.get("currency", "")).upper()
                != currency
            ):
                recovery_reason = (
                    "Razorpay reported a captured payment whose identifiers, "
                    "amount, or currency do not match the stored upgrade "
                    "payment. The capture was recorded for support review."
                )
                (
                    CompanySubscriptionPaymentService
                    ._record_multiple_captured_payments_for_review(
                        payment=payment,
                        captures=[captured_payment],
                        reason=recovery_reason,
                    )
                )
                current_upgrade = (
                    SubscriptionUpgradeRepository.get_for_payment(
                        payment.pk
                    )
                )
                return CompanySubscriptionPaymentService._reconciliation_result(
                    "manual_review",
                    subscription=subscription,
                    payment=payment,
                    upgrade_status=(
                        current_upgrade.status
                        if current_upgrade is not None
                        else None
                    ),
                    recovery_reason=recovery_reason,
                )

            with transaction.atomic():
                company = (
                    CompanySubscriptionPaymentService
                    ._get_company_for_user_for_update(user)
                )
                current_upgrade = (
                    SubscriptionUpgradeRepository.get_for_payment(
                        payment_id,
                        for_update=True,
                    )
                )
                current_subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=subscription_id,
                        company_id=company.pk,
                    )
                )
                current_payment = (
                    Payment.objects.select_for_update()
                    .filter(pk=payment_id, company_id=company.pk)
                    .first()
                )
                if (
                    current_upgrade is None
                    or current_subscription is None
                    or current_payment is None
                ):
                    return CompanySubscriptionPaymentService._reconciliation_result(
                        "unresolved",
                        subscription=current_subscription,
                        payment=current_payment,
                        order=order_response,
                    )
                if (
                    current_upgrade.status
                    == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
                ):
                    return CompanySubscriptionPaymentService._reconciliation_result(
                        "manual_review",
                        subscription=current_subscription,
                        payment=current_payment,
                        upgrade_status=current_upgrade.status,
                        recovery_reason=current_upgrade.recovery_reason,
                        order=order_response,
                    )
                if (
                    current_upgrade.status
                    == SubscriptionUpgrade.UpgradeStatus.APPLIED
                    and current_payment.status
                    == Payment.PaymentStatus.SUCCESS
                    and current_payment.razorpay_payment_id
                    == captured_payment_id
                ):
                    return CompanySubscriptionPaymentService._reconciliation_result(
                        "processed",
                        subscription=current_subscription,
                        payment=current_payment,
                        upgrade_status=current_upgrade.status,
                        order=order_response,
                    )
                if (
                    current_upgrade.status
                    == SubscriptionUpgrade.UpgradeStatus.CAPTURED
                    and current_payment.status
                    == Payment.PaymentStatus.SUCCESS
                    and current_payment.razorpay_payment_id
                    == captured_payment_id
                ):
                    upgrade_id = current_upgrade.pk
                    payment_result = current_payment
                    subscription_result = current_subscription
                elif (
                    current_upgrade.status
                    != SubscriptionUpgrade.UpgradeStatus.PENDING
                    or current_payment.status
                    != Payment.PaymentStatus.PENDING
                    or current_payment.razorpay_order_id
                    != payment.razorpay_order_id
                    or current_payment.razorpay_payment_id is not None
                    or not CompanySubscriptionPaymentService
                    ._attempt_matches_upgrade(current_payment, current_upgrade)
                ):
                    return CompanySubscriptionPaymentService._reconciliation_result(
                        "unresolved",
                        subscription=current_subscription,
                        payment=current_payment,
                        upgrade_status=current_upgrade.status,
                        order=order_response,
                    )
                else:
                    (
                        payment_result,
                        current_upgrade,
                        _,
                    ) = SubscriptionPaymentService.record_captured_upgrade_payment(
                        payment=current_payment,
                        subscription=current_subscription,
                        upgrade=current_upgrade,
                        razorpay_order_id=current_payment.razorpay_order_id,
                        razorpay_payment_id=captured_payment_id,
                    )
                    upgrade_id = current_upgrade.pk
                    subscription_result = current_subscription

        try:
            applied_upgrade = (
                SubscriptionUpgradeService.apply_captured_upgrade(upgrade_id)
            )
            if (
                applied_upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW
            ):
                result = "manual_review"
            elif (
                applied_upgrade.status
                == SubscriptionUpgrade.UpgradeStatus.CAPTURED
            ):
                result = "activation_pending"
            else:
                result = "processed"
            upgrade_status = applied_upgrade.status
            recovery_reason = applied_upgrade.recovery_reason
        except SubscriptionUpgradeApplicationPending:
            result = "activation_pending"
            upgrade_status = SubscriptionUpgrade.UpgradeStatus.CAPTURED
            recovery_reason = (
                "Payment is captured and retained. The upgrade application "
                "will be retried after this temporary application issue is "
                "resolved."
            )

        payment_result.refresh_from_db()
        if subscription_result is not None:
            subscription_result.refresh_from_db()
        return CompanySubscriptionPaymentService._reconciliation_result(
            result,
            subscription=subscription_result,
            payment=payment_result,
            upgrade_status=upgrade_status,
            order=order_response,
            recovery_reason=recovery_reason,
        )

    @staticmethod
    def _reconciliation_result(
        result,
        subscription=None,
        payment=None,
        order=None,
        upgrade_status=None,
        downgrade_status=None,
        recovery_reason="",
        recovery_id=None,
    ):
        if order is not None and payment is not None:
            with transaction.atomic():
                Company.objects.select_for_update().get(
                    pk=payment.company_id
                )
                checkout_block_reason = (
                    CompanySubscriptionPaymentService
                    ._company_checkout_block_reason(
                        payment.company_id,
                        exclude_subscription_id=(
                            payment.subscription_id
                            if payment.payment_type
                            in (
                                Payment.PaymentType.SUBSCRIPTION_UPGRADE,
                                Payment.PaymentType.SUBSCRIPTION_DOWNGRADE,
                            )
                            else None
                        ),
                    )
                )
            if checkout_block_reason:
                order = None
                result = "manual_review"
                recovery_reason = checkout_block_reason

        return {
            "result": result,
            "payment_id": payment.pk if payment is not None else None,
            "payment_status": payment.status if payment is not None else None,
            "subscription_id": (
                subscription.pk if subscription is not None else None
            ),
            "subscription_status": (
                subscription.status if subscription is not None else None
            ),
            "upgrade_status": upgrade_status,
            "downgrade_status": downgrade_status,
            "order": order,
            "recovery_reason": recovery_reason,
            "recovery_id": recovery_id,
        }

    @staticmethod
    def _verify_signature(client, order_id, payment_id, signature):
        try:
            client.utility.verify_payment_signature(
                {
                    "razorpay_order_id": order_id,
                    "razorpay_payment_id": payment_id,
                    "razorpay_signature": signature,
                }
            )
        except SignatureVerificationError as error:
            raise ValidationError(
                {"razorpay_signature": "The payment signature is invalid."}
            ) from error

    @staticmethod
    def _fetch_and_validate_provider_details(
        client,
        payment,
        order_id,
        payment_id,
    ):
        expected_amount, expected_currency = (
            CompanySubscriptionPaymentService._get_minor_amount(
                amount=payment.amount,
                currency=payment.currency,
                field_name="payment",
            )
        )

        try:
            order_details = client.order.fetch(order_id)
            payment_details = client.payment.fetch(payment_id)
        except BadRequestError as error:
            logger.warning(
                "Razorpay rejected payment verification for order %s (%s).",
                order_id,
                type(error).__name__,
            )
            raise ValidationError(
                "Razorpay could not confirm the supplied order and payment."
            ) from error
        except (
            GatewayError,
            ServerError,
            requests.exceptions.RequestException,
        ) as error:
            logger.warning(
                "Razorpay payment lookup failed for order %s (%s).",
                order_id,
                type(error).__name__,
            )
            raise RazorpayPaymentVerificationError() from error

        if not isinstance(order_details, dict) or not isinstance(
            payment_details,
            dict,
        ):
            raise ValidationError(
                "Razorpay returned invalid payment details."
            )

        payment_status = payment_details.get("status")
        if (
            order_details.get("id") != order_id
            or order_details.get("amount") != expected_amount
            or str(order_details.get("currency", "")).upper()
            != expected_currency
            or payment_details.get("id") != payment_id
            or payment_details.get("order_id") != order_id
            or payment_details.get("amount") != expected_amount
            or str(payment_details.get("currency", "")).upper()
            != expected_currency
        ):
            raise ValidationError(
                "Razorpay payment details do not match the stored order."
            )

        if payment_status == "authorized":
            raise PaymentCapturePending()
        if payment_status != "captured":
            raise ValidationError(
                "Razorpay has not captured this payment."
            )
        return payment_details

    @staticmethod
    def verify_payment(
        user,
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature,
    ):
        company = CompanySubscriptionPaymentService._get_company_for_user(
            user
        )
        payment_type = (
            Payment.objects
            .filter(
                razorpay_order_id=razorpay_order_id,
                company_id=company.pk,
            )
            .values_list("payment_type", flat=True)
            .first()
        )
        if payment_type is None:
            raise NotFound("Payment order not found.")
        if payment_type == Payment.PaymentType.AI_CREDIT_PACK:
            return CompanySubscriptionPaymentService._verify_ai_credit_pack_payment(
                user=user,
                razorpay_order_id=razorpay_order_id,
                razorpay_payment_id=razorpay_payment_id,
                razorpay_signature=razorpay_signature,
            )
        if payment_type == Payment.PaymentType.SUBSCRIPTION_UPGRADE:
            return CompanySubscriptionPaymentService._verify_upgrade_payment(
                user=user,
                razorpay_order_id=razorpay_order_id,
                razorpay_payment_id=razorpay_payment_id,
                razorpay_signature=razorpay_signature,
            )
        if payment_type == Payment.PaymentType.SUBSCRIPTION_DOWNGRADE:
            return (
                CompanySubscriptionPaymentService
                ._verify_downgrade_payment(
                    user=user,
                    razorpay_order_id=razorpay_order_id,
                    razorpay_payment_id=razorpay_payment_id,
                    razorpay_signature=razorpay_signature,
                )
            )
        return (
            CompanySubscriptionPaymentService
            ._verify_subscription_payment(
                user=user,
                razorpay_order_id=razorpay_order_id,
                razorpay_payment_id=razorpay_payment_id,
                razorpay_signature=razorpay_signature,
            )
        )

    @staticmethod
    def _verify_ai_credit_pack_payment(
        user,
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature,
    ):
        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            payment = (
                Payment.objects.select_for_update()
                .filter(
                    company_id=company.pk,
                    razorpay_order_id=razorpay_order_id,
                    payment_type=Payment.PaymentType.AI_CREDIT_PACK,
                )
                .first()
            )
            if payment is None:
                raise NotFound("Payment order not found.")
            if payment.status == Payment.PaymentStatus.SUCCESS:
                if payment.razorpay_payment_id != razorpay_payment_id:
                    raise PaymentVerificationConflict(
                        "This order has already been processed with another "
                        "payment."
                    )
                already_processed = True
            elif (
                payment.status != Payment.PaymentStatus.PENDING
                or payment.razorpay_payment_id is not None
            ):
                raise PaymentVerificationConflict()
            else:
                already_processed = False

        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        client = razorpay.Client(auth=(key_id, key_secret))
        CompanySubscriptionPaymentService._verify_signature(
            client=client,
            order_id=razorpay_order_id,
            payment_id=razorpay_payment_id,
            signature=razorpay_signature,
        )
        provider_capture = None
        if not already_processed:
            provider_capture = (
                CompanySubscriptionPaymentService
                ._fetch_and_validate_provider_details(
                    client=client,
                    payment=payment,
                    order_id=razorpay_order_id,
                    payment_id=razorpay_payment_id,
                )
            )

        from subscription_app.services.payment.ai_credit_purchase_service import (
            AICreditPurchaseService,
        )

        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            current_payment = (
                Payment.objects.select_for_update()
                .filter(
                    company_id=company.pk,
                    razorpay_order_id=razorpay_order_id,
                    payment_type=Payment.PaymentType.AI_CREDIT_PACK,
                )
                .first()
            )
            if current_payment is None:
                raise NotFound("Payment order not found.")
            if current_payment.status == Payment.PaymentStatus.SUCCESS:
                if current_payment.razorpay_payment_id != razorpay_payment_id:
                    raise PaymentVerificationConflict(
                        "This order has already been processed with another "
                        "payment."
                    )
                wallet = (
                    AICreditPurchaseService.get_wallet_for_company(company)
                )
                return AICreditPurchaseService.payment_verification_payload(
                    payment=current_payment,
                    wallet=wallet,
                )
            elif (
                current_payment.status != Payment.PaymentStatus.PENDING
                or current_payment.razorpay_payment_id is not None
                or provider_capture is None
            ):
                raise PaymentVerificationConflict()
            else:
                finalized = (
                    AICreditPurchaseService.finalize_captured_payment(
                        payment=current_payment,
                        company=company,
                        razorpay_order_id=razorpay_order_id,
                        razorpay_payment_id=razorpay_payment_id,
                        captured_amount=provider_capture["amount"],
                        captured_currency=provider_capture["currency"],
                        captured_at=provider_capture.get("captured_at"),
                    )
                )
                current_payment = finalized["payment"]
            wallet = AICreditPurchaseService.get_wallet_for_company(company)
            return AICreditPurchaseService.payment_verification_payload(
                payment=current_payment,
                wallet=wallet,
            )

    @staticmethod
    def _verify_subscription_payment(
        user,
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature,
    ):
        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            payment = (
                CompanySubscriptionPaymentRepository
                .get_payment_by_order_for_company(
                    order_id=razorpay_order_id,
                    company_id=company.pk,
                )
            )
            if payment is None:
                raise NotFound("Payment order not found.")

            if (
                payment.payment_type != Payment.PaymentType.SUBSCRIPTION
                or payment.subscription_id is None
                or payment.subscription_version is None
            ):
                raise PaymentVerificationConflict()

            subscription = SubscriptionRepository.get_subscription_for_update(
                subscription_id=payment.subscription_id,
                company_id=company.pk,
            )
            if subscription is None:
                raise PaymentVerificationConflict()

            renewal = SubscriptionRenewal.objects.filter(
                payment_id=payment.pk,
                subscription_id=subscription.pk,
            ).first()

            if (
                subscription.selection_version != payment.subscription_version
                or subscription.plan_price != payment.amount
                or (subscription.plan_currency or "").strip().upper()
                != (payment.currency or "").strip().upper()
            ):
                raise PaymentVerificationConflict(
                    "The payment does not match the current subscription selection."
                )

            already_processed = payment.status == Payment.PaymentStatus.SUCCESS
            if already_processed:
                if payment.razorpay_payment_id != razorpay_payment_id:
                    raise PaymentVerificationConflict(
                        "This order has already been processed with another payment."
                    )
                if renewal is not None:
                    if renewal.applied_at is None:
                        raise PaymentVerificationConflict()
                elif subscription.status == Subscription.SubscriptionStatus.PENDING:
                    raise PaymentVerificationConflict()
            elif (
                payment.status != Payment.PaymentStatus.PENDING
                or payment.razorpay_payment_id is not None
                or (
                    renewal is None
                    and subscription.status
                    != Subscription.SubscriptionStatus.PENDING
                )
                or (
                    renewal is not None
                    and subscription.status
                    not in (
                        Subscription.SubscriptionStatus.ACTIVE,
                        Subscription.SubscriptionStatus.EXPIRED,
                    )
                )
            ):
                raise PaymentVerificationConflict()
            payment_id = payment.pk
            subscription_id = subscription.pk

        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        client = razorpay.Client(auth=(key_id, key_secret))
        CompanySubscriptionPaymentService._verify_signature(
            client=client,
            order_id=razorpay_order_id,
            payment_id=razorpay_payment_id,
            signature=razorpay_signature,
        )
        if not already_processed:
            provider_capture = (
                CompanySubscriptionPaymentService
                ._fetch_and_validate_provider_details(
                    client=client,
                    payment=payment,
                    order_id=razorpay_order_id,
                    payment_id=razorpay_payment_id,
                )
            )
            checkout_block_reason = ""
            with transaction.atomic():
                company = (
                    CompanySubscriptionPaymentService
                    ._get_company_for_user_for_update(user)
                )
                current_payment = (
                    CompanySubscriptionPaymentRepository
                    .get_payment_by_order_for_company(
                        order_id=razorpay_order_id,
                        company_id=company.pk,
                    )
                )
                current_subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=subscription_id,
                        company_id=company.pk,
                    )
                )
                if current_payment is None or current_subscription is None:
                    raise PaymentVerificationConflict()
                renewal = SubscriptionRenewal.objects.filter(
                    payment_id=current_payment.pk,
                    subscription_id=current_subscription.pk,
                ).first()
                checkout_block_reason = (
                    CompanySubscriptionPaymentService
                    ._company_checkout_block_reason(company.pk)
                )
                if checkout_block_reason:
                    SubscriptionUpgradeService.record_unmatched_captured_payment(
                        payment=current_payment,
                        razorpay_order_id=razorpay_order_id,
                        razorpay_payment_id=razorpay_payment_id,
                        captured_amount=provider_capture.get("amount"),
                        captured_currency=provider_capture.get("currency"),
                        reason=checkout_block_reason,
                        preserve_payment_state=True,
                    )
                elif (
                    current_payment.pk != payment_id
                    or current_payment.status != Payment.PaymentStatus.PENDING
                    or current_payment.razorpay_payment_id is not None
                    or (
                        renewal is None
                        and current_subscription.status
                        != Subscription.SubscriptionStatus.PENDING
                    )
                    or (
                        renewal is not None
                        and current_subscription.status
                        not in (
                            Subscription.SubscriptionStatus.ACTIVE,
                            Subscription.SubscriptionStatus.EXPIRED,
                        )
                    )
                    or current_subscription.selection_version
                    != current_payment.subscription_version
                    or current_subscription.plan_price != current_payment.amount
                    or (current_subscription.plan_currency or "").strip().upper()
                    != (current_payment.currency or "").strip().upper()
                ):
                    if (
                        current_payment is not None
                        and current_subscription is not None
                        and current_payment.status
                        == Payment.PaymentStatus.SUCCESS
                        and current_payment.razorpay_payment_id
                        == razorpay_payment_id
                        and current_subscription.status
                        == Subscription.SubscriptionStatus.ACTIVE
                    ):
                        payment = current_payment
                        subscription = current_subscription
                    else:
                        raise PaymentVerificationConflict()
                else:
                    if renewal is not None:
                        payment, subscription, _ = (
                            SubscriptionRenewalService
                            .finalize_captured_renewal(
                                payment=current_payment,
                                subscription=current_subscription,
                                razorpay_order_id=razorpay_order_id,
                                razorpay_payment_id=razorpay_payment_id,
                                captured_at=(
                                    SubscriptionRenewalService
                                    .parse_provider_capture_timestamp(
                                        provider_capture.get("captured_at")
                                    )
                                ),
                            )
                        )
                    else:
                        payment, subscription, _ = (
                            SubscriptionPaymentService.finalize_captured_payment(
                                payment=current_payment,
                                subscription=current_subscription,
                                razorpay_order_id=razorpay_order_id,
                                razorpay_payment_id=razorpay_payment_id,
                            )
                        )
            if checkout_block_reason:
                raise PaymentVerificationConflict(checkout_block_reason)
        else:
            payment.refresh_from_db()
            subscription.refresh_from_db()

        return {
            "payment_id": payment.pk,
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_payment_id": payment.razorpay_payment_id,
            "payment_status": payment.status,
            "subscription_id": subscription.pk,
            "subscription_status": subscription.status,
            "upgrade_status": None,
        }

    @staticmethod
    def _verify_upgrade_payment(
        user,
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature,
    ):
        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            payment = (
                CompanySubscriptionPaymentRepository
                .get_payment_by_order_for_company(
                    order_id=razorpay_order_id,
                    company_id=company.pk,
                )
            )
            if payment is None:
                raise NotFound("Payment order not found.")
            if (
                payment.payment_type
                != Payment.PaymentType.SUBSCRIPTION_UPGRADE
                or payment.subscription_id is None
                or payment.subscription_version is None
            ):
                raise PaymentVerificationConflict()

            subscription = SubscriptionRepository.get_subscription_for_update(
                subscription_id=payment.subscription_id,
                company_id=company.pk,
            )
            upgrade = SubscriptionUpgradeRepository.get_for_payment(
                payment.pk,
                for_update=True,
            )
            if subscription is None or upgrade is None:
                raise PaymentVerificationConflict(
                    "The upgrade payment record is incomplete."
                )
            if not CompanySubscriptionPaymentService._attempt_matches_upgrade(
                payment,
                upgrade,
            ):
                raise PaymentVerificationConflict(
                    "The payment does not match the stored upgrade quote."
                )

            already_processed = (
                payment.status == Payment.PaymentStatus.SUCCESS
            )
            if already_processed:
                if payment.razorpay_payment_id != razorpay_payment_id:
                    raise PaymentVerificationConflict(
                        "This order has already been processed with another payment."
                    )
                if upgrade.status not in (
                    SubscriptionUpgrade.UpgradeStatus.CAPTURED,
                    SubscriptionUpgrade.UpgradeStatus.APPLIED,
                    SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
                ):
                    raise PaymentVerificationConflict()
            elif (
                payment.status != Payment.PaymentStatus.PENDING
                or payment.razorpay_payment_id is not None
                or upgrade.status != SubscriptionUpgrade.UpgradeStatus.PENDING
            ):
                raise PaymentVerificationConflict()
            payment_id = payment.pk
            subscription_id = subscription.pk
            upgrade_id = upgrade.pk

        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        client = razorpay.Client(auth=(key_id, key_secret))
        CompanySubscriptionPaymentService._verify_signature(
            client=client,
            order_id=razorpay_order_id,
            payment_id=razorpay_payment_id,
            signature=razorpay_signature,
        )

        if not already_processed:
            provider_capture = (
                CompanySubscriptionPaymentService
                ._fetch_and_validate_provider_details(
                client=client,
                payment=payment,
                order_id=razorpay_order_id,
                payment_id=razorpay_payment_id,
                )
            )
            checkout_block_reason = ""
            with transaction.atomic():
                company = (
                    CompanySubscriptionPaymentService
                    ._get_company_for_user_for_update(user)
                )
                current_payment = (
                    CompanySubscriptionPaymentRepository
                    .get_payment_by_order_for_company(
                        order_id=razorpay_order_id,
                        company_id=company.pk,
                    )
                )
                current_subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=subscription_id,
                        company_id=company.pk,
                    )
                )
                current_upgrade = (
                    SubscriptionUpgradeRepository.get_for_payment(
                        payment_id,
                        for_update=True,
                    )
                )
                if (
                    current_payment is None
                    or current_subscription is None
                    or current_upgrade is None
                ):
                    raise PaymentVerificationConflict()

                checkout_block_reason = (
                    CompanySubscriptionPaymentService
                    ._company_checkout_block_reason(
                        company.pk,
                        exclude_subscription_id=current_subscription.pk,
                    )
                )
                if checkout_block_reason:
                    SubscriptionUpgradeService.record_unmatched_captured_payment(
                        payment=current_payment,
                        razorpay_order_id=razorpay_order_id,
                        razorpay_payment_id=razorpay_payment_id,
                        captured_amount=provider_capture.get("amount"),
                        captured_currency=provider_capture.get("currency"),
                        reason=checkout_block_reason,
                        preserve_payment_state=True,
                    )
                elif (
                    current_payment.status == Payment.PaymentStatus.SUCCESS
                    and current_payment.razorpay_payment_id
                    == razorpay_payment_id
                    and current_upgrade.status in (
                        SubscriptionUpgrade.UpgradeStatus.CAPTURED,
                        SubscriptionUpgrade.UpgradeStatus.APPLIED,
                        SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW,
                    )
                ):
                    upgrade_id = current_upgrade.pk
                elif (
                    current_payment.pk != payment_id
                    or current_payment.status != Payment.PaymentStatus.PENDING
                    or current_payment.razorpay_payment_id is not None
                    or current_upgrade.status
                    != SubscriptionUpgrade.UpgradeStatus.PENDING
                    or not CompanySubscriptionPaymentService
                    ._attempt_matches_upgrade(
                        current_payment,
                        current_upgrade,
                    )
                ):
                    raise PaymentVerificationConflict()
                else:
                    _, current_upgrade, _ = (
                        SubscriptionPaymentService
                        .record_captured_upgrade_payment(
                            payment=current_payment,
                            subscription=current_subscription,
                            upgrade=current_upgrade,
                            razorpay_order_id=razorpay_order_id,
                            razorpay_payment_id=razorpay_payment_id,
                        )
                    )
                    upgrade_id = current_upgrade.pk
            if checkout_block_reason:
                raise PaymentVerificationConflict(checkout_block_reason)

        try:
            upgrade = SubscriptionUpgradeService.apply_captured_upgrade(
                upgrade_id
            )
        except SubscriptionUpgradeApplicationPending:
            upgrade = SubscriptionUpgradeRepository.get_by_id(upgrade_id)

        payment = Payment.objects.get(pk=upgrade.payment_id)
        subscription = SubscriptionRepository.get_by_id(
            upgrade.subscription_id
        )
        return {
            "payment_id": payment.pk,
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_payment_id": payment.razorpay_payment_id,
            "payment_status": payment.status,
            "subscription_id": subscription.pk,
            "subscription_status": subscription.status,
            "upgrade_status": upgrade.status,
            "recovery_reason": upgrade.recovery_reason,
        }

    @staticmethod
    def _verify_downgrade_payment(
        user,
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature,
    ):
        with transaction.atomic():
            company = (
                CompanySubscriptionPaymentService
                ._get_company_for_user_for_update(user)
            )
            payment = (
                CompanySubscriptionPaymentRepository
                .get_payment_by_order_for_company(
                    order_id=razorpay_order_id,
                    company_id=company.pk,
                )
            )
            if (
                payment is None
                or payment.payment_type
                != Payment.PaymentType.SUBSCRIPTION_DOWNGRADE
                or payment.subscription_id is None
            ):
                raise PaymentVerificationConflict()
            subscription = SubscriptionRepository.get_subscription_for_update(
                subscription_id=payment.subscription_id,
                company_id=company.pk,
            )
            downgrade = (
                SubscriptionDowngradeRepository.get_for_payment(
                    payment.pk,
                    for_update=True,
                )
            )
            if (
                subscription is None
                or downgrade is None
                or not CompanySubscriptionPaymentService
                ._attempt_matches_downgrade(payment, downgrade)
            ):
                raise PaymentVerificationConflict(
                    "The downgrade payment record is incomplete."
                )

            already_processed = payment.status == Payment.PaymentStatus.SUCCESS
            if already_processed:
                if payment.razorpay_payment_id != razorpay_payment_id:
                    raise PaymentVerificationConflict(
                        "This order has already been processed with another payment."
                    )
                if downgrade.status not in (
                    SubscriptionDowngrade.DowngradeStatus.CAPTURED,
                    SubscriptionDowngrade.DowngradeStatus.PENDING,
                    SubscriptionDowngrade.DowngradeStatus.APPLIED,
                    SubscriptionDowngrade.DowngradeStatus.MANUAL_REVIEW,
                ):
                    raise PaymentVerificationConflict()
            elif (
                payment.status != Payment.PaymentStatus.PENDING
                or payment.razorpay_payment_id is not None
                or downgrade.status
                != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
            ):
                raise PaymentVerificationConflict()
            payment_id = payment.pk
            subscription_id = subscription.pk
            downgrade_id = downgrade.pk

        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        client = razorpay.Client(auth=(key_id, key_secret))
        CompanySubscriptionPaymentService._verify_signature(
            client=client,
            order_id=razorpay_order_id,
            payment_id=razorpay_payment_id,
            signature=razorpay_signature,
        )

        if not already_processed:
            capture = (
                CompanySubscriptionPaymentService
                ._fetch_and_validate_provider_details(
                    client=client,
                    payment=payment,
                    order_id=razorpay_order_id,
                    payment_id=razorpay_payment_id,
                )
            )
            with transaction.atomic():
                company = (
                    CompanySubscriptionPaymentService
                    ._get_company_for_user_for_update(user)
                )
                current_payment = (
                    CompanySubscriptionPaymentRepository
                    .get_payment_by_order_for_company(
                        order_id=razorpay_order_id,
                        company_id=company.pk,
                    )
                )
                current_subscription = (
                    SubscriptionRepository.get_subscription_for_update(
                        subscription_id=subscription_id,
                        company_id=company.pk,
                    )
                )
                current_downgrade = (
                    SubscriptionDowngradeRepository.get_for_payment(
                        payment_id,
                        for_update=True,
                    )
                )
                if (
                    current_payment is None
                    or current_subscription is None
                    or current_downgrade is None
                ):
                    raise PaymentVerificationConflict()
                _, current_downgrade, _ = (
                    SubscriptionPaymentService
                    .record_captured_downgrade_payment(
                        payment=current_payment,
                        subscription=current_subscription,
                        downgrade=current_downgrade,
                        razorpay_order_id=razorpay_order_id,
                        razorpay_payment_id=razorpay_payment_id,
                        captured_at=(
                            SubscriptionRenewalService
                            .parse_provider_capture_timestamp(
                                capture.get("captured_at")
                            )
                        ),
                    )
                )

        downgrade = (
            SubscriptionDowngradeService.schedule_captured_downgrade(
                downgrade_id
            )
        )
        if downgrade is None:
            raise PaymentVerificationConflict(
                "The captured payment is retained, but its downgrade "
                "attempt could not be recovered."
            )
        payment = Payment.objects.get(pk=payment_id)
        subscription = SubscriptionRepository.get_by_id(subscription_id)
        return {
            "payment_id": payment.pk,
            "razorpay_order_id": payment.razorpay_order_id,
            "razorpay_payment_id": payment.razorpay_payment_id,
            "payment_status": payment.status,
            "subscription_id": subscription.pk,
            "subscription_status": subscription.status,
            "upgrade_status": None,
            "downgrade_status": downgrade.status,
            "recovery_reason": downgrade.resolution_reason,
        }

    @staticmethod
    def _lock_order_attempt(
        user,
        payment_id,
        is_upgrade,
        is_downgrade=False,
        is_credit_pack=False,
    ):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        payment = (
            Payment.objects.select_for_update()
            .filter(pk=payment_id, company_id=company.pk)
            .first()
        )
        if payment is None:
            raise NotFound("Payment attempt not found.")
        if is_credit_pack:
            if (
                payment.payment_type
                != Payment.PaymentType.AI_CREDIT_PACK
                or payment.status != Payment.PaymentStatus.PENDING
                or payment.ai_credit_pack_id is None
                or not payment.ai_credit_pack_name_snapshot
                or payment.ai_credit_credits_snapshot is None
                or payment.ai_credit_credits_snapshot <= 0
                or payment.amount is None
                or payment.amount <= 0
                or not (payment.currency or "").strip()
            ):
                raise RazorpayOrderUnresolved()
            return company, None, payment, None
        subscription = SubscriptionRepository.get_subscription_for_update(
            subscription_id=payment.subscription_id,
            company_id=company.pk,
        )
        if subscription is None:
            raise PaymentVerificationConflict(
                "The subscription for this payment attempt is unavailable."
            )

        upgrade = None
        if is_upgrade:
            upgrade = SubscriptionUpgradeRepository.get_for_payment(
                payment.pk,
                for_update=True,
            )
            if upgrade is None:
                raise PaymentVerificationConflict(
                    "The upgrade quote for this order is unavailable."
                )
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.MANUAL_REVIEW:
                raise ValidationError(
                    "This captured upgrade requires support review. "
                    "Do not create another upgrade payment."
                )
            if upgrade.status == SubscriptionUpgrade.UpgradeStatus.CAPTURED:
                raise SubscriptionUpgradeApplicationPending()
            if (
                upgrade.status != SubscriptionUpgrade.UpgradeStatus.PENDING
                or payment.status != Payment.PaymentStatus.PENDING
                or not CompanySubscriptionPaymentService
                ._attempt_matches_upgrade(payment, upgrade)
            ):
                raise RazorpayOrderUnresolved()
        elif is_downgrade:
            upgrade = SubscriptionDowngradeRepository.get_for_payment(
                payment.pk,
                for_update=True,
            )
            if (
                upgrade is None
                or upgrade.status
                != SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                or payment.status != Payment.PaymentStatus.PENDING
                or not CompanySubscriptionPaymentService
                ._attempt_matches_downgrade(payment, upgrade)
                or not SubscriptionDowngradeService.source_matches(
                    subscription,
                    upgrade,
                )
            ):
                raise RazorpayOrderUnresolved()
        else:
            currency = (subscription.plan_currency or "").strip().upper()
            renewal = SubscriptionRenewal.objects.filter(
                payment_id=payment.pk,
                subscription_id=subscription.pk,
            ).first()
            if (
                payment.status != Payment.PaymentStatus.PENDING
                or (
                    renewal is None
                    and subscription.status
                    != Subscription.SubscriptionStatus.PENDING
                )
                or (
                    renewal is not None
                    and subscription.status
                    not in (
                        Subscription.SubscriptionStatus.ACTIVE,
                        Subscription.SubscriptionStatus.EXPIRED,
                    )
                )
                or not CompanySubscriptionPaymentService
                ._attempt_matches_subscription(
                    payment,
                    subscription,
                    currency,
                )
            ):
                raise RazorpayOrderUnresolved()

        return company, subscription, payment, upgrade

    @staticmethod
    @transaction.atomic
    def _prepare_order_creation(
        user,
        payment_id,
        is_upgrade,
        is_new_payment,
        is_downgrade=False,
        is_credit_pack=False,
    ):
        key_id = getattr(settings, "RAZORPAY_KEY_ID", None)
        _, subscription, payment, upgrade = (
            CompanySubscriptionPaymentService._lock_order_attempt(
                user,
                payment_id,
                is_upgrade,
                is_downgrade,
                is_credit_pack=is_credit_pack,
            )
        )
        if not is_credit_pack:
            CompanySubscriptionPaymentService._ensure_no_unresolved_upgrade_for_company(
                payment.company_id,
                exclude_subscription_id=(
                    payment.subscription_id
                    if is_upgrade or is_downgrade
                    else None
                ),
            )
        if payment.razorpay_order_id:
            if (
                payment.order_creation_status
                != Payment.OrderCreationStatus.CREATED
            ):
                payment.order_creation_status = (
                    Payment.OrderCreationStatus.CREATED
                )
                payment.order_creation_error = ""
                CompanySubscriptionPaymentRepository.save_payment(
                    payment,
                    update_fields=[
                        "order_creation_status",
                        "order_creation_error",
                        "updated_at",
                    ],
                )
            return {
                **CompanySubscriptionPaymentService._order_response(
                    payment,
                    subscription,
                    key_id,
                )
            }, is_new_payment

        state = payment.order_creation_status
        if state == Payment.OrderCreationStatus.RESERVED:
            if not is_credit_pack:
                CompanySubscriptionPaymentService._ensure_no_unresolved_upgrade_for_company(
                    payment.company_id,
                    exclude_subscription_id=(
                        payment.subscription_id
                        if is_upgrade or is_downgrade
                        else None
                    ),
                )
            if (
                is_credit_pack
                and payment.status != Payment.PaymentStatus.PENDING
            ):
                raise RazorpayOrderUnresolved()
            if (
                is_upgrade
                and not SubscriptionUpgradeService._source_matches(
                    subscription,
                    upgrade,
                )
            ):
                raise RazorpayOrderUnresolved()
            if (
                is_downgrade
                and not SubscriptionDowngradeService.source_matches(
                    subscription,
                    upgrade,
                )
            ):
                raise RazorpayOrderUnresolved()
            attempt_id = uuid4()
            payment.order_creation_status = (
                Payment.OrderCreationStatus.IN_PROGRESS
            )
            payment.order_creation_attempt_id = attempt_id
            payment.order_creation_started_at = timezone.now()
            payment.order_creation_error = ""
            CompanySubscriptionPaymentRepository.save_payment(
                payment,
                update_fields=[
                    "order_creation_status",
                    "order_creation_attempt_id",
                    "order_creation_started_at",
                    "order_creation_error",
                    "updated_at",
                ],
            )
            action = "create"
        elif state == Payment.OrderCreationStatus.IN_PROGRESS:
            if (
                payment.order_creation_started_at is not None
                and payment.order_creation_started_at
                > timezone.now()
                - SubscriptionUpgradeService.RECOVERY_LEASE_DURATION
            ):
                raise RazorpayOrderUnresolved()
            attempt_id = payment.order_creation_attempt_id
            action = "lookup"
        elif state in (
            Payment.OrderCreationStatus.AMBIGUOUS,
            Payment.OrderCreationStatus.REJECTED,
        ):
            attempt_id = payment.order_creation_attempt_id
            action = "lookup"
        else:
            attempt_id = payment.order_creation_attempt_id
            payment.order_creation_status = (
                Payment.OrderCreationStatus.AMBIGUOUS
            )
            payment.order_creation_error = (
                "The local order-creation state is inconsistent. "
                "Reconcile by receipt before any new provider request."
            )
            CompanySubscriptionPaymentRepository.save_payment(
                payment,
                update_fields=[
                    "order_creation_status",
                    "order_creation_error",
                    "updated_at",
                ],
            )
            CompanySubscriptionPaymentService._ensure_order_creation_recovery(
                payment,
                payment.order_creation_error,
            )
            action = "lookup"

        amount, currency = (
            CompanySubscriptionPaymentService._get_minor_amount(
                payment.amount,
                payment.currency,
                "payment",
            )
        )
        return {
            "action": action,
            "attempt_id": attempt_id,
            "previous_state": state,
            "payment_id": payment.pk,
            "receipt": (
                f"aicredit-{payment.pk}"
                if is_credit_pack
                else f"subpay-{payment.pk}"
            ),
            "amount": amount,
            "currency": currency,
            "key_id": getattr(settings, "RAZORPAY_KEY_ID", None),
            "key_secret": getattr(settings, "RAZORPAY_KEY_SECRET", None),
            "is_new_payment": is_new_payment,
        }

    @staticmethod
    @transaction.atomic
    def _claim_rejected_order_attempt(
        user,
        payment_id,
        is_upgrade,
        expected_attempt_id,
        is_downgrade=False,
        is_credit_pack=False,
    ):
        _, subscription, payment, upgrade = (
            CompanySubscriptionPaymentService._lock_order_attempt(
                user,
                payment_id,
                is_upgrade,
                is_downgrade,
                is_credit_pack=is_credit_pack,
            )
        )
        if (
            payment.razorpay_order_id
            or payment.order_creation_status
            != Payment.OrderCreationStatus.REJECTED
            or payment.order_creation_attempt_id != expected_attempt_id
        ):
            return None

        if is_credit_pack:
            if (
                payment.payment_type
                != Payment.PaymentType.AI_CREDIT_PACK
                or payment.status != Payment.PaymentStatus.PENDING
            ):
                return None
        elif is_upgrade:
            if not SubscriptionUpgradeService._source_matches(
                subscription,
                upgrade,
            ):
                return None
        elif is_downgrade and not SubscriptionDowngradeService.source_matches(
            subscription,
            upgrade,
        ):
            return None
        if not is_credit_pack:
            CompanySubscriptionPaymentService._ensure_no_unresolved_upgrade_for_company(
                payment.company_id,
                exclude_subscription_id=(
                    payment.subscription_id
                    if is_upgrade or is_downgrade
                    else None
                ),
            )
        attempt_id = uuid4()
        payment.order_creation_status = Payment.OrderCreationStatus.IN_PROGRESS
        payment.order_creation_attempt_id = attempt_id
        payment.order_creation_started_at = timezone.now()
        payment.order_creation_error = ""
        CompanySubscriptionPaymentRepository.save_payment(
            payment,
            update_fields=[
                "order_creation_status",
                "order_creation_attempt_id",
                "order_creation_started_at",
                "order_creation_error",
                "updated_at",
            ],
        )
        return attempt_id

    @staticmethod
    def _ensure_order_creation_recovery(payment, reason):
        recovery, created = PaymentOrderCreationRecovery.objects.get_or_create(
            payment=payment,
            status=PaymentOrderCreationRecovery.RecoveryStatus.OPEN,
            defaults={
                "company_id": payment.company_id,
                "attempt_id": payment.order_creation_attempt_id,
                "recovery_reason": str(reason)[:2000],
            },
        )
        if not created and recovery.attempt_id is None:
            recovery.attempt_id = payment.order_creation_attempt_id
            recovery.recovery_reason = str(reason)[:2000]
            recovery.save(
                update_fields=[
                    "attempt_id",
                    "recovery_reason",
                    "updated_at",
                ]
            )
        return recovery

    @staticmethod
    @transaction.atomic
    def _record_order_creation_outcome(
        user,
        payment_id,
        attempt_id,
        state,
        error,
    ):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        payment = (
            Payment.objects.select_for_update()
            .filter(pk=payment_id, company_id=company.pk)
            .first()
        )
        if (
            payment is None
            or payment.razorpay_order_id
            or payment.order_creation_attempt_id != attempt_id
            or payment.order_creation_status
            not in (
                Payment.OrderCreationStatus.IN_PROGRESS,
                Payment.OrderCreationStatus.AMBIGUOUS,
            )
        ):
            return False

        payment.order_creation_status = state
        payment.order_creation_error = str(error)[:500]
        CompanySubscriptionPaymentRepository.save_payment(
            payment,
            update_fields=[
                "order_creation_status",
                "order_creation_error",
                "updated_at",
            ],
        )
        if state == Payment.OrderCreationStatus.AMBIGUOUS:
            CompanySubscriptionPaymentService._ensure_order_creation_recovery(
                payment,
                error,
            )
        return True

    @staticmethod
    @transaction.atomic
    def _persist_provider_order(
        user,
        payment_id,
        is_upgrade,
        attempt_id,
        order,
        is_downgrade=False,
        is_credit_pack=False,
    ):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        payment = (
            Payment.objects.select_for_update()
            .filter(pk=payment_id, company_id=company.pk)
            .first()
        )
        if payment is None:
            raise NotFound("Payment attempt not found.")

        if payment.razorpay_order_id:
            if payment.razorpay_order_id != order["id"]:
                payment.order_creation_status = (
                    Payment.OrderCreationStatus.AMBIGUOUS
                )
                payment.order_creation_error = (
                    "Provider reconciliation returned a different order "
                    "for this payment attempt."
                )
                CompanySubscriptionPaymentRepository.save_payment(
                    payment,
                    update_fields=[
                        "order_creation_status",
                        "order_creation_error",
                        "updated_at",
                    ],
                )
                CompanySubscriptionPaymentService._ensure_order_creation_recovery(
                    payment,
                    payment.order_creation_error,
                )
                return None
        elif (
            payment.order_creation_attempt_id != attempt_id
            and not (
                attempt_id is None
                and payment.order_creation_status
                == Payment.OrderCreationStatus.AMBIGUOUS
            )
        ):
            return None

        subscription = None
        if not is_credit_pack:
            subscription = SubscriptionRepository.get_subscription_for_update(
                subscription_id=payment.subscription_id,
                company_id=company.pk,
            )

        upgrade = None
        source_is_valid = False
        if is_credit_pack:
            source_is_valid = (
                payment.payment_type == Payment.PaymentType.AI_CREDIT_PACK
                and payment.status == Payment.PaymentStatus.PENDING
                and payment.ai_credit_pack_id is not None
                and bool(payment.ai_credit_pack_name_snapshot)
                and payment.ai_credit_credits_snapshot is not None
                and payment.ai_credit_credits_snapshot > 0
                and payment.amount is not None
                and payment.amount > 0
                and bool((payment.currency or "").strip())
            )
        else:
            source_is_valid = subscription is not None
        if not is_credit_pack and is_upgrade:
            upgrade = SubscriptionUpgradeRepository.get_for_payment(
                payment.pk,
                for_update=True,
            )
            source_is_valid = (
                subscription is not None
                and upgrade is not None
                and upgrade.status == SubscriptionUpgrade.UpgradeStatus.PENDING
                and payment.status == Payment.PaymentStatus.PENDING
                and CompanySubscriptionPaymentService
                ._attempt_matches_upgrade(payment, upgrade)
                and SubscriptionUpgradeService._source_matches(
                    subscription,
                    upgrade,
                )
            )
        elif not is_credit_pack and is_downgrade:
            upgrade = SubscriptionDowngradeRepository.get_for_payment(
                payment.pk,
                for_update=True,
            )
            source_is_valid = (
                subscription is not None
                and upgrade is not None
                and upgrade.status
                == SubscriptionDowngrade.DowngradeStatus.PAYMENT_PENDING
                and payment.status == Payment.PaymentStatus.PENDING
                and CompanySubscriptionPaymentService
                ._attempt_matches_downgrade(payment, upgrade)
                and SubscriptionDowngradeService.source_matches(
                    subscription,
                    upgrade,
                )
            )
        elif not is_credit_pack and subscription is not None:
            currency = (subscription.plan_currency or "").strip().upper()
            renewal = SubscriptionRenewal.objects.filter(
                payment_id=payment.pk,
                subscription_id=subscription.pk,
            ).first()
            source_is_valid = (
                payment.status == Payment.PaymentStatus.PENDING
                and (
                    (
                        renewal is not None
                        and subscription.status
                        in (
                            Subscription.SubscriptionStatus.ACTIVE,
                            Subscription.SubscriptionStatus.EXPIRED,
                        )
                    )
                    or (
                        renewal is None
                        and subscription.status
                        == Subscription.SubscriptionStatus.PENDING
                    )
                )
                and CompanySubscriptionPaymentService
                ._attempt_matches_subscription(
                    payment,
                    subscription,
                    currency,
                )
            )

        if not payment.razorpay_order_id:
            payment.razorpay_order_id = order["id"]
        payment.order_creation_status = (
            Payment.OrderCreationStatus.CREATED
        )
        payment.order_creation_error = (
            "" if source_is_valid else (
                "The provider order exists, but the associated "
                "purchase attempt changed before the order could be "
                "persisted."
                if is_credit_pack
                else (
                    "The provider order exists, but the associated "
                    "subscription attempt changed before the order could "
                    "be persisted."
                )
            )
        )
        CompanySubscriptionPaymentRepository.save_payment(
            payment,
            update_fields=[
                "razorpay_order_id",
                "order_creation_status",
                "order_creation_error",
                "updated_at",
            ],
        )
        if not source_is_valid:
            return None

        checkout_block_reason = ""
        if not is_credit_pack:
            checkout_block_reason = (
                CompanySubscriptionPaymentService
                ._company_checkout_block_reason(
                    company.pk,
                    exclude_subscription_id=(
                        payment.subscription_id
                        if is_upgrade or is_downgrade
                        else None
                    ),
                )
            )
        if checkout_block_reason:
            return None

        return CompanySubscriptionPaymentService._order_response(
            payment,
            subscription,
            getattr(settings, "RAZORPAY_KEY_ID", None),
        )

    @staticmethod
    def _persist_provider_order_safely(
        user,
        payment_id,
        is_upgrade,
        attempt_id,
        order,
        is_downgrade=False,
        is_credit_pack=False,
    ):
        try:
            return CompanySubscriptionPaymentService._persist_provider_order(
                user,
                payment_id,
                is_upgrade,
                attempt_id,
                order,
                is_downgrade,
                is_credit_pack=is_credit_pack,
            )
        except DatabaseError as error:
            logger.exception(
                "Could not persist Razorpay order for payment attempt %s.",
                payment_id,
            )
            CompanySubscriptionPaymentService._record_order_creation_outcome(
                user,
                payment_id,
                attempt_id,
                Payment.OrderCreationStatus.AMBIGUOUS,
                error,
            )
            raise RazorpayOrderUnresolved() from error

    @staticmethod
    def _create_or_recover_order(
        user,
        payment,
        is_upgrade,
        is_new_payment,
        key_id,
        key_secret,
        is_downgrade=False,
        is_credit_pack=False,
    ):
        prepared = (
            CompanySubscriptionPaymentService._prepare_order_creation(
                user=user,
                payment_id=payment.pk,
                is_upgrade=is_upgrade,
                is_new_payment=is_new_payment,
                is_downgrade=is_downgrade,
                is_credit_pack=is_credit_pack,
            )
        )
        if isinstance(prepared, tuple):
            return prepared

        attempt_id = prepared["attempt_id"]
        action = prepared["action"]
        client = razorpay.Client(auth=(key_id, key_secret))
        order = None

        if action == "lookup":
            try:
                order = (
                    CompanySubscriptionPaymentService
                    ._find_provider_order_by_receipt(
                        client,
                        prepared["receipt"],
                        prepared["amount"],
                        prepared["currency"],
                        allow_missing=True,
                    )
                )
            except RazorpayOrderUnresolved as error:
                CompanySubscriptionPaymentService._record_order_creation_outcome(
                    user,
                    payment.pk,
                    attempt_id,
                    Payment.OrderCreationStatus.AMBIGUOUS,
                    error,
                )
                raise

            if order is not None:
                response = (
                    CompanySubscriptionPaymentService
                    ._persist_provider_order_safely(
                        user,
                        payment.pk,
                        is_upgrade,
                        attempt_id,
                        order,
                        is_downgrade,
                        is_credit_pack=is_credit_pack,
                    )
                )
                if response is None:
                    raise RazorpayOrderUnresolved()
                return response, is_new_payment

            if (
                prepared["previous_state"]
                == Payment.OrderCreationStatus.REJECTED
            ):
                attempt_id = (
                    CompanySubscriptionPaymentService
                    ._claim_rejected_order_attempt(
                        user,
                        payment.pk,
                        is_upgrade,
                        attempt_id,
                        is_downgrade=is_downgrade,
                        is_credit_pack=is_credit_pack,
                    )
                )
                if attempt_id is None:
                    raise RazorpayOrderUnresolved()
            else:
                CompanySubscriptionPaymentService._record_order_creation_outcome(
                    user,
                    payment.pk,
                    attempt_id,
                    Payment.OrderCreationStatus.AMBIGUOUS,
                    "No order was found for an in-progress or ambiguous "
                    "provider attempt. A new order was not created.",
                )
                raise RazorpayOrderUnresolved()

        try:
            order = client.order.create(
                data={
                    "amount": prepared["amount"],
                    "currency": prepared["currency"],
                    "receipt": prepared["receipt"],
                }
            )
            CompanySubscriptionPaymentService._validate_provider_order(
                order,
                prepared["receipt"],
                prepared["amount"],
                prepared["currency"],
            )
        except BadRequestError as error:
            try:
                order = (
                    CompanySubscriptionPaymentService
                    ._find_provider_order_by_receipt(
                        client,
                        prepared["receipt"],
                        prepared["amount"],
                        prepared["currency"],
                        allow_missing=True,
                    )
                )
            except RazorpayOrderUnresolved as lookup_error:
                CompanySubscriptionPaymentService._record_order_creation_outcome(
                    user,
                    payment.pk,
                    attempt_id,
                    Payment.OrderCreationStatus.AMBIGUOUS,
                    lookup_error,
                )
                raise RazorpayOrderUnresolved() from error

            if order is None:
                CompanySubscriptionPaymentService._record_order_creation_outcome(
                    user,
                    payment.pk,
                    attempt_id,
                    Payment.OrderCreationStatus.AMBIGUOUS,
                    (
                        "Razorpay returned a bad-request response and receipt "
                        "lookup found no matching order. Absence from the "
                        "lookup is not treated as proof that no order was "
                        "created."
                    ),
                )
                raise RazorpayOrderUnresolved() from error
        except (
            GatewayError,
            ServerError,
            requests.exceptions.RequestException,
            RazorpayOrderUnresolved,
        ) as error:
            CompanySubscriptionPaymentService._record_order_creation_outcome(
                user,
                payment.pk,
                attempt_id,
                Payment.OrderCreationStatus.AMBIGUOUS,
                error,
            )
            raise RazorpayOrderUnresolved() from error
        except Exception as error:
            CompanySubscriptionPaymentService._record_order_creation_outcome(
                user,
                payment.pk,
                attempt_id,
                Payment.OrderCreationStatus.AMBIGUOUS,
                error,
            )
            raise

        response = CompanySubscriptionPaymentService._persist_provider_order_safely(
            user,
            payment.pk,
            is_upgrade,
            attempt_id,
            order,
            is_downgrade,
            is_credit_pack=is_credit_pack,
        )
        if response is None:
            raise RazorpayOrderUnresolved()
        return response, is_new_payment

    @staticmethod
    @transaction.atomic
    def _reserve_ai_credit_pack_order_attempt(user, pack_id):
        company = (
            CompanySubscriptionPaymentService
            ._get_company_for_user_for_update(user)
        )
        pack = (
            AICreditPack.objects.select_for_update()
            .filter(pk=pack_id)
            .first()
        )
        if pack is None:
            raise NotFound("AI credit package not found.")

        pending_payments = list(
            Payment.objects.select_for_update()
            .filter(
                company_id=company.pk,
                payment_type=Payment.PaymentType.AI_CREDIT_PACK,
                ai_credit_pack_id=pack.pk,
                status=Payment.PaymentStatus.PENDING,
            )
            .order_by("-created_at", "-pk")[:2]
        )
        if len(pending_payments) > 1:
            raise PaymentVerificationConflict(
                "Multiple pending purchases exist for this package. "
                "Contact support before retrying."
            )
        if pending_payments:
            payment = pending_payments[0]
            if (
                not payment.ai_credit_pack_name_snapshot
                or payment.ai_credit_credits_snapshot is None
                or payment.ai_credit_credits_snapshot <= 0
                or payment.amount <= 0
                or not (payment.currency or "").strip()
            ):
                raise PaymentVerificationConflict(
                    "The pending AI credit purchase has inconsistent "
                    "package details."
                )
            if not payment.razorpay_order_id and (
                not pack.is_active
                or pack.price is None
                or payment.amount != pack.price
                or payment.ai_credit_pack_name_snapshot != pack.name
                or payment.ai_credit_credits_snapshot != pack.credits
                or (payment.currency or "").strip().upper()
                != (pack.currency or "").strip().upper()
            ):
                raise PaymentVerificationConflict(
                    "The pending package price changed before an order was "
                    "created. Contact support before retrying."
                )
            return payment, False

        if (
            not pack.is_active
            or pack.price is None
            or pack.price <= 0
            or pack.credits <= 0
        ):
            raise ValidationError(
                "This AI credit package is not currently available."
            )
        CompanySubscriptionPaymentService._get_minor_amount(
            pack.price,
            pack.currency,
            "ai_credit_pack",
        )
        payment = Payment.objects.create(
            company=company,
            ai_credit_pack=pack,
            ai_credit_pack_name_snapshot=pack.name,
            ai_credit_credits_snapshot=pack.credits,
            payment_type=Payment.PaymentType.AI_CREDIT_PACK,
            amount=pack.price,
            currency=pack.currency.strip().upper(),
            status=Payment.PaymentStatus.PENDING,
            order_creation_status=Payment.OrderCreationStatus.RESERVED,
        )
        return payment, True

    @staticmethod
    def create_ai_credit_pack_order(user, pack_id):
        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        payment, is_new_payment = (
            CompanySubscriptionPaymentService
            ._reserve_ai_credit_pack_order_attempt(
                user=user,
                pack_id=pack_id,
            )
        )
        return CompanySubscriptionPaymentService._create_or_recover_order(
            user=user,
            payment=payment,
            is_upgrade=False,
            is_new_payment=is_new_payment,
            key_id=key_id,
            key_secret=key_secret,
            is_credit_pack=True,
        )

    @staticmethod
    def create_renewal_order(user):
        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        (
            _,
            payment,
            _,
            is_new_payment,
            _,
            _,
        ) = CompanySubscriptionPaymentService._reserve_renewal_order_attempt(
            user=user,
        )
        return CompanySubscriptionPaymentService._create_or_recover_order(
            user=user,
            payment=payment,
            is_upgrade=False,
            is_new_payment=is_new_payment,
            key_id=key_id,
            key_secret=key_secret,
        )

    @staticmethod
    def create_order(
        user,
        plan_id,
        is_upgrade=False,
        upgrade_quote_token=None,
    ):
        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        if is_upgrade:
            (
                _,
                payment,
                _,
                is_new_payment,
                _,
                _,
            ) = CompanySubscriptionPaymentService._reserve_upgrade_order_attempt(
                user=user,
                plan_id=plan_id,
                upgrade_quote_token=upgrade_quote_token,
            )
        else:
            (
                _,
                payment,
                is_new_payment,
                _,
                _,
            ) = CompanySubscriptionPaymentService._reserve_order_attempt(
                user=user,
                plan_id=plan_id,
            )

        return CompanySubscriptionPaymentService._create_or_recover_order(
            user=user,
            payment=payment,
            is_upgrade=is_upgrade,
            is_new_payment=is_new_payment,
            key_id=key_id,
            key_secret=key_secret,
        )

    @staticmethod
    def create_downgrade_order(user, subscription_id, plan_id):
        key_id, key_secret = (
            CompanySubscriptionPaymentService._get_credentials()
        )
        (
            _,
            payment,
            _,
            is_new_payment,
            _,
            _,
        ) = CompanySubscriptionPaymentService._reserve_downgrade_order_attempt(
            user=user,
            subscription_id=subscription_id,
            plan_id=plan_id,
        )
        return CompanySubscriptionPaymentService._create_or_recover_order(
            user=user,
            payment=payment,
            is_upgrade=False,
            is_new_payment=is_new_payment,
            key_id=key_id,
            key_secret=key_secret,
            is_downgrade=True,
        )
