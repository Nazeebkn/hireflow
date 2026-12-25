
import json
from contextlib import nullcontext
from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from candidate_app.repositories.ai.ai_interview_question_repository import (
    AIInterviewQuestionRepository,
)
from candidate_app.services.ai.ai_interview_service import (
    AIInterviewService,
)
from candidate_app.services.ai.ai_interview_task import (
    QUESTION_GENERATION_MAX_RETRIES,
    generate_ai_interview_questions,
)
from company_app.models import AIInterview


class AIInterviewQuestionGenerationTests(SimpleTestCase):
    def setUp(self):
        self.interview = Mock()
        self.interview.pk = 29
        self.interview.InterviewStatus = AIInterview.InterviewStatus
        self.interview.status = AIInterview.InterviewStatus.SCHEDULED
        self.interview.scheduled_at = timezone.now()
        self.interview.question_generation_status = (
            AIInterview.QuestionGenerationStatus.FAILED
        )
        self.interview.question_generation_updated_at = timezone.now()

    def test_failed_generation_can_be_queued_again(self):
        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterview.objects.select_for_update"
            ) as select_for_update,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewQuestionRepository.get_question_count",
                return_value=0,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.atomic"
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.on_commit"
            ) as on_commit,
        ):
            select_for_update.return_value.get.return_value = self.interview

            queued = AIInterviewService.enqueue_question_generation(
                self.interview
            )

        self.assertTrue(queued)
        self.assertEqual(
            self.interview.question_generation_status,
            AIInterview.QuestionGenerationStatus.QUEUED,
        )
        on_commit.assert_called_once()

    def test_pending_generation_transitions_to_queued(self):
        self.interview.question_generation_status = (
            AIInterview.QuestionGenerationStatus.PENDING
        )

        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterview.objects.select_for_update"
            ) as select_for_update,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewQuestionRepository.get_question_count",
                return_value=0,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.atomic"
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.on_commit"
            ) as on_commit,
        ):
            select_for_update.return_value.get.return_value = self.interview

            queued = AIInterviewService.enqueue_question_generation(
                self.interview
            )

        self.assertTrue(queued)
        self.assertEqual(
            self.interview.question_generation_status,
            AIInterview.QuestionGenerationStatus.QUEUED,
        )
        on_commit.assert_called_once()
        with patch(
            "candidate_app.services.ai.ai_interview_task."
            "generate_ai_interview_questions.apply_async",
            return_value=Mock(id="celery-task-id"),
        ) as apply_async:
            on_commit.call_args.args[0]()

        apply_async.assert_called_once_with(
            args=(self.interview.pk,),
            retry=True,
            retry_policy={
                "max_retries": 3,
                "interval_start": 0,
                "interval_step": 0.2,
                "interval_max": 1,
            },
        )

    def test_recent_queued_generation_is_not_enqueued_twice(self):
        self.interview.question_generation_status = (
            AIInterview.QuestionGenerationStatus.QUEUED
        )
        self.interview.question_generation_updated_at = timezone.now()

        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterview.objects.select_for_update"
            ) as select_for_update,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewQuestionRepository.get_question_count",
                return_value=0,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.atomic"
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.on_commit"
            ) as on_commit,
        ):
            select_for_update.return_value.get.return_value = self.interview

            queued = AIInterviewService.enqueue_question_generation(
                self.interview
            )

        self.assertFalse(queued)
        on_commit.assert_not_called()
        self.interview.save.assert_not_called()

    def test_stale_running_generation_can_be_requeued(self):
        self.interview.question_generation_status = (
            AIInterview.QuestionGenerationStatus.RUNNING
        )
        self.interview.question_generation_updated_at = (
            timezone.now() - timedelta(minutes=6)
        )

        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterview.objects.select_for_update"
            ) as select_for_update,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewQuestionRepository.get_question_count",
                return_value=0,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.atomic"
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.on_commit"
            ) as on_commit,
        ):
            select_for_update.return_value.get.return_value = self.interview

            queued = AIInterviewService.enqueue_question_generation(
                self.interview
            )

        self.assertTrue(queued)
        self.assertEqual(
            self.interview.question_generation_status,
            AIInterview.QuestionGenerationStatus.QUEUED,
        )
        on_commit.assert_called_once()

    def test_start_requeues_missing_questions_without_changing_validation(self):
        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewQuestionRepository.get_question_count",
                return_value=0,
            ),
            patch.object(
                AIInterviewService,
                "enqueue_question_generation",
            ) as enqueue,
        ):
            with self.assertRaises(ValidationError) as error:
                AIInterviewService.start_interview(self.interview)

        self.assertIn(
            "Interview questions are still being prepared",
            str(error.exception.detail),
        )
        enqueue.assert_called_once_with(self.interview)

    def test_expired_interview_is_marked_missed_before_question_check(self):
        self.interview.scheduled_at = timezone.now() - timedelta(minutes=6)

        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewQuestionRepository.get_question_count",
                return_value=0,
            ) as question_count,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewRepository.update_status"
            ) as update_status,
            patch.object(
                AIInterviewService,
                "enqueue_question_generation",
            ) as enqueue,
        ):
            with self.assertRaises(ValidationError) as error:
                AIInterviewService.start_interview(self.interview)

        self.assertIn(
            "interview start time has expired",
            str(error.exception.detail).lower(),
        )
        update_status.assert_called_once_with(
            interview=self.interview,
            status=AIInterview.InterviewStatus.MISSED,
        )
        question_count.assert_not_called()
        enqueue.assert_not_called()

    def test_invalid_status_is_rejected_before_question_check(self):
        self.interview.status = AIInterview.InterviewStatus.COMPLETED

        with (
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterviewQuestionRepository.get_question_count"
            ) as question_count,
            patch.object(
                AIInterviewService,
                "enqueue_question_generation",
            ) as enqueue,
        ):
            with self.assertRaises(ValidationError) as error:
                AIInterviewService.start_interview(self.interview)

        self.assertIn(
            "cannot be started",
            str(error.exception.detail).lower(),
        )
        question_count.assert_not_called()
        enqueue.assert_not_called()

    def test_task_marks_successful_generation_completed(self):
        interview = Mock()
        interview.question_generation_status = (
            AIInterview.QuestionGenerationStatus.PENDING
        )
        interview.question_generation_updated_at = None

        with (
            patch(
                "candidate_app.services.ai.ai_interview_task."
                "AIInterview.objects.select_for_update"
            ) as select_for_update,
            patch(
                "candidate_app.services.ai.ai_interview_task."
                "AIInterviewQuestionRepository.get_question_count",
                side_effect=[0, 1],
            ),
            patch(
                "candidate_app.services.ai.ai_interview_task."
                "transaction.atomic"
            ),
            patch.object(
                AIInterviewService,
                "generate_questions",
            ) as generate_questions,
        ):
            select_for_update.return_value.get.return_value = interview

            result = generate_ai_interview_questions.run(29)

        self.assertEqual(result, 1)
        generate_questions.assert_called_once_with(interview)
        self.assertEqual(
            interview.question_generation_status,
            AIInterview.QuestionGenerationStatus.COMPLETED,
        )

    def test_task_failure_returns_to_queued_for_celery_retry(self):
        interview = Mock()
        interview.question_generation_status = (
            AIInterview.QuestionGenerationStatus.PENDING
        )
        interview.question_generation_updated_at = None
        filter_result = Mock()

        with (
            patch(
                "candidate_app.services.ai.ai_interview_task."
                "AIInterview.objects.select_for_update"
            ) as select_for_update,
            patch(
                "candidate_app.services.ai.ai_interview_task."
                "AIInterview.objects.filter",
                return_value=filter_result,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_task."
                "AIInterviewQuestionRepository.get_question_count",
                return_value=0,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_task."
                "transaction.atomic"
            ),
            patch.object(
                AIInterviewService,
                "generate_questions",
                side_effect=RuntimeError("Gemini failed"),
            ),
        ):
            select_for_update.return_value.get.return_value = interview

            with self.assertRaises(RuntimeError):
                generate_ai_interview_questions.run(29)

        filter_result.update.assert_called_once()
        self.assertEqual(
            filter_result.update.call_args.kwargs[
                "question_generation_status"
            ],
            AIInterview.QuestionGenerationStatus.QUEUED,
        )

    def test_final_task_failure_transitions_to_failed(self):
        interview = Mock()
        interview.question_generation_status = (
            AIInterview.QuestionGenerationStatus.PENDING
        )
        interview.question_generation_updated_at = None
        filter_result = Mock()
        generate_ai_interview_questions.push_request(
            retries=QUESTION_GENERATION_MAX_RETRIES
        )

        try:
            with (
                patch(
                    "candidate_app.services.ai.ai_interview_task."
                    "AIInterview.objects.select_for_update"
                ) as select_for_update,
                patch(
                    "candidate_app.services.ai.ai_interview_task."
                    "AIInterview.objects.filter",
                    return_value=filter_result,
                ),
                patch(
                    "candidate_app.services.ai.ai_interview_task."
                    "AIInterviewQuestionRepository.get_question_count",
                    return_value=0,
                ),
                patch(
                    "candidate_app.services.ai.ai_interview_task."
                    "transaction.atomic"
                ),
                patch.object(
                    AIInterviewService,
                    "generate_questions",
                    side_effect=RuntimeError("Gemini failed"),
                ),
            ):
                select_for_update.return_value.get.return_value = interview

                with self.assertRaises(RuntimeError):
                    generate_ai_interview_questions.run(29)
        finally:
            generate_ai_interview_questions.pop_request()

        filter_result.update.assert_called_once()
        self.assertEqual(
            filter_result.update.call_args.kwargs[
                "question_generation_status"
            ],
            AIInterview.QuestionGenerationStatus.FAILED,
        )

    def test_generated_questions_are_created_for_existing_interview(self):
        question = Mock()
        interview = Mock()
        interview.application.job.skills = "Python"
        question_set = Mock()
        question_set.exists.return_value = False
        question_data = {
            "questions": [
                {
                    "question_text": "What is Python?",
                    "question_type": "THEORY",
                    "difficulty": "EASY",
                    "skill": "Python",
                    "programming_language": None,
                    "starter_code": None,
                    "test_cases": [],
                }
            ]
        }
        call_order = []

        def generate_response(prompt):
            call_order.append(("gemini", prompt))
            return json.dumps(question_data)

        def open_transaction():
            call_order.append(("atomic", None))
            return nullcontext()

        with (
            patch.object(
                AIInterviewQuestionRepository,
                "get_questions_by_interview",
                return_value=question_set,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AICreditService.require_available",
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AICreditService.consume",
            ) as consume,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "GeminiService.generate_text",
                side_effect=generate_response,
            ) as generate_text,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AIInterview.objects.select_for_update"
            ) as select_for_update,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "transaction.atomic",
                side_effect=open_transaction,
            ) as atomic,
            patch.object(
                AIInterviewQuestionRepository,
                "create_question",
                return_value=question,
            ) as create_question,
        ):
            select_for_update.return_value.get.return_value = interview
            generated = AIInterviewService.generate_questions(interview)

        self.assertEqual(generated, [question])
        self.assertEqual(
            [call[0] for call in call_order],
            ["gemini", "atomic"],
        )
        generate_text.assert_called_once()
        atomic.assert_called_once()
        self.assertEqual(
            interview.question_generation_status,
            AIInterview.QuestionGenerationStatus.COMPLETED,
        )
        create_question.assert_called_once()
        self.assertIs(
            create_question.call_args.kwargs["interview"],
            interview,
        )
        consume.assert_called_once()

    def test_failed_question_generation_does_not_consume_credits(self):
        interview = Mock()
        interview.pk = 29
        interview.application.job.skills = "Python"
        question_set = Mock()
        question_set.exists.return_value = False

        with (
            patch.object(
                AIInterviewQuestionRepository,
                "get_questions_by_interview",
                return_value=question_set,
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AICreditService.require_available",
            ),
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "AICreditService.consume",
            ) as consume,
            patch(
                "candidate_app.services.ai.ai_interview_service."
                "GeminiService.generate_text",
                side_effect=ValueError("provider failed"),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "provider failed"):
                AIInterviewService.generate_questions(interview)

        consume.assert_not_called()
