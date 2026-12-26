"""
הסיווג, ומה שהמערכת לומדת ממנו.

הקטגוריות קיימות מהרגע הראשון, אבל אף שורה אינה מסווגת מאליה:
המערכת אינה יודעת ש«פז» הוא דלק עד שמישהו אומר לה פעם אחת. כל מה
שכאן נועד לכך שאותה אמירה תיאמר פעם אחת בלבד.

הכלל נלמד משם בית העסק ולא מהתיאור המלא. התיאור כולל אסמכתא ותאריך
שמשתנים בכל חודש, ולכן כלל שנבנה ממנו לא היה תופס דבר בפעם הבאה.

שלושה מקורות ידע, לפי סדר אמינות יורד:

1. כלל שנלמד מהחלטה של אדם. הספציפי ביותר, ולכן קודם לכול.
2. שם המוטב שזוהה כשם מדריך. תשלום למדריך הוא שכר מדריכים.
3. הענף שחברת האשראי עצמה קבעה לחיוב. גס יותר, ולכן אחרון.

כל השלושה פועלים בתוך השרת. אין כאן פנייה לשירות חיצוני, ושמות
הספקים של החברה אינם יוצאים לשום מקום.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .models import Category, ClassificationRule, Direction, Transaction

# טקסט קצר מדי תופס שורות שאינן קשורות: «רכב» היה בולע «רכבת ישראל».
MINIMUM_PATTERN = 3


def matches(pattern: str, haystack: str) -> bool:
    """
    האם הסימן מופיע בטקסט כמילה שלמה.

    התאמה חלקית הייתה מסוכנת: «פז» היה תופס גם «חפז» ו«נפזר», ו«טן»
    היה תופס כל מילה שבתוכה שתי האותיות. גבול מילה פותר את זה בלי
    לפגוע בהתאמות האמיתיות, כי «פז» בדף בנק מופיע תמיד בנפרד.
    """
    if not pattern:
        return False
    return re.search(
        rf"(?<!\w){re.escape(pattern)}(?!\w)", haystack, flags=re.IGNORECASE
    ) is not None


def pattern_for(transaction: Transaction) -> str:
    """
    הטקסט שישמש כסימן ההיכר של בית העסק.

    מספרים ותווים שאינם אותיות נזרקים: «פז 12345» ו«פז 67890» הם
    אותה תחנה מבחינת הדוח, והמספר רק היה מונע מהכלל לתפוס שוב.
    """
    source = transaction.merchant or transaction.description or ""
    cleaned = re.sub(r"[\d\W_]+", " ", source, flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()[:160]


def learn(
    transaction: Transaction,
    category: Category,
    overwrite: bool = True,
) -> ClassificationRule | None:
    """
    שומר את ההחלטה כדי שלא תצטרך להיאמר שוב.

    כלל קיים מתעדכן ולא משוכפל: מי שמסווג מחדש את «פז» מתקן את
    הכלל, ואינו יוצר שני כללים סותרים על אותו טקסט.

    הכלל אינו קשור לקובץ שממנו נלמד. סימן היכר שנלמד מפירוט הכרטיס
    חל גם על דף העובר ושב, וזו בדיוק הדרך שבה ידע עובר בין השניים.

    ‎overwrite=False‎ לומד רק מה שעוד לא ידוע. כך מסקנה גסה - ענף של
    חברת האשראי, למשל - אינה דורסת החלטה של אדם ואינה מחזירה לחיים
    כלל שמישהו כיבה.
    """
    pattern = pattern_for(transaction)
    if len(pattern) < MINIMUM_PATTERN or category is None:
        return None

    rule = ClassificationRule.all_objects.filter(pattern__iexact=pattern).first()
    if rule is None:
        return ClassificationRule.objects.create(
            pattern=pattern, category=category, is_active=True,
        )
    if not overwrite:
        return None

    rule.category = category
    rule.is_active = True
    rule.deleted_at = None
    rule.save(update_fields=["category", "is_active", "deleted_at"])
    return rule


# ------------------------------------------------ הקטגוריה לפי שם

def category_from_names(root_name: str, child_name: str | None = None) -> Category | None:
    """
    מאתר קטגוריה לפי שמה, ומחזיר ריק אם אינה קיימת.

    הקטגוריות ניתנות לשינוי שם במסך, ולכן חיפוש לפי שם עלול לא
    למצוא. במקרה כזה עדיף לא לסווג מאשר לסווג לקטגוריה שגויה.
    """
    root = Category.objects.filter(
        name=root_name, parent__isnull=True, deleted_at__isnull=True,
    ).first()
    if root is None or child_name is None:
        return root

    child = Category.objects.filter(
        name=child_name, parent=root, deleted_at__isnull=True,
    ).first()
    # תת-קטגוריה ששמה שונה אינה סיבה לוותר: הקטגוריה הראשית נכונה
    # בכל מקרה, והדוח מוצג לפיה.
    return child or root


def fits_direction(category: Category, direction: str) -> bool:
    """
    האם הקטגוריה מתאימה לכיוון התנועה.

    אותו ספק יכול להופיע גם כהוצאה וגם כזיכוי: החזר מחברת ביטוח
    מגיע מאותו שם שממנו יצא התשלום. בלי הבדיקה הזו היה הזיכוי יורש
    קטגוריית הוצאה, ומעוות את דוח הרווח וההפסד.
    """
    return category.kind == direction


# ------------------------------------------------- ענף חברת האשראי

# הענף הוא עמודה בקובץ הכרטיס. חברת האשראי כבר קבעה אותו, הוא מגיע
# בתוך הקובץ, והוא נשאר בשרת. זה מה שמסווג ספק שהמערכת לא ראתה מעולם.
#
# ריק פירושו החלטה לא לסווג: לענפים האלה אין מקום בקטגוריות שהוגדרו,
# וניחוש היה מסווג בשקט בלי שאיש יבדוק.
SECTOR_MAP: dict[str, tuple[str, str | None] | None] = {
    "אנרגיה": ("רכב", "דלק"),
    "דלק": ("רכב", "דלק"),
    "רכב ותחבורה": ("רכב", None),
    "תחבורה": ("רכב", None),
    "ציוד ומשרד": ("שוטפות", "משרד וציוד"),
    "תקשורת ומחשבים": ("שוטפות", None),
    "תיירות ונסיעות": ("טיסות", None),
    "נסיעות ותיירות": ("טיסות", None),
    "מסעדות": ("אש\"ל וכיבוד", "מסעדות ואירוח"),
    "מזון ומשקאות": ("אש\"ל וכיבוד", "מזון ומשקאות"),
    "מזון": ("אש\"ל וכיבוד", "מזון ומשקאות"),
    "רפואה ובריאות": ("רפואה ובריאות", None),
    "בריאות": ("רפואה ובריאות", None),

    # «שונות» אינו אומר דבר. קטגוריה בשם הזה הייתה רק מעבירה את חוסר
    # הידיעה אל תוך הדוח, ולכן השורה נשארת ללא סיווג ומדווחת ככזו.
    "שונות": None,
}


# ------------------------------------------------------ שם המדריך

# שם בן מילה אחת אינו נבדק: «דני» לבדו היה תופס כל שורה שבה מופיעה
# המילה. נדרשות שתי מילות שם לפחות, וכולן צריכות להופיע.
INSTRUCTOR_MINIMUM_WORDS = 2
INSTRUCTOR_MINIMUM_LETTERS = 2


def name_words(full_name: str) -> list[str]:
    """מילות השם, בלי ראשי תיבות ובלי תווי הפרדה."""
    words = re.split(r"\W+", full_name or "", flags=re.UNICODE)
    return [word for word in words if len(word) >= INSTRUCTOR_MINIMUM_LETTERS]


def known_instructors() -> list[tuple[str, list[str]]]:
    """
    שמות המדריכים, מהשם הארוך לקצר.

    הארוך קודם כדי ששם בן שלוש מילים יגבר על שם בן שתיים שמוכל בו.
    מדריכים שאינם פעילים נכללים גם הם: דף בנק של שנה שעברה מזכיר
    את מי שעבד אז.
    """
    from apps.training.models import Instructor  # ייבוא מקומי: בלי תלות קבועה

    found = []
    for name in Instructor.objects.values_list("full_name", flat=True):
        words = name_words(name)
        if len(words) >= INSTRUCTOR_MINIMUM_WORDS:
            found.append((name.strip(), words))
    found.sort(key=lambda pair: len(pair[1]), reverse=True)
    return found


# ------------------------------------------------------- ההחלטה

@dataclass(frozen=True)
class Decision:
    """הקטגוריה שנבחרה, וממה היא נגזרה."""

    category: Category
    source: str           # rule / instructor / sector
    detail: str = ""      # שם המדריך, או שם הענף
    rule: ClassificationRule | None = None


class Classifier:
    """
    מסווג שורות לפי שלושת מקורות הידע.

    נטען פעם אחת ומשמש לכל השורות, כדי שקובץ בן מאות שורות לא יפנה
    למסד הנתונים מאות פעמים.
    """

    def __init__(self) -> None:
        self.rules = sorted(
            ClassificationRule.objects
            .filter(is_active=True, deleted_at__isnull=True)
            .select_related("category"),
            key=lambda rule: len(rule.pattern),
            reverse=True,
        )

        self.salary_category = category_from_names("מדריכים", "שכר מדריכים")
        self.instructors = known_instructors() if self.salary_category else []

        self.sectors: dict[str, Category | None] = {}
        for sector, names in SECTOR_MAP.items():
            self.sectors[sector] = category_from_names(*names) if names else None

        # ענפים שהופיעו בקובץ ולא הניבו קטגוריה, בין שאינם במפה ובין
        # שנרשמו בה כריקים. נאספים כדי שאפשר יהיה לומר מה חסר, במקום
        # ששורות יישארו ללא סיווג בלי הסבר.
        self.sectors_without_a_category: Counter[str] = Counter()

    # -- המקורות, לפי סדר

    def by_rule(self, haystack: str, direction: str) -> Decision | None:
        for rule in self.rules:
            if matches(rule.pattern, haystack) and fits_direction(rule.category, direction):
                return Decision(rule.category, "rule", rule.pattern, rule)
        return None

    def by_instructor(self, haystack: str, direction: str) -> Decision | None:
        if direction != Direction.EXPENSE or not self.salary_category:
            return None
        for name, words in self.instructors:
            if all(matches(word, haystack) for word in words):
                return Decision(self.salary_category, "instructor", name)
        return None

    def by_sector(self, sector: str, direction: str) -> Decision | None:
        if not sector:
            return None
        category = self.sectors.get(sector)
        if category is None:
            self.sectors_without_a_category[sector] += 1
            return None
        if not fits_direction(category, direction):
            return None
        return Decision(category, "sector", sector)

    # -- ההחלטה עצמה

    def decide(self, row) -> Decision | None:
        """
        מסווג שורה שנקראה מקובץ או תנועה שכבר נשמרה.

        שתיהן מחזיקות את אותם ארבעה שדות, ולכן אותו קוד משרת את
        הקליטה ואת ההרצה החוזרת, ואין שני מסלולים שיכולים להיפרד.
        """
        haystack = f"{row.merchant} {row.description}"
        direction = row.direction
        return (
            self.by_rule(haystack, direction)
            or self.by_instructor(haystack, direction)
            or self.by_sector(getattr(row, "issuer_sector", ""), direction)
        )


# ---------------------------------------------- הרצה על שורות קיימות

def apply_rules(queryset) -> int:
    """
    מסווג שורות לפי הכללים שכבר נלמדו, ומחזיר כמה סווגו.

    נוגע רק בשורות שאין להן סיווג. סיווג שנקבע ביד הוא החלטה של
    אדם, והרצה אוטומטית אינה מבטלת אותה.
    """
    return auto_classify(queryset)["total"]


def remember_a_sector_decision(row, decision: Decision) -> ClassificationRule | None:
    """
    הופך סיווג לפי ענף לכלל, כדי שהוא יחול גם על דף העובר ושב.

    עמודת הענף קיימת בקובץ הכרטיס בלבד. בלי הלמידה הזו היה הידע
    נשאר כלוא שם, ואותו ספק היה חוזר «ללא סיווג» בכל פעם שהוא משולם
    בהוראת קבע מהחשבון.

    לא דורס דבר: כלל קיים גובר, בין שנקבע בידי אדם ובין שנזרע מראש.
    מסקנה מענף היא השערה סבירה, לא החלטה.

    סיווג שהגיע מזיהוי שם מדריך אינו נלמד בכוונה: הוא נבדק ממילא מול
    רשימת המדריכים בכל הרצה, וכלל היה נשאר גם אחרי שהמדריך יצא.
    """
    if decision.source != "sector":
        return None
    return learn(row, decision.category, overwrite=False)


def auto_classify(queryset) -> dict:
    """
    מסווג שורות לפי שלושת המקורות, ומדווח ממה הגיע כל סיווג.

    הפירוט חשוב: סיווג לפי ענף הוא גס יותר מכלל שנלמד, ומי שקורא
    את התוצאה צריך לדעת כמה ממנה נשענת על מה.
    """
    pending = queryset.filter(category__isnull=True)
    classifier = Classifier()

    counts = {"rule": 0, "instructor": 0, "sector": 0, "total": 0}
    instructors_found: Counter[str] = Counter()

    for transaction in pending.iterator():
        decision = classifier.decide(transaction)
        if decision is None:
            continue

        transaction.category = decision.category
        fields = ["category"]

        if decision.source == "instructor":
            instructors_found[decision.detail] += 1
            note = f"זוהה כתשלום למדריך {decision.detail}."
            if note not in transaction.notes:
                joined = f"{transaction.notes} {note}".strip()
                transaction.notes = joined[:200]
                fields.append("notes")

        transaction.save(update_fields=fields)

        if decision.rule is not None:
            decision.rule.hits = decision.rule.hits + 1
            decision.rule.save(update_fields=["hits"])

        remember_a_sector_decision(transaction, decision)

        counts[decision.source] += 1
        counts["total"] += 1

    counts["instructors"] = dict(instructors_found)
    counts["sectors_without_a_category"] = dict(classifier.sectors_without_a_category)
    return counts
