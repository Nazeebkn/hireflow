
from django.conf import settings
from django.db import models
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from company_app.models import Company
from company_app.models import Job

class SubscriptionPlan(models.Model):

    class BillingInterval(models.TextChoices):
        MONTHLY = "MONTHLY", "Monthly"
        YEARLY = "YEARLY", "Yearly"

    class PlanType(models.TextChoices):
        STARTER = "STARTER", "Starter"
        GROWTH = "GROWTH", "Growth"
        BUSINESS = "BUSINESS", "Business"

    name = models.CharField(
        max_length=20,
        choices=PlanType.choices
    )

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)]
    )

    currency = models.CharField(
        max_length=3,
        default="INR"
    )

    billing_interval = models.CharField(
        max_length=10,
        choices=BillingInterval.choices,
        default=BillingInterval.MONTHLY
    )

    active_job_limit = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )

    monthly_publication_limit = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )

    monthly_ai_credit_allowance = models.PositiveIntegerField(
        validators=[MinValueValidator(0)]
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price__gte=0),
                name="subscription_plan_price_non_negative"
            ),
            models.CheckConstraint(
                condition=models.Q(active_job_limit__gte=1),
                name="subscription_plan_active_jobs_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(monthly_publication_limit__gte=1),
                name="subscription_plan_publications_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(monthly_ai_credit_allowance__gte=0),
                name="subscription_plan_ai_credits_non_negative"
            ),
            models.UniqueConstraint(
                fields=["name", "billing_interval"],
                name="unique_plan_name_billing_interval"
            ),
        ]


    def __str__(self):
        return f"{self.get_name_display()} - {self.billing_interval}"






class Subscription(models.Model):

    class SubscriptionStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACTIVE = "ACTIVE", "Active"
        EXPIRED = "EXPIRED", "Expired"
        CANCELLED = "CANCELLED", "Cancelled"

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="subscriptions"
    )

    plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="subscriptions"
    )

        # Purchased plan snapshot
    plan_name = models.CharField(
        max_length=20,
        null=True,
        blank=True
    )

    plan_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    plan_currency = models.CharField(
        max_length=3,
        null=True,
        blank=True
    )

    billing_interval = models.CharField(
        max_length=10,
        choices=SubscriptionPlan.BillingInterval.choices,
        null=True,
        blank=True
    )

    active_job_limit = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    monthly_publication_limit = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    monthly_ai_credit_allowance = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    status = models.CharField(
        max_length=10,
        choices=SubscriptionStatus.choices,
        default=SubscriptionStatus.PENDING
    )

    selection_version = models.PositiveIntegerField(default=1)

    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(null=True, blank=True)

    cancel_at_period_end = models.BooleanField(default=False)
    cancellation_requested_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    expiry_reminder_7d_sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    expiry_reminder_3d_sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    expiry_reminder_1d_sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    expired_notification_sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company"],
                condition=models.Q(status="ACTIVE"),
                name="unique_active_subscription_per_company"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(start_date__isnull=True)
                    | models.Q(end_date__isnull=True)
                    | models.Q(end_date__gt=models.F("start_date"))
                ),
                name="subscription_end_after_start"
            ),

            models.UniqueConstraint(
                fields=["company"],
                condition=models.Q(status="PENDING"),
                name="unique_pending_subscription_per_company",
            ),

        ]

    def __str__(self):
        return f"{self.company} - {self.plan} - {self.status}"


