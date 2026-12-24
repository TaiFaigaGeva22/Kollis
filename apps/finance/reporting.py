"""
החישובים שמאחורי הדשבורד.

הכל כאן פונקציות טהורות שמקבלות טווח תאריכים ומחזירות מספרים. אין
כאן עיצוב ואין HTML, ולכן אפשר לבדוק כל חישוב בנפרד - וזה חשוב
במיוחד בדוח כספי, שבו טעות מתגלה חודשים אחר כך.

שלושה כללים שחוזרים בכל הפונקציות:

נספרת רק תנועה שאושרה, שאינה מוחרגת ושאינה מחוקה. שורה שנקראה
מקובץ וממתינה לאישור קיימת במערכת אך אינה בדוח.

הסכומים בשקלים, לפי השער שהוקפא על התנועה ברגע הקליטה. דוח של מאי
נראה היום כפי שנראה במאי.

תנועה שלא סווגה אינה נעלמת. היא מופיעה תחת «ללא סיווג», כדי
שהסכום הכולל בדוח יהיה תמיד הסכום האמיתי.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import TruncMonth

from .models import Category, Direction, Transaction

ZERO = Decimal("0.00")
UNCLASSIFIED = "ללא סיווג"

HEBREW_MONTHS = [
    "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
    "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
]


def month_name(when: date) -> str:
    return f"{HEBREW_MONTHS[when.month - 1]} {when.year}"


def month_bounds(year: int, month: int) -> tuple[date, date]:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def reportable(start: date | None = None, end: date | None = None):
    """
    התנועות שנכנסות לדוח, ורק הן.

    הסינון הזה חוזר בכל חישוב, ולכן הוא מוגדר פעם אחת: אם יום אחד
    יוחלט שגם שורה שלא אושרה נספרת, יש מקום אחד לשנות בו.
    """
    rows = Transaction.objects.filter(
        deleted_at__isnull=True, is_confirmed=True, is_excluded=False,
    )
    if start:
        rows = rows.filter(occurred_on__gte=start)
    if end:
        rows = rows.filter(occurred_on__lte=end)
    return rows


def _sum(rows) -> Decimal:
    return rows.aggregate(total=Sum("amount_ils"))["total"] or ZERO


# ------------------------------------------------------------- סיכומים

@dataclass
class Totals:
    income: Decimal = ZERO
    expense: Decimal = ZERO

    @property
    def profit(self) -> Decimal:
        return self.income - self.expense

    @property
    def margin(self) -> Decimal:
        """אחוז הרווח מתוך ההכנסה. בלי הכנסה אין ממה לחשב."""
        if not self.income:
            return ZERO
        return (self.profit / self.income * 100).quantize(Decimal("0.1"))


def totals(start: date, end: date) -> Totals:
    rows = reportable(start, end)
    return Totals(
        income=_sum(rows.filter(direction=Direction.INCOME)),
        expense=_sum(rows.filter(direction=Direction.EXPENSE)),
    )


# -------------------------------------------------- פילוח ההוצאות

@dataclass
class Slice:
    name: str
    amount: Decimal
    share: Decimal
    category_id: int | None = None


def expense_breakdown(start: date, end: date) -> list[Slice]:
    """
    ההוצאות לפי קטגוריה ראשית, מהגדולה לקטנה.

    תת-קטגוריה נספרת אצל ההורה שלה: הפילוח הראשי מראה חמש קבוצות,
    והפירוט נפתח בלחיצה.
    """
    rows = reportable(start, end).filter(direction=Direction.EXPENSE)

    buckets: dict[tuple[int | None, str], Decimal] = {}
    for row in rows.select_related("category", "category__parent"):
        category = row.category
        if category is None:
            key = (None, UNCLASSIFIED)
        else:
            root = category.parent or category
            key = (root.pk, root.name)
        buckets[key] = buckets.get(key, ZERO) + row.amount_ils

    total = sum(buckets.values(), ZERO)
    slices = [
        Slice(
            name=name,
            amount=amount,
            share=(amount / total * 100).quantize(Decimal("0.1")) if total else ZERO,
            category_id=pk,
        )
        for (pk, name), amount in buckets.items()
    ]
    slices.sort(key=lambda s: s.amount, reverse=True)
    return slices


# --------------------------------------------- דוח רווח והפסד

@dataclass
class ReportLine:
    name: str
    amount: Decimal
    category_id: int | None = None
    children: list["ReportLine"] = None

    def __post_init__(self):
        if self.children is None:
            self.children = []


def profit_and_loss(start: date, end: date) -> dict:
    """
    הדוח עצמו: הכנסות, הוצאות לפי קטגוריה ותת-קטגוריה, והרווח.

    הפירוט נבנה כאן ולא בדף, כדי שהלחיצה על קטגוריה תפתח את מה
    שכבר חושב ולא תחשב מחדש.
    """
    rows = list(
        reportable(start, end).select_related("category", "category__parent")
    )

    def build(direction: str) -> list[ReportLine]:
        roots: dict[tuple[int | None, str], ReportLine] = {}
        for row in rows:
            if row.direction != direction:
                continue
            category = row.category
            if category is None:
                key, child_name = (None, UNCLASSIFIED), None
            else:
                root = category.parent or category
                key = (root.pk, root.name)
                child_name = category.name if category.parent_id else None

            line = roots.get(key)
            if line is None:
                line = ReportLine(name=key[1], amount=ZERO, category_id=key[0])
                roots[key] = line
            line.amount += row.amount_ils

            name = child_name or "ללא תת-קטגוריה"
            child = next((c for c in line.children if c.name == name), None)
            if child is None:
                child = ReportLine(
                    name=name, amount=ZERO,
                    category_id=category.pk if child_name else None,
                )
                line.children.append(child)
            child.amount += row.amount_ils

        ordered = sorted(roots.values(), key=lambda l: l.amount, reverse=True)
        for line in ordered:
            line.children.sort(key=lambda c: c.amount, reverse=True)
        return ordered

    income_lines = build(Direction.INCOME)
    expense_lines = build(Direction.EXPENSE)
    income = sum((l.amount for l in income_lines), ZERO)
    expense = sum((l.amount for l in expense_lines), ZERO)

    return {
        "income_lines": income_lines,
        "expense_lines": expense_lines,
        "income": income,
        "expense": expense,
        "profit": income - expense,
    }


# ------------------------------------------------ סדרה חודשית

@dataclass
class MonthPoint:
    month: date
    label: str
    income: Decimal
    expense: Decimal

    @property
    def profit(self) -> Decimal:
        return self.income - self.expense


def monthly_series(start: date, end: date) -> list[MonthPoint]:
    """
    הכנסות והוצאות לכל חודש בטווח.

    חודש בלי תנועות אינו מדולג אלא מופיע כאפס. דילוג היה יוצר גרף
    שבו שני חודשים רחוקים נראים צמודים, והמגמה שמשתמעת ממנו שגויה.
    """
    rows = (
        reportable(start, end)
        .annotate(month=TruncMonth("occurred_on"))
        .values("month", "direction")
        .annotate(total=Sum("amount_ils"))
    )

    found: dict[tuple[date, str], Decimal] = {
        (entry["month"].date() if hasattr(entry["month"], "date") else entry["month"],
         entry["direction"]): entry["total"] or ZERO
        for entry in rows
    }

    points, cursor = [], date(start.year, start.month, 1)
    while cursor <= end:
        points.append(MonthPoint(
            month=cursor,
            label=f"{HEBREW_MONTHS[cursor.month - 1][:3]} {str(cursor.year)[2:]}",
            income=found.get((cursor, Direction.INCOME), ZERO),
            expense=found.get((cursor, Direction.EXPENSE), ZERO),
        ))
        cursor = (date(cursor.year + 1, 1, 1) if cursor.month == 12
                  else date(cursor.year, cursor.month + 1, 1))
    return points


def cumulative_profit(points: list[MonthPoint]) -> list[Decimal]:
    running, series = ZERO, []
    for point in points:
        running += point.profit
        series.append(running)
    return series


# ------------------------------------------- יתרה לאורך זמן

def balance_series(start: date, end: date) -> list[tuple[date, Decimal]]:
    """
    היתרה בחשבון, כפי שדף הבנק עצמו מדווח אותה.

    לא מחושבת מהתנועות אלא נלקחת מעמודת היתרה שבקובץ. חישוב היה
    דורש לדעת את היתרה ההתחלתית, ולהיות תלוי בכך שכל תנועה נקלטה.
    """
    rows = (
        reportable(start, end)
        .exclude(balance_after__isnull=True)
        .order_by("occurred_on", "id")
        .values_list("occurred_on", "balance_after")
    )

    # ביום עם כמה תנועות, האחרונה היא היתרה בסוף היום
    per_day: dict[date, Decimal] = {}
    for when, balance in rows:
        per_day[when] = balance
    return sorted(per_day.items())


# ------------------------------------------------- מנויים חוזרים

@dataclass
class Recurring:
    merchant: str
    months: int
    typical: Decimal
    yearly: Decimal


def recurring_charges(start: date, end: date, least_months: int = 3) -> list[Recurring]:
    """
    חיוב שחוזר מדי חודש אצל אותו בית עסק.

    לא נשען על רשימת ספקים אלא על ההתנהגות: אותו שם, בשלושה חודשים
    שונים לפחות. כך גם מנוי שנוסף מחר יימצא, בלי שאיש יעדכן רשימה.

    הסכום השנתי הוא הערכה - הסכום האופייני כפול שתים-עשרה - והוא
    נועד לענות על «כמה זה עולה לנו בשנה».
    """
    rows = (
        reportable(start, end)
        .filter(direction=Direction.EXPENSE)
        .exclude(merchant="")
        .values_list("merchant", "occurred_on", "amount_ils")
    )

    seen: dict[str, dict] = {}
    for merchant, when, amount in rows:
        entry = seen.setdefault(merchant, {"months": set(), "amounts": []})
        entry["months"].add((when.year, when.month))
        entry["amounts"].append(amount)

    found = []
    for merchant, entry in seen.items():
        if len(entry["months"]) < least_months:
            continue
        amounts = sorted(entry["amounts"])
        typical = amounts[len(amounts) // 2]        # חציון, עמיד לחיוב חריג אחד
        found.append(Recurring(
            merchant=merchant,
            months=len(entry["months"]),
            typical=typical,
            yearly=(typical * 12).quantize(Decimal("0.01")),
        ))

    found.sort(key=lambda r: r.yearly, reverse=True)
    return found


# ------------------------------------------------------ חריגות

@dataclass
class Anomaly:
    kind: str
    headline: str
    detail: str


def anomalies(start: date, end: date, lookback_months: int = 3) -> list[Anomaly]:
    """
    סימון חריגות, בלי בינה מלאכותית ובלי לחסום דבר.

    שלוש בדיקות פשוטות: קטגוריה שקפצה מעל הממוצע של החודשים שקדמו
    לה, חיוב בודד גדול במיוחד, ובית עסק שלא הופיע מעולם.

    אלה סימונים ולא מסקנות. חריגה אמיתית ומוצדקת תסומן גם היא, וזה
    בסדר: התפקיד כאן הוא להפנות את העין, לא להחליט.
    """
    found: list[Anomaly] = []
    current = reportable(start, end).filter(direction=Direction.EXPENSE)

    # ---- קטגוריה שקפצה ----
    earlier_start = date(start.year - 1, start.month, 1) if lookback_months >= 12 else None
    before_end = start
    before_start = earlier_start or _months_before(start, lookback_months)
    before = reportable(before_start, before_end).filter(direction=Direction.EXPENSE)

    def by_root(rows) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for row in rows.select_related("category", "category__parent"):
            root = row.category.parent or row.category if row.category else None
            name = root.name if root else UNCLASSIFIED
            out[name] = out.get(name, ZERO) + row.amount_ils
        return out

    now_by_root, before_by_root = by_root(current), by_root(before)
    months_back = max(lookback_months, 1)
    for name, amount in now_by_root.items():
        average = (before_by_root.get(name, ZERO) / months_back)
        if average <= ZERO or amount <= average:
            continue
        jump = (amount - average) / average * 100
        if jump >= 50:
            found.append(Anomaly(
                kind="category",
                headline=f"{name}: גבוה ב-{jump.quantize(Decimal('1'))}% מהרגיל",
                detail=f"{amount:,.0f} ₪ בתקופה, מול ממוצע חודשי של "
                       f"{average:,.0f} ₪ בחודשים שקדמו לה.",
            ))

    # ---- חיוב בודד גדול ----
    amounts = sorted(current.values_list("amount_ils", flat=True))
    if len(amounts) >= 8:
        median = amounts[len(amounts) // 2]
        threshold = median * 10
        for row in current.filter(amount_ils__gt=threshold).order_by("-amount_ils")[:5]:
            found.append(Anomaly(
                kind="single",
                headline=f"חיוב גדול במיוחד: {row.amount_ils:,.0f} ₪",
                detail=f"{row.description} ב-{row.occurred_on:%d.%m.%y}. "
                       f"פי עשרה ויותר מהחיוב האופייני בתקופה.",
            ))

    # ---- בית עסק חדש ----
    known = set(
        reportable(None, start)
        .exclude(occurred_on__gte=start)
        .values_list("merchant", flat=True)
    )
    if known:
        fresh: dict[str, Decimal] = {}
        for merchant, amount in current.exclude(merchant="").values_list(
            "merchant", "amount_ils",
        ):
            if merchant not in known:
                fresh[merchant] = fresh.get(merchant, ZERO) + amount
        for merchant, amount in sorted(fresh.items(), key=lambda p: p[1], reverse=True)[:5]:
            found.append(Anomaly(
                kind="merchant",
                headline=f"בית עסק חדש: {merchant}",
                detail=f"{amount:,.0f} ₪ בתקופה. לא הופיע לפני כן.",
            ))

    return found


def _months_before(when: date, count: int) -> date:
    year, month = when.year, when.month - count
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, 1)


# ---------------------------------------------------- השוואה

def compare_same_month(year: int, month: int, years_back: int = 3) -> list[dict]:
    """אותו חודש לאורך שנים, מהישנה לחדשה."""
    out = []
    for offset in range(years_back, -1, -1):
        target = year - offset
        try:
            start, end = month_bounds(target, month)
        except ValueError:
            continue
        figures = totals(start, end)
        if figures.income or figures.expense:
            out.append({
                "label": f"{HEBREW_MONTHS[month - 1]} {target}",
                "totals": figures,
            })
    return out


def active_categories() -> list[Category]:
    return list(
        Category.objects
        .filter(deleted_at__isnull=True, is_active=True, parent__isnull=True)
        .order_by("kind", "order")
    )
