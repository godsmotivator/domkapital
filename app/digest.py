"""The weekly summary the bot sends on Sunday evening (and on /week)."""
from __future__ import annotations

from datetime import date, datetime, timezone

from .maincur import view as main_view
from .config import Settings
from .db import Database
from .periods import period_range
from .tz import user_tz

SEND_WEEKDAY, SEND_HOUR = 6, 20  # Sunday, from 20:00 local
EVENING_HOUR = 21


def _n(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").rstrip("0").rstrip(".")


def _change(now: float, before: float) -> str:
    if not before:
        return ""
    pct = round((now - before) / before * 100)
    return " (как на прошлой неделе)" if pct == 0 else f" ({'▲' if pct > 0 else '▼'} {abs(pct)}%)"


async def build_digest(db: Database, settings: Settings, user_id: int, now: datetime | None = None,
                       rates=None) -> str | None:
    """Text for the current week, or None when there is nothing to report."""
    now = now or datetime.now(timezone.utc)
    shown = (await main_view(db, rates, user_id, settings.currency)).text
    tz = await user_tz(db, settings.timezone, user_id)
    since, until, label = period_range("week", now, tz)
    psince, puntil, _ = period_range("week", now, tz, -1)
    totals, prev = [{k: v for k, v in (await db.totals(user_id, a, z)).items() if k in ("expense", "income")}
                    for a, z in ((since, until), (psince, puntil))]
    if not totals and not prev:
        return None
    expense, income = totals.get("expense", 0.0), totals.get("income", 0.0)
    lines = [f"🗓 Итог недели · {label}", "",
             f"💸 Расходы: {shown(expense)}{_change(expense, prev.get('expense', 0.0))}"]
    if income:
        lines.append(f"💰 Доходы: {shown(income)}")
    before = {c: s for c, s, _ in await db.stats(user_id, psince, puntil)}
    rows = await db.stats(user_id, since, until)
    if rows:
        lines += ["", "Больше всего:"]
        lines += [f"• {c}: {shown(s)}{_change(s, before.get(c, 0.0))}" for c, s, _ in rows[:3]]
        top = await db.top(user_id, since, until, 1)
        if top:
            lines.append(f"\nСамая крупная трата: {top[0].description} — {shown(top[0].amount)}")
    today = now.astimezone(tz).date()
    soon = [r for r in await db.list_recurring(user_id)
            if r["kind"] not in ("saving", "unsave") and 0 < (date.fromisoformat(r["next_date"]) - today).days <= 7]
    if soon:
        lines += ["", "На следующей неделе по расписанию:"]
        lines += [f"• {date.fromisoformat(r['next_date']):%d.%m} {r['description']} — {shown(r['amount'])}"
                  for r in sorted(soon, key=lambda r: r["next_date"])]
    bills = [b for b in await db.list_bills(user_id) if (date.fromisoformat(b["due_date"]) - today).days <= 7]
    if bills:
        lines += ["", "Нужно оплатить:"]
        for b in bills:
            money = f"{_n(b['amount'])} {b['currency']}" if b["currency"] else shown(b["amount"])
            late = " — просрочено" if date.fromisoformat(b["due_date"]) < today else ""
            lines.append(f"• {date.fromisoformat(b['due_date']):%d.%m} {b['name']} — {money}{late}")
    return "\n".join(lines)


async def ledgers(db: Database, settings: Settings) -> set[int]:
    """Every account that gets its own messages: owners and invited people with a separate ledger."""
    own = {m["account_id"] for m in await db.list_members()
           if m["mode"] == "own" and m["owner_id"] in settings.allowed_users}
    return (set(settings.allowed_users) | own) or set(await db.users())


async def due_evenings(db: Database, settings: Settings, now: datetime | None = None) -> list[tuple[int, str]]:
    """(user_id, notice key) for those who wrote nothing today and should be asked at 21:00."""
    now = now or datetime.now(timezone.utc)
    out = []
    for uid in await ledgers(db, settings):
        local = now.astimezone(await user_tz(db, settings.timezone, uid))
        key = f"evening:{local:%Y-%m-%d}"
        if local.hour < EVENING_HOUR or not await db.evening_enabled(uid) or await db.noticed(uid, key):
            continue
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        # someone who has never written anything is not nagged
        if await db.has_records(uid) and not await db.has_records(uid, midnight.isoformat(timespec="seconds")):
            out.append((uid, key))
    return out


async def due_digests(db: Database, settings: Settings, now: datetime | None = None,
                      rates=None) -> list[tuple[int, str, str]]:
    """(user_id, week key, text) for everyone whose Sunday evening has come and was not served yet."""
    now = now or datetime.now(timezone.utc)
    out = []
    for uid in await ledgers(db, settings):
        tz = await user_tz(db, settings.timezone, uid)
        local = now.astimezone(tz)
        if local.weekday() != SEND_WEEKDAY or local.hour < SEND_HOUR:
            continue
        week = "{}-W{:02d}".format(*local.isocalendar()[:2])
        enabled, last = await db.digest_state(uid)
        if not enabled or last == week:
            continue
        text = await build_digest(db, settings, uid, now, rates)
        if text:
            out.append((uid, week, text))
    return out
