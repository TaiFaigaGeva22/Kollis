"""
הדשבורד הפיננסי.

מסך אחד שעונה על «איך אנחנו עומדים»: סיכום התקופה, פילוח ההוצאות,
הכנסות מול הוצאות לאורך החודשים עם הרווח המצטבר, דוח רווח והפסד
שנפתח לפירוט, והיתרה בחשבון.

כל מסך כאן עובר דרך ‎finance_only‎. השער בודק את הדגל «רשאי לראות
נתונים פיננסיים» ואינו מכבד מנהל-על, לפי ההחלטה שהתקבלה.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from functools import wraps
from pathlib import Path

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.text import slugify

from apps.core.pdf import render_pdf, static_data_uri

from . import charts, rates, reporting
from .models import Category, Direction


def finance_only(view):
    """
    שומר הסף של כל מסך פיננסי.

    מי שלא נכנס מופנה להתחברות; מי שנכנס ואינו מסומן מקבל סירוב.
    ההבחנה חשובה: הפניה להתחברות למי שכבר מחובר הייתה נראית כתקלה.
    """

    @wraps(view)
    def guarded(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not getattr(request.user, "sees_finance", False):
            raise PermissionDenied("אין לך גישה לנתונים הפיננסיים.")
        return view(request, *args, **kwargs)

    return guarded


# ------------------------------------------------------- טווח הזמן

def _month_start(when: date) -> date:
    return date(when.year, when.month, 1)


def _months_back(when: date, count: int) -> date:
    year, month = when.year, when.month - count
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, 1)


def _parse_date(raw: str | None):
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


PRESETS = {
    "this-month": "החודש הזה",
    "last-month": "החודש שעבר",
    "this-year": "השנה הזו",
    "last-12": "שנים-עשר החודשים האחרונים",
}


def resolve_period(request) -> dict:
    """
    קובע את הטווח המוצג.

    תאריכים מפורשים גוברים על קיצור. קיצור שאינו מוכר, ותאריך שאינו
    תקין, נופלים לברירת המחדל במקום להחזיר שגיאה - דוח שנשבר בגלל
    כתובת שהועתקה לא נכון אינו עוזר לאיש.
    """
    today = date.today()
    start = _parse_date(request.GET.get("from"))
    end = _parse_date(request.GET.get("to"))

    if start and end and start <= end:
        return {"start": start, "end": end, "preset": "", "custom": True}

    preset = request.GET.get("preset", "last-12")
    if preset not in PRESETS:
        preset = "last-12"

    if preset == "this-month":
        start = _month_start(today)
        end = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    elif preset == "last-month":
        last_day_prev = _month_start(today) - timedelta(days=1)
        start, end = _month_start(last_day_prev), last_day_prev
    elif preset == "this-year":
        start, end = date(today.year, 1, 1), date(today.year, 12, 31)
    else:
        start, end = _months_back(today, 11), today

    return {"start": start, "end": end, "preset": preset, "custom": False}


def _label(period: dict) -> str:
    start, end = period["start"], period["end"]
    if start.year == end.year and start.month == end.month:
        return reporting.month_name(start)
    return f"{start:%d.%m.%Y} - {end:%d.%m.%Y}"


# ------------------------------------------------------- הדשבורד

def _dashboard_context(request, period: dict) -> dict:
    start, end = period["start"], period["end"]

    figures = reporting.totals(start, end)
    slices = reporting.expense_breakdown(start, end)
    points = reporting.monthly_series(start, end)
    cumulative = reporting.cumulative_profit(points)
    balance = reporting.balance_series(start, end)

    legend = [
        {"slice": item, "color": charts.legend_color(index)}
        for index, item in enumerate(slices)
    ]

    waiting = reporting.Transaction.objects.filter(
        deleted_at__isnull=True, is_confirmed=False,
    ).count()

    return {
        "period": period,
        "period_label": _label(period),
        "presets": PRESETS,
        "totals": figures,
        "legend": legend,
        "donut": charts.donut(slices),
        "bars": charts.bars_with_profit_line(points, cumulative),
        "balance_chart": charts.balance_line(balance),
        "report": reporting.profit_and_loss(start, end),
        "recurring": reporting.recurring_charges(start, end),
        "anomalies": reporting.anomalies(start, end),
        "comparison": reporting.compare_same_month(end.year, end.month),
        "waiting": waiting,
        "title": "דשבורד פיננסי",
    }


@finance_only
def dashboard(request):
    period = resolve_period(request)
    context = _dashboard_context(request, period)
    context["rates"] = rates.refresh_if_stale()
    return render(request, "finance/dashboard.html", context)


def _stylesheet(name: str = "finance/dashboard.css") -> str:
    """
    גיליון עיצוב כטקסט, להטמעה בהדפסה.

    הקריאה מתבצעת פעם אחת לכל הדפסה ולא נשמרת במטמון: הקבצים קטנים,
    ועותק במטמון היה מציג עיצוב ישן אחרי כל שינוי.
    """
    from django.contrib.staticfiles import finders

    found = finders.find(name)
    return Path(found).read_text(encoding="utf-8") if found else ""


@finance_only
def dashboard_pdf(request):
    """
    הדשבורד כקובץ להדפסה.

    הגרפים כבר נמצאים בדף כ-SVG, ולכן הם מודפסים כפי שהם ואינם
    זקוקים לדבר נוסף.
    """
    from apps.core.models import CompanyProfile
    from apps.core.pdf import embedded_font_css

    period = resolve_period(request)
    context = _dashboard_context(request, period)
    context["rates"] = rates.latest()        # בהדפסה לא פונים לרשת
    context["printing"] = True
    context["company"] = CompanyProfile.get()
    context["stylesheet"] = _stylesheet()
    context["print_css"] = _stylesheet("finance/dashboard_print.css")
    context["font_css"] = embedded_font_css()
    context["logo_data_uri"] = static_data_uri("brand/kollis-logo.svg")

    watermark = static_data_uri("brand/kollis-watermark.svg")
    context["watermark_data_uri"] = watermark
    # הסמל נמסר כמשתנה CSS ולא כשם קובץ: הגיליון נטען כטקסט, ואין לו
    # כתובת שממנה אפשר לפתור נתיב יחסי.
    if watermark:
        context["print_css"] += (
            f"\n:root{{--print-mark:url('{watermark}')}}"
        )

    # נייר המכתבים: הלוגו למעלה והפרטים למטה, בכל עמוד. הכותרת
    # הפנימית של הדף מוסתרת בהדפסה כדי שהלוגו לא יופיע פעמיים.
    pdf = render_pdf(
        "finance/dashboard_print.html", context,
        landscape=True, letterhead=True,
    )
    name = slugify(f"kollis-finance-{period['start']}-{period['end']}") or "dashboard"
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{name}.pdf"'
    return response


@finance_only
def category_detail(request, category_id: int):
    """
    הפירוט שמאחורי קטגוריה: כל התנועות שלה בתקופה.

    זה ה«קלוזאפ» - לחיצה על «שוטפות» מראה מה בדיוק היה בשוטפות.
    """
    period = resolve_period(request)
    category = get_object_or_404(
        Category, pk=category_id, deleted_at__isnull=True,
    )

    # תת-קטגוריה מראה את עצמה בלבד; קטגוריית אב אוספת גם את ילדיה.
    # בלי ההבחנה הזאת לחיצה על «דלק» הייתה מחזירה את כל הרכב.
    wanted = [category.pk]
    if category.parent_id is None:
        wanted += list(category.children.values_list("pk", flat=True))

    rows = (
        reporting.reportable(period["start"], period["end"])
        .filter(category__in=wanted)
        .select_related("category", "source_file")
        .order_by("-occurred_on", "-id")
    )

    return render(request, "finance/category.html", {
        "category": category,
        "period": period,
        "period_label": _label(period),
        "rows": rows,
        "total": sum((row.amount_ils for row in rows), reporting.ZERO),
        "title": f"{category.name} - פירוט",
        # הקלוזאפ הוא מסך קריאה. מי שרוצה לשנות סיווג צריך דרך להגיע
        # למסך שבו אפשר, ובלי הקישור הזה הוא לא היה מוצא אותה.
        "classify_url": (
            f"{reverse('admin:finance_transaction_changelist')}"
            f"?category__id__exact={category.pk}"
        ),
    })


@finance_only
def unclassified_detail(request):
    """התנועות שטרם סווגו. אותו מסך, בלי קטגוריה."""
    period = resolve_period(request)
    rows = (
        reporting.reportable(period["start"], period["end"])
        .filter(category__isnull=True, direction=Direction.EXPENSE)
        .select_related("source_file")
        .order_by("-occurred_on", "-id")
    )

    return render(request, "finance/category.html", {
        "category": None,
        "period": period,
        "period_label": _label(period),
        "rows": rows,
        "total": sum((row.amount_ils for row in rows), reporting.ZERO),
        "title": "ללא סיווג - פירוט",
        "classify_url": (
            f"{reverse('admin:finance_transaction_changelist')}"
            f"?category__isnull=True"
        ),
    })
