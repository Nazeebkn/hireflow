from django.db import models

from core.storages import AudioCloudinaryStorage
from users.models import User


class CandidateProfile(models.Model):

    class Gender(models.TextChoices):
        MALE = "MALE", "Male"
        FEMALE = "FEMALE", "Female"
        OTHER = "OTHER", "Other"

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="candidate_profile"
    )

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)

    phone_number = models.CharField(max_length=15)

    date_of_birth = models.DateField()

    gender = models.CharField(
        max_length=10,
        choices=Gender.choices
    )

    location = models.CharField(max_length=255)

    profile_picture = models.CharField(
        max_length=500,
        blank=True,
        null=True
    )

    headline = models.CharField(
        max_length=255,
        blank=True
    )

    about = models.TextField(
        blank=True
    )

    linkedin_url = models.URLField(
        blank=True
    )

    github_url = models.URLField(
        blank=True
    )

    portfolio_url = models.URLField(
        blank=True
    )

    resume = models.FileField(
        upload_to="candidate/resumes/",
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.first_name} {self.last_name}"
    
    
    
    
    
    
class CandidateEducation(models.Model):

    class EducationLevel(models.TextChoices):
        SSLC = "SSLC", "SSLC"
        HIGHER_SECONDARY = "HIGHER_SECONDARY", "Higher Secondary"
        DIPLOMA = "DIPLOMA", "Diploma"
        BACHELORS = "BACHELORS", "Bachelor's Degree"
        MASTERS = "MASTERS", "Master's Degree"
        DOCTORATE = "DOCTORATE", "Doctorate"
        CERTIFICATION = "CERTIFICATION", "Certification"

    candidate_profile = models.ForeignKey(
        CandidateProfile,
        on_delete=models.CASCADE,
        related_name="educations"
    )

    education_level = models.CharField(
        max_length=30,
        choices=EducationLevel.choices
    )

    institution_name = models.CharField(max_length=255)

    field_of_study = models.CharField(
        max_length=255,
        blank=True
    )

    start_date = models.DateField(
        null=True,
        blank=True
    )

    end_date = models.DateField(
        null=True,
        blank=True
    )

    score = models.CharField(
        max_length=50,
        blank=True
    )

    description = models.TextField(
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.institution_name} - {self.education_level}"
    
    


class CandidateExperience(models.Model):

    candidate_profile = models.ForeignKey(
        CandidateProfile,
        on_delete=models.CASCADE,
        related_name="experiences"
    )

    company_name = models.CharField(
        max_length=255,
        blank=True
    )

    job_title = models.CharField(
        max_length=255,
        blank=True
    )

    employment_type = models.CharField(
        max_length=50,
        blank=True
    )

    location = models.CharField(
        max_length=255,
        blank=True
    )

    start_date = models.DateField(
        null=True,
        blank=True
    )

    end_date = models.DateField(
        null=True,
        blank=True
    )

    currently_working = models.BooleanField(default=False)

    description = models.TextField(
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.job_title} at {self.company_name}"
    
    
    
    
class Skill(models.Model):

    name = models.CharField(
        max_length=100,
        unique=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class CandidateSkill(models.Model):

    class ProficiencyLevel(models.TextChoices):
        BEGINNER = "BEGINNER", "Beginner"
        INTERMEDIATE = "INTERMEDIATE", "Intermediate"
        ADVANCED = "ADVANCED", "Advanced"
        EXPERT = "EXPERT", "Expert"

    candidate_profile = models.ForeignKey(
        CandidateProfile,
        on_delete=models.CASCADE,
        related_name="skills"
    )

    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name="candidate_skills"
    )

    proficiency = models.CharField(
        max_length=20,
        choices=ProficiencyLevel.choices,
        default=ProficiencyLevel.BEGINNER
    )

    years_of_experience = models.PositiveIntegerField(
        default=0
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        unique_together = (
            "candidate_profile",
            "skill",
        )
        
    def __str__(self):
        return f"{self.candidate_profile} - {self.skill}"
    
    
    
class CandidateJobPreference(models.Model):

    class EmploymentType(models.TextChoices):
        FULL_TIME = "FULL_TIME", "Full Time"
        PART_TIME = "PART_TIME", "Part Time"
        CONTRACT = "CONTRACT", "Contract"
        INTERNSHIP = "INTERNSHIP", "Internship"
        FREELANCE = "FREELANCE", "Freelance"

    candidate_profile = models.OneToOneField(
        CandidateProfile,
        on_delete=models.CASCADE,
        related_name="job_preference"
    )

    preferred_job_role = models.CharField(
        max_length=255
    )

    preferred_locations = models.JSONField(
    default=list
    )

    minimum_salary = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    maximum_salary = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    employment_type = models.CharField(
        max_length=20,
        choices=EmploymentType.choices
    )

    remote_only = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    def __str__(self):
        return self.preferred_job_role
    
    
    
    
class Notification(models.Model):
    class NotificationType(models.TextChoices):
        # Candidate notifications
        RESUME_SCREENING_COMPLETED = (
            "RESUME_SCREENING_COMPLETED",
            "Resume Screening Completed",
        )
        AI_INTERVIEW_SCHEDULED = (
            "AI_INTERVIEW_SCHEDULED",
            "AI Interview Scheduled",
        )
        AI_INTERVIEW_REMINDER = (
            "AI_INTERVIEW_REMINDER",
            "AI Interview Reminder",
        )
        AI_INTERVIEW_COMPLETED = (
            "AI_INTERVIEW_COMPLETED",
            "AI Interview Completed",
        )
        AI_INTERVIEW_REPORT = (
            "AI_INTERVIEW_REPORT",
            "AI Interview Report Available",
        )
        AI_INTERVIEW_RESULT = (
            "AI_INTERVIEW_RESULT",
            "AI Interview Result",
        )
        
        HR_INTERVIEW_SCHEDULED = (
            "HR_INTERVIEW_SCHEDULED",
            "HR Interview Scheduled",
        )
        
        HR_INTERVIEW_RESCHEDULED = (
            "HR_INTERVIEW_RESCHEDULED",
            "HR Interview Rescheduled",
        )

        HR_INTERVIEW_CANCELLED = (
            "HR_INTERVIEW_CANCELLED",
            "HR Interview Cancelled",
        )

        HR_INTERVIEW_REPORT_READY = (
            "HR_INTERVIEW_REPORT_READY",
            "HR Interview Report Ready",
        )
        OFFER_LETTER_RECEIVED = (
            "OFFER_LETTER_RECEIVED",
            "Offer Letter Received",
        )

        # Company notifications
        NEW_CANDIDATE_APPLIED = (
            "NEW_CANDIDATE_APPLIED",
            "New Candidate Applied",
        )
        COMPANY_RESUME_SCREENING_COMPLETED = (
            "COMPANY_RESUME_SCREENING_COMPLETED",
            "Company Resume Screening Completed",
        )
        CANDIDATE_SHORTLISTED = (
            "CANDIDATE_SHORTLISTED",
            "Candidate Shortlisted",
        )
        COMPANY_AI_INTERVIEW_COMPLETED = (
            "COMPANY_AI_INTERVIEW_COMPLETED",
            "Company AI Interview Completed",
        )
        CANDIDATE_SELECTED = (
            "CANDIDATE_SELECTED",
            "Candidate Selected",
        )
        CANDIDATE_REJECTED = (
            "CANDIDATE_REJECTED",
            "Candidate Rejected",
        )
        COMPANY_SUBSCRIPTION_EXPIRY_REMINDER = (
            "COMPANY_SUBSCRIPTION_EXPIRY_REMINDER",
            "Company Subscription Expiry Reminder",
        )
        COMPANY_SUBSCRIPTION_EXPIRED = (
            "COMPANY_SUBSCRIPTION_EXPIRED",
            "Company Subscription Expired",
        )
      # Admin notifications

        NEW_COMPANY_REGISTRATION = (
            "NEW_COMPANY_REGISTRATION",
            "New Company Registration",
        )

        NEW_JOB_CREATED = (
            "NEW_JOB_CREATED",
            "New Job Created",
        )

        NEW_CANDIDATE_REGISTRATION = (
            "NEW_CANDIDATE_REGISTRATION",
            "New Candidate Registration",
        )

        NEW_JOB_APPLICATION = (
            "NEW_JOB_APPLICATION",
            "New Job Application",
)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="candidate_notifications",
    )

    notification_type = models.CharField(
        max_length=50,
        choices=NotificationType.choices,
    )

    title = models.CharField(max_length=255)

    message = models.TextField()

    action_url = models.CharField(max_length=500, blank=True, default="")

    is_read = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    
    
    
    
    
