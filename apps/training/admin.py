from django.contrib import admin
from django.urls import reverse

from apps.core.admin_utils import AMBER, GREEN, GREY, links, tag

from .models import (
    Client,
    Course,
    Enrollment,
    Instructor,
    InstructorDocument,
    Project,
    Trainee,
    Training,
    TrainingAssignment,
    TrainingDay,
    TrainingType,
    Vehicle,
    WorkDay,
)


@admin.register(TrainingType)
class TrainingTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "short_code", "is_active", "order")
    list_editable = ("short_code", "is_active", "order")
    search_fields = ("name",)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    """מאגר שמות האימונים — נבחרים מרשימה במקום להיכתב מחדש בכל פעם."""

    list_display = ("name", "is_active", "order", "occurrences")
    list_editable = ("is_active", "order")
    list_filter = ("is_active",)
    search_fields = ("name", "notes")

    @admin.display(description="מופעים")
    def occurrences(self, obj):
        return obj.trainings.count()


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    """מאגר סוגי הרכב — פתוח להוספה בכל רגע, כמו מאגר הקריטריונים."""

    list_display = ("name", "is_active", "order", "trainings_count")
    list_editable = ("is_active", "order")
    list_filter = ("is_active",)
    search_fields = ("name", "notes")

    @admin.display(description="אימונים")
    def trainings_count(self, obj):
        return obj.trainings.count()


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("name", "contact_name", "phone", "country", "requires_nda")
    list_filter = ("country", "requires_nda")
    search_fields = ("name", "company_id", "contact_name", "email")
    fieldsets = (
        (None, {"fields": ("name", "company_id", "country")}),
        ("איש קשר", {"fields": ("contact_name", "contact_role", "phone", "email")}),
        ("מסחרי", {"fields": ("payment_terms", "requires_nda", "special_requirements")}),
        ("הערות", {"fields": ("notes",)}),
    )


class InstructorDocumentInline(admin.TabularInline):
    model = InstructorDocument
    extra = 0
    fields = ("doc_type", "title", "file", "valid_until", "notes")


@admin.register(Instructor)
class InstructorAdmin(admin.ModelAdmin):
    list_display = (
        "full_name", "phone", "email", "employment_type",
        "completed_instructor_course", "from_mobility_unit", "is_active",
    )
    list_filter = (
        "employment_type", "is_active", "completed_instructor_course", "from_mobility_unit",
    )
    search_fields = ("full_name", "phone", "email")
    inlines = [InstructorDocumentInline]

    def get_fieldsets(self, request, obj=None):
        base = [
            (None, {"fields": ("full_name", "phone", "email", "is_active")}),
            ("הכשרה ושיוך", {
                "fields": ("completed_instructor_course", "from_mobility_unit", "languages"),
            }),
            ("העסקה וציוד", {"fields": ("employment_type", "equipment_size")}),
            ("הערות", {"fields": ("notes",)}),
        ]
        # תשובה 2.4 — תעריף נחשף רק למי שהוסמך לכך במפורש.
        if getattr(request.user, "can_view_rates", False) or request.user.is_superuser:
            base.insert(3, ("שכר", {"fields": ("day_rate",)}))
        return base


class TrainingDayInline(admin.TabularInline):
    model = TrainingDay
    extra = 0
    fields = ("day_number", "date", "syllabus")


class TrainingAssignmentInline(admin.TabularInline):
    model = TrainingAssignment
    extra = 0
    autocomplete_fields = ("instructor",)
    fields = ("instructor", "is_head", "notified_at", "notes")


class EnrollmentInline(admin.TabularInline):
    model = Enrollment
    extra = 0
    autocomplete_fields = ("trainee",)
    readonly_fields = ("certificate_links",)
    fields = ("serial", "trainee", "exam_score", "certificate_links", "notes")

    @admin.display(description="תעודה")
    def certificate_links(self, obj):
        if not obj.pk:
            return tag("אחרי שמירה", GREY)
        return links(
            ("תצוגה מקדימה", reverse("docs:certificate", args=[obj.pk])),
            ("הורדת PDF", reverse("docs:certificate_pdf", args=[obj.pk])),
        )


