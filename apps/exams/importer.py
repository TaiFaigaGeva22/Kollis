"""
ייבוא שאלות מתוך טקסט של מבחן קיים.

הצורך: מבחנים נכתבו עד היום בוורד, ובסופם מפתח תשובות למדריך.
הקלדה חוזרת של עשר שאלות עם ארבע אפשרויות היא ארבעים הקלדות.

החשוב מכך: מפתח התשובות נכנס למסד הנתונים בלבד. הוא אינו עובר דרך
הקוד ואינו נשמר ברפוזיטורי, שהוא פתוח לכל.

הפורמט הצפוי הוא זה של המבחנים הקיימים:

    1. השאלה כאן?
    א. אפשרות ראשונה
    ב. אפשרות שנייה
    ג. אפשרות שלישית
    ד. אפשרות רביעית

ומפתח התשובות בנפרד, באחת מהצורות:  ב ד ג א   או   1-ב, 2-ד
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LETTERS = "אבגדהו"

# «1.» או «1)» או «1 » בתחילת שורה
QUESTION_START = re.compile(r"^\s*(\d{1,2})\s*[.)]?\s+(.*)$")
# «א.» או «.א» או «א)» בתחילת שורה
OPTION_START = re.compile(rf"^\s*[.]?\s*([{LETTERS}])\s*[.)]\s*(.*)$")


@dataclass
class ParsedQuestion:
    number: int
    text: str
    options: list[str] = field(default_factory=list)
    correct: int | None = None      # מאפס

    @property
    def problems(self) -> list[str]:
        found = []
        if not self.text.strip():
            found.append("אין נוסח לשאלה")
        if len(self.options) < 2:
            found.append(f"נמצאו {len(self.options)} אפשרויות בלבד")
        if self.correct is None:
            found.append("אין תשובה נכונה במפתח")
        elif self.correct >= len(self.options):
            found.append("המפתח מצביע על אפשרות שאינה קיימת")
        return found

    @property
    def is_ready(self) -> bool:
        return not self.problems


def parse_questions(raw: str) -> list[ParsedQuestion]:
    """
    הופך את טקסט המבחן לרשימת שאלות.

    שורה שאינה פותחת שאלה ואינה אפשרות מצורפת לקודמת, כדי ששאלה
    שנשברה לשתי שורות בוורד תישאר שלמה.
    """
    questions: list[ParsedQuestion] = []
    current: ParsedQuestion | None = None
    last_option: int | None = None

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        option = OPTION_START.match(stripped)
        if option and current is not None:
            current.options.append(option.group(2).strip())
            last_option = len(current.options) - 1
            continue

        start = QUESTION_START.match(stripped)
        if start:
            current = ParsedQuestion(
                number=int(start.group(1)), text=start.group(2).strip()
            )
            questions.append(current)
            last_option = None
            continue

        if current is None:
            continue
        if last_option is None:
            current.text = f"{current.text} {stripped}".strip()
        else:
            current.options[last_option] = (
                f"{current.options[last_option]} {stripped}".strip()
            )

    return questions


def parse_answer_key(raw: str) -> dict[int, int]:
    """
    מפענח את מפתח התשובות. מחזיר {מספר שאלה: מספר אפשרות מאפס}.

    נתמכות שתי צורות: «1-ב, 2-ד» וגם רצף אותיות «ב ד ג א».
    """
    pairs = re.findall(rf"(\d{{1,2}})\s*[-–:.]\s*([{LETTERS}])", raw)
    if pairs:
        return {int(number): LETTERS.index(letter) for number, letter in pairs}

    letters = re.findall(rf"(?<![א-ת])([{LETTERS}])(?![א-ת])", raw)
    return {index: LETTERS.index(letter) for index, letter in enumerate(letters, 1)}


def parse_exam(questions_text: str, answer_key_text: str) -> list[ParsedQuestion]:
    """מחבר בין השאלות למפתח."""
    questions = parse_questions(questions_text)
    key = parse_answer_key(answer_key_text)
    for question in questions:
        question.correct = key.get(question.number)
    return questions


def import_questions(parsed: list[ParsedQuestion], *, category: str = "") -> int:
    """
    שומר את השאלות התקינות במאגר. מחזיר כמה נוספו.

    שאלה שנוסחה כבר קיים במאגר אינה נוספת שוב ואינה נדרסת.
    """
    from .models import Question, QuestionOption

    added = 0
    for item in parsed:
        if not item.is_ready:
            continue
        if Question.objects.filter(text=item.text).exists():
            continue

        question = Question.objects.create(text=item.text, category=category)
        for index, option_text in enumerate(item.options):
            QuestionOption.objects.create(
                question=question,
                text=option_text,
                is_correct=(index == item.correct),
                order=index,
            )
        added += 1
    return added
