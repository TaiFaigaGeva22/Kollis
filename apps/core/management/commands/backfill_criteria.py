"""
משלים כותרת ופירוט לקריטריונים בתבניות משוב שנוצרו לפני שהמילוי
האוטומטי נוסף.

רץ בכל העלאה ובטוח להרצה חוזרת: הוא נוגע רק בשדות ריקים, ולעולם לא
דורס נוסח שכבר קיים.

הרצה ידנית:  python manage.py backfill_criteria
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.feedback.models import Criterion, FeedbackFormCriterion


class Command(BaseCommand):
    help = "משלים נוסח חסר לקריטריונים בתבניות משוב קיימות"

    @transaction.atomic
    def handle(self, *args, **options):
        filled_title = 0
        filled_description = 0
        orphans = []

        needs_work = FeedbackFormCriterion.objects.filter(
            models_q_empty()
        ).select_related("criterion", "form")

        for item in needs_work:
            if item.criterion is None:
                orphans.append(item)
                continue

            changed = []
            if not (item.title_snapshot or "").strip():
                item.title_snapshot = item.criterion.title
                changed.append("title_snapshot")
                filled_title += 1
            if not (item.description_snapshot or "").strip():
                item.description_snapshot = item.criterion.description
                changed.append("description_snapshot")
                filled_description += 1

            if changed:
                item.save(update_fields=changed)

        if filled_title or filled_description:
            self.stdout.write(self.style.SUCCESS(
                f"הושלמו {filled_title} כותרות ו-{filled_description} פירוטים "
                f"בתבניות משוב קיימות."
            ))
        else:
            self.stdout.write("אין נוסח חסר בתבניות המשוב.")

        if orphans:
            self.stdout.write(self.style.WARNING(
                f"{len(orphans)} שורות בתבניות אינן מקושרות לקריטריון מהמאגר, "
                f"ולכן אין מהיכן להשלים אותן. צריך לבחור להן קריטריון במסך התבנית."
            ))

        # קריטריונים במאגר שאין להם משפט מפרט — לא תקלה, אבל שווה לדעת
        missing_description = Criterion.objects.filter(
            description="", is_deleted=False
        ).count()
        if missing_description:
            self.stdout.write(self.style.WARNING(
                f"{missing_description} קריטריונים במאגר בלי משפט מפרט. "
                f"במשוב תופיע להם הכותרת בלבד."
            ))


def models_q_empty():
    """שורות שחסר להן נוסח — כותרת או פירוט."""
    from django.db.models import Q

    return Q(title_snapshot="") | Q(description_snapshot="")
