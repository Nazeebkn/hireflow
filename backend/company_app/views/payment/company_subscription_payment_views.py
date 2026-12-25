from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import FileResponse
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from company_app.serializers.payment.company_subscription_payment_history_serializer import (
    CompanySubscriptionPaymentHistoryPaginationSerializer,
    CompanySubscriptionPaymentHistoryResponseSerializer,
)
from company_app.serializers.payment.company_subscription_payment_serializer import (
    CompanyAICreditPackOrderSerializer,
    CompanyAICreditPurchaseOptionsSerializer,
    CompanySubscriptionPaymentVerificationResponseSerializer,
    CompanySubscriptionOrderSerializer,
    CompanySubscriptionUpgradeQuoteRequestSerializer,
    CompanySubscriptionUpgradeQuoteResponseSerializer,
    CompanySubscriptionPaymentReconciliationResponseSerializer,
    CompanySubscriptionPaymentReconciliationRequestSerializer,
    CompanySubscriptionRecoveryResponseSerializer,
    CompanySubscriptionWebhookResponseSerializer,
    CompanySubscriptionWebhookSignatureSerializer,
    CreateCompanySubscriptionOrderSerializer,
    VerifyCompanySubscriptionPaymentSerializer,
)
from company_app.services.payment.company_subscription_payment_service import (
    CompanySubscriptionPaymentService,
)
from subscription_app.permissions import IsCompanyUser
from subscription_app.services.payment.ai_credit_purchase_service import (
    AICreditPurchaseService,
)
from subscription_app.services.payment.subscription_invoice_pdf_service import (
    SubscriptionInvoicePDFService,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceService,
)
from subscription_app.services.payment.razorpay_webhook_service import (
    RazorpayWebhookService,
)


class CompanySubscriptionPaymentHistoryAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def get(self, request):
        pagination_serializer = (
            CompanySubscriptionPaymentHistoryPaginationSerializer(
                data=request.query_params
            )
        )
        pagination_serializer.is_valid(raise_exception=True)
        history = CompanySubscriptionPaymentService.get_payment_history(
            user=request.user,
            **pagination_serializer.validated_data,
        )
        output_serializer = (
            CompanySubscriptionPaymentHistoryResponseSerializer(history)
        )
        return Response(output_serializer.data, status=status.HTTP_200_OK)


class CompanySubscriptionPaymentInvoiceAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def get(self, request, payment_id):
        invoice = SubscriptionInvoiceService.get_invoice_for_download(
            user=request.user,
            payment_id=payment_id,
        )
        pdf_file = SubscriptionInvoicePDFService.render(invoice)
        return FileResponse(
            pdf_file,
            as_attachment=True,
            filename=f"{invoice.invoice_number}.pdf",
            content_type="application/pdf",
        )


class CompanyAICreditPackListAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def get(self, request):
        company = CompanySubscriptionPaymentService._get_company_for_user(
            request.user
        )
        options = AICreditPurchaseService.get_purchase_options(company)
        output_serializer = CompanyAICreditPurchaseOptionsSerializer(
            options,
        )
        return Response(output_serializer.data, status=status.HTTP_200_OK)


class CompanyAICreditPackOrderAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def post(self, request, pack_id):
        order_data, created = (
            CompanySubscriptionPaymentService.create_ai_credit_pack_order(
                user=request.user,
                pack_id=pack_id,
            )
        )
        output_serializer = CompanyAICreditPackOrderSerializer(order_data)
        return Response(
            output_serializer.data,
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )


class CompanySubscriptionRenewalOrderAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def post(self, request):
        try:
            order_data, created = (
                CompanySubscriptionPaymentService.create_renewal_order(
                    user=request.user,
                )
            )
        except DjangoValidationError as error:
            detail = (
                error.message_dict
                if hasattr(error, "message_dict")
                else error.messages
            )
            raise DRFValidationError(detail) from error

        output_serializer = CompanySubscriptionOrderSerializer(order_data)
        return Response(
            output_serializer.data,
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )


class CompanySubscriptionOrderAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def get(self, request):
        recovery_data = (
            CompanySubscriptionPaymentService
            .get_pending_checkout_recovery(user=request.user)
        )
        output_serializer = CompanySubscriptionRecoveryResponseSerializer(
            recovery_data
        )
        return Response(output_serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        input_serializer = CreateCompanySubscriptionOrderSerializer(
            data=request.data
        )
        input_serializer.is_valid(raise_exception=True)

        try:
            order_data, created = (
                CompanySubscriptionPaymentService.create_order(
                    user=request.user,
                    plan_id=input_serializer.validated_data["plan_id"],
                    is_upgrade=input_serializer.validated_data["is_upgrade"],
                    upgrade_quote_token=input_serializer.validated_data.get(
                        "upgrade_quote_token"
                    ),
                )
            )
        except DjangoValidationError as error:
            detail = (
                error.message_dict
                if hasattr(error, "message_dict")
                else error.messages
            )
            raise DRFValidationError(detail) from error

        output_serializer = CompanySubscriptionOrderSerializer(order_data)
        return Response(
            output_serializer.data,
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )


class CompanySubscriptionUpgradeQuoteAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def post(self, request):
        input_serializer = CompanySubscriptionUpgradeQuoteRequestSerializer(
            data=request.data
        )
        input_serializer.is_valid(raise_exception=True)

        try:
            quote_data = CompanySubscriptionPaymentService.get_upgrade_quote(
                user=request.user,
                plan_id=input_serializer.validated_data["plan_id"],
            )
        except DjangoValidationError as error:
            detail = (
                error.message_dict
                if hasattr(error, "message_dict")
                else error.messages
            )
            raise DRFValidationError(detail) from error

        output_serializer = (
            CompanySubscriptionUpgradeQuoteResponseSerializer(quote_data)
        )
        return Response(output_serializer.data, status=status.HTTP_200_OK)


class CompanySubscriptionPaymentReconciliationAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def post(self, request):
        input_serializer = (
            CompanySubscriptionPaymentReconciliationRequestSerializer(
                data=request.data
            )
        )
        input_serializer.is_valid(raise_exception=True)
        result = (
            CompanySubscriptionPaymentService
            .reconcile_pending_payment(
                user=request.user,
                **input_serializer.validated_data,
            )
        )
        output_serializer = (
            CompanySubscriptionPaymentReconciliationResponseSerializer(result)
        )
        return Response(output_serializer.data, status=status.HTTP_200_OK)


class CompanySubscriptionPaymentVerificationAPIView(APIView):
    permission_classes = [IsCompanyUser]

    def post(self, request):
        input_serializer = VerifyCompanySubscriptionPaymentSerializer(
            data=request.data
        )
        input_serializer.is_valid(raise_exception=True)

        try:
            result = CompanySubscriptionPaymentService.verify_payment(
                user=request.user,
                **input_serializer.validated_data,
            )
        except DjangoValidationError as error:
            detail = (
                error.message_dict
                if hasattr(error, "message_dict")
                else error.messages
            )
            raise DRFValidationError(detail) from error

        output_serializer = (
            CompanySubscriptionPaymentVerificationResponseSerializer(result)
        )
        return Response(
            output_serializer.data,
            status=status.HTTP_200_OK,
        )


class CompanySubscriptionRazorpayWebhookAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        input_serializer = CompanySubscriptionWebhookSignatureSerializer(
            data={
                "razorpay_signature": request.headers.get(
                    "X-Razorpay-Signature",
                    "",
                ),
            }
        )
        input_serializer.is_valid(raise_exception=True)

        result = RazorpayWebhookService.process_event(
            raw_body=request.body,
            signature=input_serializer.validated_data["razorpay_signature"],
        )
        output_serializer = CompanySubscriptionWebhookResponseSerializer(
            result
        )
        return Response(
            output_serializer.data,
            status=status.HTTP_200_OK,
        )
