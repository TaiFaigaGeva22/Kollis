"""
קוד סריקה כ-SVG.

נבחר SVG ולא תמונה כדי לא לגרור ספריית עיבוד תמונה, ומפני שהתעודה
מודפסת — וקטור נשאר חד בכל גודל.
"""

import io


def qr_svg(content: str, *, size_mm: float = 22) -> str:
    """מחזיר קוד סריקה כתגית SVG מוכנה להטמעה. מחרוזת ריקה אם אין תוכן."""
    if not content:
        return ""

    try:
        import qrcode
        from qrcode.image.svg import SvgPathImage
    except ImportError:      # pragma: no cover - תלוי בסביבה
        return ""

    code = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=1,
    )
    code.add_data(content)
    code.make(fit=True)

    buffer = io.BytesIO()
    code.make_image(image_factory=SvgPathImage).save(buffer)
    markup = buffer.getvalue().decode("utf-8")

    # להסיר את הצהרת ה-XML, שאינה חוקית באמצע מסמך HTML
    if markup.startswith("<?xml"):
        markup = markup.split("?>", 1)[1].lstrip()

    # לקבוע גודל פיזי במילימטרים במקום המידות שהספרייה מייצרת
    markup = markup.replace(
        "<svg ", f'<svg width="{size_mm}mm" height="{size_mm}mm" ', 1
    )
    return markup
