"""
שערי המטבע של בנק ישראל.

נשלפים מהשירות הציבורי של הבנק, בלי מפתח, בלי תשלום ובלי בינה
מלאכותית. נשמרים אצלנו ברגע שנשלפו, ומשם הם נקראים.

למה לשמור ולא לשלוף בכל פעם: חישוב שתלוי בשירות חיצוני נשבר ביום
שהשירות למטה, ודוח של אשתקד חייב להישאר יציב. השער שהוקפא על
התנועה הוא זה שקובע בדוח; מה שמוצג בראש הדשבורד הוא השער של היום,
לידיעה.

כשל ברשת אינו שובר את הדשבורד. הוא פשוט מציג את השער האחרון שידוע,
ואומר מתי הוא נלקח.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from .models import ILS, ExchangeRate

SOURCE = "https://boi.org.il/PublicApi/GetExchangeRates?asJson=true"

# שער של יום מסוים בעבר. השירות שלמעלה מחזיר תמיד את שער היום, גם
# כששולחים לו תאריך, ולכן ההיסטוריה נשלפת ממאגר הסדרות של הבנק.
HISTORY = (
    "https://edge.boi.org.il/FusionEdgeServer/sdmx/v2/data/dataflow/"
    "BOI.STATISTICS/EXR/1.0/RER_{currency}_ILS"
    "?startperiod={start}&endperiod={end}&format=csv"
)

# כמה ימים אחורה לחפש שער. הבנק אינו מפרסם בשבתות ובחגים, ואז הכלל
# המקובל הוא השער האחרון שפורסם לפני אותו יום. אחרי שבועיים בלי
# פרסום אין יותר חג אלא תקלה, ואז מוטב לומר שאין שער מלהמציא אחד.
HISTORY_LOOKBACK_DAYS = 14
WANTED = {"USD", "EUR"}
TIMEOUT_SECONDS = 4
SOURCE_NAME = "בנק ישראל"


class RatesUnavailable(Exception):
    """השירות לא ענה, או ענה במבנה שאינו מוכר."""


def _parse(payload: dict) -> dict[str, tuple[Decimal, date]]:
    entries = payload.get("exchangeRates") or payload.get("ExchangeRates") or []
    found: dict[str, tuple[Decimal, date]] = {}

    for entry in entries:
        code = (entry.get("key") or entry.get("Key") or "").upper()
        if code not in WANTED:
            continue

        raw_rate = entry.get("currentExchangeRate", entry.get("CurrentExchangeRate"))
        raw_unit = entry.get("unit", entry.get("Unit")) or 1
        raw_when = entry.get("lastUpdate") or entry.get("LastUpdate") or ""

        try:
            rate = Decimal(str(raw_rate)) / Decimal(str(raw_unit))
        except (InvalidOperation, TypeError, ZeroDivisionError):
            continue

        when = date.today()
        if raw_when:
            try:
                when = datetime.fromisoformat(raw_when.replace("Z", "+00:00")).date()
            except ValueError:
                pass

        found[code] = (rate.quantize(Decimal("0.0001")), when)

    if not found:
        raise RatesUnavailable("התשובה מבנק ישראל לא הכילה שערים מוכרים.")
    return found


def fetch() -> dict[str, tuple[Decimal, date]]:
    request = urllib.request.Request(SOURCE, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as problem:
        raise RatesUnavailable(str(problem)) from problem
    return _parse(payload)


def store(found: dict[str, tuple[Decimal, date]]) -> int:
    written = 0
    for code, (rate, when) in found.items():
        _, created = ExchangeRate.objects.update_or_create(
            currency=code, rate_date=when,
            defaults={"rate": rate, "fetched_from": SOURCE_NAME},
        )
        written += 1 if created else 0
    return written


def latest() -> list[ExchangeRate]:
    """השער האחרון הידוע לכל מטבע, בלי לגעת ברשת."""
    out = []
    for code in sorted(WANTED):
        rate = ExchangeRate.objects.filter(currency=code).order_by("-rate_date").first()
        if rate:
            out.append(rate)
    return out


def refresh_if_stale(max_age_days: int = 1) -> list[ExchangeRate]:
    """
    מרענן רק כשהשער שבידינו ישן, ולעולם אינו מפיל את הדף.

    נקרא בטעינת הדשבורד. ברוב הטעינות הוא אינו נוגע ברשת כלל, ולכן
    אינו מאט דבר. כשהוא כן פונה והפנייה נכשלת, מוצג השער הקודם.
    """
    known = latest()
    fresh_enough = (
        len(known) == len(WANTED)
        and all(r.rate_date >= date.today() - timedelta(days=max_age_days) for r in known)
    )
    if fresh_enough:
        return known

    try:
        store(fetch())
    except RatesUnavailable:
        return known
    return latest()

# ----------------------------------------- שער של יום מסוים בעבר

def _parse_history(text: str) -> dict[date, Decimal]:
    """
    קורא את ה-CSV של מאגר הסדרות.

    העמודות נקראות לפי שמן ולא לפי מיקומן: סדר העמודות בתשובה אינו
    מובטח, ושורה שתיקרא לפי מיקום תיתן שער שגוי ביום שהוא ישתנה.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return {}

    header = [name.strip() for name in lines[0].split(",")]
    try:
        when_at = header.index("TIME_PERIOD")
        value_at = header.index("OBS_VALUE")
    except ValueError:
        return {}

    found: dict[date, Decimal] = {}
    for line in lines[1:]:
        cells = line.split(",")
        if len(cells) <= max(when_at, value_at):
            continue
        try:
            when = date.fromisoformat(cells[when_at].strip())
            rate = Decimal(cells[value_at].strip())
        except (ValueError, InvalidOperation):
            continue
        found[when] = rate.quantize(Decimal("0.0001"))
    return found


