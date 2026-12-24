"""
הגרפים, כ-SVG שנבנה בשרת.

אין כאן ספריית גרפים ואין קריאה לשירות חיצוני. שלוש סיבות:

הדפסה. הדשבורד מודפס ל-PDF דרך אותו מנוע שמפיק את המשובים. גרף
שנצייר בדפדפן על ידי קוד חיצוני עלול לצאת ריק בהדפסה, ו-SVG שכבר
נמצא בדף יוצא תמיד.

עצמאות. שירות חיצוני שנופל או משנה כתובת שובר דוח כספי. כאן אין
במה להיתלות.

פרטיות. שום מספר אינו עוזב את השרת כדי להצטייר.

המחיר: הגרפים אינם אינטראקטיביים. במקום זה, כל פרוסה היא קישור
שפותח את הפירוט שמאחוריה.
"""

from __future__ import annotations

import math
from decimal import Decimal
from html import escape

from django.utils.safestring import mark_safe

# גוונים מתוך חומרי החברה: ירוק הזית ונגזרותיו, עם חום חול לאיזון
PALETTE = [
    "#334038", "#5A7355", "#8AA37E", "#B8A882",
    "#8C6F4E", "#6E7B74", "#A9B0A3", "#C7BFAE",
]
INCOME_COLOR = "#4A7A55"
EXPENSE_COLOR = "#A4543F"
LINE_COLOR = "#2B3630"
GRID_COLOR = "#E3DDD4"
TEXT_COLOR = "#5A635C"


def _money(value) -> str:
    return f"{value:,.0f}"


def _num(value) -> float:
    return float(value or 0)


# ------------------------------------------------------------ עוגה

def donut(slices, size: int = 240, thickness: int = 34) -> str:
    """
    פילוח ההוצאות כטבעת.

    טבעת ולא עוגה מלאה: החור במרכז נושא את הסכום הכולל, וכך המספר
    החשוב ביותר אינו דורש מקרא.
    """
    total = sum(_num(s.amount) for s in slices)
    if total <= 0:
        return mark_safe(
            '<p class="fin-chart-empty">אין הוצאות מאושרות בתקופה הזו.</p>'
        )

    radius = size / 2
    inner = radius - thickness
    center = radius
    parts = []
    angle = -math.pi / 2          # מתחילים למעלה

    for index, item in enumerate(slices):
        share = _num(item.amount) / total
        sweep = share * 2 * math.pi
        color = PALETTE[index % len(PALETTE)]

        # פרוסה שהיא כמעט כל העיגול אינה ניתנת לציור כקשת אחת
        if share >= 0.9999:
            parts.append(
                f'<circle cx="{center}" cy="{center}" r="{(radius + inner) / 2}" '
                f'fill="none" stroke="{color}" stroke-width="{thickness}"/>'
            )
            break

        end = angle + sweep
        large = 1 if sweep > math.pi else 0
        x1, y1 = center + radius * math.cos(angle), center + radius * math.sin(angle)
        x2, y2 = center + radius * math.cos(end), center + radius * math.sin(end)
        x3, y3 = center + inner * math.cos(end), center + inner * math.sin(end)
        x4, y4 = center + inner * math.cos(angle), center + inner * math.sin(angle)

        parts.append(
            f'<path d="M {x1:.2f} {y1:.2f} '
            f'A {radius} {radius} 0 {large} 1 {x2:.2f} {y2:.2f} '
            f'L {x3:.2f} {y3:.2f} '
            f'A {inner} {inner} 0 {large} 0 {x4:.2f} {y4:.2f} Z" '
            f'fill="{color}"><title>{escape(item.name)} - '
            f'{_money(item.amount)} ₪ ({item.share}%)</title></path>'
        )
        angle = end

    parts.append(
        f'<text x="{center}" y="{center - 4}" text-anchor="middle" '
        f'font-size="19" font-weight="600" fill="{LINE_COLOR}">'
        f'{_money(total)} ₪</text>'
        f'<text x="{center}" y="{center + 16}" text-anchor="middle" '
        f'font-size="11.5" fill="{TEXT_COLOR}">סך ההוצאות</text>'
    )

    return mark_safe(
        f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" '
        f'role="img" aria-label="פילוח ההוצאות לפי קטגוריה">'
        + "".join(parts) + "</svg>"
    )


def legend_color(index: int) -> str:
    return PALETTE[index % len(PALETTE)]


# -------------------------------------- עמודות עם קו מצטבר

