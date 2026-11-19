"""
טופס מילוי המשוב של המדריך.

אין כאן חשבון ואין סיסמה — הקישור האישי הוא ההרשאה (תשובות 1.3, 11.5).
המסכים בנויים לטלפון: המדריך פותח, ממלא חניך אחרי חניך, ושולח בסוף.
"""

from django.contrib import messages
from django.db import models, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.models import AuditAction, AuditLog
from apps.training.models import Enrollment, Trainee

from .notifications import notify_feedback_submitted

from .models import (
    MIN_NOTES_PER_TYPE,
    FeedbackAssignment,
    FeedbackNote,
    FeedbackRating,
    FeedbackResponse,
    NoteType,
    ResponseStatus,
)


def _get_assignment(token: str) -> FeedbackAssignment:
    assignment = get_object_or_404(
        FeedbackAssignment.objects.select_related(
            "form__training__project__client", "instructor"
        ),
        token=token,
    )
    if not assignment.is_usable:
        raise Http404("הקישור אינו בתוקף")
    if assignment.opened_at is None:
        assignment.opened_at = timezone.now()
        assignment.save(update_fields=["opened_at"])
    return assignment


def _get_or_create_response(assignment, enrollment) -> FeedbackResponse:
    response, created = FeedbackResponse.objects.get_or_create(
        assignment=assignment, enrollment=enrollment
    )
    if created or not response.ratings.exists():
        for item in assignment.form.items.all():
            FeedbackRating.objects.get_or_create(response=response, form_criterion=item)
    return response


# ---------------------------------------------------------------- מסכים

def new_trainee(request, token):
    """
    משבצת מילוי ריקה: המדריך מזין את שם החניך, ומשם ממשיך למשוב עצמו.

    פתוח רק כשהתבנית מסומנת לכך. חניך ששמו והיחידה שלו כבר קיימים
    משויך לרשומה הקיימת — אחרת כל אימון היה יוצר כפילות, וההיסטוריה
    של החניך (דרישה 4.4) הייתה נשברת.
    """
    assignment = _get_assignment(token)
    form = assignment.form
    training = form.training

    if not form.instructor_adds_trainees:
        return redirect("feedback:overview", token=token)

    if request.method != "POST":
        # הספירה היא של המדריך הזה בלבד, לא של כל האימון
        done = assignment.own_enrollments().count()
        return render(request, "feedback/new_trainee.html", {
            "assignment": assignment,
            "form": form,
            "training": training,
            "client": training.project.client,
            "slot_number": done + 1,
            "expected": assignment.slots_expected,
        })

    full_name = " ".join(request.POST.get("full_name", "").split())
    organization = " ".join(request.POST.get("organization", "").split())

    if not full_name:
        messages.error(request, "צריך להזין שם מלא.")
        return redirect("feedback:new_trainee", token=token)

    trainee = Trainee.objects.filter(
        full_name__iexact=full_name, organization__iexact=organization
    ).first()
    if trainee is None:
        trainee = Trainee.objects.create(
            full_name=full_name, organization=organization, country=training.project.country
        )

    existing = Enrollment.objects.filter(training=training, trainee=trainee).first()
    if existing is not None:
        messages.error(request, f"{full_name} כבר ברשימה.")
        return redirect("feedback:fill", token=token, enrollment_id=existing.id)

    next_serial = (
        training.enrollments.aggregate(models.Max("serial"))["serial__max"] or 0
    ) + 1
    enrollment = Enrollment.objects.create(
        training=training, trainee=trainee, serial=next_serial, added_via_link=True
    )

    AuditLog.record(
        actor=None,
        action=AuditAction.CREATE,
        obj=trainee,
        note=f"נוסף לאימון «{training.name}» על ידי המדריך "
             f"{assignment.instructor.full_name} דרך קישור המשוב",
    )
    # ישר למילוי המשוב עליו — זו הפעולה שהמדריך התכוון אליה
    return redirect("feedback:fill", token=token, enrollment_id=enrollment.id)


