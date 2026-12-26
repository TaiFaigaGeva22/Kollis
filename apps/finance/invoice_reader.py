"""
קריאת חשבונית PDF, כדי שלא יהיה צריך להקליד את מה שכבר כתוב בה.

הקריאה אינה ניחוש. היא מחפשת בטקסט של הקובץ את אותן מילים שהחשבונית
עצמה כותבת - «חשבונית מס», «לתשלום עד», «סה"כ לתשלום» - ולוקחת את
המספר שלידן. מה שלא נמצא נשאר ריק ונאמר במפורש, במקום להישען על
מיקום בעמוד שישתנה בחשבונית הבאה.

הספרייה היא ‎pypdfium2‎ ולא ‎pypdf‎. שתיהן נבדקו על חשבונית אמיתית:
‎pypdf‎ איבד את מספר החשבונית, וזה בדיוק השדה שאי אפשר להשלים בניחוש.

אין כאן בינה מלאכותית ואין פנייה לשירות חיצוני. הקובץ נקרא בשרת, ושום
פרט מתוכו אינו יוצא לשום מקום.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# גרשיים נכתבים בכמה צורות: סה"כ, סה״כ. הן נראות זהות ואינן אותו תו.
Q = r"[\"'\u05f4\u05f3\u2019\u201d]?"

DATE = r"(\d{1,2}/\d{1,2}/\d{4})"
MONEY = r"([\d,]+(?:\.\d{1,2})?)"

# צירוף של שתי אותיות וגרשיים נפלט לעתים הפוך: «סה"כ» נראה «כ"סה».
# שתי הצורות מתקבלות, כי הן אותה מילה.
SUM_WORD = rf"(?:סה{Q}כ|כ{Q}סה)"
VAT_WORD = rf"(?:מע{Q}מ|מ{Q}מע)"

NUMBER_RE = re.compile(rf"חשבונית\s+מס{Q}\s*[:\-]?\s*(\d{{1,12}})")
ISSUED_RE = re.compile(rf"הופק\s+ב{Q}?\s*{DATE}")
DUE_RE = re.compile(rf"לתשלום\s+עד\s*{DATE}")
TOTAL_RE = re.compile(rf"{SUM_WORD}\s+לתשלום\D*?₪?\s*{MONEY}")
VAT_RE = re.compile(rf"{VAT_WORD}\s*(\d{{1,2}})\s*%\D*?₪?\s*{MONEY}")
SUBTOTAL_RE = re.compile(rf"{SUM_WORD}\s*₪\s*{MONEY}")

CLIENT_STARTS = re.compile(r"לכבוד")
CLIENT_ENDS = re.compile(
    rf"ח\.?פ|פ\.?ח|ת\.?ז|ז\.?ת|עוסק\s+מורשה|מורשה\s+עוסק|חשבונית\s+מס{Q}"
)

HEBREW = re.compile(r"[\u0590-\u05ff]")
JUNK = re.compile(r"[\u0000-\u001f\ufff0-\uffff]")


class InvoiceUnreadable(Exception):
    """הקובץ אינו PDF שאפשר לקרוא ממנו טקסט."""


@dataclass
class ReadInvoice:
    """מה שנמצא בקובץ, ומה שלא."""

    values: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)

    @property
    def found(self) -> list[str]:
        return list(self.values)


LABELS = {
    "number": "מספר חשבונית",
    "client_name": "לקוח",
    "issued_on": "תאריך הפקה",
    "due_on": "לתשלום עד",
    "amount_before_vat": "סכום לפני מע\"מ",
    "vat_amount": "מע\"מ",
    "amount_total": "סכום כולל",
}


# ----------------------------------------------------- המרות

def to_money(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except (InvalidOperation, AttributeError):
        return None


def to_date(raw: str) -> date | None:
    for pattern in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(raw.strip(), pattern).date()
        except ValueError:
            continue
    return None


def tidy(line: str) -> str:
    return JUNK.sub(" ", line).strip()


def reversed_words(line: str) -> str:
    """אותה שורה, בסדר מילים הפוך."""
    return " ".join(reversed(line.split()))


def in_reading_order(line: str, hebrew_is_reversed: bool) -> str:
    """
    מחזיר שורה לסדר שבו היא נכתבה.

    בעמוד שנכתב מימין לשמאל, סדר המילים שנפלט תלוי בתוכנה שהפיקה את
    הקובץ. נבדקו שתיים, ושתיהן התנהגו הפוך זו מזו: אצל האחת העברית
    יצאה בסדר קריאה והאנגלית הפוכה, ואצל השנייה להפך.

    מכאן הכלל: הכיוון נקבע פעם אחת לכל המסמך, לפי העברית שבו - ששם
    אפשר לזהות אותו בוודאות, כי אנחנו יודעים מראש מה כתוב - והטקסט
    הלטיני מקבל את הכיוון ההפוך.
    """
    if len(line.split()) < 2:
        return line
    latin = not HEBREW.search(line)
    should_flip = (not hebrew_is_reversed) if latin else hebrew_is_reversed
    return reversed_words(line) if should_flip else line


def first_match(pattern: re.Pattern, lines: list[str]):
    """
    מחפש את התבנית בשורות, בשני סדרי המילים.

    מחזיר גם אם ההתאמה נמצאה דווקא בסדר ההפוך: זו העדות לכיוון שבו
    נפלט המסמך כולו.
    """
    for line in lines:
        if match := pattern.search(line):
            return match, False
        if match := pattern.search(reversed_words(line)):
            return match, True
    return None, False


# ----------------------------------------------------- הטקסט

def extract_text(payload: bytes) -> str:
    """
    שולף את הטקסט מהקובץ, או אומר שאין בו טקסט.

    חשבונית שנסרקה כתמונה אינה מכילה טקסט, ואז אין מה לקרוא. ההודעה
    צריכה לומר את זה, ולא להיראות כתקלה.
    """
    if payload[:4] != b"%PDF":
        raise InvoiceUnreadable("הקובץ אינו PDF.")

    try:
        import pypdfium2 as pdfium
    except ImportError:  # pragma: no cover - התלות מוצהרת ב-requirements
        raise InvoiceUnreadable(
            "ספריית קריאת ה-PDF אינה מותקנת בשרת."
        ) from None

    try:
        document = pdfium.PdfDocument(payload)
        pages = [page.get_textpage().get_text_range() for page in document]
    except Exception as problem:  # noqa: BLE001 - ההודעה נמסרת למשתמש
        raise InvoiceUnreadable(f"לא ניתן לפתוח את הקובץ: {problem}") from None

    text = "\n".join(pages)
    if not HEBREW.search(text) and not re.search(r"\d", text):
        raise InvoiceUnreadable(
            "לא נמצא טקסט בקובץ. חשבונית שנסרקה כתמונה אינה ניתנת "
            "לקריאה אוטומטית, ויש למלא את הפרטים ידנית."
        )
    return text


# ----------------------------------------------------- השדות

def find_client(lines: list[str], hebrew_is_reversed: bool) -> str:
    """
    שם הלקוח: מה שכתוב אחרי «לכבוד» ולפני פרטי העוסק.

    לא לפי מספר שורה. הפריסה בעמוד משתנה, והמילה «לכבוד» היא מה
    שהחשבונית עצמה מבטיחה. בעמוד יושבים גם פרטי קוליס, ושורה קבועה
    הייתה מביאה לפעמים אותם במקום את הלקוח.
    """
    try:
        start = next(i for i, line in enumerate(lines) if CLIENT_STARTS.search(line))
    except StopIteration:
        return ""

    for line in lines[start:]:
        if CLIENT_ENDS.search(line) or CLIENT_ENDS.search(reversed_words(line)):
            break

        # התווית, והתאריך שיושב לצדה, אינם השם
        candidate = tidy(CLIENT_STARTS.sub("", line).strip(": ").strip())
        if len(re.sub(r"[\d\s,./:+\-]", "", candidate)) < 2:
            continue
        return in_reading_order(candidate, hebrew_is_reversed)[:160]

    return ""


def read_invoice(payload: bytes) -> ReadInvoice:
    """
    קורא את החשבונית ומחזיר את מה שנמצא בה.

    אינו שומר דבר ואינו מחליט דבר: מי שמעלה את הקובץ רואה את הערכים
    בטופס לפני השמירה, וההכנסה נכנסת לדוח רק כשמסמנים «שולמה». בכסף,
    קריאה אוטומטית היא טיוטה ולא עובדה.
    """
    text = extract_text(payload)
    lines = [tidy(line) for line in text.splitlines() if tidy(line)]

    result = ReadInvoice()

    # מספר החשבונית נקרא ראשון גם מפני שהוא קובע את כיוון המסמך:
    # «חשבונית מס» הוא צירוף שאנחנו יודעים מראש, ולכן הצד שבו הוא
    # נמצא מעיד על סדר המילים בכל השאר.
    match, hebrew_is_reversed = first_match(NUMBER_RE, lines)
    if match:
        result.values["number"] = match.group(1)

    if client := find_client(lines, hebrew_is_reversed):
        result.values["client_name"] = client

    for name, pattern in (("issued_on", ISSUED_RE), ("due_on", DUE_RE)):
        match, _ = first_match(pattern, lines)
        if match and (when := to_date(match.group(1))):
            result.values[name] = when

    # הסכומים נקראים שורה-שורה: «סה"כ» לבדו ו«סה"כ לתשלום» נבדלים
    # במילה אחת, ובטקסט רציף הראשון היה תופס את השני.
    for line in lines:
        for candidate in (line, reversed_words(line)):
            if "amount_total" not in result.values:
                if match := TOTAL_RE.search(candidate):
                    if amount := to_money(match.group(1)):
                        result.values["amount_total"] = amount
                    break
            if "vat_amount" not in result.values:
                if match := VAT_RE.search(candidate):
                    if amount := to_money(match.group(2)):
                        result.values["vat_amount"] = amount
                    break
            if "amount_before_vat" not in result.values and "לתשלום" not in line:
                if match := SUBTOTAL_RE.search(candidate):
                    if amount := to_money(match.group(1)):
                        result.values["amount_before_vat"] = amount
                    break

    fill_in_the_missing_amount(result.values)

    result.missing = [LABELS[name] for name in LABELS if name not in result.values]
    return result


def fill_in_the_missing_amount(values: dict) -> None:
    """
    משלים סכום אחד חסר מתוך השניים האחרים.

    חשבון ולא ניחוש: שיעור המע"מ אינו מונח, אלא נגזר ממה שכתוב
    בחשבונית. כששני סכומים בלבד נמצאו, השלישי נובע מהם.
    """
    total = values.get("amount_total")
    before = values.get("amount_before_vat")
    vat = values.get("vat_amount")

    if total is not None and before is not None and vat is None:
        values["vat_amount"] = total - before
    elif total is not None and vat is not None and before is None:
        values["amount_before_vat"] = total - vat
    elif before is not None and vat is not None and total is None:
        values["amount_total"] = before + vat
