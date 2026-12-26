"""
מסכי הניהול של המבחן.

אותו דפוס כמו המשובים: מאגר שנבנה פעם אחת, מבחן שמורכב ממנו, וקישור
שנשלח. מי שיודע לבנות משוב יודע לבנות מבחן.
"""

from django import forms
from django.contrib import admin, messages
from django.db import models
from django.urls import reverse

from apps.core.admin_mixins import SoftDeleteAdmin

from apps.core.admin_utils import (
    AMBER,
    GREEN,
    GREY,
    RED,
    copyable_link,
    links,
    simple_table,
    tag,
)

from .models import (
    Exam,
    ExamAnswer,
    ExamAttempt,
    ExamLink,
    ExamOption,
    ExamQuestion,
    ExamStatus,
    Question,
    QuestionOption,
)


# ---------------------------------------------------------------- מאגר השאלות

class QuestionOptionInline(admin.TabularInline):
    model = QuestionOption
    extra = 4
    fields = ("text", "is_correct", "order")
    formfield_overrides = {
        models.TextField: {"widget": forms.Textarea(attrs={"rows": 2, "cols": 60})},
    }
    verbose_name = "אפשרות תשובה"
    verbose_name_plural = "אפשרויות תשובה - לסמן אחת כנכונה"


class ImportQuestionsForm(forms.Form):
    """
    הדבקת מבחן קיים מוורד, במקום הקלדת ארבעים שדות.

    מפתח התשובות נשמר במסד הנתונים בלבד. הוא אינו עובר דרך הקוד
    ואינו נכנס לרפוזיטורי, שהוא פתוח לכל.
    """

    questions = forms.CharField(
        label="השאלות",
        widget=forms.Textarea(attrs={"rows": 18, "style": "width:100%"}),
        help_text="להדביק מהמבחן כמו שהוא: «1. השאלה?» ואחריה «א.» עד «ד.».",
    )
    answer_key = forms.CharField(
        label="מפתח התשובות",
        widget=forms.Textarea(attrs={"rows": 3, "style": "width:100%"}),
        help_text="«ב ד ג א ג ד א ב ג א» או «1-ב, 2-ד». "
                  "נשמר במסד הנתונים בלבד.",
    )
    category = forms.CharField(
        label="קטגוריה", required=False, max_length=80,
        help_text="לנוחות הסינון. אפשר להשאיר ריק.",
    )


@admin.register(Question)
class QuestionAdmin(SoftDeleteAdmin, admin.ModelAdmin):
    """
    מאגר השאלות, ללא שיוך ללקוח.

    אותן שאלות משמשות כל לקוח. מה שמשתנה הוא הבחירה מתוך המאגר.
    """

    change_list_template = "admin/exams/question/change_list.html"
    list_display = ("short_text", "category", "options_display", "is_active", "order")
    list_editable = ("is_active", "order")
    list_filter = ("is_active", "category", "training_types")
    search_fields = ("text", "category", "options__text")
    filter_horizontal = ("training_types",)
    inlines = [QuestionOptionInline]
    fieldsets = (
        (None, {"fields": ("text",)}),
        ("סיווג", {
            "fields": ("category", "training_types", "order"),
            "description": "לנוחות הסינון בלבד. שאלה בלי סיווג זמינה לכל מבחן.",
        }),
        ("מצב", {"fields": ("is_active", "notes")}),
    )

    def get_urls(self):
        from django.urls import path

        return [
            path(
                "import/",
                self.admin_site.admin_view(self.import_questions),
                name="exams_question_import",
            ),
            *super().get_urls(),
        ]

    def import_questions(self, request):
        """מסך הדבקה של מבחן קיים."""
        from django.shortcuts import redirect, render

        from .importer import import_questions as save_questions
        from .importer import parse_exam

        parsed = None
        if request.method == "POST":
            form = ImportQuestionsForm(request.POST)
            if form.is_valid():
                parsed = parse_exam(
                    form.cleaned_data["questions"], form.cleaned_data["answer_key"]
                )
                if request.POST.get("confirm"):
                    added = save_questions(
                        parsed, category=form.cleaned_data["category"]
                    )
                    skipped = len(parsed) - added
                    note = f"נוספו {added} שאלות למאגר."
                    if skipped:
                        note += f" {skipped} דולגו - כבר קיימות או לא שלמות."
                    self.message_user(request, note)
                    return redirect("admin:exams_question_changelist")
        else:
            form = ImportQuestionsForm()

        return render(request, "admin/exams/question/import.html", {
            **self.admin_site.each_context(request),
            "title": "ייבוא שאלות ממבחן קיים",
            "form": form,
            "parsed": parsed,
            "ready": [q for q in parsed if q.is_ready] if parsed else [],
            "broken": [q for q in parsed if not q.is_ready] if parsed else [],
            "letters": "אבגד",
            "opts": self.model._meta,
        })

    @admin.display(description="תשובות")
    def options_display(self, obj):
        total = obj.options.count()
        correct = obj.options.filter(is_correct=True).count()
        if correct == 1:
            return tag(f"{total} אפשרויות", GREEN)
        if correct == 0:
            return tag(f"{total} אפשרויות, אין תשובה נכונה", RED)
        return tag(f"{total} אפשרויות, {correct} סומנו כנכונות", RED)


