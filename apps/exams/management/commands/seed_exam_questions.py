"""
טעינת מאגר השאלות ההתחלתי מקובץ נתונים מקומי.

השאלות והתשובות אינן בקוד. קודם לכן הן היו, ומאגר הקוד ציבורי - כלומר
מפתח התשובות היה קריא לכל מי שהגיע אליו, והמבחן נשלח לחניכים באותו
זמן. נבחן שמוצא את התשובות מראש הופך את המבחן לחסר ערך.

לכן הפקודה קוראת מ-‎data/exam_questions.json‎, שאינו נשמר במאגר הקוד.
‎data/exam_questions.example.json‎ מראה את המבנה הנדרש, עם שאלות
מומצאות. בלי קובץ נתונים הפקודה אינה נכשלת אלא מודיעה שאין מה לטעון,
כדי שעלייה לאוויר לא תיעצר בגללה.

הפקודה בטוחה להרצה חוזרת: שאלה שכבר קיימת אינה נדרסת, כדי שעריכה
שנעשתה מתוך המסכים לא תתבטל בעלייה הבאה.

הרצה:  python manage.py seed_exam_questions
"""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.exams.models import Question, QuestionOption

DATA_FILE = Path(settings.BASE_DIR) / "data" / "exam_questions.json"
EXAMPLE_FILE = Path(settings.BASE_DIR) / "data" / "exam_questions.example.json"


def read_questions(path: Path) -> list[dict]:
    """
    קורא את קובץ הנתונים ובודק אותו.

    הבדיקה כאן ולא בזמן הטעינה: שאלה עם תשובה שאינה קיימת הייתה
    נשמרת בלי תשובה נכונה כלל, והנבחן היה נכשל בה בלי סיבה.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as problem:
        raise CommandError(f"{path.name} אינו קובץ JSON תקין: {problem}") from None

    questions = payload.get("questions")
    if not isinstance(questions, list) or not questions:
        raise CommandError(f"{path.name} אינו מכיל רשימת «questions».")

    for number, item in enumerate(questions, start=1):
        options = item.get("options")
        answer = item.get("answer")
        if not item.get("text"):
            raise CommandError(f"שאלה {number}: חסר «text».")
        if not isinstance(options, list) or len(options) < 2:
            raise CommandError(f"שאלה {number}: נדרשות שתי אפשרויות לפחות.")
        if not isinstance(answer, int) or not 0 <= answer < len(options):
            raise CommandError(
                f"שאלה {number}: «answer» חייב להיות מספר אפשרות קיימת, מאפס."
            )

    return questions


class Command(BaseCommand):
    help = "טוען את מאגר השאלות מקובץ נתונים מקומי (בטוח להרצה חוזרת)"

    @transaction.atomic
    def handle(self, *args, **options):
        if not DATA_FILE.exists():
            self.stdout.write(
                f"אין קובץ נתונים ב-{DATA_FILE.name}, ולכן אין מה לטעון. "
                f"המבנה הנדרש מופיע ב-{EXAMPLE_FILE.name}, "
                f"ואפשר גם לטעון שאלות ממסך «ייבוא שאלות»."
            )
            return

        questions = read_questions(DATA_FILE)

        created = 0
        for order, item in enumerate(questions, start=1):
            question, is_new = Question.objects.get_or_create(
                text=item["text"],
                defaults={"category": item.get("category", ""), "order": order},
            )
            if not is_new:
                continue

            for index, option_text in enumerate(item["options"]):
                QuestionOption.objects.create(
                    question=question,
                    text=option_text,
                    is_correct=(index == item["answer"]),
                    order=index,
                )
            created += 1

        self.stdout.write(self.style.SUCCESS(
            f"נוספו {created} שאלות. סה\"כ במאגר: {Question.objects.count()}."
        ))
        if created:
            self.stdout.write(
                "התשובות הנכונות מסומנות. אפשר לערוך הכול ממסך «מאגר שאלות»."
            )