class SubscriptionExpiryJobClosure(models.Model):

    class EmailDeliveryStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PREPARING = "PREPARING", "Preparing"
        SENDING = "SENDING", "Sending"
        FAILED = "FAILED", "Failed"
        UNKNOWN = "UNKNOWN", "Unknown"
        DELIVERED = "DELIVERED", "Delivered"
        NOT_REQUIRED = "NOT_REQUIRED", "Not required"

    subscription = models.OneToOneField(
        Subscription,
        on_delete=models.CASCADE,
        related_name="expiry_job_closure",
    )
    job_titles = models.JSONField(default=list)
    closed_at = models.DateTimeField()
    email_status = models.CharField(
        max_length=16,
        choices=EmailDeliveryStatus.choices,
    )
    email_attempt_count = models.PositiveSmallIntegerField(default=0)
    email_last_attempt_at = models.DateTimeField(null=True, blank=True)
    email_delivered_at = models.DateTimeField(null=True, blank=True)
    email_failure_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class Payment(models.Model):

    class PaymentType(models.TextChoices):
        SUBSCRIPTION = "SUBSCRIPTION", "Subscription"
        SUBSCRIPTION_UPGRADE = "SUBSCRIPTION_UPGRADE", "Subscription Upgrade"
        SUBSCRIPTION_DOWNGRADE = (
            "SUBSCRIPTION_DOWNGRADE",
            "Subscription Downgrade",
        )
        AI_CREDIT_PACK = "AI_CREDIT_PACK", "AI Credit Pack"

    class SubscriptionTransactionKind(models.TextChoices):
        NEW_SUBSCRIPTION = "NEW_SUBSCRIPTION", "New subscription"
        RENEWAL = "RENEWAL", "Renewal"

    class PaymentStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESS = "SUCCESS", "Success"
        FAILED = "FAILED", "Failed"
        REFUNDED = "REFUNDED", "Refunded"

    class OrderCreationStatus(models.TextChoices):
        NOT_APPLICABLE = "NOT_APPLICABLE", "Not applicable"
        RESERVED = "RESERVED", "Reserved"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        AMBIGUOUS = "AMBIGUOUS", "Ambiguous"
        REJECTED = "REJECTED", "Rejected"
        CREATED = "CREATED", "Created"

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="payments"
    )

    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True
    )

    ai_credit_pack = models.ForeignKey(
        "AICreditPack",
        on_delete=models.PROTECT,
        related_name="payment_records",
        null=True,
        blank=True,
    )
    ai_credit_pack_name_snapshot = models.CharField(
        max_length=100,
        null=True,
        blank=True,
    )
    ai_credit_credits_snapshot = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    subscription_version = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    subscription_transaction_kind = models.CharField(
        max_length=20,
        choices=SubscriptionTransactionKind.choices,
        null=True,
        blank=True,
    )
    subscription_plan_name_snapshot = models.CharField(
        max_length=20,
        choices=SubscriptionPlan.PlanType.choices,
        null=True,
        blank=True,
    )
    subscription_billing_interval_snapshot = models.CharField(
        max_length=10,
        choices=SubscriptionPlan.BillingInterval.choices,
        null=True,
        blank=True,
    )

    payment_type = models.CharField(
        max_length=30,
        choices=PaymentType.choices
    )

    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    currency = models.CharField(
        max_length=3,
        default="INR"
    )

    status = models.CharField(
        max_length=10,
        choices=PaymentStatus.choices,
        default=PaymentStatus.PENDING
    )

    razorpay_order_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True
    )

    razorpay_payment_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True
    )

    order_creation_status = models.CharField(
        max_length=16,
        choices=OrderCreationStatus.choices,
        default=OrderCreationStatus.NOT_APPLICABLE,
    )
    order_creation_attempt_id = models.UUIDField(
        null=True,
        blank=True,
    )
    order_creation_started_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    order_creation_error = models.TextField(blank=True, default="")

    failure_reason = models.TextField(blank=True)

    paid_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="payment_amount_must_be_positive"
            )
        ]

    def __str__(self):
        return f"{self.company} - {self.payment_type} - {self.status}"


class SubscriptionInvoiceNumberCounter(models.Model):
    year = models.PositiveSmallIntegerField(unique=True)
    last_issued_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(year__gte=1000, year__lte=9999),
                name="invoice_counter_year_four_digits",
            ),
            models.CheckConstraint(
                condition=models.Q(last_issued_number__lte=999999),
                name="invoice_counter_sequence_six_digits",
            ),
        ]

    def __str__(self):
        return f"{self.year}: {self.last_issued_number}"