class TrainingInline(admin.TabularInline):
    model = Training
    extra = 0
    show_change_link = True
    autocomplete_fields = ("course",)
    fields = ("course", "start_date", "end_date", "expected_trainees")


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "client", "training_type", "dates_display", "status", "missing_display")
    list_filter = ("status", "training_type", "country", "client")
    search_fields = ("name", "client__name")
    autocomplete_fields = ("client",)
    inlines = [TrainingInline]
    readonly_fields = ("dates_display",)
    fieldsets = (
        (None, {
            "fields": ("name", "client", "status"),
            "description": "רק שם ולקוח הם שדות חובה. השאר אפשר להשלים תוך כדי.",
        }),
        ("סוג ומיקום", {
            "fields": ("training_type", "location", "country"),
            "description": "נקבעים כאן פעם אחת וחלים על כל האימונים בפרויקט.",
        }),
        ("תאריכים", {
            "fields": ("dates_display",),
            "description": "מחושבים מהאימונים שבפרויקט. התאריך מוזן באימון בלבד.",
        }),
        ("הערות", {"fields": ("notes",)}),
    )

    @admin.display(description="תאריכים")
    def dates_display(self, obj):
        if not obj.pk:
            return tag("יחושב מהאימונים", GREY)
        span = obj.date_range_display
        if not span:
            return tag("עדיין אין אימונים עם תאריך", GREY)
        return f"{span}  ({obj.trainings.count()} אימונים)"

    @admin.display(description="חסר להשלמה")
    def missing_display(self, obj):
        missing = obj.missing_fields()
        if not missing:
            return tag("מלא", GREEN)
        return tag("، ".join(missing), AMBER)


@admin.register(Training)
class TrainingAdmin(admin.ModelAdmin):
    list_display = (
        "course", "client_display", "start_date", "end_date",
        "trainee_count", "instructor_count", "round_state", "feedback_display",
    )
    list_filter = ("project__training_type", "project__client", "course", "start_date")
    search_fields = ("name", "course__name", "project__name", "project__client__name")
    autocomplete_fields = ("project", "course")
    filter_horizontal = ("vehicles",)
    inlines = [TrainingDayInline, TrainingAssignmentInline, EnrollmentInline]
    readonly_fields = ("inherited_display", "feedback_display")
    fieldsets = (
        (None, {
            "fields": ("project", "course"),
            "description": "השם נבחר מהמאגר. אותו שם יכול לחזור בכמה תאריכים — "
                           "כל תאריך הוא מופע נפרד עם חניכים ומשובים משלו.",
        }),
        ("מהפרויקט", {
            "fields": ("inherited_display",),
            "description": "סוג ההדרכה והמיקום נקבעים בפרויקט וחלים כאן.",
        }),
        ("מתי", {
            "fields": ("start_date", "end_date"),
            "description": "התאריך הוא שמבדיל בין מופע למופע של אותו שם אימון.",
        }),
        ("רכבים והיקף", {"fields": ("vehicles", "expected_trainees")}),
        ("משוב", {"fields": ("feedback_display",)}),
        ("תעודה", {
            "fields": ("certificate_template", "certificate_course_name"),
            "description": "שם הקורס בתעודה יכול להיות שונה משם האימון.",
        }),
        ("הערות", {"fields": ("notes",)}),
    )

    @admin.display(description="לקוח")
    def client_display(self, obj):
        return obj.project.client.name

    @admin.display(description="נשלף מהפרויקט")
    def inherited_display(self, obj):
        if not obj.pk:
            return tag("ייקבע לפי הפרויקט שייבחר", GREY)
        parts = []
        if obj.training_type:
            parts.append(f"סוג הדרכה: {obj.training_type.name}")
        if obj.location:
            parts.append(f"מיקום: {obj.location}")
        if not parts:
            return tag("בפרויקט עוד לא הוגדרו סוג הדרכה ומיקום", AMBER)
        return " · ".join(parts)

    @admin.display(description="משוב")
    def feedback_display(self, obj):
        if not obj.pk:
            return "—"
        new_round = ("פתיחת סבב חדש (יום אחר, קבוצה אחרת)",
                     reverse("admin:training_training_new_round", args=[obj.pk]))

        existing = obj.feedback_forms.first()
        if existing:
            return links(
                (f"פתיחת המשוב ({existing.items.count()} קריטריונים)",
                 reverse("admin:feedback_feedbackform_change", args=[existing.pk])),
                new_round,
            )
        if obj.has_submitted_feedback:
            return links(new_round)
        return links(
            ("יצירת משוב לאימון הזה",
             reverse("admin:training_training_create_feedback", args=[obj.pk])),
            new_round,
        )

    @admin.display(description="מצב הסבב")
    def round_state(self, obj):
        if not obj.pk:
            return "—"
        if obj.has_submitted_feedback:
            return tag("משובים הוגשו", GREEN, bold=True)
        if obj.enrollments.exists():
            return tag("חניכים הוזנו", AMBER)
        return tag("פנוי", GREY)

    def get_urls(self):
        from django.urls import path

        return [
            path(
                "<int:pk>/create-feedback/",
                self.admin_site.admin_view(self.create_feedback),
                name="training_training_create_feedback",
            ),
            path(
                "<int:pk>/new-round/",
                self.admin_site.admin_view(self.new_round),
                name="training_training_new_round",
            ),
            *super().get_urls(),
        ]

    def new_round(self, request, pk):
        """
        פותח מופע חדש של אותו אימון: אותו שם, אותו פרויקט, אותם רכבים —
        בלי חניכים ובלי משובים.

        זה מה שנדרש כשאותה הדרכה חוזרת ביום אחר עם קבוצה אחרת. שימוש
        חוזר באותו מופע היה גורר את החניכים והמשובים של הסבב הקודם אל
        הקישור שנשלח למדריך.
        """
        from django.contrib import messages
        from django.shortcuts import get_object_or_404, redirect

        source = get_object_or_404(Training, pk=pk)
        fresh = Training.objects.create(
            project=source.project,
            course=source.course,
            name=source.name,
            expected_trainees=source.expected_trainees,
            certificate_template=source.certificate_template,
            certificate_course_name=source.certificate_course_name,
            created_by=request.user,
        )
        fresh.vehicles.set(source.vehicles.all())

        # אם לסבב הקודם הייתה תבנית משוב, אין סיבה לבנות אותה מחדש:
        # אותה הדרכה, אותם קריטריונים, ולרוב גם אותו נוסח מותאם.
        template = source.feedback_forms.first()
        copied = template.duplicate_to(fresh, by=request.user) if template else None

        note = ("נפתח מופע חדש של אותו אימון, בלי חניכים ובלי משובים. "
                "צריך לקבוע לו תאריך — התאריך הוא שמבדיל בינו לבין "
                "הסבב הקודם.")
        if copied:
            note += (f" תבנית המשוב הועתקה מהסבב הקודם — "
                     f"{copied.items.count()} קריטריונים, בלי המילויים.")
        messages.success(request, note)
        return redirect("admin:training_training_change", fresh.pk)

    def create_feedback(self, request, pk):
        """
        יוצר תבנית משוב לאימון עם כל מה שכבר ידוע: כותרת, מספר חניכים,
        והקריטריונים הפעילים שמתאימים לסוג ההדרכה של הפרויקט.
        """
        from django.contrib import messages
        from django.db.models import Q
        from django.shortcuts import redirect, get_object_or_404

        from apps.feedback.models import Criterion, FeedbackForm

        training = get_object_or_404(Training, pk=pk)
        existing = training.feedback_forms.first()
        if existing:
            return redirect("admin:feedback_feedbackform_change", existing.pk)

        # אין כאן בדיקה על משובים שכבר הוגשו: משוב שהוגש נשען תמיד על
        # תבנית קיימת, והשורות שמעל כבר מפנות אליה. ההגנה על בחירת
        # מופע שהסתיים יושבת ב-FeedbackForm.clean, שם היא באמת נדרשת.
        form = FeedbackForm.objects.create(training=training, created_by=request.user)

        criteria = Criterion.objects.filter(is_active=True)
        if training.training_type:
            criteria = criteria.filter(
                Q(training_types=training.training_type) | Q(training_types__isnull=True)
            ).distinct()
        for order, criterion in enumerate(criteria.order_by("order", "title"), start=1):
            form.add_criterion(criterion, order=order)

        messages.success(
            request,
            f"נוצר משוב עם {form.items.count()} קריטריונים. "
            f"אפשר להסיר מה שלא רלוונטי ולהוסיף מדריך.",
        )
        return redirect("admin:feedback_feedbackform_change", form.pk)


