from datetime import timedelta
import smtplib
from unittest.mock import patch

from django.core import mail
from django.core.files.storage import InMemoryStorage
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from candidate_app.models import CandidateProfile, Notification
from candidate_app.repositories.candidate_dashboard.candidate_dashboard_repository import (
    CandidateDashboardRepository,
)
from company_app.models import (
    Company,
    HRInterview,
    Job,
    JobApplication,
    OfferEmailDelivery,
    OfferLetter,
)
from company_app.services.offer_letter.offer_letter_pdf_service import (
    get_offer_pdf_checksum,
    save_offer_pdf,
)
from company_app.tasks import recover_offer_email_deliveries, send_offer_email
from core.storages import OfferLetterCloudinaryStorage
from users.models import User


@override_settings(
    DEFAULT_FROM_EMAIL="offers@example.com",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class OfferLetterAPITests(TestCase):
    def setUp(self):
        storage_patcher = patch.object(
            OfferLetter._meta.get_field("generated_pdf"),
            "storage",
            InMemoryStorage(),
        )
        storage_patcher.start()
        self.addCleanup(storage_patcher.stop)

        self.company_user = User.objects.create_user(
            email="company@example.com",
            password="test-password",
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="Example Company",
            industry="Technology",
            company_size="10-50",
            description="A technology company.",
            contact_person="Hiring Manager",
            contact_phone="123456789",
            country="United States",
            state="California",
            city="San Francisco",
            address="100 Main Street",
            verification_document="company/verification.pdf",
        )
        self.candidate_user = User.objects.create_user(
            email="candidate@example.com",
            password="test-password",
        )
        self.candidate = CandidateProfile.objects.create(
            user=self.candidate_user,
            first_name="Alex",
            last_name="Candidate",
            phone_number="123456789",
            date_of_birth=timezone.localdate() - timedelta(days=9000),
            gender=CandidateProfile.Gender.OTHER,
            location="San Francisco",
        )
        self.job = Job.objects.create(
            company=self.company,
            title="Software Engineer",
            description="Build reliable software.",
            location="San Francisco",
            employment_type=Job.EmploymentType.FULL_TIME,
            position="Engineering",
        )
        self.application = JobApplication.objects.create(
            candidate=self.candidate,
            job=self.job,
            submitted_resume="candidate/resume.pdf",
        )
        self.interview = HRInterview.objects.create(
            application=self.application,
            scheduled_at=timezone.now() - timedelta(days=1),
            duration=30,
            status=HRInterview.InterviewStatus.COMPLETED,
            report_status=HRInterview.ReportStatus.SUBMITTED,
            result=HRInterview.InterviewResult.HIRED,
        )
        self.company_client = APIClient()
        self.company_client.force_authenticate(self.company_user)
        self.candidate_client = APIClient()
        self.candidate_client.force_authenticate(self.candidate_user)
        self.offer_data = {
            "salary_ctc": "125000.00",
            "salary_currency": "USD",
            "employment_type": Job.EmploymentType.FULL_TIME,
            "joining_date": (
                timezone.localdate() + timedelta(days=30)
            ).isoformat(),
            "work_location": "San Francisco",
            "department": "Engineering",
            "probation_period_months": 3,
            "working_hours_per_week": "40.00",
            "offer_expiry_date": (
                timezone.localdate() + timedelta(days=20)
            ).isoformat(),
            "terms_and_conditions": "Standard employment terms.",
            "authorized_signatory_name": "Hiring Manager",
            "authorized_signatory_designation": "VP of Engineering",
            "authorized_signatory_email": "manager@example.com",
        }

    def create_offer(self):
        response = self.company_client.post(
            reverse(
                "company-offer-create",
                args=(self.application.pk,),
            ),
            self.offer_data,
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return OfferLetter.objects.get(pk=response.data["id"])

    def candidate_offer_url(self, route_name, offer):
        return (
            f"{reverse(route_name, args=(offer.pk,))}"
            f"?application_id={offer.application_id}"
        )

    def test_creates_draft_only_for_a_submitted_hired_interview(self):
        offer = self.create_offer()
        list_response = self.company_client.get(
            reverse("company-offer-list")
        )

        self.assertEqual(offer.status, OfferLetter.OfferStatus.DRAFT)
        self.assertEqual(offer.application, self.application)
        self.assertEqual(offer.company, self.company)
        self.assertEqual(offer.candidate, self.candidate)
        self.assertEqual(offer.job, self.job)
        self.assertIsNone(offer.sent_at)
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(len(list_response.data), 1)

    def test_pdf_storage_uses_raw_cloudinary_resource_type(self):
        storage = OfferLetterCloudinaryStorage()
        self.assertEqual(
            storage._get_resource_type("offer-letter.pdf"),
            "raw",
        )

    def test_rejects_rejected_or_unsubmitted_interviews(self):
        self.interview.result = HRInterview.InterviewResult.REJECTED
        self.interview.save(update_fields=("result",))
        response = self.company_client.post(
            reverse("company-offer-create", args=(self.application.pk,)),
            self.offer_data,
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(OfferLetter.objects.count(), 0)

        self.interview.result = HRInterview.InterviewResult.HIRED
        self.interview.report_status = HRInterview.ReportStatus.PENDING
        self.interview.save(update_fields=("result", "report_status"))
        response = self.company_client.post(
            reverse("company-offer-create", args=(self.application.pk,)),
            self.offer_data,
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(OfferLetter.objects.count(), 0)

        self.interview.delete()
        response = self.company_client.post(
            reverse("company-offer-create", args=(self.application.pk,)),
            self.offer_data,
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(OfferLetter.objects.count(), 0)

    def test_rejects_invalid_values_and_duplicate_offer_creation(self):
        invalid_data = dict(self.offer_data, salary_ctc="0")
        response = self.company_client.post(
            reverse("company-offer-create", args=(self.application.pk,)),
            invalid_data,
            format="json",
        )
        self.assertEqual(response.status_code, 400)

        self.create_offer()
        response = self.company_client.post(
            reverse("company-offer-create", args=(self.application.pk,)),
            self.offer_data,
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(OfferLetter.objects.count(), 1)

    def test_company_cannot_create_or_read_another_company_offer(self):
        offer = self.create_offer()
        other_user = User.objects.create_user(
            email="other-company@example.com",
            password="test-password",
        )
        other_company = Company.objects.create(
            user=other_user,
            company_name="Other Company",
            industry="Technology",
            company_size="10-50",
            description="Another company.",
            contact_person="Other Manager",
            contact_phone="987654321",
            country="United States",
            state="California",
            city="San Jose",
            address="200 Main Street",
            verification_document="company/other-verification.pdf",
        )
        client = APIClient()
        client.force_authenticate(other_user)
        detail_response = client.get(
            reverse("company-offer-detail", args=(offer.pk,))
        )
        create_response = client.post(
            reverse(
                "company-offer-create",
                args=(self.application.pk,),
            ),
            self.offer_data,
            format="json",
        )

        self.assertEqual(detail_response.status_code, 404)
        self.assertEqual(create_response.status_code, 404)
        self.assertFalse(OfferLetter.objects.filter(company=other_company).exists())

    def test_draft_is_hidden_from_candidate_endpoints(self):
        offer = self.create_offer()

        list_response = self.candidate_client.get(
            reverse("candidate-offer-list"),
            {"application_id": self.application.pk},
        )
        detail_response = self.candidate_client.get(
            self.candidate_offer_url("candidate-offer-detail", offer)
        )
        pdf_response = self.candidate_client.get(
            self.candidate_offer_url("candidate-offer-pdf", offer)
        )

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.data, [])
        self.assertEqual(detail_response.status_code, 404)
        self.assertEqual(pdf_response.status_code, 404)

    def test_sent_offer_is_hidden_from_a_different_candidate(self):
        offer = self.create_offer()
        send_response = self.company_client.post(
            reverse("company-offer-send", args=(offer.pk,))
        )
        self.assertEqual(send_response.status_code, 202)
        send_offer_email.run(
            OfferEmailDelivery.objects.get(offer=offer).pk
        )

        other_user = User.objects.create_user(
            email="other-candidate@example.com",
            password="test-password",
        )
        other_candidate = CandidateProfile.objects.create(
            user=other_user,
            first_name="Other",
            last_name="Candidate",
            phone_number="111222333",
            date_of_birth=timezone.localdate() - timedelta(days=9000),
            gender=CandidateProfile.Gender.OTHER,
            location="San Francisco",
        )
        self.assertNotEqual(other_candidate, self.candidate)
        client = APIClient()
        client.force_authenticate(other_user)

        detail_response = client.get(
            self.candidate_offer_url("candidate-offer-detail", offer)
        )
        pdf_response = client.get(
            self.candidate_offer_url("candidate-offer-pdf", offer)
        )

        self.assertEqual(detail_response.status_code, 404)
        self.assertEqual(pdf_response.status_code, 404)

    def test_pdf_generation_and_successful_send_make_offer_candidate_visible(self):
        offer = self.create_offer()
        with patch(
            "company_app.services.offer_letter.offer_letter_service.save_offer_pdf",
            wraps=save_offer_pdf,
        ) as pdf_generator:
            pdf_response = self.company_client.post(
                reverse("company-offer-pdf", args=(offer.pk,))
            )
            self.assertEqual(pdf_response.status_code, 200)
            repeated_pdf_response = self.company_client.post(
                reverse("company-offer-pdf", args=(offer.pk,))
            )
            self.assertEqual(repeated_pdf_response.status_code, 200)
            preview_response = self.company_client.get(
                reverse("company-offer-preview", args=(offer.pk,))
            )
            self.assertEqual(preview_response.status_code, 200)
            preview_pdf = b"".join(preview_response.streaming_content)
            self.assertTrue(preview_pdf.startswith(b"%PDF-"))

            offer.refresh_from_db()
            self.assertTrue(offer.generated_pdf_checksum)
            self.assertEqual(
                offer.generated_pdf_checksum,
                get_offer_pdf_checksum(offer),
            )
            with offer.generated_pdf.open("rb") as pdf_file:
                self.assertTrue(pdf_file.read().startswith(b"%PDF-"))

            send_response = self.company_client.post(
                reverse("company-offer-send", args=(offer.pk,))
            )
            self.assertEqual(send_response.status_code, 202)
            send_offer_email.run(
                OfferEmailDelivery.objects.get(offer=offer).pk
            )
            self.assertEqual(pdf_generator.call_count, 1)
        offer.refresh_from_db()

        self.assertEqual(offer.status, OfferLetter.OfferStatus.SENT)
        self.assertIsNotNone(offer.sent_at)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["candidate@example.com"])
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertEqual(mail.outbox[0].attachments[0][1], preview_pdf)
        self.assertEqual(
            Notification.objects.filter(
                user=self.candidate_user,
                notification_type=(
                    Notification.NotificationType.OFFER_LETTER_RECEIVED
                ),
            ).count(),
            1,
        )
        offer_notification = Notification.objects.get(
            user=self.candidate_user,
            notification_type=Notification.NotificationType.OFFER_LETTER_RECEIVED,
        )
        self.assertEqual(
            offer_notification.action_url,
            f"/candidate/applications/{self.application.pk}",
        )

        detail_response = self.candidate_client.get(
            self.candidate_offer_url("candidate-offer-detail", offer)
        )
        list_response = self.candidate_client.get(
            reverse("candidate-offer-list"),
            {"application_id": self.application.pk},
        )
        candidate_pdf_response = self.candidate_client.get(
            self.candidate_offer_url("candidate-offer-pdf", offer)
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(detail_response.data["status"], "SENT")
        self.assertEqual(len(list_response.data), 1)
        self.assertNotIn("candidate_email", detail_response.data)
        self.assertNotIn("authorized_signatory_email", detail_response.data)
        self.assertEqual(candidate_pdf_response.status_code, 200)
        self.assertTrue(
            b"".join(candidate_pdf_response.streaming_content).startswith(b"%PDF-")
        )

    def test_send_generates_pdf_from_latest_saved_draft(self):
        offer = self.create_offer()
        initial_pdf_response = self.company_client.get(
            reverse("company-offer-preview", args=(offer.pk,))
        )
        self.assertEqual(initial_pdf_response.status_code, 200)
        initial_pdf = b"".join(initial_pdf_response.streaming_content)

        send_response = self.company_client.post(
            reverse("company-offer-send", args=(offer.pk,))
        )
        self.assertEqual(send_response.status_code, 202)
        update_response = self.company_client.patch(
            reverse("company-offer-detail", args=(offer.pk,)),
            {"work_location": "Oakland"},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200)

        send_offer_email.run(
            OfferEmailDelivery.objects.get(offer=offer).pk
        )
        offer.refresh_from_db()

        self.assertEqual(offer.status, OfferLetter.OfferStatus.SENT)
        self.assertEqual(
            offer.generated_pdf_checksum,
            get_offer_pdf_checksum(offer),
        )
        self.assertNotEqual(
            mail.outbox[0].attachments[0][1],
            initial_pdf,
        )

    def test_dashboard_offer_count_only_includes_successfully_sent_offers(self):
        self.assertEqual(
            CandidateDashboardRepository.get_offer_count(self.candidate),
            0,
        )

        offer = self.create_offer()
        self.assertEqual(
            CandidateDashboardRepository.get_offer_count(self.candidate),
            0,
        )

        offer.sent_at = timezone.now()
        offer.save(update_fields=("sent_at",))
        self.assertEqual(
            CandidateDashboardRepository.get_offer_count(self.candidate),
            0,
        )

        offer.status = OfferLetter.OfferStatus.SENT
        offer.save(update_fields=("status",))
        self.assertEqual(
            CandidateDashboardRepository.get_offer_count(self.candidate),
            1,
        )

    def test_email_failure_keeps_offer_draft_and_creates_no_notification(self):
        offer = self.create_offer()
        with patch(
            "company_app.tasks."
            "EmailMessage.send",
            side_effect=smtplib.SMTPException("SMTP unavailable"),
        ):
            response = self.company_client.post(
                reverse("company-offer-send", args=(offer.pk,))
            )
            self.assertEqual(response.status_code, 202)
            send_offer_email.run(
                OfferEmailDelivery.objects.get(offer=offer).pk
            )

        offer.refresh_from_db()
        self.assertEqual(offer.status, OfferLetter.OfferStatus.DRAFT)
        self.assertIsNone(offer.sent_at)
        self.assertTrue(offer.generated_pdf)
        self.assertEqual(
            OfferEmailDelivery.objects.get(offer=offer).status,
            OfferEmailDelivery.DeliveryStatus.UNKNOWN,
        )
        self.assertEqual(
            Notification.objects.filter(user=self.candidate_user).count(),
            0,
        )

    def test_duplicate_send_requests_enqueue_only_one_delivery(self):
        offer = self.create_offer()
        first_response = self.company_client.post(
            reverse("company-offer-send", args=(offer.pk,))
        )
        second_response = self.company_client.post(
            reverse("company-offer-send", args=(offer.pk,))
        )

        self.assertEqual(first_response.status_code, 202)
        self.assertEqual(second_response.status_code, 202)
        self.assertEqual(
            first_response.data["delivery_status"],
            second_response.data["delivery_status"],
        )
        offer.refresh_from_db()
        self.assertEqual(offer.status, OfferLetter.OfferStatus.DRAFT)
        self.assertFalse(offer.generated_pdf)
        self.assertEqual(mail.outbox, [])
        send_offer_email.run(
            OfferEmailDelivery.objects.get(offer=offer).pk
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            Notification.objects.filter(user=self.candidate_user).count(),
            1,
        )

    def test_recovery_processes_existing_pending_delivery_once(self):
        offer = self.create_offer()
        pdf_response = self.company_client.post(
            reverse("company-offer-pdf", args=(offer.pk,))
        )
        self.assertEqual(pdf_response.status_code, 200)

        send_response = self.company_client.post(
            reverse("company-offer-send", args=(offer.pk,))
        )
        self.assertEqual(send_response.status_code, 202)
        delivery = OfferEmailDelivery.objects.get(offer=offer)
        original_request_id = delivery.request_id
        self.assertEqual(
            delivery.status,
            OfferEmailDelivery.DeliveryStatus.PENDING,
        )

        with (
            patch(
                "company_app.tasks.send_offer_email.delay",
                side_effect=lambda delivery_id: send_offer_email.run(
                    delivery_id
                ),
            ) as dispatch,
            patch(
                "company_app.services.offer_letter.offer_letter_service.save_offer_pdf",
                wraps=save_offer_pdf,
            ) as pdf_generator,
        ):
            result = recover_offer_email_deliveries.run()

        delivery.refresh_from_db()
        offer.refresh_from_db()
        self.assertEqual(result["pending_dispatched"], 1)
        dispatch.assert_called_once_with(delivery.pk)
        self.assertEqual(
            OfferEmailDelivery.objects.filter(offer=offer).count(),
            1,
        )
        self.assertEqual(delivery.request_id, original_request_id)
        self.assertEqual(
            delivery.status,
            OfferEmailDelivery.DeliveryStatus.DELIVERED,
        )
        self.assertEqual(offer.status, OfferLetter.OfferStatus.SENT)
        self.assertEqual(pdf_generator.call_count, 0)
        self.assertEqual(len(mail.outbox), 1)

    def test_ambiguous_delivery_requires_explicit_retry_confirmation(self):
        offer = self.create_offer()
        send_response = self.company_client.post(
            reverse("company-offer-send", args=(offer.pk,))
        )
        delivery = OfferEmailDelivery.objects.get(offer=offer)
        with patch(
            "company_app.tasks.EmailMessage.send",
            side_effect=smtplib.SMTPException("SMTP unavailable"),
        ):
            send_offer_email.run(delivery.pk)

        rejected_retry = self.company_client.post(
            reverse("company-offer-retry-send", args=(offer.pk,)),
            {},
            format="json",
        )
        self.assertEqual(send_response.status_code, 202)
        self.assertEqual(rejected_retry.status_code, 400)
        self.assertEqual(
            OfferEmailDelivery.objects.get(offer=offer).status,
            OfferEmailDelivery.DeliveryStatus.UNKNOWN,
        )

        confirmed_retry = self.company_client.post(
            reverse("company-offer-retry-send", args=(offer.pk,)),
            {"confirm_ambiguous": True},
            format="json",
        )
        self.assertEqual(confirmed_retry.status_code, 202)
        send_offer_email.run(delivery.pk)
        offer.refresh_from_db()
        self.assertEqual(offer.status, OfferLetter.OfferStatus.SENT)
        self.assertEqual(len(mail.outbox), 1)

    def test_sent_offer_expires_when_its_expiry_date_passes(self):
        offer = self.create_offer()
        offer.status = OfferLetter.OfferStatus.SENT
        offer.sent_at = timezone.now() - timedelta(days=2)
        offer.offer_expiry_date = timezone.localdate() - timedelta(days=1)
        offer.save(update_fields=("status", "sent_at", "offer_expiry_date"))

        response = self.candidate_client.get(
            reverse("candidate-offer-list")
        )

        offer.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["status"], "EXPIRED")
        self.assertEqual(offer.status, OfferLetter.OfferStatus.EXPIRED)

    def test_only_drafts_can_be_updated(self):
        offer = self.create_offer()
        update_response = self.company_client.patch(
            reverse("company-offer-detail", args=(offer.pk,)),
            {"work_location": "Oakland"},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200)
        offer.refresh_from_db()
        self.assertEqual(offer.work_location, "Oakland")
        send_response = self.company_client.post(
            reverse("company-offer-send", args=(offer.pk,))
        )
        self.assertEqual(send_response.status_code, 202)
        send_offer_email.run(
            OfferEmailDelivery.objects.get(offer=offer).pk
        )
        update_response = self.company_client.patch(
            reverse("company-offer-detail", args=(offer.pk,)),
            {"work_location": "San Jose"},
            format="json",
        )
        self.assertEqual(update_response.status_code, 400)
        offer.refresh_from_db()
        self.assertEqual(offer.work_location, "Oakland")

    def test_preview_regenerates_pdf_after_draft_content_changes(self):
        offer = self.create_offer()
        initial_response = self.company_client.get(
            reverse("company-offer-preview", args=(offer.pk,))
        )
        self.assertEqual(initial_response.status_code, 200)
        b"".join(initial_response.streaming_content)
        offer.refresh_from_db()
        original_checksum = offer.generated_pdf_checksum
        cached_response = self.company_client.get(
            reverse("company-offer-preview", args=(offer.pk,)),
            HTTP_IF_NONE_MATCH=f'"{original_checksum}"',
        )
        self.assertEqual(cached_response.status_code, 304)

        updated_fields = {
            "salary_ctc": "190000.00",
            "employment_type": Job.EmploymentType.CONTRACT,
            "joining_date": (
                timezone.localdate() + timedelta(days=45)
            ).isoformat(),
            "work_location": "Oakland",
        }
        update_response = self.company_client.patch(
            reverse("company-offer-detail", args=(offer.pk,)),
            updated_fields,
            format="json",
        )
        self.assertEqual(update_response.status_code, 200, update_response.data)

        with patch(
            "company_app.services.offer_letter.offer_letter_pdf_service.save_offer_pdf",
            wraps=save_offer_pdf,
        ) as pdf_generator:
            preview_response = self.company_client.get(
                reverse("company-offer-preview", args=(offer.pk,))
            )
            self.assertEqual(preview_response.status_code, 200)
            preview_pdf = b"".join(preview_response.streaming_content)
            self.assertTrue(preview_pdf.startswith(b"%PDF-"))
            self.assertEqual(pdf_generator.call_count, 1)

        offer.refresh_from_db()
        self.assertNotEqual(offer.generated_pdf_checksum, original_checksum)
        self.assertEqual(
            offer.generated_pdf_checksum,
            get_offer_pdf_checksum(offer),
        )

        with patch(
            "company_app.services.offer_letter.offer_letter_pdf_service.save_offer_pdf",
            wraps=save_offer_pdf,
        ) as pdf_generator:
            repeated_preview = self.company_client.get(
                reverse("company-offer-preview", args=(offer.pk,))
            )
            self.assertEqual(repeated_preview.status_code, 200)
            self.assertEqual(pdf_generator.call_count, 0)

    def test_preview_regenerates_missing_pdf_even_with_a_cached_etag(self):
        offer = self.create_offer()
        first_response = self.company_client.get(
            reverse("company-offer-preview", args=(offer.pk,))
        )
        self.assertEqual(first_response.status_code, 200)
        b"".join(first_response.streaming_content)
        offer.refresh_from_db()
        checksum = offer.generated_pdf_checksum

        offer.generated_pdf = ""
        offer.save(update_fields=("generated_pdf",))
        response = self.company_client.get(
            reverse("company-offer-preview", args=(offer.pk,)),
            HTTP_IF_NONE_MATCH=f'"{checksum}"',
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
        offer.refresh_from_db()
        self.assertTrue(offer.generated_pdf)
        self.assertEqual(offer.generated_pdf_checksum, checksum)

    def test_pdf_generation_failure_does_not_send_offer(self):
        offer = self.create_offer()
        with patch(
            "company_app.services.offer_letter.offer_letter_pdf_service.save_offer_pdf",
            side_effect=RuntimeError("PDF generation failed"),
        ):
            response = self.company_client.post(
                reverse("company-offer-send", args=(offer.pk,))
            )
            self.assertEqual(response.status_code, 202)
            send_offer_email.run(
                OfferEmailDelivery.objects.get(offer=offer).pk
            )

        offer.refresh_from_db()
        self.assertEqual(offer.status, OfferLetter.OfferStatus.DRAFT)
        self.assertIsNone(offer.sent_at)
        self.assertEqual(mail.outbox, [])
        self.assertFalse(Notification.objects.filter(user=self.candidate_user).exists())
        self.assertEqual(
            OfferEmailDelivery.objects.get(offer=offer).status,
            OfferEmailDelivery.DeliveryStatus.FAILED,
        )
