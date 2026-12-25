"""
מאגר כללי פתיחה, כדי שהחודש הראשון לא יהיה כולו ידני.

המערכת לומדת כל כלל מתיקון, וזה נכון - אבל «פז» הוא דלק אצל כולם,
ואין סיבה שמישהו ילמד אותה את זה פעם אחת לכל חברה. כאן יושבים רק
בתי עסק שהשיוך שלהם חד-משמעי.

מה לא נמצא כאן, ובכוונה: בנקים, העברות, משיכות מזומן וכל מה שתלוי
בהקשר. שורה כזו יכולה להיות כל דבר, וכלל שמנחש אותה גרוע מכלל שאינו
קיים - כי הוא מסווג בשקט ואיש לא בודק.

הפקודה בטוחה להרצה חוזרת: כלל שכבר קיים אינו נדרס, כדי שתיקון שנעשה
ביד לא יימחק בעליית גרסה.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.finance.models import Category, ClassificationRule

# הטקסט נבדק כהכלה בשם בית העסק, בלי תלות באותיות גדולות
RULES: dict[tuple[str, str], list[str]] = {
    ("רכב", "דלק"): [
        "פז", "סונול", "דור אלון", "דלק מוטורס", "ten", "טן",
        "yellow", "מנטה", "alonit", "אלונית", "תחנת דלק", "דלקן",
    ],
    ("רכב", "טיפולים ותיקונים"): [
        "מוסך", "צמיגים", "טסט", "רישוי רכב", "מכון רישוי",
    ],
    ("רכב", "אגרות, כבישי אגרה וחניה"): [
        "כביש 6", "דרך ארץ", "פנגו", "pango", "cellopark", "סלופארק",
        "חניון", "נתיבי איילון", "כרמלטון",
    ],
    ("רכב", "ביטוח רכב"): [
        "ביטוח חובה", "ביטוח רכב",
    ],
    ("ביטוחים", "ביטוחי חברה"): [
        "הראל", "מגדל ביטוח", "כלל ביטוח", "מנורה מבטחים", "הפניקס",
        "איילון ביטוח", "שלמה ביטוח", "ביטוח ישיר",
    ],
    ("ביטוחים", "ביטוח נסיעות לחו\"ל"): [
        "פספורטכארד", "passportcard", "ביטוח נסיעות",
    ],
    ("שוטפות", "מנויים ותוכנה"): [
        "microsoft", "מיקרוסופט", "google", "גוגל", "anthropic", "claude",
        "openai", "render.com", "adobe", "zoom", "dropbox", "canva",
        "github", "apple.com/bill", "monday", "notion", "slack",
    ],
    ("שוטפות", "תקשורת"): [
        "פרטנר", "סלקום", "פלאפון", "הוט", "בזק", "גולן טלקום",
        "rami levy תקשורת", "partner", "cellcom",
    ],
    ("שוטפות", "משרד וציוד"): [
        "office depot", "אופיס דיפו", "קרביץ", "ikea", "איקאה",
        "בית הדפוס", "דואר ישראל",
    ],
    ("טיסות", "כרטיסי טיסה"): [
        "אל על", "el al", "ישראייר", "israir", "ארקיע", "arkia",
        "wizz", "ryanair", "turkish airlines", "lufthansa",
        "issta", "איסתא", "kiwi.com",
    ],
    ("טיסות", "לינה ואש\"ל בחו\"ל"): [
        "booking.com", "airbnb", "expedia", "hotels.com",
    ],
}


class Command(BaseCommand):
    help = "זורע כללי סיווג לבתי עסק שהשיוך שלהם חד-משמעי."

    @transaction.atomic
    def handle(self, *args, **options):
        created = skipped = missing = 0

        for (root_name, child_name), patterns in RULES.items():
            category = Category.objects.filter(
                name=child_name, parent__name=root_name,
                deleted_at__isnull=True,
            ).first()
            if category is None:
                missing += 1
                self.stderr.write(f"אין קטגוריה «{root_name} ← {child_name}», דולג.")
                continue

            for pattern in patterns:
                exists = ClassificationRule.all_objects.filter(
                    pattern__iexact=pattern,
                ).exists()
                if exists:
                    skipped += 1
                    continue
                ClassificationRule.objects.create(
                    pattern=pattern, category=category, is_active=True,
                )
                created += 1

        self.stdout.write(
            f"כללי סיווג: {created} נוצרו, {skipped} כבר היו קיימים"
            + (f", {missing} קטגוריות חסרות" if missing else "")
        )