class SubscriptionInvoice(models.Model):
    payment = models.OneToOneField(
        Payment,
        on_delete=models.PROTECT,
        related_name="invoice",
    )
    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="subscription_invoices",
    )
    invoice_number = models.CharField(
        max_length=18,
        unique=True,
        editable=False,
        validators=[
            RegexValidator(regex=r"^HF-INV-\d{4}-\d{6}$"),
        ],
    )
    issue_date = models.DateField()
    company_name_snapshot = models.CharField(max_length=255)
    contact_person_snapshot = models.CharField(max_length=255)
    address_snapshot = models.TextField()
    payment_type_snapshot = models.CharField(
        max_length=30,
        choices=Payment.PaymentType.choices,
    )
    transaction_description_snapshot = models.TextField()
    amount_snapshot = models.DecimalField(max_digits=10, decimal_places=2)
    currency_snapshot = models.CharField(max_length=3)
    payment_date_snapshot = models.DateTimeField()
    razorpay_order_id_snapshot = models.CharField(
        max_length=100,
        null=True,
        blank=True,
    )
    razorpay_payment_id_snapshot = models.CharField(
        max_length=100,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            existing_invoice_number = (
                type(self).objects
                .filter(pk=self.pk)
                .values_list("invoice_number", flat=True)
                .first()
            )
            if (
                existing_invoice_number is not None
                and self.invoice_number != existing_invoice_number
            ):
                raise ValidationError(
                    {"invoice_number": "Invoice numbers cannot be changed."}
                )

        super().save(*args, **kwargs)

    def __str__(self):
        return self.invoice_number


class SubscriptionRenewal(models.Model):
    payment = models.OneToOneField(
        Payment,
        on_delete=models.PROTECT,
        related_name="subscription_renewal",
    )
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="renewals",
    )
    period_start = models.DateTimeField(null=True, blank=True)
    period_end = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        period_start__isnull=True,
                        period_end__isnull=True,
                    )
                    | models.Q(
                        period_start__isnull=False,
                        period_end__gt=models.F("period_start"),
                    )
                ),
                name="subscription_renewal_period_valid",
            )
        ]

    def __str__(self):
        return f"Renewal for subscription {self.subscription_id}"


class SubscriptionUpgrade(models.Model):

    class UpgradeStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CAPTURED = "CAPTURED", "Captured"
        APPLIED = "APPLIED", "Applied"
        FAILED = "FAILED", "Failed"
        MANUAL_REVIEW = "MANUAL_REVIEW", "Manual Review"

    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="upgrade_attempts",
    )
    source_plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="source_upgrades",
    )
    target_plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="target_upgrades",
    )
    payment = models.OneToOneField(
        Payment,
        on_delete=models.PROTECT,
        related_name="subscription_upgrade",
    )
    source_subscription_version = models.PositiveIntegerField()
    source_plan_name = models.CharField(max_length=20)
    source_plan_price = models.DecimalField(max_digits=10, decimal_places=2)
    source_plan_currency = models.CharField(max_length=3)
    source_billing_interval = models.CharField(max_length=10)
    source_start_date = models.DateTimeField()
    source_end_date = models.DateTimeField()
    target_plan_name = models.CharField(max_length=20)
    target_plan_price = models.DecimalField(max_digits=10, decimal_places=2)
    target_plan_currency = models.CharField(max_length=3)
    target_billing_interval = models.CharField(max_length=10)
    target_active_job_limit = models.PositiveIntegerField()
    target_monthly_publication_limit = models.PositiveIntegerField()
    target_monthly_ai_credit_allowance = models.PositiveIntegerField()
    unused_value_credit = models.DecimalField(max_digits=10, decimal_places=2)
    upgrade_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=UpgradeStatus.choices,
        default=UpgradeStatus.PENDING,
    )
    recovery_reason = models.TextField(blank=True, default="")
    recovery_attempt_count = models.PositiveSmallIntegerField(default=0)
    last_recovery_attempt_at = models.DateTimeField(null=True, blank=True)
    next_recovery_attempt_at = models.DateTimeField(null=True, blank=True)
    recovery_lease_token = models.UUIDField(null=True, blank=True)
    recovery_lease_expires_at = models.DateTimeField(null=True, blank=True)
    quoted_at = models.DateTimeField()
    captured_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subscription"],
                condition=models.Q(
                    status__in=["PENDING", "CAPTURED", "MANUAL_REVIEW"]
                ),
                name="unique_open_subscription_upgrade",
            ),
            models.CheckConstraint(
                condition=models.Q(unused_value_credit__gte=0),
                name="subscription_upgrade_credit_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(upgrade_amount__gt=0),
                name="subscription_upgrade_amount_positive",
            ),
        ]

    def __str__(self):
        return (
            f"Subscription {self.subscription_id} upgrade "
            f"to {self.target_plan_name} - {self.status}"
        )


