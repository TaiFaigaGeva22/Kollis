from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    Criterion,
    FeedbackAssignment,
    FeedbackForm,
    FeedbackFormCriterion,
    FeedbackNote,
    FeedbackRating,
    FeedbackResponse,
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
    model = FeedbackFormCriterion
    extra = 0
    autocomplete_fields = ("criterion",)
    fields = ("order", "criterion", "title_snapshot", "description_snapshot")
    ordering = ("order",)


class FeedbackAssignmentInline(admin.TabularInline):
    model = FeedbackAssignment
    extra = 0
    autocomplete_fields = ("instructor",)
    readonly_fields = ("link_display", "opened_at")
    fields = ("instructor", "sent_at", "opened_at", "is_revoked", "link_display")

    @admin.display(description="קישור אישי")
    def link_display(self, obj):
        if not obj.pk:
            return "—"
        return format_html('<a href="{}" target="_blank">פתיחת הטופס</a>', obj.url)


@admin.register(FeedbackForm)
class FeedbackFormAdmin(admin.ModelAdmin):
    list_display = ("title", "training", "status", "criteria_count", "assignment_count")
    list_filter = ("status", "training__training_type")
    search_fields = ("title", "training__name", "training__project__client__name")
    autocomplete_fields = ("training",)
    inlines = [FeedbackFormCriterionInline, FeedbackAssignmentInline]
    fieldsets = (
        (None, {"fields": ("training", "title", "status")}),
        ("תוכן הטופס", {"fields": ("vehicle_type", "include_exam_score", "notes_to_instructor")}),
    )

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
    actions = ["approve_selected"]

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
        return format_html(
            '<a href="{}" target="_blank">תצוגה מקדימה</a>'
            ' &nbsp;·&nbsp; '
            '<a href="{}">הורדת PDF</a>',
            reverse("docs:feedback", args=[obj.pk]),
            reverse("docs:feedback_pdf", args=[obj.pk]),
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
            return format_html('<span style="color:#0E6B6E">הכל מלא</span>')
        items = "".join(f"<li>{p}</li>" for p in problems)
        return format_html('<ul style="color:#9C6512;margin:0">{}</ul>', format_html(items))

    @admin.action(description="אישור המשובים שנבחרו")
    def approve_selected(self, request, queryset):
        count = 0
        for response in queryset:
            response.approve(by=request.user)
            count += 1
        self.message_user(request, f"{count} משובים אושרו.")


@admin.register(FeedbackAssignment)
class FeedbackAssignmentAdmin(admin.ModelAdmin):
    list_display = ("instructor", "form", "sent_at", "opened_at", "is_revoked", "link_display")
    list_filter = ("is_revoked", "form__training")
    search_fields = ("instructor__full_name", "form__title")
    autocomplete_fields = ("instructor", "form")
    readonly_fields = ("token", "link_display", "opened_at")

    @admin.display(description="קישור אישי")
    def link_display(self, obj):
        if not obj.pk:
            return "—"
        return format_html('<a href="{}" target="_blank">{}</a>', obj.url, obj.url)
