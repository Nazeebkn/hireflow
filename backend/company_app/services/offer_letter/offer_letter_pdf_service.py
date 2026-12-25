import hashlib
import json
import logging
import time
from html import escape
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import transaction
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from company_app.models import OfferLetter

logger = logging.getLogger(__name__)

OFFER_PDF_TEMPLATE_VERSION = 1
OFFER_PDF_CONTENT_FIELDS = (
    "salary_ctc",
    "salary_currency",
    "employment_type",
    "joining_date",
    "work_location",
    "department",
    "probation_period_months",
    "working_hours_per_week",
    "offer_expiry_date",
    "terms_and_conditions",
    "authorized_signatory_name",
    "authorized_signatory_designation",
    "authorized_signatory_email",
)


def _log_offer_timing(event, offer, request_id, started_at, **details):
    if request_id is None:
        return
    logger.info(
        event,
        extra={
            "offer_id": offer.pk,
            "request_id": request_id,
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
            **details,
        },
    )


def get_offer_pdf_checksum(offer, request_id=None, stage=""):
    started_at = time.perf_counter()
    company_logo = offer.company.company_logo
    content = {
        "template_version": OFFER_PDF_TEMPLATE_VERSION,
        "offer": {
            field: getattr(offer, field)
            for field in OFFER_PDF_CONTENT_FIELDS
        },
        "company": {
            "name": offer.company.company_name,
            "logo": (
                {
                    "name": company_logo.name,
                    "url": company_logo.url,
                }
                if company_logo
                else None
            ),
        },
        "candidate": {
            "first_name": offer.candidate.first_name,
            "last_name": offer.candidate.last_name,
            "email": offer.candidate.user.email,
        },
        "job": {
            "title": offer.job.title,
            "position": offer.job.position,
        },
    }
    encoded_content = json.dumps(
        content,
        default=str,
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    checksum = hashlib.sha256(encoded_content).hexdigest()
    _log_offer_timing(
        "offer_pdf_checksum_calculation",
        offer,
        request_id,
        started_at,
        stage=stage,
    )
    return checksum


def is_offer_pdf_current(
    offer,
    request_id=None,
    current_checksum=None,
):
    if not offer.generated_pdf or not offer.generated_pdf_checksum:
        return False
    if current_checksum is None:
        current_checksum = get_offer_pdf_checksum(
            offer,
            request_id,
            "freshness_check",
        )
    return bool(
            offer.generated_pdf_checksum == current_checksum
    )


def get_offer_pdf_bytes(
    offer,
    *,
    allow_regeneration=False,
    request_id=None,
    current_checksum=None,
):
    if not offer.generated_pdf:
        if allow_regeneration:
            return save_offer_pdf(
                offer,
                request_id=request_id,
                checksum=current_checksum,
            )
        raise FileNotFoundError("Offer PDF has not been generated.")

    if (
        offer.status == OfferLetter.OfferStatus.DRAFT
        and not is_offer_pdf_current(
            offer,
            request_id,
            current_checksum,
        )
    ):
        if allow_regeneration:
            return save_offer_pdf(
                offer,
                request_id=request_id,
                checksum=current_checksum,
            )
        raise ValueError("The draft offer PDF is out of date.")

    try:
        read_started = time.perf_counter()
        read_succeeded = False
        try:
            with offer.generated_pdf.open("rb") as pdf_file:
                pdf_content = pdf_file.read()
            read_succeeded = True
        finally:
            _log_offer_timing(
                "offer_pdf_storage_read",
                offer,
                request_id,
                read_started,
                outcome="success" if read_succeeded else "failed",
                bytes=len(pdf_content) if read_succeeded else 0,
            )
        return pdf_content
    except OSError:
        if (
            not allow_regeneration
            or offer.status != OfferLetter.OfferStatus.DRAFT
        ):
            raise
        logger.info(
            "offer_pdf_storage_miss",
            extra={"offer_id": offer.pk, "request_id": request_id},
        )
        return save_offer_pdf(
            offer,
            request_id=request_id,
            checksum=current_checksum,
        )


def _paragraph_text(value):
    return escape(str(value)).replace("\n", "<br/>")


def generate_offer_pdf_bytes(offer):
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=letter,
        rightMargin=0.7 * inch,
        leftMargin=0.7 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title=f"Offer Letter - {offer.job.title}",
        author=offer.company.company_name,
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="OfferTitle",
        parent=styles["Title"],
        textColor=colors.HexColor("#173B63"),
        alignment=TA_CENTER,
        spaceAfter=18,
    ))
    styles.add(ParagraphStyle(
        name="OfferSection",
        parent=styles["Heading2"],
        textColor=colors.HexColor("#173B63"),
        spaceBefore=12,
        spaceAfter=6,
    ))

    story = []
    if offer.company.company_logo:
        with offer.company.company_logo.open("rb") as logo_file:
            logo = Image(BytesIO(logo_file.read()), width=1.5 * inch, height=0.75 * inch)
        logo.hAlign = "CENTER"
        story.extend((logo, Spacer(1, 10)))

    story.append(Paragraph(_paragraph_text(offer.company.company_name), styles["OfferTitle"]))
    story.append(Paragraph("EMPLOYMENT OFFER", styles["Heading1"]))
    story.append(Spacer(1, 10))
    story.append(Paragraph(
        f"Dear {_paragraph_text(offer.candidate.first_name)} "
        f"{_paragraph_text(offer.candidate.last_name)},",
        styles["BodyText"],
    ))
    story.append(Paragraph(
        f"Candidate email: {_paragraph_text(offer.candidate.user.email)}",
        styles["BodyText"],
    ))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        f"We are pleased to offer you the position of "
        f"<b>{_paragraph_text(offer.job.title)}</b> at "
        f"<b>{_paragraph_text(offer.company.company_name)}</b>.",
        styles["BodyText"],
    ))

    story.append(Paragraph("Offer Details", styles["OfferSection"]))
    details = (
        ("Position", offer.job.title),
        ("Department", offer.department or offer.job.position or "Not specified"),
        ("Employment type", offer.get_employment_type_display()),
        ("Salary / CTC", f"{offer.salary_currency} {offer.salary_ctc:,.2f}"),
        ("Joining date", offer.joining_date.strftime("%B %d, %Y")),
        ("Work location", offer.work_location),
        ("Probation period", f"{offer.probation_period_months} months"),
        ("Working hours", f"{offer.working_hours_per_week} hours per week"),
        ("Offer valid until", offer.offer_expiry_date.strftime("%B %d, %Y")),
    )
    detail_table = Table(
        [
            [
                Paragraph(f"<b>{_paragraph_text(label)}</b>", styles["BodyText"]),
                Paragraph(_paragraph_text(value), styles["BodyText"]),
            ]
            for label, value in details
        ],
        colWidths=(2 * inch, 4.7 * inch),
        hAlign="LEFT",
    )
    detail_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFF4F9")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D4DEE8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(detail_table)
    story.append(Paragraph("Terms and Conditions", styles["OfferSection"]))
    story.append(Paragraph(
        _paragraph_text(offer.terms_and_conditions).replace("\n", "<br/>"),
        styles["BodyText"],
    ))
    story.extend((
        Spacer(1, 24),
        Paragraph("Sincerely,", styles["BodyText"]),
        Spacer(1, 26),
        Paragraph(f"<b>{_paragraph_text(offer.authorized_signatory_name)}</b>", styles["BodyText"]),
        Paragraph(_paragraph_text(offer.authorized_signatory_designation), styles["BodyText"]),
        Paragraph(_paragraph_text(offer.company.company_name), styles["BodyText"]),
    ))
    if offer.authorized_signatory_email:
        story.append(Paragraph(
            _paragraph_text(offer.authorized_signatory_email),
            styles["BodyText"],
        ))
    document.build(story)
    return output.getvalue()


