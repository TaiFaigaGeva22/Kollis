"""
משלים נוסח ואפשרויות לשאלות במבחנים שנבנו לפני תיקון ההעתקה.

שאלה שנבחרה במסך הניהול נשמרה בלי הנוסח ובלי ארבע האפשרויות, והנבחן
ראה מספר בלי שאלה ובלי מה לסמן. הפקודה משלימה את מה שחסר מתוך המאגר.

רצה בכל עלייה ובטוחה להרצה חוזרת: היא נוגעת רק בשדות ריקים, ולעולם
לא דורסת נוסח שכבר קיים או אפשרויות שנערכו ביד.

הרצה ידנית:  python manage.py backfill_exam_questions
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.exams.models import ExamQuestion


class Command(BaseCommand):
    help = "משלים נוסח ואפשרויות חסרים לשאלות במבחנים קיימים"

    @transaction.atomic
    def handle(self, *args, **options):
        fixed_text = 0
        fixed_options = 0
        orphans = []

        for item in ExamQuestion.objects.select_related("question"):
            if item.question_id is None:
                if not item.is_ready:
                    orphans.append(item)
                continue

            if not (item.text_snapshot or "").strip():
                item.text_snapshot = item.question.text
                item.save(update_fields=["text_snapshot"])
                fixed_text += 1

            copied = item.copy_options_from_bank()
            if copied:
                fixed_options += 1

        if fixed_text or fixed_options:
            self.stdout.write(self.style.SUCCESS(
                f"הושלם נוסח ל-{fixed_text} שאלות, "
                f"ואפשרויות ל-{fixed_options} שאלות."
            ))
        else:
            self.stdout.write("אין נוסח חסר במבחנים.")

        if orphans:
            self.stdout.write(self.style.WARNING(
                f"{len(orphans)} שאלות אינן מקושרות למאגר ואינן שלמות. "
                "צריך להשלים אותן ידנית במסך המבחן:"
            ))
            for item in orphans:
                self.stdout.write(f"  - מבחן {item.exam_id}, שאלה {item.pk}")