# ---------------------------------------------------------------- המבחן

class ExamOptionInline(admin.TabularInline):
    model = ExamOption
    extra = 0
    fields = ("text_snapshot", "is_correct", "order")
    formfield_overrides = {
        models.TextField: {"widget": forms.Textarea(attrs={"rows": 2, "cols": 55})},
    }
    verbose_name = "אפשרות"
    verbose_name_plural = "אפשרויות התשובה במבחן הזה"


@admin.register(ExamQuestion)
class ExamQuestionAdmin(admin.ModelAdmin):
    """נפתח מתוך המבחן, כדי לערוך את נוסח השאלה והתשובות."""

    list_display = ("text_snapshot", "exam", "order")
    inlines = [ExamOptionInline]
    autocomplete_fields = ("question",)
    fields = ("exam", "question", "text_snapshot", "order")

    def has_module_permission(self, request):
        return False      # לא ברשימה הראשית. מגיעים לכאן מתוך המבחן


class ExamQuestionInline(admin.TabularInline):
    """
    בחירת השאלות שייכנסו למבחן.

    בוחרים שאלה מהמאגר ושומרים. הנוסח וארבע התשובות מועתקים לבד,
    ומשם הם פתוחים לעריכה דרך «פתיחה לעריכה» - בלי לגעת במאגר.
    """

    model = ExamQuestion
    extra = 3
    autocomplete_fields = ("question",)
    fields = ("question", "text_snapshot", "order", "edit_link")
    readonly_fields = ("edit_link",)
    formfield_overrides = {
        models.TextField: {"widget": forms.Textarea(attrs={"rows": 2, "cols": 50})},
    }
    verbose_name = "שאלה במבחן"
    verbose_name_plural = "שאלות במבחן - לבחור מהמאגר ולשמור"

    @admin.display(description="התשובות")
    def edit_link(self, obj):
        if not obj.pk:
            return tag("יועתקו מהמאגר בשמירה", GREY)
        if not obj.is_ready:
            return tag("חסרות אפשרויות או תשובה נכונה", RED)
        return links(
            (f"פתיחה לעריכה ({obj.options.count()} אפשרויות)",
             reverse("admin:exams_examquestion_change", args=[obj.pk])),
        )


