"""
המסכים שהחניך רואה.

אין חשבון ואין סיסמה: הקישור הקבוצתי הוא ההרשאה להיבחן, והאסימון
האישי שנוצר בהזדהות הוא ההרשאה לראות את התוצאה.

הזדהות בשם בלבד היא החלטה מכוונת. חניך בסוף יום הדרכה לא יפתח
חשבון, והמבחן נועד ללמידה ולא לשמש ראיה משפטית.
"""

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.models import AuditAction, AuditLog
from apps.training.models import Enrollment, Trainee

from .models import ExamAnswer, ExamAttempt, ExamLink, ExamOption


def _find_link(token: str) -> ExamLink:
    """מאתר את הקישור, בלי לבדוק תוקף."""
    return get_object_or_404(
        ExamLink.objects.select_related("exam__training__project__client"), token=token
    )


def _open_link(request, token: str):
    """
    הקישור, אם עוד אפשר להיבחן דרכו.

    מחזיר זוג: הקישור, או None ובמקומו מסך «המבחן סגור». מי שמגיע
    באיחור צריך לקבל הסבר ולא דף שגיאה.
    """
    link = _find_link(token)
    if link.is_usable:
        return link, None

    page = render(request, "exams/closed.html", {
        "exam": link.exam,
        "training": link.exam.training,
        "reason": link.closed_reason,
    }, status=410)
    return None, page


def start(request, token):
    """מסך הפתיחה: החניך מזדהה בשמו."""
    link, closed = _open_link(request, token)
    if closed:
        return closed
    exam = link.exam

    if request.method != "POST":
        return render(request, "exams/start.html", {
            "link": link, "exam": exam,
            "training": exam.training,
            "client": exam.training.project.client,
        })

    name = " ".join(request.POST.get("full_name", "").split())
    if len(name) < 2:
        messages.error(request, "צריך להזין שם מלא.")
        return redirect("exams:start", token=token)

    existing = link.attempts.filter(full_name=name).first()
    if existing and existing.is_submitted:
        # ההגשה חד-פעמית לכל חניך במופע הזה. רענון בתאריך אחר הוא
        # מופע אחר, ושם ייפתח מבחן חדש.
        return render(request, "exams/already.html", {
            "exam": exam, "name": name,
            "training": exam.training,
        })

    attempt = existing or _open_attempt(link, name)
    return redirect("exams:fill", token=token, attempt_token=attempt.token)


def _open_attempt(link, name: str) -> ExamAttempt:
    """פותח מענה חדש, ומשייך לחניך קיים אם השם מוכר באימון."""
    training = link.exam.training
    trainee = (
        Trainee.objects.filter(
            full_name=name, enrollments__training=training
        ).first()
        or Trainee.objects.filter(full_name=name).first()
    )
    attempt = ExamAttempt.objects.create(link=link, full_name=name, trainee=trainee)
    for item in link.exam.items.all():
        ExamAnswer.objects.get_or_create(attempt=attempt, item=item)
    return attempt


def _get_attempt(link, attempt_token: str) -> ExamAttempt:
    return get_object_or_404(link.attempts, token=attempt_token)


def fill(request, token, attempt_token):
    """המבחן עצמו."""
    link, closed = _open_link(request, token)
    if closed:
        return closed
    attempt = _get_attempt(link, attempt_token)

    if attempt.is_submitted:
        return redirect("exams:result", token=token, attempt_token=attempt_token)

    answers = attempt.answers.select_related("item", "chosen").prefetch_related(
        "item__options"
    )

    if request.method == "POST":
        with transaction.atomic():
            for answer in answers:
                raw = request.POST.get(f"q{answer.item_id}", "").strip()
                answer.chosen = (
                    ExamOption.objects.filter(pk=raw, item=answer.item).first()
                    if raw.isdigit() else None
                )
                answer.save(update_fields=["chosen"])

        if request.POST.get("action") == "submit":
            missing = attempt.answers.filter(chosen__isnull=True).count()
            if missing:
                messages.error(
                    request, f"נשארו {missing} שאלות בלי תשובה. צריך לענות על כולן."
                )
                return redirect("exams:fill", token=token, attempt_token=attempt_token)
            return _submit(request, link, attempt, token)

        messages.success(request, "נשמר. אפשר להמשיך.")
        return redirect("exams:fill", token=token, attempt_token=attempt_token)

    return render(request, "exams/fill.html", {
        "link": link, "exam": link.exam, "attempt": attempt,
        "answers": answers,
        "training": link.exam.training,
        "client": link.exam.training.project.client,
    })


def _submit(request, link, attempt, token):
    attempt.submitted_at = timezone.now()
    attempt.save(update_fields=["submitted_at"])
    attempt.grade()
    attempt.publish_to_enrollment()

    AuditLog.record(
        actor=None, action=AuditAction.SEND, obj=attempt,
        note=f"{attempt.full_name} הגיש מבחן, ציון {attempt.score}",
    )
    return redirect("exams:result", token=token, attempt_token=attempt.token)


def result(request, token, attempt_token):
    """
    התוצאה האישית.

    הכתובת הזאת אישית ואינה ניתנת לניחוש, ולכן החניך יכול לחזור אליה
    בכיתה עם המדריך - גם אחרי שהמבחן עצמו נסגר. אין טעם לחסום מישהו
    מלראות את מה שהוא עצמו כתב.
    """
    link = _find_link(token)
    attempt = _get_attempt(link, attempt_token)
    if not attempt.is_submitted:
        return redirect("exams:fill", token=token, attempt_token=attempt_token)

    answers = attempt.answers.select_related("item", "chosen").prefetch_related(
        "item__options"
    )
    return render(request, "exams/result.html", {
        "link": link, "exam": link.exam, "attempt": attempt,
        "answers": answers,
        "right": sum(1 for a in answers if a.is_correct),
        "total": len(answers),
        "training": link.exam.training,
        "client": link.exam.training.project.client,
    })