@admin.register(Trainee)
class TraineeAdmin(admin.ModelAdmin):
    list_display = ("full_name", "organization", "country", "trainings_count")
    list_filter = ("country", "organization", "gender")
    search_fields = ("full_name", "organization", "phone")
    fieldsets = (
        (None, {"fields": ("full_name", "organization", "phone")}),
        ("פרטים", {"fields": ("prior_certifications", "country")}),
        ("תעודה", {
            "fields": ("gender",),
            "description": "משפיע רק על ניסוח התעודה — «ביצע» מול «ביצעה».",
        }),
        ("הערות", {"fields": ("notes",)}),
    )

    @admin.display(description="אימונים")
    def trainings_count(self, obj):
        return obj.enrollments.count()


@admin.register(WorkDay)
class WorkDayAdmin(admin.ModelAdmin):
    list_display = ("instructor", "date", "day_type", "training", "counts_for_pay")
    list_filter = ("day_type", "counts_for_pay", "date")
    search_fields = ("instructor__full_name", "training__name")
    autocomplete_fields = ("instructor", "training")
    date_hierarchy = "date"


@admin.register(TrainingAssignment)
class TrainingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("instructor", "training", "is_head", "notified_at")
    list_filter = ("is_head",)
    search_fields = ("instructor__full_name", "training__name")
    autocomplete_fields = ("instructor", "training")