class ExamLinkInline(admin.StackedInline):
    """
    הקישור נפתח ל-24 שעות בלבד.

    המבחן נעשה בסוף יום ההדרכה, ואין סיבה שהקישור יישאר פתוח אחרי
    זה. אפשר להאריך כאן תאריך לכל מבחן בנפרד - למשל לחניך שהיה חולה.
    """

    model = ExamLink
    extra = 0
    max_num = 1
    fields = ("link_display", "validity_display", "sent_at", "expires_at",
              "is_revoked")
    readonly_fields = ("link_display", "validity_display")
    verbose_name = "הקישור שעובר בקבוצה"
    verbose_name_plural = "הקישור שעובר בקבוצה"

    @admin.display(description="הקישור")
    def link_display(self, obj):
        if not obj.pk:
            return tag("ייווצר בשמירה, ויהיה פתוח ל-24 שעות", GREY)
        if not obj.is_usable:
            return tag(f"סגור. {obj.closed_reason}", RED)
        return copyable_link(obj.url)

    @admin.display(description="כמה זמן נשאר")
    def validity_display(self, obj):
        if not obj.pk:
            return tag("-", GREY)
        if not obj.is_usable:
            return tag(
                "סגור. להארכה: לשנות את «בתוקף עד» למועד עתידי ולשמור.", AMBER
            )
        hours = obj.hours_left
        if hours is None:
            return tag("בלי תאריך תפוגה", AMBER)
        if hours < 2:
            return tag(f"נותרו פחות משעתיים", AMBER, bold=True)
        return tag(f"נותרו כ-{hours} שעות", GREEN)


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ("__str__", "training", "status", "question_count", "attempts_display")
    list_filter = ("status", "training__project__client")
    search_fields = ("title", "training__name", "training__project__client__name")
    autocomplete_fields = ("training",)
    inlines = [ExamQuestionInline, ExamLinkInline]
    readonly_fields = ("readiness_display", "results_display")
    fieldsets = (
        (None, {"fields": ("training", "status")}),
        ("המבחן", {
            "fields": ("intro", "pass_mark"),
            "description": "הכותרת נבנית לבד משם האימון. ציון העובר משמש "
                           "לסימון «עבר» במסך התוצאות של החניך.",
        }),
        ("מוכנות", {"fields": ("readiness_display",)}),
        ("תוצאות", {"fields": ("results_display",)}),
        ("חריג", {"fields": ("title",), "classes": ("collapse",)}),
    )

    @admin.display(description="נבחנו")
    def attempts_display(self, obj):
        link = getattr(obj, "link", None)
        if link is None:
            return tag("אין עדיין קישור", GREY)
        done = link.attempts.filter(submitted_at__isnull=False).count()
        started = link.attempts.count()
        if not started:
            return tag("טרם נפתח", GREY)
        if done == started:
            return tag(f"{done} הגישו", GREEN, bold=True)
        return tag(f"{started} התחילו, {done} הגישו", AMBER)

    @admin.display(description="מוכנות המבחן")
    def readiness_display(self, obj):
        if not obj.pk:
            return tag("יוצג אחרי השמירה", GREY)
        items = list(obj.items.all())
        if not items:
            return tag("עוד לא נבחרו שאלות", GREY)
        broken = [item for item in items if not item.is_ready]
        if broken:
            return tag(
                f"{len(broken)} מתוך {len(items)} שאלות אינן שלמות. "
                "אסור לשלוח את הקישור כך.", RED, bold=True
            )
        return tag(f"{len(items)} שאלות, הכול מוכן לשליחה", GREEN, bold=True)

    @admin.display(description="מי נבחן ומה הציון")
    def results_display(self, obj):
        if not obj.pk or not hasattr(obj, "link"):
            return tag("יוצג אחרי שליחת הקישור", GREY)

        rows = []
        for attempt in obj.link.attempts.all():
            if attempt.is_submitted:
                state = "עבר" if attempt.passed else "לא עבר"
                rows.append((
                    attempt.full_name, attempt.score_display,
                    f"{attempt.score}", state,
                ))
            else:
                rows.append((attempt.full_name, "-", "-", "טרם הגיש"))

        if not rows:
            return tag("עוד לא נבחן איש", GREY)
        return simple_table(("שם", "נכונות", "ציון", "מצב"), rows)


# ---------------------------------------------------------------- מענים

class ExamAnswerInline(admin.TabularInline):
    model = ExamAnswer
    extra = 0
    fields = ("item", "chosen", "verdict")
    readonly_fields = ("item", "chosen", "verdict")
    can_delete = False
    verbose_name = "תשובה"
    verbose_name_plural = "מה החניך ענה"

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="")
    def verdict(self, obj):
        if obj.chosen is None:
            return tag("לא נענתה", GREY)
        return tag("נכון", GREEN) if obj.is_correct else tag("שגוי", RED)


@admin.register(ExamAttempt)
class ExamAttemptAdmin(admin.ModelAdmin):
    """המענים של החניכים. לקריאה - התוכן נכתב על ידי הנבחן."""

    list_display = ("full_name", "exam_display", "right_display", "score",
                    "verdict_display", "submitted_at")
    list_filter = ("link__exam__training", "submitted_at")
    search_fields = ("full_name", "link__exam__training__name")
    inlines = [ExamAnswerInline]
    readonly_fields = (
        "link", "trainee", "full_name", "started_at", "submitted_at",
        "score", "right_display", "result_link",
    )
    fields = ("link", "trainee", "full_name", "right_display", "score",
              "started_at", "submitted_at", "result_link")

    def has_add_permission(self, request):
        return False

    @admin.display(description="מבחן")
    def exam_display(self, obj):
        return obj.link.exam.display_title

    @admin.display(description="נכונות")
    def right_display(self, obj):
        if not obj.is_submitted:
            return "-"
        return obj.score_display

    @admin.display(description="מצב")
    def verdict_display(self, obj):
        if not obj.is_submitted:
            return tag("טרם הגיש", GREY)
        return tag("עבר", GREEN, bold=True) if obj.passed else tag("לא עבר", AMBER)

    @admin.display(description="העמוד שהחניך רואה")
    def result_link(self, obj):
        if not obj.is_submitted:
            return tag("יוצג אחרי ההגשה", GREY)
        return copyable_link(obj.result_url)
