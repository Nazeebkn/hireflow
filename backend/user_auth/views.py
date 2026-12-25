import logging

from redis.exceptions import RedisError

from django.conf import settings
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import (
    CandidateEmailChangeSerializer,
    CandidateEmailChangeVerificationSerializer,
    ForgotPasswordSerializer,
    GoogleLoginSerializer,
    GoogleSignupSerializer,
    LoginSerializer,
    LogoutSerializer,
    ResetPasswordSerializer,
    SignupSerializer,
)
from .services.auth_service import AuthService
from .permissions import IsCandidate
from .services.websocket_ticket_service import WebSocketTicketService
logger = logging.getLogger(__name__)


class SignupAPIView(APIView):
    
    def post(self, request):
        serializer = SignupSerializer(data = request.data)
        
        if serializer.is_valid():

            user, token = AuthService.signup(
                serializer.validated_data
            )
            
            uid = urlsafe_base64_encode(
                force_bytes(user.pk)
            )

            verification_link = (
                f"{settings.FRONTEND_URL}/verify-email/{uid}/{token}/"
            )

            send_mail(
                subject="Verify your HireFlow account",
                message=f"""
            Hello,

            Please click the link below to verify your HireFlow account:

            {verification_link}

            This verification link will expire in 30 minutes.

            If you did not create this account, please ignore this email.
            """,
                from_email=None,
                recipient_list=[user.email],
            )
            
            return Response(
                {"message": "Account created successfully"},
                status=status.HTTP_201_CREATED
            )
            
        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )
        

class LoginAPIView(APIView):

    def post(self, request):

        serializer = LoginSerializer(data=request.data)

        if serializer.is_valid():

            data = AuthService.login(serializer.validated_data)

            return Response(
                data,
                status=status.HTTP_200_OK
            )
            

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )
        
        
        
class ProfileAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        return Response({
            "email": request.user.email,
            "role": request.user.role,
            "pending_email": request.user.pending_email,
        })


class CandidateEmailChangeAPIView(APIView):

    permission_classes = [IsAuthenticated, IsCandidate]

    def post(self, request):
        serializer = CandidateEmailChangeSerializer(
            data=request.data,
            context={"user": request.user},
        )
        serializer.is_valid(raise_exception=True)

        pending_email = AuthService.request_candidate_email_change(
            request.user,
            serializer.validated_data["email"],
        )

        return Response(
            {
                "message": "Verification email sent.",
                "pending_email": pending_email,
            },
            status=status.HTTP_200_OK,
        )


class CandidateEmailChangeVerificationAPIView(APIView):

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = CandidateEmailChangeVerificationSerializer(
            data=request.data
        )
        serializer.is_valid(raise_exception=True)

        user = AuthService.verify_candidate_email_change(
            serializer.validated_data["token"],
        )

        return Response(
            {
                "message": "Email address updated successfully.",
                "email": user.email,
            },
            status=status.HTTP_200_OK,
        )


class NotificationWebSocketTicketAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            ticket = WebSocketTicketService.issue_ticket(
                request.user,
                request.auth,
            )
        except (RedisError, RuntimeError):
            logger.exception(
                "Unable to issue a notification WebSocket ticket for user %s.",
                request.user.pk,
            )
            return Response(
                {
                    "message": (
                        "Real-time notifications are temporarily unavailable."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {
                "ticket": ticket,
                "expires_in": settings.NOTIFICATION_WS_TICKET_TTL,
            },
            status=status.HTTP_200_OK,
        )
        
        
        
class LogoutAPIView(APIView):

    def post(self, request):

        serializer = LogoutSerializer(data=request.data)

        if serializer.is_valid():

            return Response(
                {"message": "Logout successful."},
                status=status.HTTP_200_OK
            )

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )
        
        
        
class ForgotPasswordAPIView(APIView):

    def post(self, request):

        serializer = ForgotPasswordSerializer(data=request.data)

        if serializer.is_valid():
            
            email = serializer.validated_data["email"]

            AuthService.forgot_password(email)

            return Response(
                {
                    "message": "Password reset link sent successfully."
                },
                status=status.HTTP_200_OK
            )

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )
        
        

class ResetPasswordAPIView(APIView):

    def post(self, request):

        serializer = ResetPasswordSerializer(data=request.data)

        if serializer.is_valid():
            
            user = serializer.validated_data["user"]

            AuthService.reset_password(
                user,
                serializer.validated_data["new_password"]
            )

            return Response(
                {
                    "message": "Password changed successfully."
                },
                status=status.HTTP_200_OK
            )

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )
        
        


class GoogleLoginAPIView(APIView):

    def post(self, request):
        print("GOOGLE LOGIN VIEW HIT")


        serializer = GoogleLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = AuthService.google_login(
            serializer.validated_data["token"]
        )

        return Response(
            {
                "message": "Google login successful.",
                **result,
            },
            status=status.HTTP_200_OK,
        )
                
        
class GoogleSignupAPIView(APIView):

    def post(self, request):

        serializer = GoogleSignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        serializer = GoogleSignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = AuthService.google_signup(
            serializer.validated_data["token"],
            serializer.validated_data["role"],
        )

        return Response(
            {
                "message": "Google signup successful.",
                **result,
            },
            status=status.HTTP_201_CREATED,
        )
        


class VerifyEmailAPIView(APIView):

    def get(self, request, uid, token):

        AuthService.verify_email(
            uid,
            token
        )

        return Response(
            {
                "message": "Email verified successfully."
            },
            status=status.HTTP_200_OK
        )