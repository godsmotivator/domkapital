from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo

PERIODS = {"today": "Сегодня", "week": "Неделя", "month": "Месяц", "year": "Год"}
FAR_FUTURE = "9999-12-31T00:00:00+00:00"


def period_range(period: str, now_utc: datetime, tz: tzinfo) -> tuple[str, str, str]:
    """Return (start_iso_utc, end_iso_utc, label) for a period in the user's timezone."""
    local = now_utc.astimezone(tz)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "today":
        start, label = midnight, local.strftime("%d.%m.%Y")
    elif period == "week":
        start = midnight - timedelta(days=local.weekday())
        label = f"неделя с {start.strftime('%d.%m')}"
    elif period == "year":
        start, label = midnight.replace(month=1, day=1), local.strftime("%Y")
    else:
        start, label = midnight.replace(day=1), local.strftime("%m.%Y")
    return start.astimezone(timezone.utc).isoformat(timespec="seconds"), FAR_FUTURE, label