def save_offer_pdf(offer, request_id=None, checksum=None):
    generation_started = time.perf_counter()
    generation_succeeded = False
    try:
        pdf_content = generate_offer_pdf_bytes(offer)
        generation_succeeded = True
    finally:
        _log_offer_timing(
            "offer_pdf_generation",
            offer,
            request_id,
            generation_started,
            outcome="success" if generation_succeeded else "failed",
        )
    generation_duration_ms = round(
        (time.perf_counter() - generation_started) * 1000,
        2,
    )
    if checksum is None:
        checksum = get_offer_pdf_checksum(offer, request_id, "pdf_save")
    previous_name = offer.generated_pdf.name if offer.generated_pdf else None
    storage_started = time.perf_counter()
    storage_succeeded = False
    try:
        offer.generated_pdf.save(
            f"offer-letter-{offer.pk}.pdf",
            ContentFile(pdf_content),
            save=False,
        )
        storage_succeeded = True
    finally:
        _log_offer_timing(
            "offer_pdf_storage_save",
            offer,
            request_id,
            storage_started,
            outcome="success" if storage_succeeded else "failed",
        )
    storage_duration_ms = round(
        (time.perf_counter() - storage_started) * 1000,
        2,
    )
    offer.generated_pdf_checksum = checksum
    offer.save(
        update_fields=(
            "generated_pdf",
            "generated_pdf_checksum",
            "updated_at",
        )
    )
    if previous_name and previous_name != offer.generated_pdf.name:
        storage = offer.generated_pdf.storage
        transaction.on_commit(lambda: storage.delete(previous_name))
    logger.info(
        "offer_pdf_generation_complete",
        extra={
            "offer_id": offer.pk,
            "request_id": request_id,
            "generation_ms": generation_duration_ms,
            "storage_save_ms": storage_duration_ms,
            "bytes": len(pdf_content),
        },
    )
    return pdf_content
