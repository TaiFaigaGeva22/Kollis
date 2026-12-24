"""
קריאת קבצי האקסל של הבנק ושל חברת האשראי.

שתי החלטות שמנחות את כל הקובץ הזה:

הכותרות מזוהות לפי שמן ולא לפי מיקומן. הבנק מתחיל את הטבלה בשורה
החמישית היום, ועשוי להתחיל בשישית מחר. חיפוש לפי שם עמודה שורד
שינויים כאלה, וחיפוש לפי מספר שורה נשבר בשקט.

שום שורה אינה נכנסת לדוח מעצמה. כל מה שנקרא כאן נשמר כ«ממתינה
לאישור», ומישהו עובר עליה. קריאה אוטומטית טועה - תאריך שנקרא הפוך,
סכום שנקלט מהעמודה השכנה - וטעות בדוח כספי מתגלה חודשים אחר כך.
"""

from __future__ import annotations

import hashlib
import re
from io import BytesIO
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .models import (
    ClassificationRule,
    Direction,
    SourceFile,
    SourceKind,
    SourceStatus,
    Transaction,
)

# חברות האשראי שחיובן המרוכז מופיע בדף העובר ושב
CARD_ISSUERS = [
    "כאל", "כ.א.ל", "ישראכרט", "ישרא כרט", "מקס", "מאקס",
    "לאומי קארד", "אמריקן אקספרס", "דיינרס", "cal", "max", "isracard",
]

# כמה ימים לפני ואחרי תקופת הכרטיס עדיין נחשבים לאותו חיוב
ISSUER_WINDOW_DAYS = 45


class IngestError(Exception):
    """הקובץ אינו נראה כמו מה שהוכרז עליו."""


# ------------------------------------------------------------- כלי עזר

def normalize(value) -> str:
    """כותרות מגיעות עם ירידות שורה בתוכן, ולכן משווים בלעדיהן."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def to_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = normalize(value)
    if not text:
        return None
    for pattern in ("%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def to_amount(value):
    """
    מחזיר סכום חיובי, או None כשהתא ריק.

    סימן המינוס נזרק במתכוון: הכיוון נקבע מהעמודה שבה הסכום ישב
    (חובה מול זכות), ולא מהסימן. כך שורה שנרשמה עם מינוס בעמודת
    החובה אינה הופכת פתאום להכנסה.
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float, Decimal)):
        amount = Decimal(str(value))
    else:
        text = re.sub(r"[^\d.,-]", "", str(value)).replace(",", "")
        if not text or text in {"-", "."}:
            return None
        try:
            amount = Decimal(text)
        except InvalidOperation:
            return None
    amount = abs(amount).quantize(Decimal("0.01"))
    return amount if amount > 0 else None


def find_header(worksheet, required: list[str], search_rows: int = 20):
    """
    מאתר את שורת הכותרות ומחזיר מיפוי משם עמודה למספרה.

    מחפש לפי שם ולא לפי מיקום, כדי שתוספת של שורת כותרת בקובץ של
    הבנק לא תשבור את הקריאה בשקט.
    """
    limit = min(search_rows, worksheet.max_row)
    for row in range(1, limit + 1):
        labels = {
            normalize(worksheet.cell(row, col).value): col
            for col in range(1, worksheet.max_column + 1)
            if normalize(worksheet.cell(row, col).value)
        }
        if all(name in labels for name in required):
            return row, labels
    raise IngestError(
        "לא נמצאה בקובץ שורת כותרות עם העמודות: " + ", ".join(required)
    )


# -------------------------------------------------------- שורה שנקראה

@dataclass
class ParsedRow:
    row_number: int
    occurred_on: date
    description: str
    direction: str
    amount: Decimal
    merchant: str = ""
    reference: str = ""
    balance_after: Decimal | None = None
    issuer_sector: str = ""
    notes: str = ""


@dataclass
class IngestResult:
    created: int = 0
    skipped: int = 0
    excluded: int = 0
    classified: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return "\n".join(self.notes)


# ------------------------------------------------------- קריאת הבנק

BANK_REQUIRED = ["תאריך", "הפעולה", "חובה", "זכות"]


