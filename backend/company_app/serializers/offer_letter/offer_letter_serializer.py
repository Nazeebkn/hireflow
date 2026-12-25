from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from company_app.models import OfferLetter


class OfferLetterWriteSerializer(serializers.ModelSerializer):
    salary_ctc = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    salary_currency = serializers.RegexField(r"^[A-Z]{3}$")
    working_hours_per_week = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.01"),
        max_value=Decimal("168"),
    )

    class Meta:
        model = OfferLetter
        fields = (
            "salary_ctc",
            "salary_currency",
            "employment_type",
            "joining_date",
            "work_location",
            "department",
            "probation_period_months",
            "working_hours_per_week",
            "offer_expiry_date",
            "terms_and_conditions",
            "authorized_signatory_name",
            "authorized_signatory_designation",
            "authorized_signatory_email",
        )

    def validate(self, attrs):
        merged = {}
        if self.instance is not None:
            merged.update({
                field: getattr(self.instance, field)
                for field in self.Meta.fields
            })
        merged.update(attrs)

        today = timezone.localdate()
        if merged["joining_date"] < today:
            raise serializers.ValidationError({
                "joining_date": "Joining date cannot be in the past."
            })
        if merged["offer_expiry_date"] <= today:
            raise serializers.ValidationError({
                "offer_expiry_date": "Offer expiry date must be in the future."
            })
        if not merged["terms_and_conditions"].strip():
            raise serializers.ValidationError({
                "terms_and_conditions": "Terms and conditions are required."
            })
        if not merged["authorized_signatory_name"].strip():
            raise serializers.ValidationError({
                "authorized_signatory_name": "A signatory name is required."
            })
        if not merged["authorized_signatory_designation"].strip():
            raise serializers.ValidationError({
                "authorized_signatory_designation": (
                    "A signatory designation is required."
                )
            })
        return merged


class CompanyOfferLetterSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company.company_name")
    candidate_name = serializers.SerializerMethodField()
    candidate_email = serializers.EmailField(source="candidate.user.email")
    job_title = serializers.CharField(source="job.title")
    pdf_available = serializers.SerializerMethodField()
    delivery_status = serializers.SerializerMethodField()
    delivery_failure_message = serializers.SerializerMethodField()

    class Meta:
        model = OfferLetter
        fields = (
            "id",
            "application_id",
            "company_name",
            "candidate_name",
            "candidate_email",
            "job_title",
            "salary_ctc",
            "salary_currency",
            "employment_type",
            "joining_date",
            "work_location",
            "department",
            "probation_period_months",
            "working_hours_per_week",
            "offer_expiry_date",
            "terms_and_conditions",
            "authorized_signatory_name",
            "authorized_signatory_designation",
            "authorized_signatory_email",
            "status",
            "pdf_available",
            "delivery_status",
            "delivery_failure_message",
            "created_at",
            "updated_at",
            "sent_at",
        )
        read_only_fields = fields

    def get_candidate_name(self, offer):
        return f"{offer.candidate.first_name} {offer.candidate.last_name}".strip()

    def get_pdf_available(self, offer):
        return bool(offer.generated_pdf)

    def get_delivery_status(self, offer):
        delivery = getattr(offer, "email_delivery", None)
        return delivery.status if delivery else None

    def get_delivery_failure_message(self, offer):
        delivery = getattr(offer, "email_delivery", None)
        return delivery.failure_message if delivery else ""
