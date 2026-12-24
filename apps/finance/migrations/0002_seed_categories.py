"""
הקטגוריות שהוגדרו, כולל תתי-הקטגוריות שנמנו בשמן.

נכנסות כאן ולא בפקודה נפרדת כדי שהן יהיו קיימות מיד אחרי העלייה
לאוויר, בלי שאיש יצטרך להריץ דבר. הרשימה היא נקודת פתיחה: אפשר
להוסיף, לשנות שם ולהוציא משימוש מתוך המערכת.

ביטוח רכב נמצא במתכוון תחת «רכב» ולא תחת «ביטוחים», לפי ההחלטה
שהתקבלה. כל ביטוח אחר תחת «ביטוחים».
"""

from django.db import migrations

EXPENSES = [
    ("רכב", [
        "ביטוח רכב",
        "דלק",
        "טיפולים ותיקונים",
        "אגרות, כבישי אגרה וחניה",
    ]),
    ("מדריכים", [
        "שכר מדריכים",
        "החזרי הוצאות למדריכים",
    ]),
    ("שוטפות", [
        "מנויים ותוכנה",
        "משרד וציוד",
        "תקשורת",
    ]),
    ("טיסות", [
        "כרטיסי טיסה",
        "לינה ואש\"ל בחו\"ל",
    ]),
    ("ביטוחים", [
        "ביטוח נסיעות לחו\"ל",
        "ביטוחי חברה",
    ]),
]

INCOME = [
    ("הכנסות", [
        "הדרכות",
        "אחר",
    ]),
]


def seed(apps, schema_editor):
    Category = apps.get_model("finance", "Category")

    def add(name, kind, parent=None, order=0):
        existing = Category.objects.filter(
            name=name, parent=parent, deleted_at__isnull=True,
        ).first()
        if existing:
            return existing
        return Category.objects.create(
            name=name, kind=kind, parent=parent, order=order, is_active=True,
        )

    for group, kind in ((EXPENSES, "expense"), (INCOME, "income")):
        for root_order, (root_name, children) in enumerate(group, start=1):
            root = add(root_name, kind, order=root_order * 10)
            for child_order, child_name in enumerate(children, start=1):
                add(child_name, kind, parent=root, order=child_order)


def unseed(apps, schema_editor):
    """
    מוחק רק קטגוריות שעדיין ריקות.

    קטגוריה שכבר סווגו אליה תנועות נשארת: גלגול המסד לאחור אינו
    סיבה למחוק נתונים אמיתיים.
    """
    Category = apps.get_model("finance", "Category")
    names = {n for n, kids in EXPENSES + INCOME for n in [n, *kids]}
    Category.objects.filter(name__in=names, transactions__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [("finance", "0001_initial")]

    operations = [migrations.RunPython(seed, unseed)]