def read_bank(worksheet) -> list[ParsedRow]:
    header_row, columns = find_header(worksheet, BANK_REQUIRED)
    rows: list[ParsedRow] = []

    for number in range(header_row + 1, worksheet.max_row + 1):
        def cell(label):
            col = columns.get(label)
            return worksheet.cell(number, col).value if col else None

        when = to_date(cell("תאריך"))
        if not when:
            continue

        debit = to_amount(cell("חובה"))
        credit = to_amount(cell("זכות"))
        if debit is None and credit is None:
            continue

        detail = normalize(cell("פרטים"))
        action = normalize(cell("הפעולה")) or "תנועה בחשבון"

        rows.append(ParsedRow(
            row_number=number,
            occurred_on=when,
            description=f"{action} - {detail}" if detail else action,
            merchant=action,
            direction=Direction.EXPENSE if debit is not None else Direction.INCOME,
            amount=debit if debit is not None else credit,
            reference=normalize(cell("אסמכתא")),
            balance_after=to_amount(cell("יתרה בש''ח")) or to_amount(cell('יתרה בש"ח')),
            notes=normalize(cell("הערה")),
        ))
    return rows


# ------------------------------------------------- קריאת כרטיס האשראי

CARD_REQUIRED = ["תאריך עסקה", "שם בית עסק", "סכום חיוב"]


def read_card(worksheet) -> list[ParsedRow]:
    header_row, columns = find_header(worksheet, CARD_REQUIRED)
    rows: list[ParsedRow] = []

    for number in range(header_row + 1, worksheet.max_row + 1):
        def cell(label):
            col = columns.get(label)
            return worksheet.cell(number, col).value if col else None

        when = to_date(cell("תאריך עסקה"))
        charged = to_amount(cell("סכום חיוב"))
        merchant = normalize(cell("שם בית עסק"))
        if not when or charged is None or not merchant:
            continue

        note_parts = [p for p in (normalize(cell("הערות")), normalize(cell("סוג עסקה"))) if p]

        # חברת האשראי כבר המירה מטבע זר. כששני הסכומים נבדלים, המקורי
        # נשמר כהערה ולא כמטבע - הקובץ אינו אומר באיזה מטבע מדובר.
        original = to_amount(cell("סכום עסקה"))
        if original is not None and abs(original - charged) > Decimal("0.01"):
            note_parts.append(f"סכום עסקה מקורי: {original}")

        rows.append(ParsedRow(
            row_number=number,
            occurred_on=when,
            description=merchant,
            merchant=merchant,
            direction=Direction.EXPENSE,
            amount=charged,
            issuer_sector=normalize(cell("ענף")),
            notes=" | ".join(note_parts)[:200],
        ))
    return rows


READERS = {SourceKind.BANK: read_bank, SourceKind.CARD: read_card}


# ----------------------------------------------------- סיווג אוטומטי

def suggest_category(row: ParsedRow):
    """
    מציע קטגוריה לפי כלל שנלמד מתיקון קודם.

    הכלל הספציפי ביותר קודם: «תחנת דלק פז» גובר על «פז». בלי זה,
    כלל רחב היה בולע את המדויק ממנו.
    """
    haystack = f"{row.merchant} {row.description}".lower()
    rules = (
        ClassificationRule.objects
        .filter(is_active=True, deleted_at__isnull=True)
        .select_related("category")
    )
    best = None
    for rule in rules:
        if rule.pattern.lower() in haystack:
            if best is None or len(rule.pattern) > len(best.pattern):
                best = rule
    return best


def looks_like_a_card_charge(row: ParsedRow) -> bool:
    text = f"{row.merchant} {row.description}".lower()
    return any(issuer.lower() in text for issuer in CARD_ISSUERS)


def a_card_statement_covers(when: date) -> bool:
    """האם כבר נקלט פירוט כרטיס לתקופה שסביב התאריך הזה."""
    from datetime import timedelta

    window = timedelta(days=ISSUER_WINDOW_DAYS)
    return SourceFile.objects.filter(
        kind=SourceKind.CARD,
        deleted_at__isnull=True,
        period_start__lte=when + window,
        period_end__gte=when - window,
    ).exists()


