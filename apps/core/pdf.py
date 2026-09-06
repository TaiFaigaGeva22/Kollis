"""
הפקת PDF ממסמכי HTML.

המנוע הוא Chromium דרך Playwright — אותו מנוע רינדור של הדפדפן. הבחירה הזאת
נעשתה כי עברית ו-RTL חייבים לצאת מדויקים, וספריות PDF קלות יותר
(WeasyPrint, xhtml2pdf) או שאינן נתמכות ב-Windows או שמעוותות טקסט דו-כיווני.

המסמכים עצמם הם תבניות HTML רגילות תחת templates/documents/ — אפשר לפתוח
אותן בדפדפן כדי לראות בדיוק מה ייצא ל-PDF.
"""

from __future__ import annotations

from django.template.loader import render_to_string

# שוליים בהתאם למסמכי הוורד הקיימים של החברה
PAGE_MARGINS = {"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"}


class PdfEngineUnavailable(RuntimeError):
    """Playwright או Chromium אינם מותקנים."""


def html_to_pdf(html: str, *, landscape: bool = False) -> bytes:
    """ממיר מחרוזת HTML ל-PDF בגודל A4. התעודה מודפסת לרוחב."""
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
            page = browser.new_page()
            page.set_content(html, wait_until="load")
            # להמתין לטעינת הגופנים, אחרת העברית עלולה לצאת בגופן חלופי
            page.evaluate("() => document.fonts.ready")
            return page.pdf(
                format="A4",
                landscape=landscape,
                print_background=True,
                # לתעודה הפריסה נקבעת בעיצוב עצמו, בלי שוליים מבחוץ
                margin={"top": "0", "bottom": "0", "left": "0", "right": "0"}
                if landscape else PAGE_MARGINS,
                prefer_css_page_size=landscape,
            )
        finally:
            browser.close()


def render_pdf(template_name: str, context: dict, *, landscape: bool = False) -> bytes:
    """מרנדר תבנית ומחזיר PDF."""
    return html_to_pdf(render_to_string(template_name, context), landscape=landscape)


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
