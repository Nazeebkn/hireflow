import logging
import secrets
from smtplib import SMTPException
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import (
    PasswordResetTokenGenerator,
    default_token_generator,
)
from django.core.mail import send_mail
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db import IntegrityError, transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from google.auth.transport import requests
from google.oauth2 import id_token
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from company_app.models import Company
from user_auth.repositories.auth_repository import AuthRepository
from users.models import User

from admin_app.services.notification.notification_service import (
    AdminNotificationService,
)

EMAIL_CHANGE_TOKEN_MAX_AGE = 30 * 60
EMAIL_CHANGE_SIGNING_SALT = "user_auth.candidate_email_change"
logger = logging.getLogger(__name__)


class AuthService:

    @staticmethod
    def forgot_password(email):

        try:
            user = AuthRepository.get_user_by_email(email)

        except User.DoesNotExist:
            raise serializers.ValidationError({
                "message": "No account found with this email."
            })

        token_generator = PasswordResetTokenGenerator()

        token = token_generator.make_token(user)

        uid = urlsafe_base64_encode(force_bytes(user.pk))

        reset_link = (
            f"{settings.FRONTEND_URL}/reset-password/{uid}/{token}"
        )

        send_mail(
            subject="Reset Your Password",
            message=f"""
            Click the link below to reset your password:

            {reset_link}

            This password reset link will expire in 30 minutes.

            If you did not request a password reset, please ignore this email.
            """,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
        
        
        
        
    @staticmethod
    def reset_password(user, new_password):

        user.set_password(new_password)
        AuthRepository.save_user(user)
        
        
        
            
    @staticmethod
    def signup(validated_data):

        user = AuthRepository.create_user(validated_data)

        if user.role == User.UserRole.COMPANY:
            AdminNotificationService.notify_admins(
                notification_type="NEW_COMPANY_REGISTERED",
                title="New Company Registration",
                message=f"New company registered with email {user.email}.",
            )

        elif user.role == User.UserRole.CANDIDATE:
            AdminNotificationService.notify_admins(
                notification_type="NEW_CANDIDATE_REGISTERED",
                title="New Candidate Registration",
                message=f"New candidate registered with email {user.email}.",
            )

        token = default_token_generator.make_token(user)

        return user, token
        
        
    
    
    @staticmethod
    def login(validated_data):

        email = validated_data["email"]
        password = validated_data["password"]

        db_user = AuthRepository.get_user_by_email_or_none(email)

        if not db_user:
            raise serializers.ValidationError({
                "message": "Invalid email or password."
            })

        if not db_user.is_active:
            raise serializers.ValidationError({
                "message": "Your account has been suspended. Please check your email for more details."
            })

        if (
            db_user.role != User.UserRole.ADMIN
            and not db_user.is_staff
            and not db_user.is_superuser
            and not db_user.email_verified
        ):
            raise serializers.ValidationError({
                "message": "Please verify your email before logging in."
            })

        user = AuthRepository.authenticate_user(
            email,
            password
        )

        if not user:
            raise serializers.ValidationError({
                "message": "Invalid email or password."
            })
            
            
        
        if user.role == User.UserRole.CANDIDATE:

            send_mail(
                subject="Login Successful - HireFlow",
                message=(
                    f"Hello {user.email},\n\n"
                    "You have successfully logged in to HireFlow.\n\n"
                    "You can now access your candidate dashboard "
                    "and explore available job opportunities.\n\n"
                    "If you did not perform this login, please "
                    "secure your account.\n\n"
                    "Thank you for choosing HireFlow!"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=False,
            )



        refresh = RefreshToken.for_user(user)

        profile_completed = user.profile_completed
        approval_status = None

        if user.role == "COMPANY":
            
            company = Company.objects.filter(
                user=user
            ).first()

            if company:
                approval_status = company.approval_status

        return {
            "message": "Login successful.",
            "refresh": str(refresh),
            "access": str(refresh.access_token),
            "user": {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "profile_completed": profile_completed,
                "approval_status": approval_status,
            }
        }
        
        
    @staticmethod
    def verify_google_token(token):

        try:
            id_info = id_token.verify_oauth2_token(
                token,
                requests.Request(),
                settings.GOOGLE_CLIENT_ID,
            )

        except ValueError:
            raise serializers.ValidationError(
                {"token": ["Invalid Google token."]}
            )

        if not id_info.get("email_verified"):
            raise serializers.ValidationError(
                {"token": ["Google email is not verified."]}
            )

        return id_info
        
        
        
    @staticmethod
    def google_signup(token, role):

        id_info = AuthService.verify_google_token(token)

        email = id_info["email"]

        user = AuthRepository.get_user_by_email_or_none(email)

        if user:
            raise serializers.ValidationError({
                "message": "Account already exists. Please login."
            })

        user = AuthRepository.create_google_user(
            email,
            role,
        )

        if user.role == User.UserRole.COMPANY:
            AdminNotificationService.notify_admins(
                notification_type="NEW_COMPANY_REGISTERED",
                title="New Company Registration",
                message=f"New company registered with email {user.email}.",
            )

        elif user.role == User.UserRole.CANDIDATE:
            AdminNotificationService.notify_admins(
                notification_type="NEW_CANDIDATE_REGISTERED",
                title="New Candidate Registration",
                message=f"New candidate registered with email {user.email}.",
            )

        refresh = RefreshToken.for_user(user)

        return {
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "user": {
                "id": user.id,
                "email": user.email,
                "role": user.role,
            },
        }
            
        
    @staticmethod
    def google_login(token):

        id_info = AuthService.verify_google_token(token)

        email = id_info["email"]

        user = AuthRepository.get_user_by_email_or_none(email)

        if not user:
            matching_users = User.objects.filter(
                google_login_email__iexact=email
            )
            if matching_users.count() == 1:
                user = matching_users.first()

        if not user:
            raise serializers.ValidationError({
                "message": "Account not found. Please sign up using Google first."
            })

        if not user.is_active:
            raise serializers.ValidationError({
                "message": "Your account has been suspended. Please check your email for more details."
            })

        refresh = RefreshToken.for_user(user)

        approval_status = None

        if user.role == User.UserRole.COMPANY:

            company = Company.objects.filter(
                user=user
            ).first()

            if company:
                approval_status = company.approval_status

        return {
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "user": {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "profile_completed": user.profile_completed,
                "approval_status": approval_status,
            },
        }
        
        
        
    @staticmethod
    def verify_email(uid, token):

        try:
            user_id = force_str(
                urlsafe_base64_decode(uid)
            )

            user = AuthRepository.get_user_by_id(user_id)

        except (TypeError, ValueError, OverflowError):
            raise serializers.ValidationError(
                {"message": "Invalid verification link."}
            )

        if not default_token_generator.check_token(user, token):
            raise serializers.ValidationError(
                {"message": "Invalid or expired verification link."}
            )

        user.email_verified = True
        AuthRepository.save_user(user)

        return user

    @staticmethod
    def request_candidate_email_change(user, new_email):
        new_email = new_email.strip().lower()
        nonce = secrets.token_urlsafe(32)

        with transaction.atomic():
            account = User.objects.select_for_update().get(pk=user.pk)

            if new_email == account.email.casefold():
                raise serializers.ValidationError({
                    "email": ["This is already your registered email."]
                })

            if User.objects.filter(email__iexact=new_email).exclude(
                pk=account.pk
            ).exists():
                raise serializers.ValidationError({
                    "email": ["An account with this email already exists."]
                })

            account.pending_email = new_email
            account.email_change_nonce = nonce
            account.save(
                update_fields=[
                    "pending_email",
                    "email_change_nonce",
                    "updated_at",
                ]
            )

        token = TimestampSigner(
            salt=EMAIL_CHANGE_SIGNING_SALT
        ).sign_object({
            "user_id": str(account.pk),
            "email": new_email,
            "nonce": nonce,
        })
        verification_url = (
            f"{settings.FRONTEND_URL.rstrip('/')}"
            "/candidate/settings/verify-email-change?"
            f"{urlencode({'token': token})}"
        )

        send_mail(
            subject="Verify your new HireFlow email address",
            message=(
                f"Hello,\n\n"
                f"You requested to change your HireFlow account email "
                f"to {new_email}.\n\n"
                f"Verify this address using the secure link below:\n"
                f"{verification_url}\n\n"
                "Your existing email address remains active until you "
                "complete verification. This link expires in 30 minutes. "
                "If you did not request this change, you can ignore this "
                "message; your account email will not change."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[new_email],
            fail_silently=False,
        )

        return new_email

    @staticmethod
    def verify_candidate_email_change(token):
        signer = TimestampSigner(salt=EMAIL_CHANGE_SIGNING_SALT)
        try:
            payload = signer.unsign_object(
                token,
                max_age=EMAIL_CHANGE_TOKEN_MAX_AGE,
            )
        except SignatureExpired as exc:
            raise serializers.ValidationError({
                "token": [
                    "This email change link has expired. Request a new link."
                ]
            }) from exc
        except BadSignature as exc:
            raise serializers.ValidationError({
                "token": ["This email change link is invalid."]
            }) from exc

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("user_id"), str)
            or not isinstance(payload.get("email"), str)
            or not isinstance(payload.get("nonce"), str)
        ):
            raise serializers.ValidationError({
                "token": ["This email change link is invalid."]
            })

        old_email = None

        try:
            with transaction.atomic():
                try:
                    account = User.objects.select_for_update().get(
                        pk=payload["user_id"]
                    )
                except (
                    TypeError,
                    ValueError,
                    OverflowError,
                    User.DoesNotExist,
                ) as exc:
                    raise serializers.ValidationError({
                        "token": ["This email change link is invalid."]
                    }) from exc

                if account.role != User.UserRole.CANDIDATE:
                    raise serializers.ValidationError({
                        "token": ["This email change link is invalid."]
                    })

                pending_email = account.pending_email

                if (
                    not pending_email
                    or not account.email_change_nonce
                ):
                    raise serializers.ValidationError({
                        "token": [
                            "This email change link has already been used "
                            "or cancelled."
                        ]
                    })

                if (
                    payload["user_id"] != str(account.pk)
                    or payload["email"] != pending_email
                    or payload["nonce"] != account.email_change_nonce
                ):
                    raise serializers.ValidationError({
                        "token": [
                            "This email change link is no longer current."
                        ]
                    })

                if User.objects.filter(
                    email__iexact=pending_email
                ).exclude(pk=account.pk).exists():
                    raise serializers.ValidationError({
                        "email": [
                            "An account with this email already exists."
                        ]
                    })

                old_email = account.email
                account.google_login_email = (
                    account.google_login_email or old_email
                )
                account.email = pending_email
                account.email_verified = True
                account.pending_email = None
                account.email_change_nonce = None

                account.save(
                    update_fields=[
                        "email",
                        "email_verified",
                        "pending_email",
                        "email_change_nonce",
                        "google_login_email",
                        "updated_at",
                    ]
                )
        except IntegrityError as exc:
            raise serializers.ValidationError({
                "email": [
                    "An account with this email already exists."
                ]
            }) from exc

        try:
            send_mail(
                subject="Your HireFlow account email was changed",
                message=(
                    f"The email address for your HireFlow account was "
                    f"changed from {old_email} to {account.email}.\n\n"
                    "If you did not make this change, please secure your "
                    "account and contact HireFlow support."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[old_email],
                fail_silently=False,
            )
        except (SMTPException, OSError):
            logger.exception(
                "Unable to send candidate email-change notice to the "
                "previous address for user %s.",
                account.pk,
            )

        return account
