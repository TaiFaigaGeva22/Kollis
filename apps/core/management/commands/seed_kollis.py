"""
טעינת נתוני בסיס: סוגי ההדרכה ומאגר הקריטריונים ההתחלתי.

הקריטריונים לקוחים מטופס המשוב האמיתי של החברה. אפשר וצריך להוסיף עליהם
במסך «מאגר קריטריונים» — הפקודה הזו לא מוחקת ולא דורסת מה שכבר קיים.

הרצה:  python manage.py seed_kollis
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.feedback.models import Criterion
from apps.training.models import TrainingType, Vehicle

TRAINING_TYPES = [
    ("נהיגת שטח", "offroad", 1),
    ("נהיגת כביש", "road", 2),
    ("משולב שטח וכביש", "combined", 3),
    ("הטסת רחפנים", "drone", 4),
]

# סוגי הרכב שמופיעים במסמכים הקיימים של החברה. אפשר להוסיף עוד מהמערכת.
VEHICLES = [
    ("טויוטה היילקס", 1),
    ("טויוטה היילקס אדוונצ׳ר 2.8 משודרג", 2),
    ("טויוטה היילקס ממוגן – פלסן רא״ם", 3),
]

# (כותרת, משפט מפרט, קטגוריה, סוגי הדרכה, סדר)
CRITERIA = [
    (
        "תוכן עיוני",
        "הכרת הרכב ומערכותיו, שיעור נהיגת שטח, שיעור גרירה וחילוץ, "
        "שיעור נהיגה בכבישים מפותלים, דגשים לנהיגה ברכב ממוגן",
        "ידע ולמידה",
        ["נהיגת שטח", "נהיגת כביש", "משולב שטח וכביש"],
        1,
    ),
    (
        "בדיקות מקדימות לנהיגה",
        "נוזלים תא מנוע, גלגלים, אורות",
        "בטיחות ותקינות",
        ["נהיגת שטח", "נהיגת כביש", "משולב שטח וכביש"],
        2,
    ),
    (
        "תרגולות מגרש סטרילי",
        "תרגול מצבי חירום וקיצון, תרגולות מימד",
        "שליטה ברכב",
        ["נהיגת שטח", "נהיגת כביש", "משולב שטח וכביש"],
        3,
    ),
    (
        "נהיגת שטח",
        "תפעול טכני, שימוש בגיר ותיבת העברה, קריאת שטח, בחירת נתיב ומעבר מכשולים",
        "שליטה ברכב",
        ["נהיגת שטח", "משולב שטח וכביש"],
        4,
    ),
    (
        "נהיגה בכביש מהיר",
        "צפי ותכנון, מיקום נכון בכביש, הימנעות מסכנות, תפעול טכני",
        "תודעת מצב",
        ["נהיגת כביש", "משולב שטח וכביש"],
        5,
    ),
    (
        "נהיגה בכביש מפותל",
        "סדר פעולות נכון בסיבוב, קו נכון בסיבוב, עבודת הגה, בטיחות",
        "שליטה ברכב",
        ["נהיגת כביש", "משולב שטח וכביש"],
        6,
    ),
    (
        "שימור ידע מההסמכה",
        "האם מפגין שליטה בחומר, זוכר תכנים שנלמדו במהלך ההסמכה (לא הרענון), "
        "מיישם ומבצע לפי מה שנלמד?",
        "ידע ולמידה",
        ["נהיגת שטח", "נהיגת כביש", "משולב שטח וכביש"],
        7,
    ),
    (
        "תרגול נהיגה הררי מפותל",
        "תפעול גיר בהתאם לשימוש בכוח זמין, שימוש בגיר לצורך בלימת מנוע בירידות "
        "ממושכות, עבודה נכונה בסיבובים, עבודת הגה",
        "שליטה ברכב",
        ["נהיגת כביש", "משולב שטח וכביש"],
        8,
    ),
    (
        "נהיגה ברכב ממוגן",
        "הימנעות מהעברות משקל, התמודדות עם מרחקי עצירה ושמירת מרחק, נהיגת שטח, "
        "ירידות ממושכות ושימוש בעזרי בלימה",
        "שליטה ברכב",
        ["נהיגת שטח", "נהיגת כביש", "משולב שטח וכביש"],
        9,
    ),
]


class Command(BaseCommand):
    help = "טוען סוגי הדרכה ומאגר קריטריונים התחלתי (בטוח להרצה חוזרת)"

    @transaction.atomic
    def handle(self, *args, **options):
        types_by_name = {}
        created_types = 0
        for name, code, order in TRAINING_TYPES:
            obj, created = TrainingType.objects.get_or_create(
                name=name, defaults={"short_code": code, "order": order}
            )
            types_by_name[name] = obj
            created_types += int(created)

        created_vehicles = 0
        for name, order in VEHICLES:
            _, created = Vehicle.objects.get_or_create(
                name=name, defaults={"order": order}
            )
            created_vehicles += int(created)

        created_criteria = 0
        for title, description, category, type_names, order in CRITERIA:
            criterion, created = Criterion.objects.get_or_create(
                title=title,
                defaults={
                    "description": description,
                    "category": category,
                    "order": order,
                },
            )
            if created:
                created_criteria += 1
                criterion.training_types.set(
                    [types_by_name[n] for n in type_names if n in types_by_name]
                )

        certificate_created = self._ensure_certificate_template()

        self.stdout.write(self.style.SUCCESS(
            f"נוספו {created_types} סוגי הדרכה, {created_vehicles} סוגי רכב "
            f"ו-{created_criteria} קריטריונים. "
            f"סה\"כ במאגר: {Criterion.objects.count()} קריטריונים."
        ))
        if certificate_created:
            self.stdout.write(self.style.SUCCESS("נוצרה תבנית תעודה ברירת מחדל."))

    def _ensure_certificate_template(self) -> bool:
        """תבנית תעודה אחת, בניסוח ובצבעים של התעודה הקיימת של החברה."""
        from apps.certificates.models import CertificateTemplate

        if CertificateTemplate.objects.exists():
            return False

        CertificateTemplate.objects.create(
            name="תעודה סטנדרטית",
            is_default=True,
            intro_line="וזאת לתעודה כי –",
            body_template="ביצע בהצלחה {course}",
            body_template_female="ביצעה בהצלחה {course}",
            signatory_name="IDAN VOSCO",
            date_caption="DATE",
        )
        return True
