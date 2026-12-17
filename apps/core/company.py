"""
פרטי החברה שמופיעים על כל מסמך שיוצא ללקוח.

נשמרים במסד ולא בקוד, כדי שאפשר יהיה לשנות טלפון או כתובת מהמערכת
בלי לגעת בפיתוח. קיימת רשומה אחת בלבד.
"""

from django.db import models


class CompanyProfile(models.Model):
    """נייר המכתבים של החברה: מה מופיע בראש כל מסמך ובתחתיתו."""

    legal_name = models.CharField(
        "שם החברה", max_length=160, default="Kollis Strategic Solutions"
    )

    # פרטי הקשר נשארים ריקים בקוד ומוזנים פעם אחת מתוך המערכת.
    # מספר טלפון ושם של אדם הם מידע אישי, ואין להם מקום ברפוזיטורי.
    contact_name = models.CharField(
        "שם איש הקשר", max_length=120, blank=True,
        help_text="מופיע בתחתית כל מסמך. למלא פעם אחת.",
    )
    phone = models.CharField("טלפון", max_length=40, blank=True)
    email = models.EmailField("דוא״ל", blank=True)
    website = models.CharField("אתר", max_length=120, blank=True)

    logo = models.FileField(
        "לוגו למסמכים", upload_to="brand/", blank=True,
        help_text="אם ריק - ישמש הלוגו המובנה. עדיף SVG או PNG שקוף.",
    )
    show_watermark = models.BooleanField(
        "סמל דהוי ברקע המסמך", default=True,
    )

    class Meta:
        verbose_name = "נייר מכתבים ופרטי חברה"
        verbose_name_plural = "נייר מכתבים ופרטי חברה"

    def __str__(self) -> str:
        return self.legal_name

    def save(self, *args, **kwargs):
        """
        רשומה אחת בלבד — אין משמעות לשתי גרסאות של נייר מכתבים.

        לא מספיק להצביע על המזהה הקיים: צריך גם לומר ל-Django שזו כבר
        לא רשומה חדשה, אחרת הוא ינסה להוסיף שורה נוספת וייכשל.
        """
        if self.pk is None:
            existing = type(self).objects.values_list("pk", flat=True).first()
            if existing is not None:
                self.pk = existing
                self._state.adding = False
                kwargs["force_insert"] = False
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """לא מוחקים — מסמכים תלויים בזה. אפשר רק לרוקן שדות."""
        return None, {}

    @classmethod
    def get(cls):
        """מחזיר את הרשומה, ויוצר אותה עם ברירות המחדל אם עוד אין."""
        profile = cls.objects.first()
        if profile is None:
            profile = cls.objects.create()
        return profile

    @property
    def contact_items(self) -> list[tuple[str, str]]:
        """(סוג, ערך) לכל פריט שמופיע בכותרת התחתונה, בלי הריקים."""
        items = []
        if self.contact_name:
            items.append(("name", self.contact_name))
        if self.phone:
            items.append(("phone", self.phone))
        if self.email:
            items.append(("email", self.email))
        if self.website:
            items.append(("web", self.website))
        return items
