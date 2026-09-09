"""
מסמכים להפצה — משוב חניך וסיכום אימון.

לכל מסמך שתי כתובות:
  תצוגה מקדימה ב-HTML  — לבדיקה מהירה בדפדפן לפני שליחה
  הורדת PDF            — הקובץ שנשלח ללקוח

הגישה למורשי המערכת בלבד. כל צפייה נרשמת ביומן הפעולות (דרישה 11.6).
"""

import io
import zipfile

from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import iri_to_uri

from apps.feedback.models import FeedbackResponse, NoteType
from apps.summaries.models import TrainingSummary

from .models import AuditAction, AuditLog
from .pdf import (
    PdfEngineUnavailable,
    render_pdf,
    render_pdf_many,
    safe_filename,
    static_data_uri,
)


def _letterhead() -> dict:
    """נייר המכתבים — נוסף לכל מסמך שיוצא ללקוח."""
    from django.contrib.staticfiles.storage import staticfiles_storage

    from .models import CompanyProfile

    company = CompanyProfile.get()
    logo_url = (
        company.logo.url if company.logo
        else staticfiles_storage.url("brand/kollis-logo.svg")
    )
    return {
        "company": company,
        "logo_url": logo_url,
        # תבניות הכותרות של מנוע ההדפסה אינן פותרות כתובות יחסיות,
        # ולכן הלוגו והסמל מוטמעים בתוכן.
        "logo_data_uri": static_data_uri("brand/kollis-logo.svg"),
        "watermark_data_uri": static_data_uri("brand/kollis-watermark.svg"),
    }


def _pdf_response(pdf_bytes: bytes, filename: str) -> HttpResponse:
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    quoted = iri_to_uri(f"{filename}.pdf")
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quoted}"
    return response


# מספר המשובים בהורדה אחת. כל מסמך לוקח כשנייה, והשרת מנתק בקשה
# שנמשכת יותר משתי דקות — עדיף לעצור עם הסבר מאשר להיתקע באמצע.
BUNDLE_LIMIT = 40


