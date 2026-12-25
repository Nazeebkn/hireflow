import json
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import Mock, patch

from django.db.models.fields.files import FieldFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from candidate_app.models import (
    AIInterviewAnswer,
    AIInterviewQuestion,
    CandidateProfile,
)
from candidate_app.repositories.ai.ai_interview_answer_repository import (
    AIInterviewAnswerRepository,
)
from candidate_app.services.ai.ai_interview_service import AIInterviewService
from candidate_app.services.ai.ai_interview_task import (
    generate_ai_interview_questions,
    process_coding_answer,
    process_voice_answer,
)
from candidate_app.services.ai.resume_screening_service import (
    ResumeScreeningService,
)
from candidate_app.services.ai.resume_screening_task import (
    run_resume_screening,
)
from company_app.models import (
    AIInterview,
    Company,
    Job,
    JobApplication,
)
from subscription_app.models import (
    AICreditTransaction,
    AICreditWallet,
    CompanySubscriptionUsage,
    Subscription,
    SubscriptionPlan,
)
from users.models import User


class AICreditEndToEndTests(TestCase):
    def setUp(self):
        self.company_user = User.objects.create_user(
            email="ai-credit-e2e-company@example.com",
            role=User.UserRole.COMPANY,
        )
        self.company = Company.objects.create(
            user=self.company_user,
            company_name="AI Credit E2E Company",
            industry="Technology",
            company_size="1-10",
            description="End-to-end AI credit tests",
            contact_person="Hiring Manager",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="1 Test Street",
            verification_document="company/verification.pdf",
        )
        self.plan = SubscriptionPlan.objects.create(
            name=SubscriptionPlan.PlanType.GROWTH,
            price="100.00",
            active_job_limit=25,
            monthly_publication_limit=50,
            monthly_ai_credit_allowance=150,
        )
        now = timezone.now()
        self.subscription = Subscription.objects.create(
            company=self.company,
            plan=self.plan,
            plan_name=self.plan.name,
            plan_price=self.plan.price,
            plan_currency=self.plan.currency,
            billing_interval=self.plan.billing_interval,
            active_job_limit=self.plan.active_job_limit,
            monthly_publication_limit=self.plan.monthly_publication_limit,
            monthly_ai_credit_allowance=150,
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=now - timedelta(days=1),
            end_date=now + timedelta(days=29),
        )
        CompanySubscriptionUsage.objects.create(
            company=self.company,
            subscription=self.subscription,
            period_start=self.subscription.start_date,
            period_end=self.subscription.end_date,
        )
        self.wallet = AICreditWallet.objects.create(
            company=self.company,
            monthly_credits_remaining=150,
        )
        AICreditTransaction.objects.create(
            company=self.company,
            subscription=self.subscription,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=150,
            description="Growth plan allowance",
            idempotency_key="ai-e2e-initial-growth-allowance",
        )
        self.candidate, self.application = self.create_application(
            "ai-credit-e2e-candidate@example.com",
            "Candidate",
        )
        self.interview = AIInterview.objects.create(
            application=self.application,
            scheduled_at=now + timedelta(days=1),
            duration=30,
            status=AIInterview.InterviewStatus.SCHEDULED,
        )

    def create_application(self, email, first_name):
        candidate_user = User.objects.create_user(
            email=email,
            role=User.UserRole.CANDIDATE,
        )
        candidate = CandidateProfile.objects.create(
            user=candidate_user,
            first_name=first_name,
            last_name="Candidate",
            phone_number="1234567890",
            date_of_birth=date(1995, 1, 1),
            gender=CandidateProfile.Gender.OTHER,
            location="Test City",
        )
        job = Job.objects.create(
            company=self.company,
            title="Software Engineer",
            description="AI credit integration test job",
            location="Test City",
            employment_type=Job.EmploymentType.FULL_TIME,
            skills="Python",
        )
        application = JobApplication.objects.create(
            candidate=candidate,
            job=job,
            submitted_resume="resumes/test-candidate.pdf",
            status=JobApplication.ApplicationStatus.SHORTLISTED,
        )
        return candidate, application

    @staticmethod
    def generated_questions():
        return json.dumps(
            {
                "questions": [
                    {
                        "question_text": f"Theory question {index}",
                        "question_type": "THEORY",
                        "difficulty": "EASY",
                        "skill": "Python",
                        "programming_language": None,
                        "starter_code": None,
                        "test_cases": [],
                    }
                    for index in range(1, 4)
                ]
                + [
                    {
                        "question_text": "Return the input value.",
                        "question_type": "CODING",
                        "difficulty": "EASY",
                        "skill": "Python",
                        "programming_language": "Python",
                        "starter_code": "",
                        "test_cases": [
                            {
                                "input": "1",
                                "expected_output": "1",
                            }
                        ],
                    }
                ]
            }
        )

    @override_settings(
        CELERY_TASK_ALWAYS_EAGER=True,
        CELERY_TASK_EAGER_PROPAGATES=True,
    )
    def test_candidate_ai_flow_charges_ten_credits_once_and_refreshes_api(self):
        screening_response = Mock()
        screening_response.output_text = json.dumps(
            {
                "overall_score": 40,
                "skills_score": 40,
                "experience_score": 40,
                "education_score": 40,
                "recommendation": "REJECTED",
                "summary": "Screening complete",
                "strengths": [],
                "gaps": [],
            }
        )
        screening_client = Mock()
        screening_client.interactions.create.return_value = (
            screening_response
        )
        with (
            patch.object(
                ResumeScreeningService,
                "get_client",
                return_value=screening_client,
            ),
            patch.object(
                FieldFile,
                "open",
                side_effect=lambda *args, **kwargs: BytesIO(b"resume"),
            ),
            patch(
                "candidate_app.services.ai.resume_screening_service."
                "NotificationService.create_notification",
            ),
        ):
            run_resume_screening(self.application.pk)
            run_resume_screening(self.application.pk)

        resume_debits = AICreditTransaction.objects.filter(
            transaction_type=AICreditTransaction.TransactionType.DEBIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
        )
        self.assertEqual(resume_debits.count(), 1)
        self.assertEqual(resume_debits.get().amount, 2)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 148)

        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "GeminiService.generate_text",
                return_value=self.generated_questions(),
            ) as generate_text,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertTrue(
                AIInterviewService.enqueue_question_generation(
                    self.interview
                )
            )
        self.assertEqual(
            generate_ai_interview_questions.apply_async(
                args=(self.interview.pk,)
            ).get(),
            4,
        )

        generate_text.assert_called_once()
        self.assertEqual(
            AIInterviewQuestion.objects.filter(
                interview=self.interview
            ).count(),
            4,
        )
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 143)

        self.interview.refresh_from_db()
        self.interview.status = AIInterview.InterviewStatus.IN_PROGRESS
        self.interview.save(update_fields=["status"])
        theory_questions = AIInterviewQuestion.objects.filter(
            interview=self.interview,
            question_type=AIInterviewQuestion.QuestionType.THEORY,
        )
        for question in theory_questions:
            def save_audio_stub(answer, audio_recording):
                answer.submitted_at = timezone.now()
                answer.save(
                    update_fields=["submitted_at", "updated_at"]
                )
                return answer

            with (
                patch.object(
                    AIInterviewAnswerRepository,
                    "update_voice_answer",
                    side_effect=save_audio_stub,
                ),
                patch(
                    "candidate_app.services.ai.ai_interview_task."
                    "SpeechToTextService.transcribe_audio",
                    return_value="Candidate answer",
                ),
                patch(
                    "candidate_app.services.ai.ai_interview_service."
                    "GeminiService.generate_text",
                    return_value=json.dumps(
                        {
                            "score": 85,
                            "feedback": "Correct and clear.",
                        }
                    ),
                ) as evaluate_answer,
            ):
                answer = AIInterviewService.submit_voice_answer(
                    question=question,
                    audio_recording=Mock(),
                    answer_text="Candidate answer",
                )
                process_voice_answer.apply_async(
                    args=(answer.pk,)
                ).get()
                evaluate_answer.assert_called_once()

        coding_question = AIInterviewQuestion.objects.get(
            interview=self.interview,
            question_type=AIInterviewQuestion.QuestionType.CODING,
        )
        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "execute_test_cases",
                return_value=[{"passed": True}],
            ),
            patch.object(process_coding_answer, "delay"),
        ):
            AIInterviewService.submit_coding_answer(
                coding_question,
                "def solution(value): return value",
            )

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 140)
        debit_total = sum(
            AICreditTransaction.objects.filter(
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
                credit_source=AICreditTransaction.CreditSource.MONTHLY,
            ).values_list("amount", flat=True)
        )
        self.assertEqual(debit_total, 10)

        with (
            patch.object(
                AIInterviewService,
                "generate_interview_report",
                return_value=Mock(id=1, overall_score=90),
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "NotificationService.create_notification",
            ),
        ):
            completed_interview, _ = AIInterviewService.complete_interview(
                self.interview
            )
            AIInterviewService.complete_interview(completed_interview)

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 140)

        client = APIClient()
        client.force_authenticate(self.company_user)
        response = client.get(reverse("company-active-subscription"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["usage"]["monthly_ai_credits_used"],
            10,
        )
        self.assertEqual(
            response.data["monthly_ai_credit_allowance"],
            150,
        )
        self.assertEqual(
            response.data["usage"]["monthly_ai_credits_remaining"],
            140,
        )

    def test_two_candidates_share_only_their_company_credit_balance(self):
        second_candidate, second_application = self.create_application(
            "ai-credit-e2e-second-candidate@example.com",
            "Second",
        )
        del second_candidate
        screening_response = Mock()
        screening_response.output_text = json.dumps(
            {
                "overall_score": 40,
                "skills_score": 40,
                "experience_score": 40,
                "education_score": 40,
                "recommendation": "REJECTED",
                "summary": "Screening complete",
                "strengths": [],
                "gaps": [],
            }
        )
        screening_client = Mock()
        screening_client.interactions.create.return_value = (
            screening_response
        )
        with (
            patch.object(
                ResumeScreeningService,
                "get_client",
                return_value=screening_client,
            ),
            patch.object(
                FieldFile,
                "open",
                side_effect=lambda *args, **kwargs: BytesIO(b"resume"),
            ),
            patch(
                "candidate_app.services.ai.resume_screening_service."
                "NotificationService.create_notification",
            ),
        ):
            ResumeScreeningService.screen_resume(self.application)
            ResumeScreeningService.screen_resume(second_application)

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 146)

        other_user = User.objects.create_user(
            email="ai-credit-e2e-other-company@example.com",
            role=User.UserRole.COMPANY,
        )
        other_company = Company.objects.create(
            user=other_user,
            company_name="Other AI Credit E2E Company",
            industry="Technology",
            company_size="1-10",
            description="Company isolation test",
            contact_person="Hiring Manager",
            contact_phone="1234567890",
            country="Test Country",
            state="Test State",
            city="Test City",
            address="2 Test Street",
            verification_document="company/verification.pdf",
        )
        other_subscription = Subscription.objects.create(
            company=other_company,
            plan=self.plan,
            plan_name=self.plan.name,
            plan_price=self.plan.price,
            plan_currency=self.plan.currency,
            billing_interval=self.plan.billing_interval,
            active_job_limit=self.plan.active_job_limit,
            monthly_publication_limit=self.plan.monthly_publication_limit,
            monthly_ai_credit_allowance=150,
            status=Subscription.SubscriptionStatus.ACTIVE,
            start_date=self.subscription.start_date,
            end_date=self.subscription.end_date,
        )
        other_wallet = AICreditWallet.objects.create(
            company=other_company,
            monthly_credits_remaining=150,
        )
        AICreditTransaction.objects.create(
            company=other_company,
            subscription=other_subscription,
            transaction_type=AICreditTransaction.TransactionType.CREDIT,
            credit_source=AICreditTransaction.CreditSource.MONTHLY,
            amount=150,
            description="Other company plan allowance",
            idempotency_key="ai-e2e-other-company-allowance",
        )
        other_job = Job.objects.create(
            company=other_company,
            title="Other company job",
            description="Company isolation test job",
            location="Test City",
            employment_type=Job.EmploymentType.FULL_TIME,
        )
        other_application = JobApplication.objects.create(
            candidate=self.candidate,
            job=other_job,
            submitted_resume="resumes/other-company-candidate.pdf",
        )
        with (
            patch.object(
                ResumeScreeningService,
                "get_client",
                return_value=screening_client,
            ),
            patch.object(
                FieldFile,
                "open",
                side_effect=lambda *args, **kwargs: BytesIO(b"resume"),
            ),
            patch(
                "candidate_app.services.ai.resume_screening_service."
                "NotificationService.create_notification",
            ),
        ):
            ResumeScreeningService.screen_resume(other_application)

        self.wallet.refresh_from_db()
        other_wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 146)
        self.assertEqual(other_wallet.monthly_credits_remaining, 148)

    def test_failed_resume_generation_and_theory_evaluation_are_not_charged(
        self,
    ):
        with (
            patch.object(
                ResumeScreeningService,
                "get_client",
                side_effect=RuntimeError("resume provider failed"),
            ),
            patch.object(
                FieldFile,
                "open",
                return_value=BytesIO(b"resume"),
            ),
            patch(
                "candidate_app.services.ai.resume_screening_service."
                "NotificationService.create_notification",
            ),
        ):
            run_resume_screening(self.application.pk)

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 150)
        self.assertFalse(
            AICreditTransaction.objects.filter(
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
            ).exists()
        )

        with patch(
            "candidate_app.services.ai.ai_interview_service."
            "GeminiService.generate_text",
            side_effect=RuntimeError("question provider failed"),
        ):
            with self.assertRaises(RuntimeError):
                AIInterviewService.generate_questions(self.interview)

        question = AIInterviewQuestion.objects.create(
            interview=self.interview,
            question_text="Theory question",
            question_type=AIInterviewQuestion.QuestionType.THEORY,
            question_order=1,
        )
        answer = AIInterviewAnswer.objects.create(
            question=question,
            answer_text="Candidate answer",
            submitted_at=timezone.now(),
        )
        with patch(
            "candidate_app.services.ai.ai_interview_service."
            "GeminiService.generate_text",
            side_effect=RuntimeError("evaluation provider failed"),
        ):
            with self.assertRaises(RuntimeError):
                AIInterviewService.evaluate_theory_answer(
                    question,
                    answer,
                )

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.monthly_credits_remaining, 150)
        self.assertFalse(
            AICreditTransaction.objects.filter(
                transaction_type=AICreditTransaction.TransactionType.DEBIT,
            ).exists()
        )
