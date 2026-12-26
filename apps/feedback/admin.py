from django import forms
from django.contrib import admin, messages
from django.db import models
from django.urls import reverse
from django.utils.html import format_html

from apps.core.admin_mixins import SoftDeleteAdmin

from apps.core.middleware import get_current_user
from apps.core.models import AuditAction, AuditLog
from apps.training import models as tm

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
class CriterionAdmin(SoftDeleteAdmin, admin.ModelAdmin):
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


class DuplicateFeedbackFormForm(forms.Form):
    """
    לאן מעתיקים את התבנית.

    שני מסלולים. הנפוץ: אותה הדרכה בדיוק, בתאריך אחר — ואז אין טעם
    לפתוח קודם אימון חדש ביד, ומספיק להזין תאריך. השני: אימון שכבר
    קיים במערכת.
    """

    NEW_ROUND = "new"
    EXISTING = "existing"

    mode = forms.ChoiceField(
        label="להעתיק אל",
        choices=[
            (NEW_ROUND, "מופע חדש של אותו אימון - רק תאריך אחר"),
            (EXISTING, "אימון אחר שכבר קיים"),
        ],
        widget=forms.RadioSelect,
        initial=NEW_ROUND,
    )
    start_date = forms.DateField(
        label="תאריך המופע החדש",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="אותו שם אימון, אותו לקוח, אותם רכבים - יום אחר.",
    )
    training = forms.ModelChoiceField(
        label="האימון הקיים",
        queryset=tm.Training.objects.none(),
        required=False,
        help_text="מוצגים רק מופעים שעדיין אין להם תבנית משוב.",
    )

    def __init__(self, *args, source=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.source = source
        taken = FeedbackForm.objects.values_list("training_id", flat=True)
        self.fields["training"].queryset = (
            tm.Training.objects.exclude(pk__in=taken)
            .select_related("project__client", "course")
            .order_by("-start_date", "-created_at")
        )

    def clean(self):
        data = super().clean()
        mode = data.get("mode")

        if mode == self.NEW_ROUND and not data.get("start_date"):
            self.add_error("start_date", "צריך תאריך למופע החדש.")
        if mode == self.EXISTING and not data.get("training"):
            self.add_error("training", "צריך לבחור אימון.")
        return data


class FeedbackFormCriterionInline(admin.TabularInline):
    """
    בחירת הקריטריונים שייכנסו למשוב.

    בוחרים קריטריון מהמאגר, והנוסח שלו נכתב מיד לשני השדות שלידו —
    בלי להקליד דבר. משם הוא פתוח לעריכה: אותו קריטריון מנוסח קצת
    אחרת בין הדרכה להדרכה, ולרוב מדובר במילה או שתיים.

    העריכה נוגעת למשוב הזה בלבד. המאגר אינו משתנה, ומשובים אחרים
    שנבנו ממנו אינם מושפעים.
    """

    model = FeedbackFormCriterion
    extra = 3
    autocomplete_fields = ("criterion",)
    fields = ("criterion", "title_snapshot", "description_snapshot", "order")
    ordering = ("order",)
    verbose_name = "קריטריון במשוב"
    verbose_name_plural = (
        "קריטריונים במשוב - לבחור מהמאגר, והנוסח נפתח לעריכה"
    )

    # שדה פירוט בגובה מלא היה מרסק את השורה. שתי שורות מספיקות לנוסח
    # הקיים, והשדה גדל לבד בגלילה.
    formfield_overrides = {
        models.TextField: {"widget": forms.Textarea(attrs={"rows": 2, "cols": 45})},
    }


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
    done = assignment.responses.exclude(status=ResponseStatus.DRAFT).count()
    started = assignment.responses.count()
    total = assignment.slots_expected

    if not total:
        # לא נקבע מספר מראש: אין מכנה, רק מה שנעשה בפועל
        if done and done == started:
            return tag(f"הוגש · {done} משובים", GREEN, bold=True)
        if assignment.opened_at is None:
            return tag("טרם נפתח", GREY)
        return tag(f"בתהליך · {started} התחיל, {done} הוגש", AMBER)

    if done == total:
        return tag(f"הוגש · {done}/{total}", GREEN, bold=True)
    if assignment.opened_at is None:
        return tag("טרם נפתח", GREY)
    return tag(f"בתהליך · {started}/{total} התחיל, {done} הוגש", AMBER)


class FeedbackAssignmentInline(admin.TabularInline):
    model = FeedbackAssignment
    extra = 0
    autocomplete_fields = ("instructor",)
    fields = ("instructor", "slots", "send_display", "link_display",
              "progress_display", "opened_at")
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
            return "-"
        return assignment_progress(obj)


@admin.register(FeedbackForm)
class FeedbackFormAdmin(admin.ModelAdmin):
    list_display = ("__str__", "training", "status", "criteria_count", "assignment_count")
    list_filter = ("status", "training__project__training_type")
    search_fields = ("title", "training__name", "training__project__client__name")
    autocomplete_fields = ("training",)
    inlines = [FeedbackFormCriterionInline, FeedbackAssignmentInline]
    readonly_fields = ("from_training_display", "coverage_display",
                       "duplicate_display")
    fieldsets = (
        (None, {"fields": ("training", "status")}),
        ("נשלף מהאימון", {
            "fields": ("from_training_display",),
            "description": "כותרת, סוגי רכב ומספר חניכים נלקחים מהאימון. "
                           "לשינוי - לערוך את האימון.",
        }),
        ("מעקב", {
            "fields": ("coverage_display",),
            "description": "כמה מחניכי האימון כבר קיבלו משוב - מכל "
                           "המדריכים יחד.",
        }),
        ("תוכן הטופס", {"fields": ("include_exam_score", "notes_to_instructor")}),
        ("רשימת החניכים", {
            "fields": ("instructor_adds_trainees",),
            "description": "כברירת מחדל המדריך מזין את שמות החניכים בעצמו, "
                           "ומספר המשבצות שיראה נקבע לפי «מספר חניכים» באימון. "
                           "לבטל את הסימון רק אם הזנת את הרשימה מראש.",
        }),
        ("שכפול", {
            "fields": ("duplicate_display",),
            "description": "אותה הדרכה חוזרת עם קבוצה אחרת? להעתיק את "
                           "התבנית במקום לבנות מחדש. המשובים שמולאו "
                           "אינם מועתקים.",
        }),
        ("חריג", {
            "fields": ("title",),
            "classes": ("collapse",),
        }),
    )

    def get_urls(self):
        from django.urls import path

        return [
            path(
                "<int:pk>/duplicate/",
                self.admin_site.admin_view(self.duplicate),
                name="feedback_feedbackform_duplicate",
            ),
            *super().get_urls(),
        ]

    @admin.display(description="שכפול התבנית")
    def duplicate_display(self, obj):
        if not obj.pk:
            return tag("יהיה זמין אחרי השמירה", GREY)
        return links(
            (f"העתקה לאימון אחר ({obj.items.count()} קריטריונים)",
             reverse("admin:feedback_feedbackform_duplicate", args=[obj.pk])),
        )

    def duplicate(self, request, pk):
        """
        מעתיק את התבנית למופע אימון אחר.

        אותה הדרכה חוזרת שבוע אחר כך עם קבוצה אחרת. העותק נושא את אותם
        קריטריונים ואת הנוסח שהותאם, ואינו נושא שום משוב.
        """
        from django.core.exceptions import ValidationError
        from django.shortcuts import get_object_or_404, redirect, render

        source = get_object_or_404(FeedbackForm, pk=pk)

        if request.method == "POST":
            chooser = DuplicateFeedbackFormForm(request.POST, source=source)
            if chooser.is_valid():
                mode = chooser.cleaned_data["mode"]
                try:
                    if mode == DuplicateFeedbackFormForm.NEW_ROUND:
                        fresh = source.training.open_new_round(
                            by=request.user,
                            start_date=chooser.cleaned_data["start_date"],
                            with_template=False,
                        )
                        copy = source.duplicate_to(fresh, by=request.user)
                        target = fresh
                    else:
                        target = chooser.cleaned_data["training"]
                        copy = source.duplicate_to(target, by=request.user)
                except ValidationError as error:
                    self.message_user(request, " ".join(error.messages),
                                      level=messages.ERROR)
                else:
                    self.message_user(
                        request,
                        f"התבנית הועתקה אל «{target}» - "
                        f"{copy.items.count()} קריטריונים, בלי משובים.",
                    )
                    return redirect("admin:feedback_feedbackform_change", copy.pk)
        else:
            chooser = DuplicateFeedbackFormForm(source=source)

        return render(request, "admin/feedback/feedbackform/duplicate.html", {
            **self.admin_site.each_context(request),
            "title": "העתקת תבנית משוב לאימון אחר",
            "source": source,
            "form": chooser,
            "opts": self.model._meta,
        })

    def render_change_form(self, request, context, *args, **kwargs):
        """
        מוסיף לדף את נוסח כל הקריטריונים שבמאגר.

        המאגר קטן, ולכן זול יותר למסור אותו פעם אחת עם הדף מאשר לפנות
        לשרת בכל בחירה. הסקריפט בדף משתמש בו כדי למלא את הכותרת ואת
        הפירוט ברגע שנבחר קריטריון.
        """
        context["criteria_texts"] = {
            str(criterion.pk): {
                "title": criterion.title,
                "description": criterion.description,
            }
            for criterion in Criterion.objects.all()
        }
        return super().render_change_form(request, context, *args, **kwargs)

    @admin.display(description="כיסוי החניכים")
    def coverage_display(self, obj):
        """
        כמה מחניכי האימון כבר קיבלו משוב.

        כשהמדריכים ממלאים בלי מספר שנקבע מראש, זה המקום היחיד שבו
        רואים אם מישהו נשכח.
        """
        if not obj.pk:
            return tag("יוצג אחרי השמירה", GREY)

        expected = obj.slots_expected
        covered = (
            obj.training.enrollments.filter(
                feedback_responses__assignment__form=obj
            )
            .exclude(feedback_responses__status=ResponseStatus.DRAFT)
            .distinct()
            .count()
        )
        if not expected:
            return tag(f"{covered} חניכים קיבלו משוב", GREEN if covered else GREY)
        if covered >= expected:
            return tag(f"הושלם · {covered}/{expected}", GREEN, bold=True)
        return tag(f"{covered}/{expected} חניכים קיבלו משוב", AMBER)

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


class FeedbackResponseForm(forms.ModelForm):
    """
    מוסיף את שם החניך למסך המשוב עצמו.

    השם נשמר ברשומת החניך ולא במשוב, ולכן עד עכשיו צריך היה לעבור
    למסך «חניכים» כדי לתקן שגיאת כתיב — בדיוק ברגע שבו עוברים על
    המשוב ורואים אותה. התיקון כאן נוגע באותה רשומת חניך, ולכן הוא
    מתוקן גם בהיסטוריה שלו ובכל מסמך שיופק מחדש.

    אין כאן נעילה אחרי הגשה: טעות בשם מתגלה כמעט תמיד אחריה, ומסמך
    שיוצא ללקוח עם שם שגוי הוא בדיוק מה שאסור.
    """

    trainee_name = forms.CharField(
        label="שם החניך",
        max_length=140,
        required=True,
        help_text="ניתן לתיקון בכל שלב, גם אחרי ההגשה והאישור. "
                  "התיקון נשמר ברשומת החניך ומופיע בכל מסמך שיופק מחדש.",
    )

    class Meta:
        model = FeedbackResponse
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        trainee = self._trainee()
        if trainee:
            self.fields["trainee_name"].initial = trainee.full_name
        else:
            # משוב חדש שעוד אין לו חניך — השם ייקבע מהשיבוץ שייבחר
            self.fields["trainee_name"].required = False
            self.fields["trainee_name"].disabled = True
            self.fields["trainee_name"].help_text = (
                "יופיע אחרי בחירת החניך באימון ושמירה."
            )

    def _trainee(self):
        enrollment = getattr(self.instance, "enrollment", None)
        return getattr(enrollment, "trainee", None) if enrollment else None

    def save(self, commit=True):
        response = super().save(commit=commit)
        trainee = self._trainee()
        new_name = (self.cleaned_data.get("trainee_name") or "").strip()

        if trainee and new_name and new_name != trainee.full_name:
            was = trainee.full_name
            trainee.full_name = new_name
            trainee.save(update_fields=["full_name"])
            AuditLog.record(
                actor=get_current_user(),
                action=AuditAction.UPDATE,
                obj=trainee,
                note=f"שם החניך שונה מ«{was}» ל«{new_name}» ממסך המשוב",
            )
        return response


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
    form = FeedbackResponseForm
    inlines = [FeedbackRatingInline, FeedbackNoteInline]
    readonly_fields = (
        "submitted_at", "approved_at", "approved_by", "sent_at",
        "missing_display", "document_links",
    )
    actions = ["download_pdf_selected", "approve_selected"]

    fieldsets = (
        (None, {
            "fields": ("assignment", "enrollment", "trainee_name", "status"),
        }),
        ("ציון מבחן", {"fields": ("exam_score",)}),
        ("בקרה", {"fields": ("missing_display", "reviewer_notes")}),
        ("מסמך", {"fields": ("document_links",)}),
        ("מועדים", {"fields": ("submitted_at", "approved_at", "approved_by", "sent_at")}),
    )

    @admin.display(description="מסמך המשוב")
    def document_links(self, obj):
        if not obj.pk:
            return "-"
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
        return avg if avg is not None else "-"

    @admin.display(description="חסר להגשה")
    def missing_display(self, obj):
        if not obj.pk:
            return "-"
        problems = obj.missing_for_submit()
        if not problems:
            return tag("הכל מלא", GREEN)
        return bullet_list(problems, AMBER)

    @admin.action(description="הורדת המשובים שנבחרו - קובץ PDF נפרד לכל אחד")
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
                f"בפעם אחת - כדאי לסמן פחות ולחזור על הפעולה.",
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
        "progress_display", "opened_at", "notification_display",
    )

    fieldsets = (
        (None, {
            "fields": ("form", "instructor", "slots"),
            "description": "כשיש כמה מדריכים באימון אחד - לחלק ביניהם את "
                           "מספר החניכים. כל מדריך יראה רק את אלה שהוא "
                           "פתח, ויוכל להגיש בלי להמתין לחברו.",
        }),
        ("שליחה למדריך", {
            "fields": ("send_display", "link_display", "message_display"),
            "description": "הקישור אישי ומרכז את כל החניכים של המדריך באימון. "
                           "אין צורך בחשבון ובסיסמה.",
        }),
        ("מעקב", {"fields": ("progress_display", "sent_at", "opened_at", "is_revoked")}),
        ("התראות", {
            "fields": ("notification_display",),
            "description": "כשהמדריך מגיש, נשלחת הודעה למי שמוגדר כאן. "
                           "לבדיקה: לסמן את הקישור ברשימה ולבחור "
                           "«שליחת מייל בדיקה».",
        }),
    )

    actions = ["send_test_notification"]

    @admin.action(description="שליחת מייל בדיקה למי שמוגדר לקבל התראות")
    def send_test_notification(self, request, queryset):
        """
        שולח את ההתראה האמיתית, כדי לוודא שההגדרה עובדת — בלי להמתין
        למדריך שיגיש. כשהשליחה נכשלת מוצג נוסח השגיאה עצמו, כי הוא
        שמסביר אם חסרה סיסמה או שהתיבה חוסמת SMTP.
        """
        from .notifications import send_test_notification as send_test

        assignment = queryset.first()
        if assignment is None:
            self.message_user(request, "צריך לסמן קישור אחד.",
                              level=messages.WARNING)
            return

        ok, note = send_test(assignment)
        self.message_user(
            request, note, level=messages.SUCCESS if ok else messages.WARNING
        )

    @admin.display(description="מצב ההתראות")
    def notification_display(self, obj):
        from .notifications import notification_status

        note = notification_status()
        return tag(note, GREEN if "נשלחות אל" in note else AMBER)

    @admin.display(description="שליחה בלחיצה")
    def send_display(self, obj):
        if not obj.pk:
            return "-"
        if not obj.is_usable:
            return tag("הקישור אינו בתוקף", RED)
        return assignment_send_buttons(obj)

    @admin.display(description="או להעתיק ידנית")
    def link_display(self, obj):
        if not obj.pk:
            return "-"
        if not obj.is_usable:
            return tag("הקישור אינו בתוקף", RED)
        return copyable_link(obj.url)

    @admin.display(description="נוסח ההודעה")
    def message_display(self, obj):
        if not obj.pk:
            return "-"
        return format_html(
            '<pre style="white-space:pre-wrap;margin:0;font-family:inherit;'
            'background:#f6f8f7;padding:8px;border-radius:6px">{}</pre>',
            assignment_message(obj),
        )

    @admin.display(description="מצב המילוי")
    def progress_display(self, obj):
        if not obj.pk:
            return "-"
        return assignment_progress(obj)
