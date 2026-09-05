from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import TrainingSummary


@admin.register(TrainingSummary)
class TrainingSummaryAdmin(admin.ModelAdmin):
    list_display = ("title", "training", "status", "approved_at")
    list_filter = ("status", "training__training_type")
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
            return "—"
        return format_html(
            '<a href="{}" target="_blank">תצוגה מקדימה</a>'
            ' &nbsp;·&nbsp; '
            '<a href="{}">הורדת PDF</a>',
            reverse("docs:summary", args=[obj.pk]),
            reverse("docs:summary_pdf", args=[obj.pk]),
        )

    @admin.display(description="ממוצע קבוצתי לכל קריטריון")
    def averages_display(self, obj):
        if not obj.pk:
            return "—"
        rows = obj.criteria_averages()
        if not rows:
            return "אין עדיין משובים מאושרים לאימון הזה."
        cells = "".join(
            f"<tr><td style='padding:2px 10px'>{r['title']}</td>"
            f"<td style='padding:2px 10px'><b>{r['average']}</b></td>"
            f"<td style='padding:2px 10px;color:#777'>{r['count']} דירוגים</td></tr>"
            for r in rows
        )
        return format_html("<table>{}</table>", format_html(cells))

    def _notes_table(self, rows, empty):
        if not rows:
            return empty
        cells = "".join(
            f"<li>{r['text']} <span style='color:#777'>({r['trainee']} · {r['instructor']})</span></li>"
            for r in rows
        )
        return format_html("<ul style='margin:0'>{}</ul>", format_html(cells))

    @admin.display(description="דגשי שיפור שכתבו המדריכים במשובים")
    def improve_helper(self, obj):
        if not obj.pk:
            return "—"
        return self._notes_table(obj.improve_notes_from_feedback(), "אין עדיין.")

    @admin.display(description="דגשי שימור שכתבו המדריכים במשובים")
    def maintain_helper(self, obj):
        if not obj.pk:
            return "—"
        return self._notes_table(obj.maintain_notes_from_feedback(), "אין עדיין.")

    @admin.action(description="אישור הסיכומים שנבחרו")
    def approve_selected(self, request, queryset):
        count = 0
        for summary in queryset:
            summary.approve(by=request.user)
            count += 1
        self.message_user(request, f"{count} סיכומים אושרו.")
