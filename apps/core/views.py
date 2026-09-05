"""
מסמכים להפצה — משוב חניך וסיכום אימון.

לכל מסמך שתי כתובות:
  תצוגה מקדימה ב-HTML  — לבדיקה מהירה בדפדפן לפני שליחה
  הורדת PDF            — הקובץ שנשלח ללקוח

הגישה למורשי המערכת בלבד. כל צפייה נרשמת ביומן הפעולות (דרישה 11.6).
"""

from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.encoding import iri_to_uri

from apps.feedback.models import FeedbackResponse, NoteType
from apps.summaries.models import TrainingSummary

from .models import AuditAction, AuditLog
from .pdf import PdfEngineUnavailable, render_pdf, safe_filename


def _pdf_response(pdf_bytes: bytes, filename: str) -> HttpResponse:
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    quoted = iri_to_uri(f"{filename}.pdf")
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quoted}"
    return response


def _engine_error(exc: PdfEngineUnavailable) -> HttpResponse:
    return HttpResponse(
        f"<h1>מנוע ה-PDF אינו זמין</h1><pre>{exc}</pre>",
        content_type="text/html; charset=utf-8",
        status=503,
    )


# ---------------------------------------------------------------- משוב

def _feedback_context(response: FeedbackResponse, *, preview: bool) -> dict:
    return {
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