class AIInterviewQuestion(models.Model):

    class QuestionType(models.TextChoices):
        THEORY = "THEORY", "Theory"
        CODING = "CODING", "Coding"

    class Difficulty(models.TextChoices):
        EASY = "EASY", "Easy"
        MEDIUM = "MEDIUM", "Medium"
        HARD = "HARD", "Hard"

    interview = models.ForeignKey(
        "company_app.AIInterview",
        on_delete=models.CASCADE,
        related_name="questions",
    )

    question_text = models.TextField()

    question_type = models.CharField(
        max_length=20,
        choices=QuestionType.choices,
    )

    difficulty = models.CharField(
        max_length=20,
        choices=Difficulty.choices,
        default=Difficulty.MEDIUM,
    )
    
    skill = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    question_order = models.PositiveIntegerField()

    programming_language = models.CharField(
        max_length=50,
        blank=True,
        null=True,
    )

    starter_code = models.TextField(
        blank=True,
        null=True,
    )

    test_cases = models.JSONField(
        default=list,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["question_order"]
        unique_together = ("interview", "question_order")




class AIInterviewAnswer(models.Model):

    question = models.OneToOneField(
        AIInterviewQuestion,
        on_delete=models.CASCADE,
        related_name="answer",
    )

    answer_text = models.TextField(
        blank=True,
        null=True,
    )
    
    audio_recording = models.FileField(
        upload_to="candidate/ai_interview_answers/",
        storage=AudioCloudinaryStorage(),
        blank=True,
        null=True,
    )

    submitted_code = models.TextField(
        blank=True,
        null=True,
    )

    test_results = models.JSONField(
        default=list,
        blank=True,
    )

    score = models.PositiveIntegerField(
        default=0,
    )

    ai_feedback = models.TextField(
        blank=True,
        null=True,
    )

    submitted_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    
    

class AIInterviewReport(models.Model):

    interview = models.OneToOneField(
        "company_app.AIInterview",
        on_delete=models.CASCADE,
        related_name="candidate_report",
    )

    overall_score = models.PositiveIntegerField(
        default=0,
    )

    total_questions = models.PositiveIntegerField(
        default=0,
    )

    answered_questions = models.PositiveIntegerField(
        default=0,
    )

    strengths = models.JSONField(
        default=list,
        blank=True,
    )

    areas_to_improve = models.JSONField(
        default=list,
        blank=True,
    )

    skill_analysis = models.JSONField(
        default=list,
        blank=True,
    )

    recommendation = models.CharField(
        max_length=50,
        blank=True,
        null=True,
    )

    summary = models.TextField(
        blank=True,
        null=True,
    )

    generated_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def __str__(self):
        return f"AI Interview Report - Interview {self.interview_id}"