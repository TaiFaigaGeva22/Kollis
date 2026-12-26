"""
קריאת קבצי האקסל של הבנק ושל חברת האשראי.

שתי החלטות שמנחות את כל הקובץ הזה:

הכותרות מזוהות לפי שמן ולא לפי מיקומן. הבנק מתחיל את הטבלה בשורה
החמישית היום, ועשוי להתחיל בשישית מחר. חיפוש לפי שם עמודה שורד
שינויים כאלה, וחיפוש לפי מספר שורה נשבר בשקט.

שורה שנקראה מקובץ נכנסת לדוח מיד. הקריאה כאן אינה ניחוש אלא קריאת
עמודות לפי שם, והדרישה לאשר מאות שורות ביד הייתה עבודה בלי תמורה.
מה שכן דורש שיקול דעת הוא הסיווג, לא הסכום. שורה תמיד ניתנת להוצאה
מהדוח במסך התנועות.
"""

from __future__ import annotations

import hashlib
import re
from io import BytesIO
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .classify import Classifier, remember_a_sector_decision
from .models import (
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
    by_rule: int = 0
    by_instructor: int = 0
    by_sector: int = 0
    instructors_found: dict = field(default_factory=dict)
    sectors_without_a_category: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return "\n".join(self.notes)


# ------------------------------------------- מה השתבש, במילים

def read_payload(source) -> bytes:
    """
    מחזיר את תוכן הקובץ, או מסביר למה הוא איננו.

    הקובץ שהועלה יושב על הדיסק של השרת, והדיסק הזה נבנה מחדש בכל
    עדכון גרסה. בלי ההסבר הזה הכישלון נראה כתקלה במערכת, ולא כמה
    שהוא: הקובץ פשוט אינו שם עוד.
    """
    try:
        with source.upload.open("rb") as handle:
            return handle.read()
    except FileNotFoundError:
        raise IngestError(
            "הקובץ עצמו כבר אינו נמצא בשרת, ולכן אין מה לקרוא. "
            "קבצים שהועלו נמחקים בכל עדכון גרסה של המערכת. "
            "התנועות שנקראו מהקובץ בעבר נשמרו ולא אבדו; "
            "כדי לקרוא אותו שוב יש להעלות אותו מחדש."
        ) from None


def open_workbook(payload: bytes):
    """
    פותח את הקובץ כגיליון, ואומר מה הוא כן אם אינו גיליון.

    ‎openpyxl‎ זורק הודעה באנגלית שאינה אומרת דבר למי שהעלה קובץ
    שגוי. כאן מזוהים שלושת המקרים הנפוצים לפי חתימת הקובץ עצמו,
    ולא לפי הסיומת שבשמו, שאפשר לשנות בלי לשנות את התוכן.
    """
    import openpyxl

    if payload[:4] == b"%PDF":
        raise IngestError(
            "הקובץ הזה הוא PDF ולא גיליון אקסל. קריאה אוטומטית של דפי "
            "בנק עובדת על קובצי אקסל בלבד."
        )
    if payload[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise IngestError(
            "זהו קובץ אקסל בפורמט הישן (xls.), שאינו נתמך. "
            "לפתוח אותו באקסל, לשמור כ-xlsx, ולהעלות מחדש."
        )
    if payload[:2] != b"PK":
        raise IngestError(
            "הקובץ אינו גיליון אקסל. יש להוריד מאתר הבנק את הגרסה "
            "לאקסל (xlsx.)."
        )
    try:
        return openpyxl.load_workbook(BytesIO(payload), data_only=True)
    except Exception as problem:  # noqa: BLE001 - ההודעה נמסרת למשתמש
        raise IngestError(
            f"לא ניתן לפתוח את הקובץ כגיליון אקסל: {problem}"
        ) from None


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


# ----------------------------------------------- חיוב מרוכז של האשראי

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


def read_with(reader, workbook, source) -> list[ParsedRow]:
    """
    קורא את הגיליון, ומבחין בין «קובץ לא מוכר» ל«סוג שגוי».

    שתי הטעויות נראות זהות למי שקורא: העמודות לא נמצאו. אבל אחת
    נפתרת בשינוי שדה אחד במסך, והשנייה דורשת קובץ אחר. ההודעה
    צריכה לומר במה מדובר.
    """
    try:
        return reader(workbook.active)
    except IngestError as problem:
        other = SourceKind.CARD if source.kind == SourceKind.BANK else SourceKind.BANK
        try:
            READERS[other](workbook.active)
        except IngestError:
            raise problem from None
        raise IngestError(
            f"הקובץ סומן כ«{source.get_kind_display()}», אך העמודות שבו "
            f"הן של «{SourceKind(other).label}». יש לשנות את «סוג הקובץ» "
            f"ולקרוא מחדש."
        ) from None


# ------------------------------------------------------- הקליטה עצמה

def ingest(source: SourceFile) -> IngestResult:
    """
    קורא את הקובץ ויוצר ממנו תנועות הממתינות לאישור.

    הקריאה בטוחה לחזרה: שורה שכבר נוצרה מאותו קובץ ומאותה שורה אינה
    נוצרת שוב. כך אפשר לקרוא קובץ מחדש אחרי תיקון בלי לשכפל אותו.
    """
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
    payload = read_payload(source)

    source.content_hash = hashlib.sha256(payload).hexdigest()
    workbook = open_workbook(payload)

    rows = read_with(reader, workbook, source)
    result = IngestResult()

    if not rows:
        raise IngestError("לא נמצאו בקובץ שורות תנועה שניתן לקרוא.")

    dates = [row.occurred_on for row in rows]
    source.period_start, source.period_end = min(dates), max(dates)

    already = set(
        Transaction.objects.filter(source_file=source)
        .values_list("source_row", flat=True)
    )

    # נטען פעם אחת לכל הקובץ: כללים, שמות המדריכים ומפת הענפים. בלי
    # זה היה קובץ בן מאות שורות פונה למסד הנתונים מאות פעמים.
    classifier = Classifier()

    for row in rows:
        if row.row_number in already:
            result.skipped += 1
            continue

        extra_note = ""
        decision = classifier.decide(row)
        if decision:
            result.classified += 1
            result.by_rule += decision.source == "rule"
            result.by_instructor += decision.source == "instructor"
            result.by_sector += decision.source == "sector"

            if decision.rule is not None:
                decision.rule.hits = decision.rule.hits + 1
                decision.rule.save(update_fields=["hits"])

            if decision.source == "instructor":
                extra_note = f"זוהה כתשלום למדריך {decision.detail}."
                result.instructors_found[decision.detail] = (
                    result.instructors_found.get(decision.detail, 0) + 1
                )

            # סיווג לפי ענף נלמד כסימן היכר, כדי שאותו ספק יסווג גם
            # כשהוא מופיע בדף העובר ושב, שאין בו עמודת ענף.
            remember_a_sector_decision(row, decision)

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
            category=decision.category if decision else None,
            is_confirmed=True,
            is_excluded=excluded,
            excluded_reason=reason,
            notes=f"{row.notes} {extra_note}".strip()[:200],
        )
        result.created += 1

    result.notes.append(f"נקראו {len(rows)} שורות מהקובץ.")
    result.notes.append(f"נוצרו {result.created} תנועות ונכנסו לדוח.")
    if result.skipped:
        result.notes.append(f"{result.skipped} שורות כבר היו קיימות ולא נוצרו שוב.")
    if result.classified:
        parts = []
        if result.by_rule:
            parts.append(f"{result.by_rule} לפי כללים שנלמדו")
        if result.by_instructor:
            parts.append(f"{result.by_instructor} כתשלום למדריך")
        if result.by_sector:
            parts.append(f"{result.by_sector} לפי ענף חברת האשראי")
        result.notes.append(
            f"{result.classified} שורות סווגו אוטומטית: {', '.join(parts)}."
        )

    result.sectors_without_a_category = dict(classifier.sectors_without_a_category)
    if result.sectors_without_a_category:
        listed = ", ".join(
            f"«{sector}» ({count})"
            for sector, count in sorted(
                result.sectors_without_a_category.items(),
                key=lambda pair: -pair[1],
            )
        )
        result.notes.append(
            f"ענפים שאין להם קטגוריה מתאימה, והשורות שלהם נשארו ללא סיווג: "
            f"{listed}."
        )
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
    source.status = SourceStatus.CONFIRMED
    source.save(update_fields=[
        "rows_read", "parse_notes", "status", "content_hash",
        "period_start", "period_end",
    ])
    return result
