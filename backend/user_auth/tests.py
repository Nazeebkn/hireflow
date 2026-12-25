
# Create your tests here.
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.test import TestCase
from rest_framework.test import APIClient

from django.core.signing import TimestampSigner
from user_auth.services.auth_service import (
    EMAIL_CHANGE_SIGNING_SALT,
    AuthService,
)
from users.models import User


class CandidateEmailChangeTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="candidate@example.com",
            password="SecurePass123!",
            role=User.UserRole.CANDIDATE,
            email_verified=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def request_email_change(self, email="new-candidate@example.com"):
        return self.client.post(
            "/api/auth/candidate/email-change/",
            {"email": email},
            format="json",
        )

    @patch("user_auth.services.auth_service.send_mail")
    def test_request_and_confirm_email_change(self, send_mail_mock):
        response = self.request_email_change()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["pending_email"],
            "new-candidate@example.com",
        )

        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "candidate@example.com")
        self.assertIsNotNone(self.user.pending_email)
        profile_response = self.client.get("/api/auth/profile/")
        self.assertEqual(profile_response.status_code, 200)
        self.assertEqual(
            profile_response.data["email"],
            "candidate@example.com",
        )
        self.assertEqual(
            profile_response.data["pending_email"],
            "new-candidate@example.com",
        )
        self.assertEqual(
            send_mail_mock.call_args.kwargs["recipient_list"],
            ["new-candidate@example.com"],
        )
        message = send_mail_mock.call_args.kwargs["message"]
        self.assertIn("new-candidate@example.com", message)
        self.assertIn("remains active until", message)

        verification_url = next(
            line.strip()
            for line in message.splitlines()
            if "/candidate/settings/verify-email-change?" in line
        )
        token = parse_qs(urlparse(verification_url).query)["token"][0]

        verification_client = APIClient()
        response = verification_client.post(
            "/api/auth/candidate/email-change/verify/",
            {"token": token},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new-candidate@example.com")
        self.assertTrue(self.user.email_verified)
        self.assertIsNone(self.user.pending_email)
        self.assertIsNone(self.user.email_change_nonce)
        self.assertEqual(self.user.google_login_email, "candidate@example.com")
        self.assertEqual(
            send_mail_mock.call_args.kwargs["recipient_list"],
            ["candidate@example.com"],
        )

        replay_response = verification_client.post(
            "/api/auth/candidate/email-change/verify/",
            {"token": token},
            format="json",
        )
        self.assertEqual(replay_response.status_code, 400)

    def test_rejects_invalid_and_duplicate_addresses(self):
        User.objects.create_user(
            email="taken@example.com",
            password="SecurePass123!",
            role=User.UserRole.CANDIDATE,
        )

        invalid_response = self.request_email_change("not-an-email")
        self.assertEqual(invalid_response.status_code, 400)

        duplicate_response = self.request_email_change("TAKEN@example.com")
        self.assertEqual(duplicate_response.status_code, 400)
        self.assertEqual(
            duplicate_response.data["email"][0],
            "An account with this email already exists.",
        )
        current_email_response = self.request_email_change(
            "CANDIDATE@example.com"
        )
        self.assertEqual(current_email_response.status_code, 400)

    @patch("user_auth.services.auth_service.send_mail")
    def test_verification_rechecks_address_if_another_account_claims_it(
        self,
        send_mail_mock,
    ):
        self.request_email_change()
        message = send_mail_mock.call_args.kwargs["message"]
        verification_url = next(
            line.strip()
            for line in message.splitlines()
            if "/candidate/settings/verify-email-change?" in line
        )
        token = parse_qs(urlparse(verification_url).query)["token"][0]
        User.objects.create_user(
            email="new-candidate@example.com",
            password="SecurePass123!",
            role=User.UserRole.CANDIDATE,
        )

        response = APIClient().post(
            "/api/auth/candidate/email-change/verify/",
            {"token": token},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "candidate@example.com")

    def test_email_change_endpoints_require_candidate_authentication(self):
        anonymous_client = APIClient()
        response = anonymous_client.post(
            "/api/auth/candidate/email-change/",
            {"email": "new-candidate@example.com"},
            format="json",
        )
        self.assertEqual(response.status_code, 401)

        company_user = User.objects.create_user(
            email="company@example.com",
            password="SecurePass123!",
            role=User.UserRole.COMPANY,
        )
        company_client = APIClient()
        company_client.force_authenticate(user=company_user)
        response = company_client.post(
            "/api/auth/candidate/email-change/",
            {"email": "new-company@example.com"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_unauthenticated_verification_rejects_invalid_token(self):
        response = APIClient().post(
            "/api/auth/candidate/email-change/verify/",
            {"token": "tampered-or-invalid"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_verification_token_cannot_target_a_non_candidate(self):
        company_user = User.objects.create_user(
            email="company@example.com",
            password="SecurePass123!",
            role=User.UserRole.COMPANY,
            pending_email="new-company@example.com",
            email_change_nonce="a-valid-looking-nonce",
        )
        token = TimestampSigner(
            salt=EMAIL_CHANGE_SIGNING_SALT
        ).sign_object({
            "user_id": str(company_user.pk),
            "email": company_user.pending_email,
            "nonce": company_user.email_change_nonce,
        })

        response = APIClient().post(
            "/api/auth/candidate/email-change/verify/",
            {"token": token},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        company_user.refresh_from_db()
        self.assertEqual(company_user.email, "company@example.com")

    @patch("user_auth.services.auth_service.send_mail")
    def test_rejects_expired_verification_token(self, send_mail_mock):
        self.request_email_change()
        message = send_mail_mock.call_args.kwargs["message"]
        verification_url = next(
            line.strip()
            for line in message.splitlines()
            if "/candidate/settings/verify-email-change?" in line
        )
        token = parse_qs(urlparse(verification_url).query)["token"][0]

        with patch(
            "user_auth.services.auth_service.EMAIL_CHANGE_TOKEN_MAX_AGE",
            -1,
        ):
            response = APIClient().post(
                "/api/auth/candidate/email-change/verify/",
                {"token": token},
                format="json",
            )

        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "candidate@example.com")

    @patch.object(AuthService, "verify_google_token")
    @patch("user_auth.services.auth_service.send_mail")
    def test_google_login_keeps_working_with_previous_verified_address(
        self,
        send_mail_mock,
        verify_google_token_mock,
    ):
        self.request_email_change()
        message = send_mail_mock.call_args.kwargs["message"]
        verification_url = next(
            line.strip()
            for line in message.splitlines()
            if "/candidate/settings/verify-email-change?" in line
        )
        token = parse_qs(urlparse(verification_url).query)["token"][0]
        APIClient().post(
            "/api/auth/candidate/email-change/verify/",
            {"token": token},
            format="json",
        )

        verify_google_token_mock.return_value = {
            "email": "candidate@example.com",
            "email_verified": True,
        }
        result = AuthService.google_login("google-id-token")

        self.assertEqual(result["user"]["email"], "new-candidate@example.com")
