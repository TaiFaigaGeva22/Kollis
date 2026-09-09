from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from apps.core.admin_utils import (
    AMBER,
    GREEN,
    GREY,
    RED,
    bullet_list,
    copyable_link,
    links,
    send_buttons,
    simple_table,
    tag,
)

from .models import (
    Criterion,
    FeedbackAssignment,
    FeedbackForm,
    FeedbackFormCriterion,
    FeedbackNote,
    FeedbackRating,
    FeedbackResponse,
    ResponseStatus,
)


@admin.register(Criterion)
class CriterionAdmin(admin.ModelAdmin):
    """
    מאגר הקריטריונים — פתוח להוספה ולעריכה בכל רגע.
    קריטריון שיצא משימוש: להוריד את הסימון «פעיל», לא למחוק.
    """

    list_display = ("title", "category", "training_types_display", "is_active", "order")
    list_editable = ("is_active", "order")
    list_filter = ("is_active", "category", "training_types")
    search_fields = ("title", "description", "category")
    filter_horizontal = ("training_types",)
    ordering = ("order", "title")

    fieldsets = (
        (None, {
            "fields": ("title", "description"),
            "description": "הכותרת היא השורה הראשונה בטבלת המשוב; "
                           "המשפט המפרט מופיע מתחתיה.",
        }),
        ("שיוך", {"fields": ("category", "training_types")}),
        ("תצוגה", {"fields": ("is_active", "order")}),
    )

    @admin.display(description="סוגי הדרכה")
    def training_types_display(self, obj):
        names = [t.name for t in obj.training_types.all()]
        return "، ".join(names) if names else "כל הסוגים"


class FeedbackFormCriterionInline(admin.TabularInline):
    """
    בחירת הקריטריונים שייכנסו למשוב.

    יש כאן שדה אחד בלבד: הקריטריון. הכותרת, הפירוט והסדר נשמרים לבד
    בשמירה, ולכן אין מה להקליד. הנוסח מוצג לצד הבחירה כדי לראות בדיוק
    מה יופיע למדריך.
    """

    model = FeedbackFormCriterion
    extra = 3
    autocomplete_fields = ("criterion",)
    fields = ("criterion", "preview_display", "order")
    readonly_fields = ("preview_display",)
    ordering = ("order",)
    verbose_name = "קריטריון במשוב"
    verbose_name_plural = "קריטריונים במשוב — לבחור מהמאגר ולשמור"

    @admin.display(description="כפי שיופיע במשוב")
    def preview_display(self, obj):
        if not obj.pk:
            return tag("ייקבע לפי הקריטריון שייבחר", GREY)
        if not obj.preview:
            return tag("הקריטריון נמחק מהמאגר", RED)
        return obj.preview


def assignment_message(assignment) -> str:
    """ההודעה שנשלחת למדריך יחד עם הקישור."""
    training = assignment.form.training
    client = training.project.client
    dates = training.date_range_display
    when = f" ({dates})" if dates else ""
    return (
        f"שלום {assignment.instructor.full_name},\n"
        f"מצורף קישור למילוי משוב על אימון «{training.name}» "
        f"עבור {client.name}{when}.\n"
        f"הקישור אישי ומרכז את כל החניכים שלך באימון:\n"
        f"{assignment.url}\n"
        f"תודה, צוות Kollis"
    )


def assignment_send_buttons(assignment):
    instructor = assignment.instructor
    return send_buttons(
        url=assignment.url,
        phone=instructor.phone,
        email=instructor.email,
        message=assignment_message(assignment),
        subject=f"משוב לאימון {assignment.form.training.name}",
    )


def assignment_progress(assignment):
    """כמה משובים כבר הוגשו מתוך כמה חניכים."""
    total = assignment.form.training.enrollments.count()
    if not total:
        return tag("אין חניכים באימון", AMBER)

    done = assignment.responses.exclude(status=ResponseStatus.DRAFT).count()
    started = assignment.responses.count()

    if done == total:
        return tag(f"הוגש · {done}/{total}", GREEN, bold=True)
    if assignment.opened_at is None:
        return tag("טרם נפתח", GREY)
    return tag(f"בתהליך · {started}/{total} התחיל, {done} הוגש", AMBER)


