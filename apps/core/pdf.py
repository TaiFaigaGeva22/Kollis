"""
הפקת PDF ממסמכי HTML.

המנוע הוא Chromium דרך Playwright — אותו מנוע רינדור של הדפדפן. הבחירה
הזאת נעשתה כי עברית ו-RTL חייבים לצאת מדויקים, וספריות PDF קלות יותר
(WeasyPrint, xhtml2pdf) או שאינן נתמכות ב-Windows או שמעוותות טקסט
דו-כיווני.

נייר המכתבים נמסר למנוע דרך מנגנון הכותרות המובנה שלו ולא כאלמנטים
בעמוד. אלמנט position:fixed מצויר פעם אחת בלבד, ולכן במסמך רב-עמודים
הוא נעלם מהעמוד השני ואילך — מה שקרה כאן בפועל.
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator

from django.contrib.staticfiles import finders
from django.template.loader import render_to_string

# שוליים בהתאם למסמכי הוורד הקיימים של החברה, עם מקום לכותרות
PAGE_MARGINS = {"top": "32mm", "bottom": "26mm", "left": "16mm", "right": "16mm"}
LANDSCAPE_MARGINS = {"top": "0", "bottom": "0", "left": "0", "right": "0"}


class PdfEngineUnavailable(RuntimeError):
    """Playwright או Chromium אינם מותקנים."""


@lru_cache(maxsize=8)
def static_data_uri(path: str) -> str:
    """
    קובץ סטטי כמחרוזת data.

    תבניות הכותרות של מנוע ההדפסה אינן יודעות לפתור כתובות יחסיות,
    ולכן הלוגו חייב להיות מוטמע בתוכן.
    """
    found = finders.find(path)
    if not found:
        return ""
    raw = Path(found).read_bytes()
    suffix = Path(found).suffix.lower()
    media_type = {
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".woff2": "font/woff2",
    }.get(suffix, "application/octet-stream")
    return f"data:{media_type};base64,{base64.b64encode(raw).decode()}"


# הטווחים שגוגל מגדירה לקבצים האלה. בלעדיהם הדפדפן היה טוען את שני
# הקבצים לכל תו, ולכן עברית הייתה עלולה להיבנות מהקובץ הלועזי.
_FONT_FILES = (
    ("brand/fonts/assistant-hebrew.woff2",
     "U+0307-0308, U+0590-05FF, U+200C-2010, U+20AA, U+25CC, U+FB1D-FB4F"),
    ("brand/fonts/assistant-latin.woff2",
     "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, "
     "U+02DC, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, "
     "U+2215, U+FEFF, U+FFFD"),
)


@lru_cache(maxsize=1)
def embedded_font_css() -> str:
    """
    הגופן Assistant, מוטבע בתוך המסמך ולא נמשך מהרשת.

    מסמך שמושך גופן מגוגל תלוי בכך שהשרת מצליח לצאת החוצה בזמן
    ההפקה. כשהפנייה נכשלת הדפדפן נופל לגופן ברירת המחדל שלו, והמסמך
    כולו יוצא בגופן אחר - בלי שדבר ייראה שבור בקוד.

    הגופן הוא גופן משתנה: אותו קובץ משרת את כל המשקלים, ולכן די
    בשני קבצים - עברית ולועזית.

    נשמר במטמון כי הוא זהה בכל מסמך, והקידוד עולה כמה עשרות
    אלפיות השנייה.
    """
    blocks = []
    for path, unicode_range in _FONT_FILES:
        uri = static_data_uri(path)
        if not uri:
            continue
        blocks.append(
            "@font-face{"
            "font-family:'Assistant';"
            "font-style:normal;"
            "font-weight:200 800;"
            f"src:url({uri}) format('woff2');"
            f"unicode-range:{unicode_range};"
            "}"
        )
    return "".join(blocks)


@contextmanager
def _printer() -> Iterator:
    """
    מנוע ההדפסה, פתוח פעם אחת.

    הפעלת Chromium היא החלק היקר בתהליך. כשמפיקים כמה מסמכים ברצף
    עדיף לפתוח אותו פעם אחת ולהדפיס דרכו את כולם.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - תלוי בסביבה
        raise PdfEngineUnavailable(
            "Playwright אינו מותקן. להתקנה:\n"
            "  python -m pip install playwright\n"
            "  python -m playwright install chromium"
        ) from exc

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            yield browser.new_page()
        finally:
            browser.close()