def bars_with_profit_line(points, cumulative, width: int = 720, height: int = 300) -> str:
    """
    הכנסות מול הוצאות לכל חודש, והרווח המצטבר על גביהן.

    הקו יושב על ציר משלו: הרווח המצטבר גדל לאורך השנה ומגיע לסכומים
    אחרים לגמרי מאלה של חודש בודד. ציר משותף היה מרסק את העמודות
    לפס דק בתחתית.
    """
    if not points:
        return mark_safe('<p class="fin-chart-empty">אין נתונים בתקופה הזו.</p>')

    pad_top, pad_bottom, pad_side = 18, 38, 56
    plot_w = width - pad_side * 2
    plot_h = height - pad_top - pad_bottom

    bar_peak = max(
        [_num(p.income) for p in points] + [_num(p.expense) for p in points] + [1]
    )
    line_values = [_num(v) for v in cumulative] or [0]
    line_top = max(line_values + [1])
    line_bottom = min(line_values + [0])
    line_span = (line_top - line_bottom) or 1

    slot = plot_w / len(points)
    bar_w = min(slot * 0.3, 26)
    parts = []

    # ---- קווי עזר אופקיים ----
    for step in range(5):
        y = pad_top + plot_h * step / 4
        value = bar_peak * (1 - step / 4)
        parts.append(
            f'<line x1="{pad_side}" y1="{y:.1f}" x2="{width - pad_side}" '
            f'y2="{y:.1f}" stroke="{GRID_COLOR}" stroke-width="1"/>'
            f'<text x="{width - pad_side + 7}" y="{y + 4:.1f}" font-size="10" '
            f'fill="{TEXT_COLOR}">{_money(value)}</text>'
        )

    # ---- העמודות ----
    for index, point in enumerate(points):
        middle = pad_side + slot * (index + 0.5)
        for value, color, offset in (
            (_num(point.income), INCOME_COLOR, -bar_w - 2),
            (_num(point.expense), EXPENSE_COLOR, 2),
        ):
            bar_h = plot_h * value / bar_peak
            parts.append(
                f'<rect x="{middle + offset:.1f}" y="{pad_top + plot_h - bar_h:.1f}" '
                f'width="{bar_w:.1f}" height="{max(bar_h, 0):.1f}" rx="2" '
                f'fill="{color}"><title>{escape(point.label)} - '
                f'{_money(value)} ₪</title></rect>'
            )
        parts.append(
            f'<text x="{middle:.1f}" y="{height - 18}" text-anchor="middle" '
            f'font-size="10.5" fill="{TEXT_COLOR}">{escape(point.label)}</text>'
        )

    # ---- קו הרווח המצטבר ----
    coords = []
    for index, value in enumerate(line_values):
        x = pad_side + slot * (index + 0.5)
        y = pad_top + plot_h * (1 - (value - line_bottom) / line_span)
        coords.append((x, y))

    if len(coords) > 1:
        path = " ".join(
            f"{'M' if i == 0 else 'L'} {x:.1f} {y:.1f}"
            for i, (x, y) in enumerate(coords)
        )
        parts.append(
            f'<path d="{path}" fill="none" stroke="{LINE_COLOR}" '
            f'stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
        )
    for (x, y), value in zip(coords, line_values):
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.4" fill="#FFFFFF" '
            f'stroke="{LINE_COLOR}" stroke-width="2"><title>רווח מצטבר: '
            f'{_money(value)} ₪</title></circle>'
        )

    return mark_safe(
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="auto" '
        f'preserveAspectRatio="xMidYMid meet" role="img" '
        f'aria-label="הכנסות מול הוצאות לפי חודש, עם קו הרווח המצטבר">'
        + "".join(parts) + "</svg>"
    )


# ------------------------------------------------- יתרה לאורך זמן

def balance_line(series, width: int = 720, height: int = 200) -> str:
    """היתרה בחשבון, כפי שדף הבנק דיווח אותה."""
    if len(series) < 2:
        return mark_safe(
            '<p class="fin-chart-empty">צריך לפחות שני דפי בנק מאושרים '
            'כדי לצייר את היתרה לאורך זמן.</p>'
        )

    pad_top, pad_bottom, pad_side = 16, 30, 56
    plot_w = width - pad_side * 2
    plot_h = height - pad_top - pad_bottom

    values = [_num(balance) for _, balance in series]
    top, bottom = max(values), min(values + [0])
    span = (top - bottom) or 1
    step = plot_w / (len(series) - 1)

    coords = [
        (pad_side + step * index, pad_top + plot_h * (1 - (value - bottom) / span))
        for index, value in enumerate(values)
    ]
    path = " ".join(
        f"{'M' if i == 0 else 'L'} {x:.1f} {y:.1f}" for i, (x, y) in enumerate(coords)
    )
    area = (
        f"{path} L {coords[-1][0]:.1f} {pad_top + plot_h:.1f} "
        f"L {coords[0][0]:.1f} {pad_top + plot_h:.1f} Z"
    )

    first, last = series[0][0], series[-1][0]
    return mark_safe(
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="auto" '
        f'preserveAspectRatio="xMidYMid meet" role="img" '
        f'aria-label="היתרה בחשבון לאורך זמן">'
        f'<line x1="{pad_side}" y1="{pad_top}" x2="{width - pad_side}" '
        f'y2="{pad_top}" stroke="{GRID_COLOR}"/>'
        f'<line x1="{pad_side}" y1="{pad_top + plot_h}" x2="{width - pad_side}" '
        f'y2="{pad_top + plot_h}" stroke="{GRID_COLOR}"/>'
        f'<text x="{width - pad_side + 7}" y="{pad_top + 4}" font-size="10" '
        f'fill="{TEXT_COLOR}">{_money(top)}</text>'
        f'<text x="{width - pad_side + 7}" y="{pad_top + plot_h + 4}" font-size="10" '
        f'fill="{TEXT_COLOR}">{_money(bottom)}</text>'
        f'<path d="{area}" fill="{LINE_COLOR}" fill-opacity=".07"/>'
        f'<path d="{path}" fill="none" stroke="{LINE_COLOR}" stroke-width="2.2" '
        f'stroke-linejoin="round"/>'
        f'<text x="{pad_side}" y="{height - 10}" font-size="10.5" '
        f'fill="{TEXT_COLOR}">{first:%d.%m.%y}</text>'
        f'<text x="{width - pad_side}" y="{height - 10}" text-anchor="end" '
        f'font-size="10.5" fill="{TEXT_COLOR}">{last:%d.%m.%y}</text>'
        f'</svg>'
    )
