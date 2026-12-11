"""Envelopes in the piggy bank, trip mode and dates to remember: the chat phrases and small rules."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from .currencies import extract_currency
from .parser import Expense, to_float_safe
from .periods import MONTHS_GEN
from .tz import user_tz

_NUM = r"(?P<n>\d[\d ]*(?:[.,]\d+)?)"
_NEW_ENVELOPE = re.compile(rf"^(?:новый|создай|создать) конверт\s+(?P<name>.+?)(?:\s+{_NUM})?$", re.IGNORECASE)
_MOVE = re.compile(rf"^(?P<dir>в конверт|из конверта)\s+(?P<name>.+?)\s+{_NUM}\s*(?:лари|₾)?$", re.IGNORECASE)
_TRIP_END = re.compile(r"^(?:конец поездки|закончить поездку|поездка (?:окончена|закончена)|вернулся из поездки)[.!]?$",
                       re.IGNORECASE)
_TRIP = re.compile(r"^поездка(?:\s+в)?(?:\s+(?P<rest>\D+?))?[.!?]?$", re.IGNORECASE)
_EVENT = re.compile(r"^(?P<what>день рождения|др|праздник|годовщина)\s+(?P<who>.+?)\s+(?P<d>\d{1,2})"
                    r"(?:[./](?P<m>\d{1,2})|\s+(?P<month>[а-яё]+))$", re.IGNORECASE)
_LARI = re.compile(r"лари|₾|\bgel\b", re.IGNORECASE)


def parse(text: str) -> tuple | None:
    """What one of these three features was asked to do, or None for any other message."""
    text = " ".join(text.split())
    if m := _NEW_ENVELOPE.match(text):
        return "envelope_new", m["name"].strip()[:30], to_float_safe(m["n"]) if m["n"] else 0.0
    if m := _MOVE.match(text):
        return "envelope_move", m["name"].strip()[:30], to_float_safe(m["n"]), m["dir"].lower() == "в конверт"
    if _TRIP_END.match(text):
        return ("trip_end",)
    if m := _TRIP.match(text):
        rest = (m["rest"] or "").split()
        if not rest:
            return ("trip_status",)
        _, code, _, ok = extract_currency("1 " + rest[-1])
        if ok and code and len(rest) > 1:
            return "trip_start", " ".join(rest[:-1])[:30], code
        return None
    if m := _EVENT.match(text):
        month = int(m["m"]) if m["m"] else next(
            (i + 1 for i, stem in enumerate(MONTHS_GEN) if m["month"].lower().startswith(stem[:3])), 0)
        day = int(m["d"])
        if not valid_date(day, month):
            return None
        who, what = m["who"].strip()[:40], m["what"].lower()
        name = who if what == "праздник" else f"{'день рождения' if what == 'др' else what} {who}"
        return "event", name[:1].upper() + name[1:], day, month
    return None


# --- trip mode ---------------------------------------------------------------
def trip_tag(name: str) -> str:
    return re.sub(r"[^0-9a-zа-яё]+", "", name.lower())[:20] or "поездка"


def add_tag(tags: str, tag: str) -> str:
    return tags if tag in tags.split() else f"{tags} {tag}".strip()


def apply_trip(items: list[Expense], trip: dict, text: str) -> list[Expense]:
    """On a trip an expense with no currency named is in the local money, unless «лари» is said."""
    if _LARI.search(text):
        return items
    return [replace(e, currency=trip["code"]) if e.kind == "expense" and not e.currency else e for e in items]


async def trip_totals(db, user_id: int, trip: dict, now: datetime | None = None) -> dict:
    tag = trip_tag(trip["name"])
    # a day of slack: an expense entered for the first day carries an earlier hour than the moment of the start
    since = (datetime.fromisoformat(trip["since"]) - timedelta(days=1)).isoformat(timespec="seconds")
    rows = [r for r in await db.tagged(user_id, since) if tag in r["tags"].split()]
    categories: dict[str, float] = {}
    for r in rows:
        categories[r["category"]] = categories.get(r["category"], 0) + r["amount"]
    now = now or datetime.now(timezone.utc)
    return {"spent": round(sum(r["amount"] for r in rows), 2),
            "local": round(sum(r["orig_amount"] or 0 for r in rows if r["currency"] == trip["code"]), 2),
            "count": len(rows), "days": (now.date() - datetime.fromisoformat(trip["since"]).date()).days + 1,
            "categories": sorted(categories.items(), key=lambda x: -x[1])}


def trip_report(trip: dict, totals: dict, money, local_money) -> str:
    lines = [f"✈️ {trip['name']}: дней {totals['days']}, трат {totals['count']}.",
             f"Всего {money(totals['spent'])}" + (f" ({local_money(totals['local'])})" if totals["local"] else "") + "."]
    lines += [f"• {name}: {money(v)}" for name, v in totals["categories"][:6]]
    return "\n".join(lines)


# --- dates to remember -------------------------------------------------------
def valid_date(day: int, month: int) -> bool:
    try:
        date(2024, month, day)  # a leap year: 29 February is a real birthday
        return True
    except ValueError:
        return False


def next_date(day: int, month: int, today: date) -> date:
    for year in (today.year, today.year + 1):
        try:
            when = date(year, month, day)
        except ValueError:  # 29 February in an ordinary year
            when = date(year, month, 28)
        if when >= today:
            return when
    return when


def event_view(rows: list[dict], today: date) -> list[dict]:
    out = [{**r, "date": next_date(r["day"], r["month"], today).isoformat(),
            "days_left": (next_date(r["day"], r["month"], today) - today).days} for r in rows]
    return sorted(out, key=lambda r: r["days_left"])


def when_text(days: int) -> str:
    return "сегодня" if days == 0 else "завтра" if days == 1 else f"через {days} дн."


async def due_events(db, settings, now: datetime) -> list[tuple[int, str, str]]:
    """(account, notice key, message): a week ahead and on the day itself, from 10 in the morning."""
    out = []
    for user_id in await db.event_owners():
        local = now.astimezone(await user_tz(db, settings.timezone, user_id))
        if local.hour < 10:
            continue
        for e in event_view(await db.list_events(user_id), local.date()):
            if e["days_left"] > 7:
                continue
            key = f"{'eventday' if e['days_left'] == 0 else 'event'}:{e['id']}:{e['date'][:4]}"
            if await db.noticed(user_id, key):
                continue
            text = f"🎁 {e['name']}: {when_text(e['days_left'])}, {int(e['date'][8:])} {MONTHS_GEN[int(e['date'][5:7]) - 1]}."
            usual = await db.average_expense(user_id, "Подарки")
            if usual and e["days_left"]:
                text += f"\nНа подарки у вас в среднем уходит {usual:,.0f} {settings.currency}.".replace(",", " ")
            out.append((user_id, key, text))
    return out
