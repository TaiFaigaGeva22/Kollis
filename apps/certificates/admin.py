from django.contrib import admin

from apps.core.admin_utils import GREY, tag

from .models import CertificateLogo, CertificateTemplate


class CertificateLogoInline(admin.TabularInline):
    model = CertificateLogo
    extra = 0
    fields = ("order", "image", "caption")
    ordering = ("order",)


@admin.register(CertificateTemplate)
class CertificateTemplateAdmin(admin.ModelAdmin):
    """
    כל חלק בתעודה נערך כאן — הטקסטים, הלוגואים, החתימה והצבעים.
    """

    list_display = ("name", "is_default", "signatory_name", "logo_count")
    list_filter = ("is_default",)
    search_fields = ("name", "body_template", "signatory_name")
    inlines = [CertificateLogoInline]

    fieldsets = (
        (None, {"fields": ("name", "is_default")}),
        ("הטקסטים על התעודה", {
            "fields": ("intro_line", "body_template", "body_template_female"),
            "description": "אפשר לשלב בטקסט: {course} שם הקורס · {client} הלקוח · "
                           "{date} תאריך · {trainee} שם החניך.",
        }),
        ("חתימה", {"fields": ("signature_image", "signatory_name", "signatory_caption")}),
        ("לוגו ותאריך", {"fields": ("logo", "date_caption")}),
        ("קוד סריקה", {
            "fields": ("qr_content",),
            "description": "אם ריק — לא יופיע קוד סריקה על התעודה.",
        }),
        ("צבעים", {
            "fields": ("background_color", "text_color", "accent_color"),
            "description": "בכתיב #RRGGBB. ברירת המחדל היא צבעי המותג.",
        }),
    )

    @admin.display(description="לוגואים נוספים")
    def logo_count(self, obj):
        count = obj.extra_logos.count()
        return count or tag("אין", GREY)