# ------------------------------------------------------- הקליטה עצמה

def ingest(source: SourceFile) -> IngestResult:
    """
    קורא את הקובץ ויוצר ממנו תנועות הממתינות לאישור.

    הקריאה בטוחה לחזרה: שורה שכבר נוצרה מאותו קובץ ומאותה שורה אינה
    נוצרת שוב. כך אפשר לקרוא קובץ מחדש אחרי תיקון בלי לשכפל אותו.
    """
    import openpyxl

    reader = READERS.get(source.kind)
    if reader is None:
        raise IngestError(
            f"קריאה אוטומטית קיימת לעובר ושב ולכרטיס אשראי בלבד, "
            f"ולא ל«{source.get_kind_display()}»."
        )
    if not source.upload:
        raise IngestError("לא צורף קובץ.")

    # הקובץ נקרא לזיכרון ונסגר מיד. השארת הידית פתוחה נועלת את הקובץ
    # במערכת ההפעלה, ואז אי אפשר להחליף אותו או למחוק אותו.
    with source.upload.open("rb") as handle:
        payload = handle.read()

    source.content_hash = hashlib.sha256(payload).hexdigest()
    workbook = openpyxl.load_workbook(BytesIO(payload), data_only=True)

    rows = reader(workbook.active)
    result = IngestResult()

    if not rows:
        raise IngestError("לא נמצאו בקובץ שורות תנועה שניתן לקרוא.")

    dates = [row.occurred_on for row in rows]
    source.period_start, source.period_end = min(dates), max(dates)

    already = set(
        Transaction.objects.filter(source_file=source)
        .values_list("source_row", flat=True)
    )

    for row in rows:
        if row.row_number in already:
            result.skipped += 1
            continue

        rule = suggest_category(row)
        if rule:
            rule.hits = rule.hits + 1
            rule.save(update_fields=["hits"])
            result.classified += 1

        excluded, reason = False, ""
        if (source.kind == SourceKind.BANK
                and looks_like_a_card_charge(row)
                and a_card_statement_covers(row.occurred_on)):
            excluded = True
            reason = "חיוב מרוכז של חברת האשראי. הפירוט נקלט מקובץ הכרטיס."
            result.excluded += 1

        Transaction.objects.create(
            source_file=source,
            source_row=row.row_number,
            occurred_on=row.occurred_on,
            description=row.description[:255],
            merchant=row.merchant[:160],
            reference=row.reference[:60],
            direction=row.direction,
            amount=row.amount,
            amount_ils=row.amount,
            balance_after=row.balance_after,
            issuer_sector=row.issuer_sector[:80],
            category=rule.category if rule else None,
            is_confirmed=False,
            is_excluded=excluded,
            excluded_reason=reason,
            notes=row.notes[:200],
        )
        result.created += 1

    result.notes.append(f"נקראו {len(rows)} שורות מהקובץ.")
    result.notes.append(f"נוצרו {result.created} תנועות הממתינות לאישור.")
    if result.skipped:
        result.notes.append(f"{result.skipped} שורות כבר היו קיימות ולא נוצרו שוב.")
    if result.classified:
        result.notes.append(f"{result.classified} סווגו אוטומטית לפי כללים שנלמדו.")
    if result.excluded:
        result.notes.append(
            f"{result.excluded} שורות הוחרגו כחיוב מרוכז של חברת האשראי, "
            f"כדי שלא ייספרו פעמיים."
        )
    elif source.kind == SourceKind.BANK and any(looks_like_a_card_charge(r) for r in rows):
        result.notes.append(
            "נמצא חיוב של חברת אשראי בדף העובר ושב, אך לא נקלט פירוט כרטיס "
            "לתקופה הזו. השורה נספרת כרגיל. אם יועלה פירוט הכרטיס, יש לקרוא "
            "את הקובץ הזה מחדש כדי שלא ייספר פעמיים."
        )

    source.rows_read = len(rows)
    source.parse_notes = result.summary
    source.status = SourceStatus.PARSED
    source.save(update_fields=[
        "rows_read", "parse_notes", "status", "content_hash",
        "period_start", "period_end",
    ])
    return result