def remove_trainee(request, token, enrollment_id):
    """
    הסרת חניך שהמדריך הוסיף בטעות. אפשרית רק כל עוד המשוב עליו לא הוגש,
    ורק לחניך שהמדריך עצמו הוסיף — לא לרשימה שהגיעה ממרכז התפעול.
    """
    assignment = _get_assignment(token)
    if request.method != "POST":
        return redirect("feedback:overview", token=token)

    enrollment = get_object_or_404(
        Enrollment, pk=enrollment_id, training=assignment.form.training
    )

    if not enrollment.added_via_link:
        messages.error(request, "אפשר להסיר רק חניך שהוזן מכאן.")
        return redirect("feedback:overview", token=token)

    submitted = FeedbackResponse.objects.filter(
        enrollment=enrollment, assignment=assignment
    ).exclude(status=ResponseStatus.DRAFT).exists()
    if submitted:
        messages.error(request, "המשוב על החניך הזה כבר הוגש ולכן אי אפשר להסיר אותו.")
        return redirect("feedback:overview", token=token)

    name = enrollment.trainee.full_name
    FeedbackResponse.objects.filter(enrollment=enrollment, assignment=assignment).delete()
    enrollment.delete()

    messages.success(request, f"{name} הוסר מהרשימה.")
    return redirect("feedback:overview", token=token)


def overview(request, token):
    """מסך הפתיחה: פרטי האימון ורשימת החניכים למילוי."""
    assignment = _get_assignment(token)
    form = assignment.form
    training = form.training

    rows = []
    for enrollment in assignment.own_enrollments():
        response = FeedbackResponse.objects.filter(
            assignment=assignment, enrollment=enrollment
        ).first()
        if response is None:
            state, missing = "not_started", None
        elif response.status != ResponseStatus.DRAFT:
            state, missing = "submitted", []
        else:
            missing = response.missing_for_submit()
            state = "draft" if missing else "ready"
        rows.append({
            "enrollment": enrollment,
            "trainee": enrollment.trainee,
            "response": response,
            "state": state,
            "missing_count": len(missing) if missing else 0,
        })

    all_ready = bool(rows) and all(r["state"] in ("ready", "submitted") for r in rows)
    already_submitted = bool(rows) and all(r["state"] == "submitted" for r in rows)
    can_add_trainees = form.instructor_adds_trainees and not already_submitted

    # משבצות ריקות: כמה משובים המדריך עוד אמור למלא כדי להגיע למספר שנקבע.
    # כשלא נקבע מספר מראש אין משבצות ריקות — יש קישור «הוספת חניך נוסף»,
    # והמדריך מגיש כשסיים. אחרת הוא היה נחסם עד שימלא מספר שרירותי.
    empty_slots = []
    if can_add_trainees and not assignment.is_open_ended:
        missing = assignment.slots_expected - len(rows)
        empty_slots = list(range(len(rows) + 1, len(rows) + 1 + max(0, missing)))

    return render(request, "feedback/overview.html", {
        "assignment": assignment,
        "form": form,
        "training": training,
        "client": training.project.client,
        "rows": rows,
        "all_ready": all_ready and not empty_slots,
        "already_submitted": already_submitted,
        "can_add_trainees": can_add_trainees,
        "empty_slots": empty_slots,
        "expected": assignment.slots_expected,
    })


