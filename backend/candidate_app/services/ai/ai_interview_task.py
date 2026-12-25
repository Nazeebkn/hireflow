import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from candidate_app.models import AIInterviewAnswer
from candidate_app.repositories.ai.ai_interview_answer_repository import (
    AIInterviewAnswerRepository,
)
from candidate_app.repositories.ai.ai_interview_question_repository import (
    AIInterviewQuestionRepository,
)
from candidate_app.services.ai.ai_interview_service import (
    AIInterviewService,
)
from candidate_app.services.ai.speech_to_text_service import (
    SpeechToTextService,
)
from company_app.models import AIInterview
from subscription_app.services.subscription.ai_credit_service import (
    AICreditLimitExceeded,
    AICreditService,
)


logger = logging.getLogger(__name__)
QUESTION_GENERATION_MAX_RETRIES = 3


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_kwargs={"max_retries": QUESTION_GENERATION_MAX_RETRIES},
)
def generate_ai_interview_questions(self, interview_id):

    task_started_at = timezone.now()
    attempt_started_at = None
    try:
        with transaction.atomic():
            interview = (
                AIInterview.objects
                .select_for_update()
                .get(id=interview_id)
            )
            question_count = (
                AIInterviewQuestionRepository.get_question_count(
                    interview
                )
            )
            if question_count:
                interview.question_generation_status = (
                    AIInterview.QuestionGenerationStatus.COMPLETED
                )
                interview.question_generation_updated_at = timezone.now()
                interview.save(
                    update_fields=[
                        "question_generation_status",
                        "question_generation_updated_at",
                        "updated_at",
                    ]
                )
                return question_count

            now = timezone.now()
            last_updated = interview.question_generation_updated_at
            if (
                interview.question_generation_status
                == AIInterview.QuestionGenerationStatus.RUNNING
                and last_updated
                and now - last_updated
                < AIInterviewService.QUESTION_GENERATION_STALE_AFTER
            ):
                return 0

            interview.question_generation_status = (
                AIInterview.QuestionGenerationStatus.RUNNING
            )
            attempt_started_at = now
            interview.question_generation_updated_at = attempt_started_at
            interview.save(
                update_fields=[
                    "question_generation_status",
                    "question_generation_updated_at",
                    "updated_at",
                ]
            )

        AIInterviewService.generate_questions(interview)
        question_count = (
            AIInterviewQuestionRepository.get_question_count(
                interview
            )
        )
        if not question_count:
            raise ValueError(
                "Question generation completed without saving questions."
            )

        with transaction.atomic():
            interview = (
                AIInterview.objects
                .select_for_update()
                .get(id=interview_id)
            )
            interview.question_generation_status = (
                AIInterview.QuestionGenerationStatus.COMPLETED
            )
            interview.question_generation_updated_at = timezone.now()
            interview.save(
                update_fields=[
                    "question_generation_status",
                    "question_generation_updated_at",
                    "updated_at",
                ]
            )
            logger.info(
                "Generated %s questions for AI interview %s.",
                question_count,
                interview_id,
            )
            return question_count
    except AICreditLimitExceeded:
        logger.warning(
            "Question generation was blocked for AI interview %s because "
            "the company has no available AI credits.",
            interview_id,
        )
        if attempt_started_at:
            AIInterview.objects.filter(
                pk=interview_id,
                question_generation_status=(
                    AIInterview.QuestionGenerationStatus.RUNNING
                ),
                question_generation_updated_at=attempt_started_at,
            ).update(
                question_generation_status=(
                    AIInterview.QuestionGenerationStatus.FAILED
                ),
                question_generation_updated_at=timezone.now(),
            )
        return 0
    except Exception:
        logger.exception(
            "AI interview question generation failed for interview %s.",
            interview_id,
        )
        next_status = (
            AIInterview.QuestionGenerationStatus.FAILED
            if self.request.retries >= QUESTION_GENERATION_MAX_RETRIES
            else AIInterview.QuestionGenerationStatus.QUEUED
        )
        try:
            if attempt_started_at:
                AIInterview.objects.filter(
                    pk=interview_id,
                    question_generation_status=(
                        AIInterview.QuestionGenerationStatus.RUNNING
                    ),
                    question_generation_updated_at=attempt_started_at,
                ).update(
                    question_generation_status=next_status,
                    question_generation_updated_at=timezone.now(),
                )
            elif (
                self.request.retries >= QUESTION_GENERATION_MAX_RETRIES
            ):
                AIInterview.objects.filter(
                    pk=interview_id,
                    question_generation_status=(
                        AIInterview.QuestionGenerationStatus.QUEUED
                    ),
                    question_generation_updated_at__lte=task_started_at,
                ).update(
                    question_generation_status=(
                        AIInterview.QuestionGenerationStatus.FAILED
                    ),
                    question_generation_updated_at=timezone.now(),
                )
        except Exception:
            logger.exception(
                "Could not update question-generation state for "
                "AI interview %s after task failure.",
                interview_id,
            )

        raise


@shared_task
def process_voice_answer(answer_id):

    try:
        answer = (
            AIInterviewAnswer.objects
            .select_related("question")
            .get(id=answer_id)
        )
        if answer.ai_feedback:
            return answer

        AICreditService.require_available(
            answer.question.interview.application.job.company_id,
            AICreditService.Operation.THEORY_ANSWER_EVALUATION,
            answer.pk,
        )

        # 1. Convert audio to text
        transcript = SpeechToTextService.transcribe_audio(
            answer.audio_recording
        )

        # 2. Save transcript
        answer.answer_text = transcript

        answer.save(
            update_fields=[
                "answer_text",
                "updated_at",
            ]
        )

        # 3. Evaluate answer using Gemini
        AIInterviewService.evaluate_theory_answer(
            question=answer.question,
            answer=answer,
        )

    except AIInterviewAnswer.DoesNotExist:

        print(
            f"AI interview answer {answer_id} not found."
        )

    except AICreditLimitExceeded:
        logger.warning(
            "Theory-answer evaluation was blocked for answer %s because "
            "the company has no available AI credits.",
            answer_id,
        )

    except Exception as exc:

        print(
            f"Voice answer processing failed "
            f"for answer {answer_id}: {exc}"
        )
        
        
@shared_task
def process_coding_answer(answer_id):
    try:
        answer = (
            AIInterviewAnswer.objects
            .select_related("question")
            .get(id=answer_id)
        )

        # ============================================================
        # USE SAVED EXECUTION SCORE
        # ============================================================
        execution_score = answer.score  # <<< CHANGED

        # ============================================================
        # GEMINI AI EVALUATION
        # ============================================================
        AIInterviewAnswerRepository.update_score(
            answer=answer,
            score=execution_score,
            ai_feedback=(
                "Coding answer evaluated based on "
                "automated test results."
            ),
        )
        

    except AIInterviewAnswer.DoesNotExist:

        print(
            f"AI interview answer {answer_id} not found."
        )

    except Exception as exc:

        print(
            f"Coding answer processing failed "
            f"for answer {answer_id}: {exc}"
        )