"""
תשתית משותפת לכל המערכת: משתמשים והרשאות, בסיס למחיקה רכה, ויומן פעולות.
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from .company import CompanyProfile  # noqa: F401  (נרשם כמודל של האפליקציה)


# ---------------------------------------------------------------- משתמשים

class Role(models.TextChoices):
    """
    התפקיד הוא תיאור, לא הרשאה.

    מה שמותר למשתמש נקבע בדגלים שלמטה בלבד. התפקיד מופיע ברשימת
    המשתמשים וביומן הפעולות כדי שיהיה ברור מי זה, ואינו פותח ואינו
    חוסם דבר. שינוי תפקיד אינו משנה גישה.
    """

    COMPANY_MANAGER = "company_manager", "מנהל חברה"
    DEPUTY_CEO = "deputy_ceo", "סמנכ\"ל"
    OPS_MANAGER = "ops_manager", "מנהל תפעול"
    CONTENT_LEAD = "content_lead", "אחראי תכנים הדרכתיים"
    VIEWER = "viewer", "צפייה בלבד"


class User(AbstractUser):
    """
    משתמש מורשה במערכת. לפי תשובה 12.4 מדובר בעד חמישה אנשים.
    מדריכים וחניכים אינם משתמשים — הם מקבלים קישור אישי בלבד.
    """

    full_name = models.CharField("שם מלא", max_length=120, blank=True)
    phone = models.CharField("טלפון", max_length=30, blank=True)
    role = models.CharField("תפקיד", max_length=30, choices=Role.choices, default=Role.VIEWER)

    # כל מי שמקבל חשבון במערכת הזו הוא עובד של החברה — מדריכים וחניכים
    # אינם מקבלים חשבון כלל. לכן ברירת המחדל היא גישה, ולא היעדר גישה:
    # אחרת כל משתמש חדש נוצר בלי יכולת להיכנס, בלי שום סימן שמסביר למה.
    is_staff = models.BooleanField(
        "רשאי להיכנס למערכת",
        default=True,
        help_text="בלי סימון כאן המשתמש לא יוכל להתחבר כלל.",
    )

    # תשובה 2.4 — תעריפי מדריכים גלויים רק למי שאחראי על חישובי שכר.
    can_view_rates = models.BooleanField(
        "רשאי לראות תעריפים ושכר",
        default=False,
        help_text="הרשאה נפרדת ומכוונת. ברירת מחדל: לא.",
    )

    # תשובה 11.4 — מחיקה היא פעולה ידנית של מורשה בלבד.
    can_delete_records = models.BooleanField(
        "רשאי למחוק רשומות",
        default=False,
        help_text="מחיקה במערכת היא רכה - הרשומה נשמרת ומסומנת כמחוקה.",
    )

    # בלי הפרדה כזאת, כל מי שנכנס למערכת יכול היה להעניק לעצמו כל הרשאה.
    can_manage_users = models.BooleanField(
        "רשאי לנהל משתמשים והרשאות",
        default=False,
        help_text="הוספת משתמשים, שינוי הרשאות ומחיקתם. מיועד לבעלי החברה "
                  "בלבד. מי שאין לו סימון כאן לא רואה את מסך המשתמשים כלל.",
    )

    # ----- גישה לנתונים פיננסיים -----
    #
    # שני סימונים נפרדים, ובכוונה. הראשון הוא הצפייה עצמה, והשני
    # הוא הזכות לקבוע מי צופה. כך בעל התחום שולט ברשימה בלי לקבל
    # שליטה על כלל המשתמשים והרשאותיהם.
    #
    # «מנהל-על» אינו עוקף את השניים. זו חריגה מהברירה הרגילה של
    # ג'נגו, והיא מכוונת: נתון פיננסי נראה רק למי שהורשה במפורש,
    # ולא למי שבמקרה הוגדר כמנהל-על.
    can_view_finance = models.BooleanField(
        "רשאי לראות נתונים פיננסיים",
        default=False,
        help_text="הכנסות, הוצאות, דוח רווח והפסד והדשבורד. "
                  "מי שאין לו סימון כאן לא רואה את המסכים כלל, "
                  "גם אם הוא מנהל-על.",
    )
    can_manage_finance_access = models.BooleanField(
        "רשאי לקבוע מי רואה נתונים פיננסיים",
        default=False,
        help_text="מעניק ומסיר את ההרשאה הקודמת לאחרים. מיועד לבעל "
                  "התחום הפיננסי בלבד.",
    )

    @property
    def sees_finance(self) -> bool:
        """
        הבדיקה היחידה שמסכים פיננסיים נשענים עליה.

        מכוון שהיא אינה מכבדת מנהל-על: אחרת כל מי שהוגדר כמנהל-על
        היה רואה את נתוני החברה, וזה ההפך ממה שנדרש.
        """
        return bool(self.is_active and self.can_view_finance)

    class Meta:
        verbose_name = "משתמש"
        verbose_name_plural = "משתמשים"

    def __str__(self) -> str:
        return self.full_name or self.get_username()

    def clean(self):
        """
        חייב להישאר לפחות מנהל משתמשים אחד.

        אין גישה לטרמינל בשרת, ולכן הסרת ההרשאה מהאחרון שנותר הייתה
        נועלת את כולם מחוץ לניהול המשתמשים בלי דרך חזרה.
        """
        super().clean()
        self._keep_one_finance_manager()

        if not self.pk or self.can_manage_users:
            return

        manager = type(self).objects.filter(pk=self.pk, can_manage_users=True)
        if not manager.exists():
            return

        others = type(self).objects.filter(
            can_manage_users=True, is_active=True
        ).exclude(pk=self.pk)
        if not others.exists():
            raise ValidationError({
                "can_manage_users": "זהו מנהל המשתמשים האחרון. צריך למנות "
                                    "מנהל נוסף לפני שמסירים ממנו את ההרשאה.",
            })

    def _keep_one_finance_manager(self):
        """
        חייב להישאר מי שרשאי לקבוע את הגישה הפיננסית.

        אם יוסר האחרון, איש לא יוכל להעניק גישה לנתונים הפיננסיים -
        ואין דרך לתקן את זה מתוך המערכת.
        """
        if self.can_manage_finance_access:
            return
        was_manager = type(self).objects.filter(
            pk=self.pk, can_manage_finance_access=True
        ).exists()
        if not was_manager:
            return

        others = type(self).objects.filter(
            can_manage_finance_access=True, is_active=True
        ).exclude(pk=self.pk)
        if not others.exists():
            raise ValidationError({
                "can_manage_finance_access":
                    "זהו האחרון שרשאי לקבוע גישה פיננסית. צריך למנות "
                    "אחר לפני שמסירים ממנו את ההרשאה.",
            })


# ---------------------------------------------------------------- בסיסים

class TimeStampedModel(models.Model):
    created_at = models.DateTimeField("נוצר בתאריך", auto_now_add=True)
    updated_at = models.DateTimeField("עודכן בתאריך", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="נוצר על ידי",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        abstract = True


class SoftDeleteQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(is_deleted=False)

    def dead(self):
        return self.filter(is_deleted=True)


class AliveManager(models.Manager):
    """מנהל ברירת המחדל — מציג רק רשומות שלא נמחקו."""

    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db).filter(is_deleted=False)


class SoftDeleteModel(models.Model):
    """
    תשובה 11.4: «לא למחוק שום דבר אלא אם זה ביצוע ידני של אחד מהרשאים למחוק».
    לכן מחיקה כאן היא סימון בלבד — המידע נשאר במסד ואפשר לשחזר אותו.
    """

    is_deleted = models.BooleanField("נמחק", default=False, editable=False)
    deleted_at = models.DateTimeField("נמחק בתאריך", null=True, blank=True, editable=False)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="נמחק על ידי",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )

    objects = AliveManager()
    all_objects = models.Manager()

    class Meta:
        abstract = True

    def soft_delete(self, by=None):
        self.is_deleted = True
        self.deleted_at = timezone.now()
        self.deleted_by = by
        self.save(update_fields=["is_deleted", "deleted_at", "deleted_by"])

    def restore(self):
        self.is_deleted = False
        self.deleted_at = None
        self.deleted_by = None
        self.save(update_fields=["is_deleted", "deleted_at", "deleted_by"])


# ---------------------------------------------------------------- יומן פעולות

class AuditAction(models.TextChoices):
    CREATE = "create", "יצירה"
    UPDATE = "update", "עדכון"
    DELETE = "delete", "מחיקה"
    VIEW = "view", "צפייה"
    LOGIN = "login", "כניסה"
    LOGOUT = "logout", "יציאה"
    SEND = "send", "שליחה"
    APPROVE = "approve", "אישור"


class AuditLog(models.Model):
    """תשובה 11.6 — תיעוד מי צפה, מי שינה ומתי."""

    at = models.DateTimeField("מועד", default=timezone.now, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="מבצע",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_entries",
    )
    actor_label = models.CharField("מבצע (טקסט)", max_length=200, blank=True)
    action = models.CharField("פעולה", max_length=20, choices=AuditAction.choices)
    model_label = models.CharField("סוג רשומה", max_length=100, blank=True)
    object_id = models.CharField("מזהה רשומה", max_length=50, blank=True)
    object_repr = models.CharField("תיאור רשומה", max_length=300, blank=True)
    changes = models.JSONField("שינויים", default=dict, blank=True)
    ip_address = models.GenericIPAddressField("כתובת IP", null=True, blank=True)
    note = models.CharField("הערה", max_length=300, blank=True)

    class Meta:
        verbose_name = "רישום ביומן"
        verbose_name_plural = "יומן פעולות"
        ordering = ["-at"]

    def __str__(self) -> str:
        return f"{self.at:%d/%m/%Y %H:%M} · {self.actor_label} · {self.get_action_display()} · {self.object_repr}"

    @classmethod
    def record(cls, *, actor=None, action, obj=None, changes=None, ip=None, note=""):
        return cls.objects.create(
            actor=actor if getattr(actor, "pk", None) else None,
            actor_label=str(actor) if actor else "מערכת",
            action=action,
            model_label=obj._meta.verbose_name if obj is not None else "",
            object_id=str(getattr(obj, "pk", "")) if obj is not None else "",
            object_repr=str(obj)[:300] if obj is not None else "",
            changes=changes or {},
            ip_address=ip,
            note=note,
        )