class FeedbackAssignmentInline(admin.TabularInline):
    model = FeedbackAssignment
    extra = 0
    autocomplete_fields = ("instructor",)
    readonly_fields = ("send_display", "link_display", "progress_display", "opened_at")
    fields = (
        "instructor", "send_display", "link_display", "progress_display",
        "sent_at", "is_revoked",
    )

    @admin.display(description="שליחה")
    def send_display(self, obj):
        if not obj.pk:
            return tag("יופיע אחרי שמירה", GREY)
        if not obj.is_usable:
            return tag("הקישור אינו בתוקף", RED)
        return assignment_send_buttons(obj)

    @admin.display(description="או להעתיק ידנית")
    def link_display(self, obj):
        if not obj.pk:
            return tag("הקישור ייווצר אחרי שמירה", GREY)
        if not obj.is_usable:
            return tag("הקישור אינו בתוקף", RED)
        return copyable_link(obj.url)

    @admin.display(description="מצב המילוי")
    def progress_display(self, obj):
        if not obj.pk:
            return "—"
        return assignment_progress(obj)


@admin.register(FeedbackForm)
class FeedbackFormAdmin(admin.ModelAdmin):
    list_display = ("__str__", "training", "status", "criteria_count", "assignment_count")
    list_filter = ("status", "training__project__training_type")
    search_fields = ("title", "training__name", "training__project__client__name")
    autocomplete_fields = ("training",)
    inlines = [FeedbackFormCriterionInline, FeedbackAssignmentInline]
    readonly_fields = ("from_training_display",)
    fieldsets = (
        (None, {"fields": ("training", "status")}),
        ("נשלף מהאימון", {
            "fields": ("from_training_display",),
            "description": "כותרת, סוגי רכב ומספר חניכים נלקחים מהאימון. "
                           "לשינוי — לערוך את האימון.",
        }),
        ("תוכן הטופס", {"fields": ("include_exam_score", "notes_to_instructor")}),
        ("רשימת החניכים", {
            "fields": ("instructor_adds_trainees",),
            "description": "כברירת מחדל המדריך מזין את שמות החניכים בעצמו, "
                           "ומספר המשבצות שיראה נקבע לפי «מספר חניכים» באימון. "
                           "לבטל את הסימון רק אם הזנת את הרשימה מראש.",
        }),
        ("חריג", {
            "fields": ("title",),
            "classes": ("collapse",),
        }),
    )

    @admin.display(description="פרטים מהאימון")
    def from_training_display(self, obj):
        if not obj.pk:
            return tag("יוצג אחרי בחירת אימון ושמירה", GREY)
        rows = [
            ("כותרת המסמך", obj.display_title),
            ("שורה שנייה", obj.subtitle),
            ("סוגי רכב", obj.vehicle_display or "לא נבחרו"),
            ("מספר חניכים", obj.slots_expected or "לא הוגדר"),
        ]
        return simple_table(("שדה", "ערך"), rows)

    @admin.display(description="קריטריונים")
    def criteria_count(self, obj):
        return obj.items.count()

    @admin.display(description="מדריכים")
    def assignment_count(self, obj):
        return obj.assignments.count()


class FeedbackRatingInline(admin.TabularInline):
    model = FeedbackRating
    extra = 0
    fields = ("form_criterion", "score", "comment")
    readonly_fields = ("form_criterion",)
    can_delete = False


class FeedbackNoteInline(admin.TabularInline):
    model = FeedbackNote
    extra = 0
    fields = ("note_type", "order", "text")


