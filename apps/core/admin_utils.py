"""
עזרים לבניית תצוגות במסכי הניהול.

כל פונקציה כאן מייצרת HTML בטוח: כל טקסט שמגיע מהמשתמשים — שם חניך,
הערה שמדריך כתב, דגש לשיפור — עובר בריחה לפני שהוא נכנס לעמוד.
זה חשוב במיוחד כאן, כי חלק מהטקסטים נכתבים דרך קישור ציבורי בלי חשבון.
"""

from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

# מפריד בין קישורים. חייב להיות מסומן כבטוח, אחרת התו עצמו יוצג כטקסט.
LINK_SEPARATOR = mark_safe(" &nbsp;·&nbsp; ")

GREEN = "#0E6B6E"
AMBER = "#9C6512"
RED = "#A63A2A"
GREY = "#777"


def tag(text: str, color: str = "", bold: bool = False):
    """טקסט צבוע קצר — «הכל מלא», «טרם נפתח» וכדומה."""
    element = "b" if bold else "span"
    style = f"color:{color}" if color else ""
    return format_html('<{} style="{}">{}</{}>', element, style, text, element)


def bullet_list(items, color: str = ""):
    """רשימת תבליטים מתוך מחרוזות שמקורן במשתמשים."""
    if not items:
        return ""
    style = f"color:{color};margin:0" if color else "margin:0"
    return format_html(
        '<ul style="{}">{}</ul>',
        style,
        format_html_join("", "<li>{}</li>", ((item,) for item in items)),
    )


def annotated_list(rows, color: str = ""):
    """
    רשימה שבה לכל שורה טקסט ראשי והערה אפורה בסוגריים.
    rows: איטרבל של זוגות (טקסט, הערה).
    """
    if not rows:
        return ""
    style = f"color:{color};margin:0" if color else "margin:0"
    return format_html(
        '<ul style="{}">{}</ul>',
        style,
        format_html_join(
            "",
            '<li>{} <span style="color:#777">({})</span></li>',
            ((text, note) for text, note in rows),
        ),
    )


def simple_table(header, rows):
    """טבלה קטנה לתצוגה בתוך מסך ניהול."""
    if not rows:
        return ""
    return format_html(
        '<table style="border-collapse:collapse">{}{}</table>',
        format_html_join(
            "", '<th style="text-align:right;padding:2px 10px">{}</th>',
            ((cell,) for cell in header),
        ),
        format_html_join(
            "",
            "<tr>{}</tr>",
            (
                (format_html_join(
                    "", '<td style="padding:2px 10px">{}</td>', ((cell,) for cell in row)
                ),)
                for row in rows
            ),
        ),
    )


def copyable_link(url: str):
    """שדה קישור שאפשר להעתיק בלחיצה אחת — זה מה שנשלח למדריך."""
    return format_html(
        '<input type="text" value="{}" readonly dir="ltr" '
        'style="width:24em;font-size:11px;padding:3px" onclick="this.select()">'
        ' <button type="button" class="button" style="padding:3px 8px" '
        'onclick="navigator.clipboard.writeText(this.previousElementSibling.value);'
        'this.textContent=\'הועתק\'">העתקת הקישור</button>',
        url,
    )


def israeli_phone_to_international(phone: str) -> str:
    """
    ממיר טלפון ישראלי לפורמט שוואטסאפ דורש: קידומת מדינה בלי סימן חיבור.
    «050-123-4567» → «972501234567»
    מחזיר מחרוזת ריקה אם זה לא נראה כמו מספר טלפון.
    """
    digits = "".join(character for character in phone if character.isdigit())
    if not digits:
        return ""
    if digits.startswith("972"):
        return digits
    if digits.startswith("0"):
        return "972" + digits[1:]
    return digits


def send_buttons(*, url: str, phone: str = "", email: str = "", message: str = "",
                 subject: str = ""):
    """
    כפתורי שליחה שלא דורשים שום הגדרת שרת: פותחים וואטסאפ או את תוכנת
    הדואר עם ההודעה מוכנה, ומשאירים למשתמש ללחוץ «שלח».
    """
    from urllib.parse import quote

    body = message or url
    buttons = []

    international = israeli_phone_to_international(phone)
    if international:
        buttons.append((
            f"https://wa.me/{international}?text={quote(body)}",
            "שליחה בוואטסאפ",
        ))

    if email:
        buttons.append((
            f"mailto:{quote(email)}?subject={quote(subject)}&body={quote(body)}",
            "שליחה במייל",
        ))

    if not buttons:
        return tag("אין טלפון או דוא״ל למדריך — אפשר להעתיק את הקישור ידנית", GREY)

    return format_html_join(
        mark_safe(" "),
        '<a class="button" style="padding:3px 10px" href="{}" target="_blank">{}</a>',
        buttons,
    )


def links(*pairs):
    """שורת קישורים מופרדת בנקודה: ((טקסט, כתובת), ...)"""
    return format_html_join(
        LINK_SEPARATOR,
        '<a href="{}" target="_blank">{}</a>',
        ((url, text) for text, url in pairs),
    )