def fetch_history(currency: str, start: date, end: date) -> dict[date, Decimal]:
    """השערים שפורסמו בטווח. ימים בלי פרסום פשוט אינם בתשובה."""
    url = HISTORY.format(currency=currency.upper(), start=start, end=end)
    request = urllib.request.Request(url, headers={"Accept": "text/csv"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            text = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as problem:
        raise RatesUnavailable(str(problem)) from problem
    return _parse_history(text)


def for_date(currency: str, when: date) -> ExchangeRate | None:
    """
    השער שלפיו ממירים סכום של יום מסוים.

    מחזיר את השער של אותו יום, ואם הבנק לא פרסם בו - את השער האחרון
    שפורסם לפניו. זה הכלל המקובל לשער היציג, והוא מה שמאפשר להמיר
    חשבונית שהופקה בשבת.

    מה שנשלף נשמר אצלנו, ולכן אותה חשבונית לא תפנה לרשת פעמיים,
    ודוח ישן אינו תלוי בכך שהשירות עונה היום.
    """
    code = currency.upper()
    if code == ILS:
        return None

    earliest = when - timedelta(days=HISTORY_LOOKBACK_DAYS)

    def known():
        return (
            ExchangeRate.objects
            .filter(currency=code, rate_date__lte=when, rate_date__gte=earliest)
            .order_by("-rate_date")
            .first()
        )

    # שער של אותו יום בדיוק הוא התשובה הסופית ואין מה לחפש אחריו
    exact = ExchangeRate.objects.filter(currency=code, rate_date=when).first()
    if exact:
        return exact

    try:
        found = fetch_history(code, earliest, when)
    except RatesUnavailable:
        # הרשת למטה. מוטב שער ידוע מוקדם יותר, עם התאריך שלו גלוי,
        # מאשר לעצור את העבודה.
        return known()

    for day, rate in found.items():
        ExchangeRate.objects.update_or_create(
            currency=code, rate_date=day,
            defaults={"rate": rate, "fetched_from": SOURCE_NAME},
        )
    return known()


def to_ils(amount: Decimal, currency: str, when: date):
    """
    ממיר סכום לשקלים לפי השער של יום מסוים, ומחזיר גם את השער.

    הקורא שומר את השער ואת תאריכו על התנועה, ומאותו רגע הסכום
    השקלי קפוא: שער הדולר של מחר אינו משנה חשבונית של מאי.

    מחזיר ‎(amount_ils, rate, rate_date)‎, או ‎(None, None, None)‎
    כשאין שער - ואז הקורא אומר זאת במפורש ואינו ממציא סכום.
    """
    if currency.upper() == ILS:
        return amount, None, None

    rate = for_date(currency, when)
    if rate is None:
        return None, None, None

    converted = (amount * rate.rate).quantize(Decimal("0.01"))
    return converted, rate.rate, rate.rate_date
