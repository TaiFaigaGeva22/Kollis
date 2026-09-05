from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import AuditLog, User

admin.site.site_header = "מערכת קוליס"
admin.site.site_title = "קוליס"
admin.site.index_title = "ניהול"


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "full_name", "role", "can_view_rates", "is_active", "is_staff")
    list_filter = ("role", "can_view_rates", "is_active", "is_staff")
    search_fields = ("username", "full_name", "email")
    ordering = ("username",)

    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("פרטים", {"fields": ("full_name", "email", "phone")}),
        ("תפקיד והרשאות", {
            "fields": ("role", "can_view_rates", "can_delete_records",
                       "is_active", "is_staff", "is_superuser", "groups", "user_permissions"),
        }),
        ("תאריכים", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("username", "full_name", "email", "role", "password1", "password2"),
        }),
    )


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """יומן פעולות — לקריאה בלבד (תשובה 11.6)."""

    list_display = ("at", "actor_label", "action", "model_label", "object_repr", "ip_address")
    list_filter = ("action", "model_label", "at")
    search_fields = ("actor_label", "object_repr", "note")
    date_hierarchy = "at"
    ordering = ("-at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
