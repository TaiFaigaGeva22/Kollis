from django.contrib import admin
from django.utils.html import format_html

from .models import (
    Client,
    Enrollment,
    Instructor,
    InstructorDocument,
    Project,
    Trainee,
    Training,
    TrainingAssignment,
    TrainingDay,
    TrainingType,
    WorkDay,
)


@admin.register(TrainingType)
class TrainingTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "short_code", "is_active", "order")
    list_editable = ("short_code", "is_active", "order")
    search_fields = ("name",)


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
    fields = ("serial", "trainee", "exam_score", "notes")


class TrainingInline(admin.TabularInline):
    model = Training
    extra = 0
    show_change_link = True
    fields = ("name", "training_type", "start_date", "end_date", "location")


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "client", "training_type", "start_date", "status", "missing_display")
    list_filter = ("status", "training_type", "country", "client")
    search_fields = ("name", "client__name")
    autocomplete_fields = ("client",)
    inlines = [TrainingInline]
    fieldsets = (
        (None, {
            "fields": ("name", "client", "status"),
            "description": "רק שם ולקוח הם שדות חובה. השאר אפשר להשלים תוך כדי.",
        }),
        ("מתי ואיפה", {"fields": ("training_type", "start_date", "end_date", "location", "country")}),
        ("הערות", {"fields": ("notes",)}),
    )

    @admin.display(description="חסר להשלמה")
    def missing_display(self, obj):
        missing = obj.missing_fields()
        if not missing:
            return format_html('<span style="color:#0E6B6E">מלא</span>')
        return format_html('<span style="color:#9C6512">{}</span>', "، ".join(missing))


@admin.register(Training)
class TrainingAdmin(admin.ModelAdmin):
    list_display = (
        "name", "client_display", "training_type", "start_date", "end_date",
        "trainee_count", "instructor_count",
    )
    list_filter = ("training_type", "project__client", "start_date")
    search_fields = ("name", "project__name", "project__client__name")
    autocomplete_fields = ("project",)
    inlines = [TrainingDayInline, TrainingAssignmentInline, EnrollmentInline]
    fieldsets = (
        (None, {"fields": ("project", "name", "training_type")}),
        ("מתי ואיפה", {"fields": ("start_date", "end_date", "location", "vehicle_type")}),
        ("היקף", {"fields": ("expected_trainees",)}),
        ("הערות", {"fields": ("notes",)}),
    )

    @admin.display(description="לקוח")
    def client_display(self, obj):
        return obj.project.client.name


@admin.register(Trainee)
class TraineeAdmin(admin.ModelAdmin):
    list_display = ("full_name", "organization", "country", "trainings_count")
    list_filter = ("country", "organization")
    search_fields = ("full_name", "organization", "phone")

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