def _print_one(page, html: str, *, landscape: bool,
               header_html: str, footer_html: str) -> bytes:
    page.set_content(html, wait_until="load")
    # להמתין לטעינת הגופנים, אחרת העברית עלולה לצאת בגופן חלופי
    page.evaluate("() => document.fonts.ready")
    return page.pdf(
        format="A4",
        landscape=landscape,
        print_background=True,
        margin=LANDSCAPE_MARGINS if landscape else PAGE_MARGINS,
        prefer_css_page_size=landscape,
        display_header_footer=bool(header_html or footer_html),
        header_template=header_html or "<span></span>",
        footer_template=footer_html or "<span></span>",
    )


def html_to_pdf(
    html: str,
    *,
    landscape: bool = False,
    header_html: str = "",
    footer_html: str = "",
) -> bytes:
    """ממיר מחרוזת HTML ל-PDF בגודל A4."""
    with _printer() as page:
        return _print_one(
            page, html,
            landscape=landscape, header_html=header_html, footer_html=footer_html,
        )


def render_pdf(
    template_name: str,
    context: dict,
    *,
    landscape: bool = False,
    letterhead: bool = True,
) -> bytes:
    """
    מרנדר תבנית ומחזיר PDF.

    letterhead=True מוסיף את הלוגו והכותרת התחתונה בכל עמוד. התעודה
    מעצבת את עצמה במלואה ולכן אינה זקוקה לזה.
    """
    header_html = footer_html = ""
    if letterhead:
        header_html = render_to_string("documents/letterhead_header.html", context)
        footer_html = render_to_string("documents/letterhead_footer.html", context)

    return html_to_pdf(
        render_to_string(template_name, context),
        landscape=landscape,
        header_html=header_html,
        footer_html=footer_html,
    )


def render_pdf_many(
    documents: Iterable[tuple[str, str, dict]],
    *,
    landscape: bool = False,
    letterhead: bool = True,
) -> list[tuple[str, bytes]]:
    """
    מרנדר כמה מסמכים בהפעלה אחת של מנוע ההדפסה.

    documents — רצף של (שם הקובץ, שם התבנית, ההקשר).
    מחזיר זוגות של (שם הקובץ, תוכן ה-PDF), לפי הסדר שנמסר.

    כל ה-HTML נבנה מראש, לפני פתיחת המנוע: המנוע רץ בלולאת אירועים
    משלו, ובתוכה Django חוסם כל פנייה למסד הנתונים.
    """
    prepared = []
    for name, template_name, context in documents:
        header_html = footer_html = ""
        if letterhead:
            header_html = render_to_string("documents/letterhead_header.html", context)
            footer_html = render_to_string("documents/letterhead_footer.html", context)
        prepared.append(
            (name, render_to_string(template_name, context), header_html, footer_html)
        )

    if not prepared:
        return []

    with _printer() as page:
        return [
            (
                name,
                _print_one(
                    page, html,
                    landscape=landscape,
                    header_html=header_html,
                    footer_html=footer_html,
                ),
            )
            for name, html, header_html, footer_html in prepared
        ]


def safe_filename(*parts: str) -> str:
    """
    בונה שם קובץ נקי מתוך שמות בעברית.

    שומר אותיות, ספרות, רווחים ומקפים; כל השאר הופך למקף.
    """
    raw = " - ".join(part.strip() for part in parts if part and part.strip())
    cleaned = []
    for char in raw:
        if char.isalnum() or char in " -_.":
            cleaned.append(char)
        else:
            cleaned.append("-")

    name = "".join(cleaned)
    # לכווץ רצפים — במיוחד נקודות, כדי ש-".." לא ישרוד לתוך שם קובץ
    for pair, single in (("--", "-"), ("..", "."), ("  ", " ")):
        while pair in name:
            name = name.replace(pair, single)
    name = name.strip(" -_.")
    return name[:120] or "document"
