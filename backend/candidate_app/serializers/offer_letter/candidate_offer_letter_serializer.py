from rest_framework import serializers

from company_app.models import OfferLetter


class CandidateOfferLetterSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company.company_name")
    job_title = serializers.CharField(source="job.title")
    pdf_available = serializers.SerializerMethodField()

    class Meta:
        model = OfferLetter
        fields = (
            "id",
            "application_id",
            "company_name",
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
            "status",
            "pdf_available",
            "created_at",
            "sent_at",
        )
        read_only_fields = fields

    def get_pdf_available(self, offer):
        return bool(offer.generated_pdf)
