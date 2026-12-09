"""Repeating payments: dates, the chat phrases that create them, and posting the due ones."""
from __future__ import annotations

import calendar
import logging
import re
from datetime import date, datetime, time, timedelta, timezone

from .db import Database
from .parser import Expense
from .rates import convert
from .tz import user_tz

log = logging.getLogger(__name__)

PERIOD_NAMES = {"month": "каждый месяц", "week": "каждую неделю"}
WEEKDAY_NAMES = ["понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"]
_WEEKDAYS = {"понедельник": 0, "вторник": 1, "среду": 2, "четверг": 3, "пятницу": 4, "субботу": 5, "воскресенье": 6}

_DAY_NO = r"(?:(?P<day>\d{1,2})\s*(?:-?(?:го|е)\s*)?(?:числа\s+)|(?P<day2>\d{1,2})-?го\s+)"
_PATTERNS = [
    ("month", re.compile(rf"^(?:ежемесячно|кажд(?:ый|ого)\s+месяца?)[\s,:]+{_DAY_NO}?", re.IGNORECASE)),
    ("month", re.compile(rf"^{_DAY_NO}кажд(?:ого|ый)\s+месяца?[\s,:]+", re.IGNORECASE)),
    ("week", re.compile(r"^(?:еженедельно|каждую\s+неделю)[\s,:]+", re.IGNORECASE)),
    ("week", re.compile(r"^кажд(?:ый|ую|ое)\s+(?P<wd>" + "|".join(_WEEKDAYS) + r")[\s,:]+", re.IGNORECASE)),
]


def parse_command(text: str) -> tuple[str, int | None, str] | None:
    """«каждый месяц 5 числа аренда 1200» -> ("month", 5, "аренда 1200"). None for ordinary messages."""
    text = text.strip()
    for period, rx in _PATTERNS:
        m = rx.match(text)
        if not m:
            continue
        g = m.groupdict()
        if g.get("wd"):
            day = _WEEKDAYS[g["wd"].lower()]
        else:
            raw = g.get("day") or g.get("day2")
            day = int(raw) if raw else None
            if day is not None and not 1 <= day <= 31:
                return None
        rest = text[m.end():].strip(" .")
        return (period, day, rest) if rest else None
    return None


def _month_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def next_after(period: str, day: int, d: date) -> date:
    if period == "week":
        return d + timedelta(days=7)
    year, month = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return _month_day(year, month, day)


def first_date(period: str, day: int | None, today: date) -> tuple[int, date]:
    """(stored day, first occurrence on or after today) for a rule created from chat."""
    if period == "week":
        wd = today.weekday() if day is None else day
        return wd, today + timedelta(days=(wd - today.weekday()) % 7)
    day = today.day if day is None else day
    d = _month_day(today.year, today.month, day)
    return day, d if d >= today else next_after("month", day, d)


def describe(period: str, day: int) -> str:
    if period == "week":
        form = "каждую" if day in (2, 4, 5) else "каждое" if day == 6 else "каждый"
        return f"{form} {WEEKDAY_NAMES[day]}"
    return f"каждый месяц {day}-го"


async def run_due(db: Database, rates, default_tz: str, now: datetime | None = None,
                  user_id: int | None = None) -> list[dict]:
    """Create the records whose date has come (also missed ones after downtime). Returns what was added."""
    now = now or datetime.now(timezone.utc)
    added: list[dict] = []
    for rule in await db.list_recurring(user_id):
        tz = await user_tz(db, default_tz, rule["user_id"])
        today = now.astimezone(tz).date()
        due = date.fromisoformat(rule["next_date"])
        for _ in range(24):
            if due > today:
                break
            amount = rule["orig_amount"] if rule["currency"] else rule["amount"]
            conv = await convert(Expense(amount, rule["description"], rule["category"], rule["kind"], 0,
                                         rule["currency"], rule["rate"]), rates)
            if conv is None:
                log.warning("No rate for recurring rule %s, will retry", rule["id"])
                break
            when = now if due == today else datetime.combine(due, time(12, 0), tzinfo=tz)
            following = next_after(rule["period"], rule["day"], due)
            # move the date first: if anything fails later we skip a payment instead of doubling it
            await db.set_recurring_next(rule["id"], following.isoformat())
            rec_id = await db.add(rule["user_id"], conv.amount, rule["description"], rule["category"], when,
                                  rule["kind"], conv.currency, conv.orig_amount, conv.rate,
                                  tags=rule["tags"], note=rule["note"])
            added.append({"user_id": rule["user_id"], "record_id": rec_id, "amount": conv.amount,
                          "description": rule["description"], "category": rule["category"], "kind": rule["kind"],
                          "next": following})
            due = following
    return added


async def create_rules(db: Database, rates, default_tz: str, user_id: int, period: str, day: int | None,
                       items: list[Expense], tags: str = "", note: str = "",
                       now: datetime | None = None) -> list[dict] | None:
    """Rules from a chat phrase; a payment due today is posted right away. None = a rate is unknown."""
    now = now or datetime.now(timezone.utc)
    tz = await user_tz(db, default_tz, user_id)
    stored_day, first = first_date(period, day, now.astimezone(tz).date())
    converted = [await convert(e, rates) for e in items]
    if any(c is None for c in converted):
        return None
    rules = []
    for e, c in zip(items, converted):
        rule_id = await db.add_recurring(
            user_id, amount=c.amount, description=e.description, category=e.category, kind=e.kind, period=period,
            day=stored_day, next_date=first.isoformat(), currency=c.currency, orig_amount=c.orig_amount,
            rate=e.rate, tags=tags, note=note)  # rate None = use the market rate on each payment day
        rules.append({"id": rule_id, "description": e.description, "amount": c.amount, "period": period,
                      "day": stored_day, "first": first})
    return rules


async def rule_from_record(db: Database, default_tz: str, user_id: int, record_id: int, period: str,
                           now: datetime | None = None) -> int | None:
    """«Repeat this»: the record itself counts as the first payment, the next one comes a period later."""
    now = now or datetime.now(timezone.utc)
    row = await db.get(user_id, record_id)
    if row is None or period not in PERIOD_NAMES:
        return None
    tz = await user_tz(db, default_tz, user_id)
    base = datetime.fromisoformat(row.created_at).astimezone(tz).date()
    day = base.weekday() if period == "week" else base.day
    today = now.astimezone(tz).date()
    upcoming = next_after(period, day, base)
    while upcoming <= today:  # do not back-fill when an old record is turned into a rule
        upcoming = next_after(period, day, upcoming)
    return await db.add_recurring(
        user_id, amount=row.amount, description=row.description, category=row.category, kind=row.kind,
        period=period, day=day, next_date=upcoming.isoformat(), currency=row.currency,
        orig_amount=row.orig_amount, rate=None, tags=row.tags, note=row.note)