class SubscriptionDowngrade(models.Model):

    class DowngradeStatus(models.TextChoices):
        PAYMENT_PENDING = "PAYMENT_PENDING", "Payment Pending"
        CAPTURED = "CAPTURED", "Payment Captured"
        PAYMENT_FAILED = "PAYMENT_FAILED", "Payment Failed"
        MANUAL_REVIEW = "MANUAL_REVIEW", "Manual Review"
        PENDING = "PENDING", "Pending"
        APPLIED = "APPLIED", "Applied"
        CANCELLED = "CANCELLED", "Cancelled"
        INVALIDATED = "INVALIDATED", "Invalidated"

    payment = models.OneToOneField(
        Payment,
        on_delete=models.PROTECT,
        related_name="subscription_downgrade",
        null=True,
        blank=True,
    )
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="downgrade_requests",
    )
    source_plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="source_downgrades",
    )
    target_plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="target_downgrades",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requested_subscription_downgrades",
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cancelled_subscription_downgrades",
    )
    source_subscription_version = models.PositiveIntegerField()
    source_plan_name = models.CharField(max_length=20)
    source_plan_price = models.DecimalField(max_digits=10, decimal_places=2)
    source_plan_currency = models.CharField(max_length=3)
    source_billing_interval = models.CharField(max_length=10)
    target_plan_name = models.CharField(max_length=20)
    target_plan_price = models.DecimalField(max_digits=10, decimal_places=2)
    target_plan_currency = models.CharField(max_length=3)
    target_billing_interval = models.CharField(max_length=10)
    target_active_job_limit = models.PositiveIntegerField()
    target_monthly_publication_limit = models.PositiveIntegerField()
    target_monthly_ai_credit_allowance = models.PositiveIntegerField()
    effective_at = models.DateTimeField()
    applied_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)
    resolution_reason = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=DowngradeStatus.choices,
        default=DowngradeStatus.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subscription"],
                condition=models.Q(
                    status__in=[
                        "PAYMENT_PENDING",
                        "CAPTURED",
                        "PENDING",
                        "MANUAL_REVIEW",
                    ]
                ),
                name="unique_pending_subscription_downgrade",
            ),
            models.CheckConstraint(
                condition=models.Q(effective_at__gt=models.F("created_at")),
                name="subscription_downgrade_effective_after_request",
            ),
        ]

    def __str__(self):
        return (
            f"Subscription {self.subscription_id} downgrade "
            f"to {self.target_plan_name} - {self.status}"
        )


class SubscriptionUpgradeRecovery(models.Model):

    class RecoveryStatus(models.TextChoices):
        OPEN = "OPEN", "Open"
        RESOLVED = "RESOLVED", "Resolved"

    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="upgrade_recoveries",
    )
    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="subscription_upgrade_recoveries",
    )
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="upgrade_recoveries",
        null=True,
        blank=True,
    )
    razorpay_order_id = models.CharField(
        max_length=100,
        null=True,
        blank=True,
    )
    razorpay_payment_id = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
    )
    capture_key = models.CharField(max_length=64, unique=True)
    captured_amount_minor = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )
    captured_currency = models.CharField(max_length=3, blank=True, default="")
    status = models.CharField(
        max_length=10,
        choices=RecoveryStatus.choices,
        default=RecoveryStatus.OPEN,
    )
    recovery_reason = models.TextField()
    resolution_decision = models.CharField(
        max_length=32,
        blank=True,
        default="",
    )
    resolution_reason = models.TextField(blank=True, default="")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="resolved_subscription_upgrade_recoveries",
        null=True,
        blank=True,
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["company", "status"],
                name="subupg_rec_company_status",
            ),
        ]

    def __str__(self):
        return (
            f"Captured payment {self.payment_id} "
            f"requires review ({self.status})"
        )


