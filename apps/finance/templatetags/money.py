"""
הצגת סכומים.

‎intcomma‎ של ג'נגו תלוי בהגדרות השפה, ובעברית הוא אינו מקבץ אלפים.
דוח כספי בלי מפריד אלפים קשה לקריאה - ‎248500‎ מול ‎248,500‎ - ולכן
העיצוב נקבע כאן במפורש.

אותה פונקציה משמשת גם את הגרפים, כך שהמספר בגרף ובטבלה נראה זהה.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def shekels(value) -> str:
    """סכום עגול עם מפריד אלפים, בלי סימן המטבע."""
    try:
        amount = Decimal(str(value or 0))
    except (InvalidOperation, TypeError, ValueError):
        return "0"
    return f"{amount:,.0f}"


@register.filter
def shekels_abs(value) -> str:
    """
    אותו דבר, בלי הסימן.

    משמש כשהמילה שלצדו כבר אומרת את הכיוון: «הפסד של מינוס 8,699»
    נקרא כאילו הרווחנו.
    """
    try:
        amount = abs(Decimal(str(value or 0)))
    except (InvalidOperation, TypeError, ValueError):
        return "0"
    return f"{amount:,.0f}"
