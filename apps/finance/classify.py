"""
הסיווג, ומה שהמערכת לומדת ממנו.

הקטגוריות קיימות מהרגע הראשון, אבל אף שורה אינה מסווגת מאליה:
המערכת אינה יודעת ש«פז» הוא דלק עד שמישהו אומר לה פעם אחת. כל מה
שכאן נועד לכך שאותה אמירה תיאמר פעם אחת בלבד.

הכלל נלמד משם בית העסק ולא מהתיאור המלא. התיאור כולל אסמכתא ותאריך
שמשתנים בכל חודש, ולכן כלל שנבנה ממנו לא היה תופס דבר בפעם הבאה.
"""

from __future__ import annotations

import re

from .models import Category, ClassificationRule, Transaction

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


def learn(transaction: Transaction, category: Category) -> ClassificationRule | None:
    """
    שומר את ההחלטה כדי שלא תצטרך להיאמר שוב.

    כלל קיים מתעדכן ולא משוכפל: מי שמסווג מחדש את «פז» מתקן את
    הכלל, ואינו יוצר שני כללים סותרים על אותו טקסט.
    """
    pattern = pattern_for(transaction)
    if len(pattern) < MINIMUM_PATTERN or category is None:
        return None

    rule = ClassificationRule.all_objects.filter(pattern__iexact=pattern).first()
    if rule is None:
        return ClassificationRule.objects.create(
            pattern=pattern, category=category, is_active=True,
        )

    rule.category = category
    rule.is_active = True
    rule.deleted_at = None
    rule.save(update_fields=["category", "is_active", "deleted_at"])
    return rule


def apply_rules(queryset) -> int:
    """
    מסווג שורות לפי הכללים שכבר נלמדו, ומחזיר כמה סווגו.

    נוגע רק בשורות שאין להן סיווג. סיווג שנקבע ביד הוא החלטה של
    אדם, והרצה אוטומטית אינה מבטלת אותה.
    """
    rules = list(
        ClassificationRule.objects
        .filter(is_active=True, deleted_at__isnull=True)
        .select_related("category")
    )
    if not rules:
        return 0

    # הארוך ביותר קודם: «תחנת דלק פז» גובר על «פז». בלי זה היה
    # הכלל הרחב בולע את המדויק ממנו, לפי סדר מקרי.
    rules.sort(key=lambda rule: len(rule.pattern), reverse=True)

    classified = 0
    for transaction in queryset.filter(category__isnull=True):
        haystack = f"{transaction.merchant} {transaction.description}"
        for rule in rules:
            if matches(rule.pattern, haystack):
                transaction.category = rule.category
                transaction.save(update_fields=["category"])
                rule.hits = rule.hits + 1
                rule.save(update_fields=["hits"])
                classified += 1
                break
    return classified