def fill(request, token, enrollment_id):
    """מילוי המשוב על חניך אחד."""
    assignment = _get_assignment(token)
    form = assignment.form
    enrollment = get_object_or_404(
        Enrollment.objects.select_related("trainee"),
        pk=enrollment_id,
        training=form.training,
    )
    response = _get_or_create_response(assignment, enrollment)

    if request.method == "POST":
        if not response.is_editable_by_instructor:
            messages.error(request, "המשוב כבר הוגש ואינו ניתן לעריכה מכאן.")
            return redirect("feedback:overview", token=token)

        with transaction.atomic():
            for rating in response.ratings.select_related("form_criterion"):
                raw_score = request.POST.get(f"score_{rating.form_criterion_id}", "").strip()
                rating.score = int(raw_score) if raw_score.isdigit() else None
                rating.comment = request.POST.get(f"comment_{rating.form_criterion_id}", "").strip()
                rating.save(update_fields=["score", "comment"])

            if form.include_exam_score:
                raw_exam = request.POST.get("exam_score", "").strip()
                response.exam_score = int(raw_exam) if raw_exam.isdigit() else None
                response.save(update_fields=["exam_score", "updated_at"])

            for note_type in (NoteType.IMPROVE, NoteType.MAINTAIN):
                texts = [
                    t.strip()
                    for t in request.POST.getlist(f"note_{note_type}")
                    if t.strip()
                ]
                response.notes.filter(note_type=note_type).delete()
                FeedbackNote.objects.bulk_create([
                    FeedbackNote(response=response, note_type=note_type, text=text, order=index)
                    for index, text in enumerate(texts)
                ])

        if request.POST.get("action") == "next":
            messages.success(request, f"נשמר: {enrollment.trainee.full_name}")
            return redirect("feedback:overview", token=token)

        messages.success(request, "נשמר.")
        return redirect("feedback:fill", token=token, enrollment_id=enrollment.id)

    ratings = list(response.ratings.select_related("form_criterion").order_by("form_criterion__order"))
    improve = list(response.notes.filter(note_type=NoteType.IMPROVE).order_by("order"))
    maintain = list(response.notes.filter(note_type=NoteType.MAINTAIN).order_by("order"))

    # תמיד להציג לפחות את מספר השדות הנדרש
    while len(improve) < MIN_NOTES_PER_TYPE:
        improve.append(None)
    while len(maintain) < MIN_NOTES_PER_TYPE:
        maintain.append(None)

    return render(request, "feedback/fill.html", {
        "assignment": assignment,
        "form": form,
        "training": form.training,
        "client": form.training.project.client,
        "enrollment": enrollment,
        "trainee": enrollment.trainee,
        "response": response,
        "ratings": ratings,
        "improve_notes": improve,
        "maintain_notes": maintain,
        "score_range": [1, 2, 3, 4, 5],
        "min_notes": MIN_NOTES_PER_TYPE,
        "missing": response.missing_for_submit(),
    })


def submit_all(request, token):
    """שליחה סופית של כל המשובים של המדריך באימון הזה."""
    assignment = _get_assignment(token)
    if request.method != "POST":
        return redirect("feedback:overview", token=token)

    responses = list(
        FeedbackResponse.objects.filter(
            assignment=assignment, status=ResponseStatus.DRAFT
        ).select_related("enrollment__trainee")
    )

    blocked = []
    for response in responses:
        problems = response.missing_for_submit()
        if problems:
            blocked.append((response.enrollment.trainee.full_name, problems))

    if blocked:
        for name, problems in blocked:
            messages.error(request, f"{name}: {problems[0]}")
        return redirect("feedback:overview", token=token)

    with transaction.atomic():
        for response in responses:
            response.submit()
        assignment.sent_at = assignment.sent_at or timezone.now()
        assignment.save(update_fields=["sent_at"])

    AuditLog.record(
        actor=None,
        action=AuditAction.SEND,
        obj=assignment,
        note=f"המדריך {assignment.instructor.full_name} שלח {len(responses)} משובים",
    )

    # ההתראה נשלחת אחרי שהכול נשמר, ולעולם לא מפילה את ההגשה
    notify_feedback_submitted(assignment, len(responses))

    return redirect("feedback:done", token=token)


def done(request, token):
    assignment = _get_assignment(token)
    return render(request, "feedback/done.html", {
        "assignment": assignment,
        "training": assignment.form.training,
    })
