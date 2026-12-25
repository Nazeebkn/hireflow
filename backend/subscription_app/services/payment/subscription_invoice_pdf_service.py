from html import escape
from io import BytesIO

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


class SubscriptionInvoicePDFService:
    @staticmethod
    def render(invoice):
        output = BytesIO()
        document = SimpleDocTemplate(
            output,
            pagesize=letter,
            rightMargin=0.65 * inch,
            leftMargin=0.65 * inch,
            topMargin=0.6 * inch,
            bottomMargin=0.6 * inch,
            title=invoice.invoice_number,
        )
        base_styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "SubscriptionInvoiceTitle",
            parent=base_styles["Title"],
            alignment=TA_LEFT,
            textColor=colors.HexColor("#172554"),
            fontSize=20,
            leading=24,
            spaceAfter=4,
        )
        section_style = ParagraphStyle(
            "SubscriptionInvoiceSection",
            parent=base_styles["Heading2"],
            textColor=colors.HexColor("#172554"),
            fontSize=11,
            leading=14,
            spaceBefore=10,
            spaceAfter=5,
        )
        body_style = ParagraphStyle(
            "SubscriptionInvoiceBody",
            parent=base_styles["BodyText"],
            fontSize=9,
            leading=13,
        )
        label_style = ParagraphStyle(
            "SubscriptionInvoiceLabel",
            parent=body_style,
            textColor=colors.HexColor("#475569"),
        )
        amount_style = ParagraphStyle(
            "SubscriptionInvoiceAmount",
            parent=body_style,
            alignment=TA_RIGHT,
            fontName="Helvetica-Bold",
        )

        def paragraph(value, style=body_style):
            safe_value = escape(str(value)).replace("\n", "<br/>")
            return Paragraph(safe_value, style)

        issue_date = invoice.issue_date.strftime("%d %b %Y")
        payment_date = timezone.localtime(
            invoice.payment_date_snapshot
        ).strftime("%d %b %Y, %I:%M %p %Z")
        story = [
            Paragraph("Subscription Invoice", title_style),
            paragraph("Non-GST invoice", label_style),
            Spacer(1, 14),
        ]

        invoice_details = Table(
            [
                [
                    paragraph("Invoice number", label_style),
                    paragraph(invoice.invoice_number),
                    paragraph("Issue date", label_style),
                    paragraph(issue_date),
                ],
            ],
            colWidths=[1.05 * inch, 2.45 * inch, 0.75 * inch, 1.65 * inch],
        )
        invoice_details.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.extend(
            [
                invoice_details,
                Paragraph("Bill to", section_style),
                paragraph(invoice.company_name_snapshot),
                paragraph(invoice.contact_person_snapshot),
                paragraph(invoice.address_snapshot),
                Paragraph("Transaction details", section_style),
                paragraph(invoice.transaction_description_snapshot),
                Spacer(1, 12),
            ]
        )

        amount = (
            f"{invoice.amount_snapshot:,.2f} "
            f"{invoice.currency_snapshot}"
        )
        details_rows = [
            [paragraph("Payment date", label_style), paragraph(payment_date)],
            [paragraph("Payment type", label_style), paragraph(invoice.payment_type_snapshot)],
            [paragraph("Amount", label_style), paragraph(amount, amount_style)],
        ]
        if invoice.razorpay_order_id_snapshot:
            details_rows.append(
                [
                    paragraph("Razorpay order reference", label_style),
                    paragraph(invoice.razorpay_order_id_snapshot),
                ]
            )
        if invoice.razorpay_payment_id_snapshot:
            details_rows.append(
                [
                    paragraph("Razorpay payment reference", label_style),
                    paragraph(invoice.razorpay_payment_id_snapshot),
                ]
            )

        details_table = Table(
            details_rows,
            colWidths=[2.0 * inch, 4.0 * inch],
        )
        details_table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, -2), 0.35, colors.HexColor("#E2E8F0")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(details_table)
        document.build(story)
        output.seek(0)
        return output
