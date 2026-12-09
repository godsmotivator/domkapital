from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo

# buttons in the bot
PERIODS = {"today": "Сегодня", "week": "Неделя", "month": "Месяц", "year": "Год"}
# periods in the Mini App
APP_PERIODS = {"day": "День", "week": "Неделя", "month": "Месяц", "year": "Год", "all": "Всё"}
FAR_FUTURE = "9999-12-31T00:00:00+00:00"
FAR_PAST = "0001-01-01T00:00:00+00:00"

MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
          "октябрь", "ноябрь", "декабрь"]
MONTHS_GEN = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _shift_months(dt: datetime, months: int) -> datetime:
    y, m = divmod(dt.year * 12 + dt.month - 1 + months, 12)
    return dt.replace(year=y, month=m + 1, day=1)


def period_range(period: str, now_utc: datetime, tz: tzinfo, offset: int = 0) -> tuple[str, str, str]:
    """Return (start_iso_utc, end_iso_utc, label) for a period in the user's timezone.

    `offset` moves the period: 0 = current, -1 = previous, and so on.
    """
    if period == "all":
        return FAR_PAST, FAR_FUTURE, "Всё время"
    local = now_utc.astimezone(tz)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period in ("today", "day"):
        start = midnight + timedelta(days=offset)
        end = start + timedelta(days=1)
        label = start.strftime("%d.%m.%Y")
    elif period == "week":
        start = midnight - timedelta(days=local.weekday()) + timedelta(weeks=offset)
        end = start + timedelta(days=7)
        last = end - timedelta(days=1)
        label = (f"{start.day}–{last.day} {MONTHS_GEN[last.month - 1]}" if start.month == last.month
                 else f"{start.day} {MONTHS_GEN[start.month - 1]} – {last.day} {MONTHS_GEN[last.month - 1]}")
    elif period == "year":
        start = midnight.replace(year=midnight.year + offset, month=1, day=1)
        end = start.replace(year=start.year + 1)
        label = str(start.year)
    else:  # month
        start = _shift_months(midnight, offset)
        end = _shift_months(start, 1)
        label = f"{MONTHS[start.month - 1]} {start.year}"
    return _iso(start), _iso(end), label
