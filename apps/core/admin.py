from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import AuditLog, CompanyProfile, User

admin.site.site_header = "מערכת קוליס"
admin.site.site_title = "קוליס"
admin.site.index_title = "ניהול"


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """
    ניהול משתמשים פתוח רק למי שסומן «רשאי לנהל משתמשים והרשאות».

    בלי ההגבלה הזאת כל מי שנכנס למערכת היה יכול ליצור לעצמו משתמש
    נוסף או להעניק לעצמו כל הרשאה, ומידור התעריפים היה חסר משמעות.
    למי שאין את ההרשאה, מסך המשתמשים לא מופיע כלל.
    """

    list_display = (
        "username", "full_name", "role",
        "can_manage_users", "can_view_rates", "is_active",
    )
    list_filter = ("role", "can_manage_users", "can_view_rates", "is_active", "is_staff")
    search_fields = ("username", "full_name", "email")
    ordering = ("username",)

    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("פרטים", {"fields": ("full_name", "email", "phone")}),
        ("תפקיד וגישה", {"fields": ("role", "is_staff", "is_active")}),
        ("הרשאות רגישות", {
            "fields": ("can_manage_users", "can_view_rates", "can_delete_records"),
            "description": "«ניהול משתמשים» מאפשר ליצור משתמשים ולשנות הרשאות. "
                           "לתת רק לבעלי החברה.",
        }),
        ("גישה לנתונים פיננסיים", {
            "fields": ("can_view_finance", "can_manage_finance_access"),
            "description": "רשימת הצופים נקבעת על ידי מי שסומן «רשאי לקבוע "
                           "מי רואה». מי שאין לו את הסימון הזה רואה את "
                           "השדות אך אינו יכול לשנותם - גם לא מנהל-על.",
        }),
        ("מתקדם", {
            "fields": ("is_superuser", "groups", "user_permissions"),
            "classes": ("collapse",),
        }),
        ("תאריכים", {"fields": ("last_login", "date_joined")}),
    )

    FINANCE_FIELDS = ("can_view_finance", "can_manage_finance_access")

    @staticmethod
    def finance_area_has_an_owner() -> bool:
        return User.objects.filter(
            is_active=True, can_manage_finance_access=True,
        ).exists()

    def get_readonly_fields(self, request, obj=None):
        """
        רק מי שרשאי לקבוע גישה פיננסית יכול לשנות את שני הסימונים.

        בלי זה, כל מנהל משתמשים היה מעניק לעצמו גישה לנתוני החברה -
        וההפרדה הייתה חסרת משמעות.

        יוצא אחד, לפעם הראשונה בלבד: כל עוד אין במערכת אף בעל תחום
        פיננסי פעיל, מנהל משתמשים רשאי למנות אחד. בלי זה אי אפשר היה
        למנות את הראשון - רק בעל ההרשאה יכול להעניק אותה, ואין כזה.
        החלון נסגר מעצמו ברגע שהראשון מונה, ולא נפתח שוב.
        """
        readonly = tuple(super().get_readonly_fields(request, obj))

        may_set = getattr(request.user, "can_manage_finance_access", False) or (
            self._may_manage(request) and not self.finance_area_has_an_owner()
        )
        if not may_set:
            readonly += self.FINANCE_FIELDS
        return readonly

    # -- מי בכלל רשאי להגיע לכאן --------------------------------

    @staticmethod
    def _may_manage(request) -> bool:
        return bool(getattr(request.user, "can_manage_users", False))

    def has_module_permission(self, request):
        return self._may_manage(request)

    def has_view_permission(self, request, obj=None):
        return self._may_manage(request)

    def has_add_permission(self, request):
        return self._may_manage(request)

    def has_change_permission(self, request, obj=None):
        return self._may_manage(request)

    def has_delete_permission(self, request, obj=None):
        return self._may_manage(request)
    add_fieldsets = (
        ("פרטי המשתמש", {
            "classes": ("wide",),
            "fields": ("username", "full_name", "email", "phone"),
        }),
        ("סיסמה", {
            "classes": ("wide",),
            "fields": ("password1", "password2"),
            "description": "סיסמה זמנית. אחרי הכניסה הראשונה כדאי שהמשתמש "
                           "יחליף אותה בעצמו במסך «שינוי סיסמה».",
        }),
        ("תפקיד והרשאות", {
            "classes": ("wide",),
            "fields": ("role", "is_staff", "is_superuser", "can_manage_users",
                       "can_view_rates", "can_delete_records"),
            # «מנהל-על» ישב עד כה רק במסך העריכה, בתוך מקטע מקופל. מי שפתח
            # משתמש חדש בלי לדעת עליו יצר משתמש שנכנס למערכת ורואה מסך
            # כמעט ריק, בלי שום רמז למה. כאן הוא גלוי ברגע היצירה.
            "description": "«מנהל-על» פותח את כל המסכים - לקוחות, אימונים, "
                           "משובים וסיכומים. בלעדיו המשתמש ייכנס ויראה מסך "
                           "כמעט ריק. «ניהול משתמשים» ו«תעריפים ושכר» "
                           "מיועדים לבעלי החברה בלבד.",
        }),
    )


@admin.register(CompanyProfile)
class CompanyProfileAdmin(admin.ModelAdmin):
    """
    נייר המכתבים — מה מופיע בראש כל מסמך שיוצא ללקוח ובתחתיתו.
    רשומה אחת בלבד.
    """

    fieldsets = (
        (None, {"fields": ("legal_name",)}),
        ("הכותרת התחתונה במסמכים", {
            "fields": ("contact_name", "phone", "email", "website"),
            "description": "שדה שיישאר ריק פשוט לא יופיע.",
        }),
        ("מראה", {"fields": ("logo", "show_watermark")}),
    )

    def has_add_permission(self, request):
        return not CompanyProfile.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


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
