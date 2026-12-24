"""
המודול הפיננסי: הכנסות, הוצאות, וההמרה ביניהן לדוח אחד.

שלוש החלטות מבנה שחוזרות על עצמן כאן, וכדאי להכיר אותן לפני הקוד:

הקפאה. שער מטבע נשמר על התנועה עצמה ברגע הקליטה, ולא מחושב מחדש
בכל צפייה. דוח של מאי חייב להיראות היום בדיוק כמו שנראה במאי, גם
אם השער השתנה מאז. זו אותה גישה שבה נוסח הקריטריון מוקפא במשוב.

אישור עין. שום שורה שנקראה מקובץ אינה נחשבת נתון עד שמישהו אישר
אותה. עד אז היא קיימת, נספרת, ומסומנת כממתינה - אבל לא נכנסת
לדוח. קריאה אוטומטית טועה, וטעות בדוח כספי יקרה יותר מדקה עבודה.

מקור אחד לכל שורה. לכל תנועה יש קובץ מקור והשורה המקורית שממנה
נוצרה. כשהדוח מראה מספר שנראה מוזר, אפשר להגיע ממנו עד לשורה
בקובץ הבנק שיצרה אותו.
"""

from __future__ import annotations

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import SoftDeleteModel, TimeStampedModel

ILS = "ILS"

CURRENCIES = [
    (ILS, "שקל חדש"),
    ("USD", "דולר אמריקאי"),
    ("EUR", "אירו"),
]


class Direction(models.TextChoices):
    INCOME = "income", "הכנסה"
    EXPENSE = "expense", "הוצאה"


# -------------------------------------------------------------- קטגוריות

class Category(SoftDeleteModel, TimeStampedModel):
    """
    קטגוריה, ותת-קטגוריה מתחתיה.

    שתי רמות בלבד, במתכוון. «רכב» היא קטגוריה, «דלק» היא תת-קטגוריה
    שלה, ואין רמה שלישית. הדוח מוצג לפי הרמה הראשונה, והלחיצה עליה
    פותחת את השנייה - וזה בדיוק מה שהוגדר.

    ביטוח רכב יושב תחת «רכב». כל ביטוח אחר תחת «ביטוחים». הכלל הזה
    כתוב גם בעזרה שמופיעה במסך הסיווג, כדי שלא יצטרכו לזכור אותו.
    """

    name = models.CharField("שם", max_length=80)
    kind = models.CharField(
        "סוג", max_length=10, choices=Direction.choices,
        default=Direction.EXPENSE,
    )
    parent = models.ForeignKey(
        "self", verbose_name="תחת הקטגוריה",
        null=True, blank=True, on_delete=models.PROTECT,
        related_name="children",
        help_text="ריק = קטגוריה ראשית. אחרת זו תת-קטגוריה שלה.",
    )
    order = models.PositiveIntegerField("סדר תצוגה", default=0)
    is_active = models.BooleanField(
        "פעילה", default=True,
        help_text="קטגוריה שיצאה משימוש - להוריד את הסימון, לא למחוק. "
                  "תנועות שכבר סווגו אליה נשארות כפי שהן.",
    )
    notes = models.CharField("הערה פנימית", max_length=200, blank=True)

    class Meta:
        verbose_name = "קטגוריה"
        verbose_name_plural = "קטגוריות"
        ordering = ["order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "parent"],
                condition=models.Q(deleted_at__isnull=True),
                name="finance_category_unique_name_under_parent",
            ),
        ]

    def __str__(self) -> str:
        if self.parent_id:
            return f"{self.parent.name} / {self.name}"
        return self.name

    def clean(self) -> None:
        super().clean()

        if self.parent_id and self.parent_id == self.pk:
            raise ValidationError({"parent": "קטגוריה אינה יכולה להיות תחת עצמה."})

        if self.parent_id and self.parent.parent_id:
            raise ValidationError({
                "parent": "יש שתי רמות בלבד. אי אפשר לשים תת-קטגוריה "
                          "תחת תת-קטגוריה אחרת.",
            })

        if self.parent_id and self.parent.kind != self.kind:
            raise ValidationError({
                "kind": "תת-קטגוריה חייבת להיות מאותו סוג כמו הקטגוריה "
                        f"שמעליה ({self.parent.get_kind_display()}).",
            })

        if self.pk and self.parent_id and self.children.exists():
            raise ValidationError({
                "parent": "לקטגוריה הזו כבר יש תת-קטגוריות, ולכן היא "
                          "אינה יכולה להיכנס תחת קטגוריה אחרת.",
            })

    @property
    def is_root(self) -> bool:
        return self.parent_id is None


