"""
תעודות סיום.

התעודה בנויה כתבנית שכל חלק בה ניתן לעריכה — לוגואים, המשפטים, החתימה,
הצבעים — כך שאפשר להתאים תעודה לכל לקוח בלי לגעת בקוד.

השם, שם הקורס והתאריך נשלפים מהאימון ומוזנים לתוך התבנית אוטומטית.
"""

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel


class CertificateTemplate(TimeStampedModel):
    name = models.CharField(
        "שם התבנית", max_length=120,
        help_text="לשימוש פנימי בלבד. לדוגמה: «תעודה - ארגון לדוגמה».",
    )
    is_default = models.BooleanField(
        "תבנית ברירת מחדל", default=False,
        help_text="התבנית שתשמש לאימון שלא הוגדרה לו תבנית משלו.",
    )

    # ---- תוכן ----------------------------------------------------

    intro_line = models.CharField(
        "שורה מעל השם", max_length=120, default="וזאת לתעודה כי -",
    )
    body_template = models.CharField(
        "משפט מתחת לשם", max_length=250,
        default="ביצע בהצלחה {course}",
        help_text="אפשר לשלב: {course} שם הקורס · {client} הלקוח · "
                  "{date} תאריך · {trainee} שם החניך",
    )
    body_template_female = models.CharField(
        "משפט מתחת לשם - לשון נקבה", max_length=250, blank=True,
        default="ביצעה בהצלחה {course}",
        help_text="ישמש כשידוע שהחניכה היא אישה. אם ריק - ישמש המשפט הרגיל.",
    )

    # ---- חתימה ---------------------------------------------------

    signatory_name = models.CharField(
        "שם החותם", max_length=120, blank=True, default="IDAN VOSCO",
    )
    signatory_caption = models.CharField(
        "כיתוב מתחת לחתימה", max_length=60, blank=True, default="",
        help_text="לדוגמה: «חתימה». אם ריק - יופיע שם החותם בלבד.",
    )
    signature_image = models.FileField(
        "תמונת חתימה", upload_to="certificates/", blank=True,
        help_text="PNG עם רקע שקוף או SVG.",
    )

    # ---- לוגו ותאריך ---------------------------------------------

    logo = models.FileField(
        "לוגו ראשי", upload_to="certificates/", blank=True,
        help_text="אם ריק - ישמש הלוגו של קוליס.",
    )
    date_caption = models.CharField("כיתוב מתחת לתאריך", max_length=40, blank=True, default="DATE")

    # ---- קוד סריקה -----------------------------------------------

    qr_content = models.CharField(
        "תוכן קוד הסריקה", max_length=300, blank=True,
        help_text="אפשר לשלב את אותם שדות. אם ריק - לא יופיע קוד סריקה.",
    )

    # ---- עיצוב ---------------------------------------------------

    background_color = models.CharField("צבע רקע", max_length=9, default="#EFE8E1")
    text_color = models.CharField("צבע טקסט", max_length=9, default="#122118")
    accent_color = models.CharField("צבע קווי ההדגשה", max_length=9, default="#B5A16A")

    class Meta:
        verbose_name = "תבנית תעודה"
        verbose_name_plural = "תבניות תעודה"
        ordering = ["-is_default", "name"]

    def __str__(self) -> str:
        return f"{self.name}{' (ברירת מחדל)' if self.is_default else ''}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # תבנית ברירת מחדל אחת בלבד, אחרת לא ברור באיזו נבחר
        if self.is_default:
            CertificateTemplate.objects.exclude(pk=self.pk).filter(
                is_default=True
            ).update(is_default=False)

    @classmethod
    def get_default(cls):
        return cls.objects.filter(is_default=True).first() or cls.objects.first()

    def render_body(self, context: dict, *, female: bool = False) -> str:
        template = self.body_template
        if female and self.body_template_female:
            template = self.body_template_female
        return fill_placeholders(template, context)

    def render_qr(self, context: dict) -> str:
        return fill_placeholders(self.qr_content, context) if self.qr_content else ""


class CertificateLogo(models.Model):
    """
    לוגואים נוספים בתחתית התעודה — בדרך כלל של הלקוח ושל שותפים.
    משתנים מלקוח ללקוח, ולכן שייכים לתבנית ולא לקוד.
    """

    template = models.ForeignKey(
        CertificateTemplate, verbose_name="תבנית", on_delete=models.CASCADE,
        related_name="extra_logos",
    )
    image = models.FileField("לוגו", upload_to="certificates/logos/")
    caption = models.CharField("כיתוב", max_length=80, blank=True)
    order = models.PositiveIntegerField("סדר", default=0)

    class Meta:
        verbose_name = "לוגו בתעודה"
        verbose_name_plural = "לוגואים בתעודה"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.caption or f"לוגו {self.pk}"


def fill_placeholders(template: str, context: dict) -> str:
    """
    מחליף {שדה} בערך שלו. שדה לא מוכר נשאר כמו שהוא במקום להפיל את
    הפקת התעודה — עדיף שיראו טקסט חריג מאשר שהמסמך לא ייווצר.
    """
    result = template
    for key, value in context.items():
        result = result.replace("{" + key + "}", str(value if value is not None else ""))
    return result


def validate_colour(value: str):
    if not value.startswith("#") or len(value) not in (4, 7, 9):
        raise ValidationError("צבע צריך להיכתב בצורה #RRGGBB")
