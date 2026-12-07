from django.contrib import admin
from django.urls import reverse

from apps.core.admin_utils import annotated_list, links, simple_table

from .models import TrainingSummary


@admin.register(TrainingSummary)
class TrainingSummaryAdmin(admin.ModelAdmin):
    list_display = ("title", "training", "status", "approved_at")
    list_filter = ("status", "training__project__training_type")
    search_fields = ("title", "training__name", "training__project__client__name")
    autocomplete_fields = ("training",)
    readonly_fields = (
        "approved_at", "approved_by", "sent_at",
        "averages_display", "improve_helper", "maintain_helper", "document_links",
    )
    actions = ["approve_selected"]

    fieldsets = (
        (None, {"fields": ("training", "title", "status", "document_links")}),
        ("מחושב מהמשובים", {
            "fields": ("averages_display",),
            "description": "מתעדכן לבד מהמשובים המאושרים של האימון.",
        }),
        ("תוכן הסיכום", {
            "fields": ("exceptional_events", "lessons"),
        }),
        ("סיכום חניכים", {
            "fields": ("trainee_summary", "trainee_maintain", "trainee_improve", "maintain_helper"),
        }),
        ("סיכום מדריכים", {
            "fields": ("instructor_summary", "instructor_maintain", "instructor_improve", "improve_helper"),
        }),
        ("סיום", {"fields": ("closing_note",)}),
        ("מה נכלל במסמך", {"fields": ("include_criteria_averages", "include_exam_table")}),
        ("מועדים", {"fields": ("approved_at", "approved_by", "sent_at")}),
    )

    @admin.display(description="מסמך הסיכום")
    def document_links(self, obj):
        if not obj.pk:
            return "-"
        return links(
            ("תצוגה מקדימה", reverse("docs:summary", args=[obj.pk])),
            ("הורדת PDF", reverse("docs:summary_pdf", args=[obj.pk])),
        )

    @admin.display(description="ממוצע קבוצתי לכל קריטריון")
    def averages_display(self, obj):
        if not obj.pk:
            return "-"
        rows = obj.criteria_averages()
        if not rows:
            return "אין עדיין משובים מאושרים לאימון הזה."
        return simple_table(
            ("קריטריון", "ממוצע", "דירוגים"),
            [(row["title"], row["average"], row["count"]) for row in rows],
        )

    def _notes_table(self, rows, empty):
        if not rows:
            return empty
        return annotated_list(
            (row["text"], f"{row['trainee']} · {row['instructor']}") for row in rows
        )

    @admin.display(description="דגשי שיפור שכתבו המדריכים במשובים")
    def improve_helper(self, obj):
        if not obj.pk:
            return "-"
        return self._notes_table(obj.improve_notes_from_feedback(), "אין עדיין.")

    @admin.display(description="דגשי שימור שכתבו המדריכים במשובים")
    def maintain_helper(self, obj):
        if not obj.pk:
            return "-"
        return self._notes_table(obj.maintain_notes_from_feedback(), "אין עדיין.")

    @admin.action(description="אישור הסיכומים שנבחרו")
    def approve_selected(self, request, queryset):
        count = 0
        for summary in queryset:
            summary.approve(by=request.user)
            count += 1
        self.message_user(request, f"{count} סיכומים אושרו.")