def _zip_response(files: list[tuple[str, bytes]], filename: str) -> HttpResponse:
    """
    אורז קבצים לחבילה אחת להורדה.

    כל מסמך נשאר קובץ נפרד בתוך החבילה — לא מסמך אחד ארוך — כדי
    שאפשר יהיה לשלוח כל משוב לחניך שלו.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, content in files:
            bundle.writestr(name, content)

    response = HttpResponse(buffer.getvalue(), content_type="application/zip")
    quoted = iri_to_uri(f"{filename}.zip")
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quoted}"
    return response


def feedback_pdf_bundle(responses, *, actor) -> HttpResponse:
    """
    כמה משובים בהורדה אחת, כל אחד כקובץ PDF נפרד.

    משמש את הפעולה הקבוצתית במסך המשובים. הרינדור נעשה בהפעלה אחת
    של מנוע ההדפסה, ולכן עשרה משובים אינם לוקחים פי עשרה מאחד.
    """
    documents = []
    used_names: set[str] = set()
    for response in responses:
        name = safe_filename(
            "משוב",
            response.enrollment.trainee.full_name,
            response.enrollment.training.name,
        )
        # שני חניכים באותו שם היו דורסים זה את הקובץ של זה
        unique, serial = name, 2
        while f"{unique}.pdf" in used_names:
            unique, serial = f"{name} ({serial})", serial + 1
        used_names.add(f"{unique}.pdf")
        documents.append(
            (f"{unique}.pdf", "documents/feedback_doc.html",
             _feedback_context(response, preview=False))
        )

    files = render_pdf_many(documents)

    for response in responses:
        AuditLog.record(actor=actor, action=AuditAction.VIEW, obj=response,
                        note="הורדת PDF במסגרת הורדה קבוצתית")

    stamp = timezone.localtime().strftime("%Y-%m-%d")
    return _zip_response(files, safe_filename("משובים", stamp))


def _engine_error(exc: PdfEngineUnavailable) -> HttpResponse:
    return HttpResponse(
        f"<h1>מנוע ה-PDF אינו זמין</h1><pre>{exc}</pre>",
        content_type="text/html; charset=utf-8",
        status=503,
    )


# ---------------------------------------------------------------- משוב

def _feedback_context(response: FeedbackResponse, *, preview: bool) -> dict:
    return {
        **_letterhead(),
        "response": response,
        "form": response.assignment.form,
        "training": response.enrollment.training,
        "client": response.enrollment.training.project.client,
        "trainee": response.enrollment.trainee,
        "instructor": response.assignment.instructor,
        "ratings": response.ratings.select_related("form_criterion").order_by(
            "form_criterion__order"
        ),
        "improve_notes": response.notes.filter(note_type=NoteType.IMPROVE).order_by("order"),
        "maintain_notes": response.notes.filter(note_type=NoteType.MAINTAIN).order_by("order"),
        "preview": preview,
        "pdf_url": reverse("docs:feedback_pdf", args=[response.pk]),
    }


def _get_response(pk: int) -> FeedbackResponse:
    return get_object_or_404(
        FeedbackResponse.objects.select_related(
            "assignment__form__training__project__client",
            "assignment__instructor",
            "enrollment__trainee",
        ),
        pk=pk,
    )


@staff_member_required
def feedback_preview(request, pk):
    from django.shortcuts import render

    response = _get_response(pk)
    AuditLog.record(actor=request.user, action=AuditAction.VIEW, obj=response,
                    note="תצוגה מקדימה של מסמך המשוב")
    return render(request, "documents/feedback_doc.html",
                  _feedback_context(response, preview=True))


@staff_member_required
def feedback_pdf(request, pk):
    response = _get_response(pk)
    try:
        pdf_bytes = render_pdf("documents/feedback_doc.html",
                               _feedback_context(response, preview=False))
    except PdfEngineUnavailable as exc:
        return _engine_error(exc)

    AuditLog.record(actor=request.user, action=AuditAction.VIEW, obj=response,
                    note="הפקת PDF של מסמך המשוב")
    name = safe_filename("משוב", response.enrollment.trainee.full_name,
                         response.enrollment.training.name)
    return _pdf_response(pdf_bytes, name)


# ---------------------------------------------------------------- סיכום

def _summary_context(summary: TrainingSummary, *, preview: bool) -> dict:
    return {
        **_letterhead(),
        "summary": summary,
        "training": summary.training,
        "client": summary.client,
        "trainee_names": summary.trainee_names,
        "days": summary.training.days.order_by("day_number"),
        "exam_rows": summary.exam_rows,
        "criteria_averages": summary.criteria_averages(),
        "preview": preview,
        "pdf_url": reverse("docs:summary_pdf", args=[summary.pk]),
    }


def _get_summary(pk: int) -> TrainingSummary:
    return get_object_or_404(
        TrainingSummary.objects.select_related("training__project__client"), pk=pk
    )


@staff_member_required
def summary_preview(request, pk):
    from django.shortcuts import render

    summary = _get_summary(pk)
    AuditLog.record(actor=request.user, action=AuditAction.VIEW, obj=summary,
                    note="תצוגה מקדימה של מסמך הסיכום")
    return render(request, "documents/summary_doc.html",
                  _summary_context(summary, preview=True))


# ---------------------------------------------------------------- תעודה

def _certificate_context(enrollment, *, preview: bool) -> dict:
    from django.contrib.staticfiles.storage import staticfiles_storage

    from apps.certificates.models import CertificateTemplate
    from apps.certificates.qr import qr_svg

    training = enrollment.training
    trainee = enrollment.trainee
    template = training.certificate_template or CertificateTemplate.get_default()
    if template is None:
        template = CertificateTemplate(name="ברירת מחדל")   # לא נשמר — רק לתצוגה

    issue_date = (
        enrollment.certificate_issued_at.date()
        if enrollment.certificate_issued_at
        else (training.end_date or training.start_date or timezone.localdate())
    )
    course = training.certificate_course_name or training.name

    fields = {
        "trainee": trainee.full_name,
        "course": course,
        "client": training.project.client.name,
        "date": f"{issue_date.day}.{issue_date.month}.{issue_date.year}",
        "training": training.name,
    }

    logo_url = (
        template.logo.url if template.logo
        else staticfiles_storage.url("brand/kollis-logo.svg")
    )

    return {
        "template": template,
        "enrollment": enrollment,
        "trainee": trainee,
        "training": training,
        "client": training.project.client,
        "statement": template.render_body(
            fields, female=(trainee.gender == "female")
        ),
        "issue_date": fields["date"],
        "logo_url": logo_url,
        "extra_logos": template.extra_logos.all() if template.pk else [],
        "qr_svg": qr_svg(template.render_qr(fields)),
        "preview": preview,
    }


def _get_enrollment(pk: int):
    from apps.training.models import Enrollment

    return get_object_or_404(
        Enrollment.objects.select_related(
            "trainee", "training__project__client", "training__certificate_template"
        ),
        pk=pk,
    )


@staff_member_required
def certificate_preview(request, pk):
    from django.shortcuts import render

    enrollment = _get_enrollment(pk)
    AuditLog.record(actor=request.user, action=AuditAction.VIEW, obj=enrollment,
                    note="תצוגה מקדימה של תעודה")
    return render(request, "documents/certificate.html",
                  _certificate_context(enrollment, preview=True))


@staff_member_required
def certificate_pdf(request, pk):
    enrollment = _get_enrollment(pk)
    try:
        pdf_bytes = render_pdf(
            "documents/certificate.html",
            _certificate_context(enrollment, preview=False),
            landscape=True,
            letterhead=False,   # התעודה מעצבת את עצמה במלואה
        )
    except PdfEngineUnavailable as exc:
        return _engine_error(exc)

    if enrollment.certificate_issued_at is None:
        enrollment.certificate_issued_at = timezone.now()
        enrollment.save(update_fields=["certificate_issued_at"])

    AuditLog.record(actor=request.user, action=AuditAction.VIEW, obj=enrollment,
                    note="הפקת תעודה")
    name = safe_filename("תעודה", enrollment.trainee.full_name,
                         enrollment.training.name)
    return _pdf_response(pdf_bytes, name)


@staff_member_required
def summary_pdf(request, pk):
    summary = _get_summary(pk)
    try:
        pdf_bytes = render_pdf("documents/summary_doc.html",
                               _summary_context(summary, preview=False))
    except PdfEngineUnavailable as exc:
        return _engine_error(exc)

    AuditLog.record(actor=request.user, action=AuditAction.VIEW, obj=summary,
                    note="הפקת PDF של מסמך הסיכום")
    name = safe_filename("סיכום", summary.training.name, summary.client.name)
    return _pdf_response(pdf_bytes, name)