# ------------------------------------------------------------ קבצי מקור

class SourceKind(models.TextChoices):
    BANK = "bank", "עובר ושב"
    CARD = "card", "כרטיס אשראי"
    INVOICE = "invoice", "חשבונית"
    MANUAL = "manual", "הזנה ידנית"


class SourceStatus(models.TextChoices):
    UPLOADED = "uploaded", "הועלה, טרם נקרא"
    PARSED = "parsed", "נקרא, ממתין לאישור"
    CONFIRMED = "confirmed", "אושר"
    FAILED = "failed", "הקריאה נכשלה"


class SourceFile(SoftDeleteModel, TimeStampedModel):
    """
    קובץ שהועלה, והשורות שנקראו ממנו.

    הסוג אינו קישוט: חיוב חודשי מרוכז של חברת האשראי מופיע גם בדף
    העובר ושב כשורה אחת, וגם בפירוט הכרטיס כשלושים שורות. בלי לדעת
    מה מקורו של כל קובץ, כל הוצאה בכרטיס הייתה נספרת פעמיים.

    טביעת האצבע של התוכן מונעת העלאה כפולה של אותו קובץ, גם אם שמו
    שונה.
    """

    kind = models.CharField("סוג הקובץ", max_length=10, choices=SourceKind.choices)
    upload = models.FileField("הקובץ", upload_to="finance/sources/%Y/%m/", blank=True)
    original_name = models.CharField("שם הקובץ כפי שהועלה", max_length=255, blank=True)
    content_hash = models.CharField(
        "טביעת אצבע של התוכן", max_length=64, blank=True, db_index=True,
    )

    period_start = models.DateField("מתאריך", null=True, blank=True)
    period_end = models.DateField("עד תאריך", null=True, blank=True)

    status = models.CharField(
        "מצב", max_length=12, choices=SourceStatus.choices,
        default=SourceStatus.UPLOADED,
    )
    rows_read = models.PositiveIntegerField("שורות שנקראו", default=0)
    parse_notes = models.TextField(
        "הערות הקריאה", blank=True,
        help_text="מה נקרא, מה דולג ולמה. נכתב על ידי המערכת.",
    )

    uploaded_by = models.ForeignKey(
        "core.User", verbose_name="הועלה על ידי",
        null=True, blank=True, on_delete=models.SET_NULL,
        related_name="finance_uploads",
    )

    class Meta:
        verbose_name = "טעינת קובץ"
        verbose_name_plural = "טעינת קבצים"
        ordering = ["-period_end", "-id"]

    def __str__(self) -> str:
        label = self.get_kind_display()
        if self.period_start and self.period_end:
            return f"{label} | {self.period_start:%d.%m.%y} - {self.period_end:%d.%m.%y}"
        return f"{label} | {self.original_name or self.pk}"

    @property
    def awaiting_confirmation(self) -> int:
        return self.transactions.filter(is_confirmed=False, deleted_at__isnull=True).count()


# ---------------------------------------------------------------- תנועות