@admin.register(FeedbackResponse)
class FeedbackResponseAdmin(admin.ModelAdmin):
    """
    מסך הבקרה של תשובה 5.11 — מורשה עובר על המשוב, עורך אם צריך, ומאשר.
    עריכה אפשרית גם אחרי האישור.
    """

    list_display = (
        "trainee_display", "instructor_display", "training_display",
        "status", "average_display", "submitted_at",
    )
    list_filter = ("status", "assignment__form__training")
    search_fields = (
        "enrollment__trainee__full_name",
        "assignment__instructor__full_name",
        "assignment__form__training__name",
    )
    inlines = [FeedbackRatingInline, FeedbackNoteInline]
    readonly_fields = (
        "submitted_at", "approved_at", "approved_by", "sent_at",
        "missing_display", "document_links",
    )
    actions = ["download_pdf_selected", "approve_selected"]

    fieldsets = (
        (None, {"fields": ("assignment", "enrollment", "status")}),
        ("ציון מבחן", {"fields": ("exam_score",)}),
        ("בקרה", {"fields": ("missing_display", "reviewer_notes")}),
        ("מסמך", {"fields": ("document_links",)}),
        ("מועדים", {"fields": ("submitted_at", "approved_at", "approved_by", "sent_at")}),
    )

    @admin.display(description="מסמך המשוב")
    def document_links(self, obj):
        if not obj.pk:
            return "—"
        return links(
            ("תצוגה מקדימה", reverse("docs:feedback", args=[obj.pk])),
            ("הורדת PDF", reverse("docs:feedback_pdf", args=[obj.pk])),
        )

    @admin.display(description="חניך")
    def trainee_display(self, obj):
        return obj.enrollment.trainee.full_name

    @admin.display(description="מדריך")
    def instructor_display(self, obj):
        return obj.assignment.instructor.full_name

    @admin.display(description="אימון")
    def training_display(self, obj):
        return obj.enrollment.training.name

    @admin.display(description="ממוצע")
    def average_display(self, obj):
        avg = obj.average_score
        return avg if avg is not None else "—"

    @admin.display(description="חסר להגשה")
    def missing_display(self, obj):
        if not obj.pk:
            return "—"
        problems = obj.missing_for_submit()
        if not problems:
            return tag("הכל מלא", GREEN)
        return bullet_list(problems, AMBER)

    @admin.action(description="הורדת המשובים שנבחרו — קובץ PDF נפרד לכל אחד")
    def download_pdf_selected(self, request, queryset):
        """
        מסמנים משובים ברשימה ומורידים את כולם בפעם אחת.

        הקבצים יורדים כחבילה אחת (ZIP), ובתוכה כל משוב הוא קובץ PDF
        בפני עצמו — כדי שאפשר יהיה לשלוח לכל חניך את שלו. הדפדפן
        אינו מאפשר להוריד עשרות קבצים נפרדים בלחיצה אחת.
        """
        from apps.core.pdf import PdfEngineUnavailable
        from apps.core.views import BUNDLE_LIMIT, feedback_pdf_bundle

        responses = list(
            queryset.select_related(
                "assignment__form__training__project__client",
                "assignment__instructor",
                "enrollment__trainee",
            ).order_by("assignment__form__training", "enrollment__serial")
        )

        if len(responses) > BUNDLE_LIMIT:
            self.message_user(
                request,
                f"נבחרו {len(responses)} משובים. אפשר להוריד עד {BUNDLE_LIMIT} "
                f"בפעם אחת — כדאי לסמן פחות ולחזור על הפעולה.",
                level=messages.WARNING,
            )
            return None

        try:
            return feedback_pdf_bundle(responses, actor=request.user)
        except PdfEngineUnavailable as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
            return None

    @admin.action(description="אישור המשובים שנבחרו")
    def approve_selected(self, request, queryset):
        count = 0
        for response in queryset:
            response.approve(by=request.user)
            count += 1
        self.message_user(request, f"{count} משובים אושרו.")


@admin.register(FeedbackAssignment)
class FeedbackAssignmentAdmin(admin.ModelAdmin):
    """
    מסך המעקב אחרי הקישורים שנשלחו: מי קיבל, מי פתח, מי כבר הגיש.
    """

    list_display = (
        "instructor", "form", "progress_display", "sent_at", "opened_at", "is_revoked",
    )
    list_filter = ("is_revoked", "form__training")
    search_fields = ("instructor__full_name", "form__title")
    autocomplete_fields = ("instructor", "form")
    readonly_fields = (
        "token", "send_display", "link_display", "message_display",
        "progress_display", "opened_at",
    )

    fieldsets = (
        (None, {"fields": ("form", "instructor")}),
        ("שליחה למדריך", {
            "fields": ("send_display", "link_display", "message_display"),
            "description": "הקישור אישי ומרכז את כל החניכים של המדריך באימון. "
                           "אין צורך בחשבון ובסיסמה.",
        }),
        ("מעקב", {"fields": ("progress_display", "sent_at", "opened_at", "is_revoked")}),
    )

    @admin.display(description="שליחה בלחיצה")
    def send_display(self, obj):
        if not obj.pk:
            return "—"
        if not obj.is_usable:
            return tag("הקישור אינו בתוקף", RED)
        return assignment_send_buttons(obj)

    @admin.display(description="או להעתיק ידנית")
    def link_display(self, obj):
        if not obj.pk:
            return "—"
        if not obj.is_usable:
            return tag("הקישור אינו בתוקף", RED)
        return copyable_link(obj.url)

    @admin.display(description="נוסח ההודעה")
    def message_display(self, obj):
        if not obj.pk:
            return "—"
        return format_html(
            '<pre style="white-space:pre-wrap;margin:0;font-family:inherit;'
            'background:#f6f8f7;padding:8px;border-radius:6px">{}</pre>',
            assignment_message(obj),
        )

    @admin.display(description="מצב המילוי")
    def progress_display(self, obj):
        if not obj.pk:
            return "—"
        return assignment_progress(obj)
