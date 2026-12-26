"""
שתי קטגוריות הוצאה נוספות: אש"ל וכיבוד, ורפואה ובריאות.

הקליטה הראשונה מקובץ אשראי אמיתי הראתה ש-12 שורות נשארו ללא סיווג,
וכולן מארבעה ענפים שלא היה להם מקום בקטגוריות שהוגדרו: רפואה
ובריאות, מסעדות, מזון ומשקאות ושונות. שלושת הראשונים מקבלים כאן בית.

«שונות» נשאר בלי קטגוריה במתכוון: זהו שם שאינו אומר דבר, וקטגוריה
בשם הזה הייתה רק מעבירה את חוסר הידיעה לתוך הדוח.

אש"ל בחו"ל נשאר תחת «טיסות», שם הוא כבר קיים. הקטגוריה כאן היא
לארץ בלבד, והכלל כתוב בהערה שלה כדי שלא יצטרכו לזכור אותו.
"""

from django.db import migrations

ADDED = [
    ("אש\"ל וכיבוד", 60,
     "אש\"ל ולינה בחו\"ל נמצאים תחת «טיסות». כאן רק בארץ.",
     ["מסעדות ואירוח", "מזון ומשקאות"]),
    ("רפואה ובריאות", 70,
     "בדיקות כשירות למדריכים, ציוד עזרה ראשונה וכיוצא באלה.",
     ["בדיקות רפואיות", "ציוד רפואי ועזרה ראשונה"]),
]


def seed(apps, schema_editor):
    Category = apps.get_model("finance", "Category")

    def add(name, parent=None, order=0, notes=""):
        existing = Category.objects.filter(
            name=name, parent=parent, deleted_at__isnull=True,
        ).first()
        if existing:
            return existing
        return Category.objects.create(
            name=name, kind="expense", parent=parent,
            order=order, is_active=True, notes=notes,
        )

    for root_name, root_order, notes, children in ADDED:
        root = add(root_name, order=root_order, notes=notes)
        for child_order, child_name in enumerate(children, start=1):
            add(child_name, parent=root, order=child_order)


def unseed(apps, schema_editor):
    """
    מוחק רק את מה שעדיין ריק, כמו בזריעה הראשונה.

    תתי-הקטגוריות קודם: קטגוריה ראשית מוגנת מפני מחיקה כל עוד יש
    מתחתיה תת-קטגוריה, ולכן בסדר ההפוך לא היה נמחק דבר.
    """
    Category = apps.get_model("finance", "Category")
    roots = {root for root, _, _, _ in ADDED}
    children = {name for _, _, _, kids in ADDED for name in kids}

    Category.objects.filter(
        name__in=children, parent__isnull=False, transactions__isnull=True,
    ).delete()
    Category.objects.filter(
        name__in=roots, parent__isnull=True,
        transactions__isnull=True, children__isnull=True,
    ).delete()


class Migration(migrations.Migration):

    dependencies = [("finance", "0004_invoice_document_alter_invoice_source_file")]

    operations = [migrations.RunPython(seed, unseed)]
