from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from subscription_app.models import (
    AICreditPack,
    PaymentOrderCreationRecovery,
    SubscriptionUpgradeRecovery,
)
from subscription_app.services.subscription.subscription_upgrade_service import (
    SubscriptionUpgradeService,
)


class CaptureRecoveryResolutionForm(forms.Form):
    decision = forms.ChoiceField(
        choices=(
            ("KEEP_BLOCKED", "Resolve investigation; keep checkout blocked"),
        ),
        help_text=(
            "Checkout remains blocked. Releasing it requires a separate "
            "verified resolution for every captured payment and its upgrade."
        ),
    )
    resolution_reason = forms.CharField(
        min_length=10,
        widget=forms.Textarea(attrs={"rows": 5}),
        help_text="Record the evidence reviewed and the support decision.",
    )


class OrderRecoveryResolutionForm(forms.Form):
    decision = forms.ChoiceField(
        choices=(
            ("NO_ORDER_CONFIRMED", "Support confirmed no order exists"),
            ("ORDER_CONFIRMED", "Confirm the validated order shown below"),
        ),
    )
    provider_order_id = forms.CharField(
        required=False,
        max_length=100,
        help_text=(
            "Required for ORDER_CONFIRMED; must match the order already "
            "persisted after receipt validation."
        ),
    )
    resolution_reason = forms.CharField(
        min_length=10,
        widget=forms.Textarea(attrs={"rows": 5}),
        help_text=(
            "Record the provider investigation, the order identity if "
            "confirmed, and the support decision."
        ),
    )


class RecoveryAdminMixin:
    resolution_form_class = None
    resolution_title = "Resolve payment recovery"

    def get_urls(self):
        opts = self.model._meta
        custom_urls = [
            path(
                "<path:object_id>/resolve/",
                self.admin_site.admin_view(self.resolve_recovery_view),
                name=f"{opts.app_label}_{opts.model_name}_resolve",
            ),
        ]
        return custom_urls + super().get_urls()

    def resolution_link(self, obj):
        url = reverse(
            f"admin:{self.model._meta.app_label}_"
            f"{self.model._meta.model_name}_resolve",
            args=(obj.pk,),
        )
        return format_html('<a href="{}">Review / resolve</a>', url)

    resolution_link.short_description = "Support resolution"

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def resolve_recovery_view(self, request, object_id):
        obj = self.get_object(request, object_id)
        if obj is None:
            raise Http404
        if (
            not request.user.is_staff
            or not self.has_change_permission(request, obj)
        ):
            raise PermissionDenied

        form = self.resolution_form_class(
            request.POST or None,
        )
        if request.method == "POST" and form.is_valid():
            try:
                if isinstance(obj, SubscriptionUpgradeRecovery):
                    SubscriptionUpgradeService.resolve_capture_recovery(
                        recovery_id=obj.pk,
                        actor=request.user,
                        decision=form.cleaned_data["decision"],
                        resolution_reason=form.cleaned_data[
                            "resolution_reason"
                        ],
                    )
                else:
                    SubscriptionUpgradeService.resolve_order_creation_recovery(
                        recovery_id=obj.pk,
                        actor=request.user,
                        decision=form.cleaned_data["decision"],
                        resolution_reason=form.cleaned_data[
                            "resolution_reason"
                        ],
                        provider_order_id=form.cleaned_data[
                            "provider_order_id"
                        ],
                    )
            except ValidationError as error:
                form.add_error(None, error)
            else:
                self.log_change(
                    request,
                    obj,
                    (
                        f"Support resolution "
                        f"{form.cleaned_data['decision']} recorded. "
                        f"Reason: {form.cleaned_data['resolution_reason']}"
                    ),
                )
                self.message_user(
                    request,
                    "The support resolution was recorded.",
                    messages.SUCCESS,
                )
                return redirect(
                    reverse(
                        f"admin:{self.model._meta.app_label}_"
                        f"{self.model._meta.model_name}_change",
                        args=(obj.pk,),
                    )
                )

        context = {
            **self.admin_site.each_context(request),
            "title": self.resolution_title,
            "original": obj,
            "opts": self.model._meta,
            "form": form,
            "media": form.media,
            "change_url": reverse(
                f"admin:{self.model._meta.app_label}_"
                f"{self.model._meta.model_name}_change",
                args=(obj.pk,),
            ),
        }
        return TemplateResponse(
            request,
            "admin/subscription_app/recovery_resolution.html",
            context,
        )


@admin.register(SubscriptionUpgradeRecovery)
class SubscriptionUpgradeRecoveryAdmin(RecoveryAdminMixin, admin.ModelAdmin):
    resolution_form_class = CaptureRecoveryResolutionForm
    list_display = (
        "id",
        "company",
        "payment",
        "razorpay_order_id",
        "razorpay_payment_id",
        "status",
        "created_at",
        "resolution_link",
    )
    list_filter = ("status", "created_at")
    search_fields = (
        "company__company_name",
        "payment__id",
        "razorpay_order_id",
        "razorpay_payment_id",
        "capture_key",
    )
    readonly_fields = (
        "payment",
        "company",
        "subscription",
        "razorpay_order_id",
        "razorpay_payment_id",
        "capture_key",
        "status",
        "captured_amount_minor",
        "captured_currency",
        "recovery_reason",
        "resolution_decision",
        "resolution_reason",
        "resolved_by",
        "resolved_at",
        "created_at",
        "updated_at",
        "resolution_link",
    )


@admin.register(PaymentOrderCreationRecovery)
class PaymentOrderCreationRecoveryAdmin(RecoveryAdminMixin, admin.ModelAdmin):
    resolution_form_class = OrderRecoveryResolutionForm
    resolution_title = "Resolve ambiguous payment order attempt"
    list_display = (
        "id",
        "company",
        "payment",
        "provider_order_id",
        "attempt_id",
        "status",
        "created_at",
        "resolution_link",
    )
    list_filter = ("status", "created_at")
    search_fields = ("company__company_name", "payment__id", "attempt_id")

    @admin.display(description="Stored Razorpay order ID")
    def provider_order_id(self, obj):
        return obj.payment.razorpay_order_id or ""

    readonly_fields = (
        "payment",
        "company",
        "provider_order_id",
        "attempt_id",
        "status",
        "recovery_reason",
        "resolution_decision",
        "resolution_reason",
        "resolved_by",
        "resolved_at",
        "created_at",
        "updated_at",
        "resolution_link",
    )


@admin.register(AICreditPack)
class AICreditPackAdmin(admin.ModelAdmin):
    list_display = ("name", "credits", "price", "currency", "is_active")
    list_editable = ("price", "currency", "is_active")
    readonly_fields = ("name", "credits")
    fields = ("name", "credits", "price", "currency", "is_active")
    ordering = ("credits",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
