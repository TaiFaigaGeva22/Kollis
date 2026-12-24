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

from .models import ExchangeRate

SOURCE = "https://boi.org.il/PublicApi/GetExchangeRates?asJson=true"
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