class Transaction(SoftDeleteModel, TimeStampedModel):
    """
    שורה אחת בדוח: הוצאה או הכנסה.

    הסכום נשמר פעמיים - במטבע המקורי וגם בשקלים - יחד עם השער ששימש
    להמרה והתאריך שלו. כך דוח ישן נשאר נכון לזמנו, ואפשר תמיד להראות
    מאיפה הגיע המספר.
    """

    source_file = models.ForeignKey(
        SourceFile, verbose_name="קובץ מקור",
        null=True, blank=True, on_delete=models.PROTECT,
        related_name="transactions",
    )
    source_row = models.PositiveIntegerField(
        "שורה בקובץ", null=True, blank=True,
        help_text="מספר השורה בקובץ המקורי, למי שרוצה לבדוק.",
    )

    occurred_on = models.DateField("תאריך", db_index=True)
    description = models.CharField("תיאור", max_length=255)
    merchant = models.CharField(
        "בית עסק", max_length=160, blank=True, db_index=True,
        help_text="מי קיבל או שילם. משמש גם לסיווג אוטומטי בפעם הבאה.",
    )
    reference = models.CharField("אסמכתא", max_length=60, blank=True)

    direction = models.CharField("סוג", max_length=10, choices=Direction.choices)

    amount = models.DecimalField(
        "סכום במטבע המקורי", max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    currency = models.CharField("מטבע", max_length=3, choices=CURRENCIES, default=ILS)
    amount_ils = models.DecimalField(
        "סכום בשקלים", max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    rate_used = models.DecimalField(
        "השער ששימש להמרה", max_digits=10, decimal_places=4, default=Decimal("1"),
    )
    rate_date = models.DateField(
        "תאריך השער", null=True, blank=True,
        help_text="ריק בתנועה שכבר בשקלים.",
    )

    balance_after = models.DecimalField(
        "יתרה אחרי התנועה", max_digits=12, decimal_places=2, null=True, blank=True,
        help_text="מגיע מדף העובר ושב, ומשמש לגרף היתרה לאורך זמן.",
    )

    category = models.ForeignKey(
        Category, verbose_name="קטגוריה",
        null=True, blank=True, on_delete=models.PROTECT,
        related_name="transactions",
        help_text="ריק = טרם סווג. תנועה לא מסווגת מופיעה בדוח תחת «ללא סיווג».",
    )
    issuer_sector = models.CharField(
        "ענף לפי חברת האשראי", max_length=80, blank=True,
        help_text="מה שחברת האשראי כתבה. רמז לסיווג בלבד, לא קובע.",
    )

    is_confirmed = models.BooleanField(
        "אושר", default=False, db_index=True,
        help_text="שורה שנקראה מקובץ נכנסת לדוח רק אחרי אישור.",
    )
    is_excluded = models.BooleanField(
        "מוחרגת מהדוח", default=False,
        help_text="לדוגמה: חיוב מרוכז של חברת האשראי, שפירוטו כבר נספר.",
    )
    excluded_reason = models.CharField("סיבת ההחרגה", max_length=200, blank=True)

    notes = models.CharField("הערה", max_length=200, blank=True)

    class Meta:
        verbose_name = "תנועה"
        verbose_name_plural = "תנועות"
        ordering = ["-occurred_on", "-id"]
        indexes = [
            models.Index(fields=["direction", "occurred_on"]),
            models.Index(fields=["category", "occurred_on"]),
        ]

    def __str__(self) -> str:
        sign = "+" if self.direction == Direction.INCOME else "-"
        return f"{self.occurred_on:%d.%m.%y} {sign}{self.amount_ils:,.2f} ₪ {self.description}"

    def clean(self) -> None:
        super().clean()

        if self.currency == ILS and self.rate_used != Decimal("1"):
            raise ValidationError({
                "rate_used": "תנועה בשקלים אינה מומרת, ולכן השער חייב להיות 1.",
            })

        if self.currency != ILS and not self.rate_date:
            raise ValidationError({
                "rate_date": "תנועה במטבע זר חייבת לשאת את תאריך השער ששימש להמרה.",
            })

        if self.is_excluded and not self.excluded_reason:
            raise ValidationError({
                "excluded_reason": "החרגה בלי סיבה כתובה לא תהיה מובנת בעוד חצי שנה.",
            })

        if self.category_id and self.category.kind != self.direction:
            raise ValidationError({
                "category": "הקטגוריה שייכת לצד השני של הדוח "
                            f"({self.category.get_kind_display()}).",
            })

    @property
    def counts_in_report(self) -> bool:
        """רק תנועה מאושרת, לא מוחרגת ולא מחוקה נכנסת לדוח."""
        return bool(self.is_confirmed and not self.is_excluded and self.deleted_at is None)


# ------------------------------------------------------------- חשבוניות

class Invoice(SoftDeleteModel, TimeStampedModel):
    """
    חשבונית שהופקה ללקוח. זהו מקור ההכנסה היחיד.

    החשבונית והתנועה שהיא יוצרת נשמרות בנפרד: החשבונית היא המסמך,
    התנועה היא השורה בדוח. כך אפשר לראות חשבונית שהופקה אך טרם
    שולמה, בלי שהיא תנפח את ההכנסות של החודש.
    """

    source_file = models.ForeignKey(
        SourceFile, verbose_name="קובץ החשבונית",
        null=True, blank=True, on_delete=models.PROTECT,
        related_name="invoices",
    )

    number = models.CharField("מספר חשבונית", max_length=40, db_index=True)
    client_name = models.CharField("לקוח", max_length=160)
    issued_on = models.DateField("תאריך הפקה")
    due_on = models.DateField(
        "לתשלום עד", null=True, blank=True,
        help_text="מה שכתוב בחשבונית. בסיס לדוח גיל חוב, אם יוחלט להוסיפו.",
    )

    amount_before_vat = models.DecimalField(
        "סכום לפני מע\"מ", max_digits=12, decimal_places=2,
    )
    vat_amount = models.DecimalField(
        "מע\"מ", max_digits=12, decimal_places=2, default=Decimal("0"),
    )
    amount_total = models.DecimalField(
        "סך הכל לתשלום", max_digits=12, decimal_places=2,
    )
    currency = models.CharField("מטבע", max_length=3, choices=CURRENCIES, default=ILS)

    is_paid = models.BooleanField("שולמה", default=False)
    paid_on = models.DateField("תאריך התשלום", null=True, blank=True)

    transaction = models.OneToOneField(
        Transaction, verbose_name="התנועה בדוח",
        null=True, blank=True, on_delete=models.SET_NULL,
        related_name="invoice_of",
    )

    notes = models.CharField("הערה", max_length=200, blank=True)

    class Meta:
        verbose_name = "חשבונית"
        verbose_name_plural = "חשבוניות"
        ordering = ["-issued_on", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["number"],
                condition=models.Q(deleted_at__isnull=True),
                name="finance_invoice_unique_number",
            ),
        ]

    def __str__(self) -> str:
        return f"חשבונית {self.number} | {self.client_name}"

    def clean(self) -> None:
        super().clean()

        expected = (self.amount_before_vat or Decimal("0")) + (self.vat_amount or Decimal("0"))
        if self.amount_total is not None and abs(self.amount_total - expected) > Decimal("0.05"):
            raise ValidationError({
                "amount_total": "הסכום הכולל אינו שווה לסכום לפני מע\"מ ועוד המע\"מ. "
                                "כדאי לבדוק מול החשבונית עצמה.",
            })

        if self.is_paid and not self.paid_on:
            raise ValidationError({"paid_on": "חשבונית שסומנה כשולמה צריכה תאריך תשלום."})

        if self.paid_on and self.issued_on and self.paid_on < self.issued_on:
            raise ValidationError({"paid_on": "התשלום אינו יכול להקדים את ההפקה."})


# --------------------------------------------------------- שערי מטבע

class ExchangeRate(TimeStampedModel):
    """
    שער יציג של בנק ישראל, כפי שנקרא ביום מסוים.

    נשמר אצלנו ולא נשלף בכל חישוב: חישוב שתלוי בשירות חיצוני נשבר
    ביום שהשירות למטה, ודוח של אשתקד חייב להישאר יציב.
    """

    currency = models.CharField("מטבע", max_length=3, choices=CURRENCIES)
    rate_date = models.DateField("תאריך השער")
    rate = models.DecimalField("שער בשקלים", max_digits=10, decimal_places=4)
    fetched_from = models.CharField(
        "מקור", max_length=120, default="בנק ישראל",
    )

    class Meta:
        verbose_name = "שער מטבע"
        verbose_name_plural = "שערי מטבע"
        ordering = ["-rate_date", "currency"]
        constraints = [
            models.UniqueConstraint(
                fields=["currency", "rate_date"],
                name="finance_rate_unique_per_currency_and_day",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_currency_display()} {self.rate_date:%d.%m.%y} = {self.rate} ₪"


# ------------------------------------------------------- סיווג אוטומטי

class ClassificationRule(SoftDeleteModel, TimeStampedModel):
    """
    כלל סיווג שנלמד מתיקון.

    כשמישהו מסווג «פז» לדלק, המערכת שומרת את הכלל ומציעה אותו בפעם
    הבאה. ההצעה תמיד ניתנת לדחייה, והדחייה מעדכנת את הכלל - כך
    שהסיווג נעשה מדויק יותר עם הזמן בלי שאיש יכתוב קוד.
    """

    pattern = models.CharField(
        "הטקסט שמזהה", max_length=160,
        help_text="מופיע בשם בית העסק או בתיאור. אינו תלוי אותיות גדולות.",
    )
    category = models.ForeignKey(
        Category, verbose_name="מסווג לקטגוריה",
        on_delete=models.PROTECT, related_name="rules",
    )
    hits = models.PositiveIntegerField("מספר ההתאמות", default=0)
    is_active = models.BooleanField("פעיל", default=True)

    class Meta:
        verbose_name = "כלל סיווג"
        verbose_name_plural = "כללי סיווג"
        ordering = ["-hits", "pattern"]
        constraints = [
            models.UniqueConstraint(
                fields=["pattern"],
                condition=models.Q(deleted_at__isnull=True),
                name="finance_rule_unique_pattern",
            ),
        ]

    def __str__(self) -> str:
        return f"«{self.pattern}» ← {self.category}"
