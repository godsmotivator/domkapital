"""Envelopes in the piggy bank, trip mode and dates to remember: the chat phrases and small rules."""
from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from .currencies import extract_currency
from .maincur import CHOICES, view as main_view
from .parser import Expense, to_float_safe
from .periods import MONTHS_GEN
from .tz import user_tz

_NUM = r"(?P<n>\d[\d ]*(?:[.,]\d+)?)"
_NEW_ENVELOPE = re.compile(rf"^(?:новый|создай|создать) конверт\s+(?P<name>.+?)(?:\s+{_NUM})?$", re.IGNORECASE)
_MOVE = re.compile(rf"^(?P<dir>в конверт|из конверта)\s+(?P<name>.+?)\s+{_NUM}\s*(?:лари|₾)?$", re.IGNORECASE)
_TRIP_END = re.compile(r"^(?:конец поездки|закончить поездку|поездка (?:окончена|закончена)|вернулся из поездки)[.!]?$",
                       re.IGNORECASE)
_TRIP = re.compile(r"^поездка(?:\s+в)?(?:\s+(?P<rest>\D+?))?[.!?]?$", re.IGNORECASE)
_EVENT = re.compile(r"^(?P<what>день рождения|др|праздник|годовщина|(?:важная )?дата)\s+(?P<who>.+?)\s+(?P<d>\d{1,2})"
                    r"(?:[./](?P<m>\d{1,2})(?:[./](?P<y1>\d{4}))?"
                    r"|\s+(?P<month>[а-яё]+)(?:\s+(?P<y2>\d{4})(?:\s*(?:года|г\.?))?)?)$", re.IGNORECASE)
_LARI = re.compile(r"лари|₾|\bgel\b", re.IGNORECASE)


_MAIN = re.compile(r"^(?:(?:сделай|поставь|смени)\s+)?(?:основн|главн)\w+\s+валют\w+(?:\s+(?:на|это))?[\s:—-]+(?P<c>[^\d]{1,20})$",
                   re.IGNORECASE)


def parse_main(text: str) -> str | None:
    """«основная валюта доллар», «сделай основной валютой евро» -> USD, EUR."""
    m = _MAIN.match(text.strip().rstrip(".!"))
    if not m:
        return None
    rest, code, _, ok = extract_currency("1 " + m["c"].strip())
    return code if ok and code in CHOICES and rest.strip() == "1" else None


def parse(text: str) -> tuple | None:
    """What one of these three features was asked to do, or None for any other message."""
    chosen = parse_main(text)
    if chosen:
        return "main", chosen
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
        year = int(m["y1"] or m["y2"] or 0) or None
        if not valid_date(day, month, year):
            return None
        who, what = m["who"].strip()[:40], m["what"].lower()
        if what == "годовщина":
            kind, name = "date", f"годовщина {who}"
        elif what.endswith("дата"):
            kind, name = "date", who
        elif what == "праздник":
            kind, name = "holiday", who
        else:
            kind, name = "birthday", f"день рождения {who}"
        return "event", name[:1].upper() + name[1:], day, month, year, kind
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
KINDS = {"birthday": "🎂", "holiday": "🎉", "date": "⭐"}


def kind_of(name: str) -> str:
    """For dates saved before there were sections."""
    name = name.lower()
    if name.startswith(("день рождения", "др ")):
        return "birthday"
    return "date" if name.startswith("годовщина") else "holiday"


def valid_date(day: int, month: int, year: int | None = None) -> bool:
    if year is not None and not 1900 <= year <= date.today().year:
        return False
    try:
        # without a year take a leap one: 29 February is a real birthday
        return date(year or 2024, month, day) <= date.today() or year is None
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


def years_word(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return "год"
    return "года" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "лет"


def exact_age(born: date, today: date) -> tuple[int, int, int]:
    """Full years, months and days lived."""
    months = (today.year - born.year) * 12 + today.month - born.month - (today.day < born.day)
    year, month = divmod(born.year * 12 + born.month - 1 + months, 12)
    anchor = date(year, month + 1, min(born.day, monthrange(year, month + 1)[1]))
    if anchor > today:  # born at the end of a month, today is the end of a shorter one
        months, anchor = months - 1, today
    return months // 12, months % 12, (today - anchor).days


def event_view(rows: list[dict], today: date) -> list[dict]:
    out = []
    for r in rows:
        when = next_date(r["day"], r["month"], today)
        view = {**r, "kind": r.get("kind") or kind_of(r["name"]), "date": when.isoformat(), "days_left": (when - today).days, "turns": "", "age": ""}
        if r.get("year") and when.year > r["year"]:
            n = when.year - r["year"]
            view["turns"] = f"{n} {years_word(n)}"
            born = date(r["year"], r["month"], r["day"])
            if born <= today:
                y, m, d = exact_age(born, today)
                view["age"] = f"{y} {years_word(y)} {m} мес. {d} дн."
        out.append(view)
    return sorted(out, key=lambda r: r["days_left"])


def when_text(days: int) -> str:
    return "сегодня" if days == 0 else "завтра" if days == 1 else f"через {days} дн."


async def due_events(db, settings, now: datetime, rates=None) -> list[tuple[int, str, str]]:
    """(account, notice key, message): a week ahead and on the day itself, from 10 in the morning."""
    out = []
    for user_id in await db.event_owners():
        local = now.astimezone(await user_tz(db, settings.timezone, user_id))
        if local.hour < 10:
            continue
        for e in event_view(await db.list_events(user_id), local.date()):
            if e["days_left"] > 7:
                continue
            key = f"{'eventday' if e['days_left'] == 0 else 'event'}:{e['id']}:{e['date']}"
            if await db.noticed(user_id, key):
                continue
            text = f"{KINDS[e['kind']]} {e['name']}: {when_text(e['days_left'])}, {int(e['date'][8:])} {MONTHS_GEN[int(e['date'][5:7]) - 1]}."
            if e["turns"]:
                verb = ("Исполняется" if e["days_left"] == 0 else "Исполнится") if e["kind"] == "birthday" else "Лет с этого дня:"
                text += f" {verb} {e['turns']}."
            usual = await db.average_expense(user_id, "Подарки")
            if usual and e["days_left"] and e["kind"] != "date":
                v = await main_view(db, rates, user_id, settings.currency)
                text += f"\nНа подарки у вас в среднем уходит {v.text(round(usual * 1.0, 0))}."
            out.append((user_id, key, text))
    return out