class PaymentOrderCreationRecovery(models.Model):

    class RecoveryStatus(models.TextChoices):
        OPEN = "OPEN", "Open"
        RESOLVED = "RESOLVED", "Resolved"

    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="order_creation_recoveries",
    )
    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="payment_order_creation_recoveries",
    )
    attempt_id = models.UUIDField(null=True, blank=True)
    status = models.CharField(
        max_length=10,
        choices=RecoveryStatus.choices,
        default=RecoveryStatus.OPEN,
    )
    recovery_reason = models.TextField()
    resolution_decision = models.CharField(
        max_length=32,
        blank=True,
        default="",
    )
    resolution_reason = models.TextField(blank=True, default="")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="resolved_payment_order_creation_recoveries",
        null=True,
        blank=True,
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["payment"],
                condition=models.Q(status="OPEN"),
                name="unique_open_payment_order_recovery",
            ),
        ]
        indexes = [
            models.Index(
                fields=["company", "status"],
                name="payord_rec_company_status",
            ),
        ]

    def __str__(self):
        return (
            f"Payment {self.payment_id} order creation "
            f"requires review ({self.status})"
        )







class AICreditPack(models.Model):

    name = models.CharField(max_length=100, unique=True)

    description = models.CharField(max_length=500, blank=True, default="")

    credits = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0.01)]
    )

    currency = models.CharField(
        max_length=3,
        default="INR"
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(credits__gte=1),
                name="credit_pack_credits_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(price__gt=0),
                name="credit_pack_price_positive"
            ),
        ]

    def __str__(self):
        return f"{self.name} - {self.credits} credits"







class CompanySubscriptionUsage(models.Model):

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="subscription_usages"
    )

    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="usage_records"
    )

    period_start = models.DateTimeField()
    period_end = models.DateTimeField()

    jobs_published = models.PositiveIntegerField(default=0)

    ai_credits_used = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subscription", "period_start", "period_end"],
                name="unique_subscription_usage_period"
            ),
            models.CheckConstraint(
                condition=models.Q(period_end__gt=models.F("period_start")),
                name="usage_period_end_after_start"
            ),
        ]

    def __str__(self):
        return f"{self.company} - Usage - {self.period_start.date()}"






class AICreditWallet(models.Model):

    company = models.OneToOneField(
        Company,
        on_delete=models.PROTECT,
        related_name="ai_credit_wallet"
    )

    monthly_credits_remaining = models.PositiveIntegerField(default=0)

    purchased_credits_remaining = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def total_available_credits(self):
        return (
            self.monthly_credits_remaining
            + self.purchased_credits_remaining
        )

    def __str__(self):
        return f"{self.company} - {self.total_available_credits} credits"







class AICreditTransaction(models.Model):

    class TransactionType(models.TextChoices):
        CREDIT = "CREDIT", "Credit"
        DEBIT = "DEBIT", "Debit"

    class CreditSource(models.TextChoices):
        MONTHLY = "MONTHLY", "Monthly Plan"
        PURCHASED = "PURCHASED", "Purchased"

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="ai_credit_transactions"
    )

    transaction_type = models.CharField(
        max_length=10,
        choices=TransactionType.choices
    )

    credit_source = models.CharField(
        max_length=10,
        choices=CreditSource.choices
    )

    amount = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )

    description = models.CharField(max_length=255, blank=True)

    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="credit_transactions",
        null=True,
        blank=True
    )

    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="credit_transactions",
        null=True,
        blank=True
    )

    idempotency_key = models.CharField(
        max_length=100,
        unique=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return (
            f"{self.company} - {self.transaction_type} "
            f"- {self.amount} credits"
        )





class JobPublication(models.Model):

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="job_publications"
    )

    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.PROTECT,
        related_name="job_publications"
    )

    job = models.ForeignKey(
        Job,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="publication_records"
    )

    job_reference_id = models.PositiveIntegerField(unique=True)

    period_start = models.DateTimeField()
    period_end = models.DateTimeField()

    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(period_end__gt=models.F("period_start")),
                name="job_publication_period_valid"
            )
        ]

        ordering = ["-published_at"]

    def __str__(self):
        return f"{self.company} - Job {self.job_reference_id}"
