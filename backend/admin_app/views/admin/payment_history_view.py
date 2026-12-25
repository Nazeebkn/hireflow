from rest_framework import status
from django.http import FileResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from admin_app.permissions import IsAdminUser
from admin_app.serializers.admin.payment_history_serializer import (
    AdminPaymentHistoryPaginationSerializer,
    AdminPaymentHistoryResponseSerializer,
)
from admin_app.services.admin.payment_history_service import (
    AdminPaymentHistoryService,
)
from subscription_app.services.payment.subscription_invoice_pdf_service import (
    SubscriptionInvoicePDFService,
)
from subscription_app.services.payment.subscription_invoice_service import (
    SubscriptionInvoiceService,
)


class AdminPaymentHistoryAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        pagination_serializer = AdminPaymentHistoryPaginationSerializer(
            data=request.query_params,
        )
        pagination_serializer.is_valid(raise_exception=True)
        history = AdminPaymentHistoryService.get_payment_history(
            **pagination_serializer.validated_data,
        )
        output_serializer = AdminPaymentHistoryResponseSerializer(history)
        return Response(output_serializer.data, status=status.HTTP_200_OK)


class AdminPaymentInvoiceAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, payment_id):
        invoice = SubscriptionInvoiceService.get_invoice_for_admin(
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
