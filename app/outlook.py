"""Looking ahead: money left after the coming payments, and progress towards the piggy bank goal."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from .bills import next_due, today_of
from .db import Database
from .parser import Expense
from .rates import convert, valuate
from .recurring import next_after


async def upcoming(db: Database, rates, default_tz: str, user_id: int, days: int = 30,
                   now: datetime | None = None) -> dict:
    """What has to be paid within `days` (overdue included) and what the balance keeps after that."""
    today = await today_of(db, default_tz, user_id, now)
    horizon = today + timedelta(days=days)
    total, unknown, keys = 0.0, 0, []

    async def count(amount: float, currency: str | None, rate: float | None, key: str) -> None:
        nonlocal total, unknown
        conv = await convert(Expense(amount, "x", "x", currency=currency, rate=rate), rates)
        keys.append(key)
        if conv is None:
            unknown += 1
        else:
            total += conv.amount

    for b in await db.list_bills(user_id):
        due = date.fromisoformat(b["due_date"])
        while due <= horizon:
            await count(b["amount"], b["currency"], b["rate"], f"b{b['id']}:{due}")
            if not b["period"]:
                break
            due = next_due(b["period"], b["day"], due)
    for r in await db.list_recurring(user_id):
        if r["kind"] not in ("expense", "saving"):
            continue
        due = date.fromisoformat(r["next_date"])
        while due <= horizon:
            await count(r["orig_amount"] if r["currency"] else r["amount"], r["currency"], r["rate"], f"r{r['id']}:{due}")
            due = next_after(r["period"], r["day"], due)
    for d in await db.list_debts(user_id):
        if d["direction"] == "me" and d["due_date"] and date.fromisoformat(d["due_date"]) <= horizon:
            await count(d["remaining"], d["currency"], d["rate"], f"d{d['id']}:{d['due_date']}")
    balance = await db.balance(user_id)
    return {"days": days, "total": round(total, 2), "balance": balance, "free": round(balance - total, 2),
            "unknown": unknown, "keys": sorted(keys)}


async def goal_progress(db: Database, rates, default_tz: str, user_id: int, now: datetime | None = None) -> dict | None:
    """The goal in its own currency, with the piggy bank valued at today's rates."""
    goal = await db.get_goal(user_id)
    if goal is None:
        return None
    holdings = await valuate(await db.holdings(user_id), rates)
    saved_base = sum(h["value"] if h["value"] is not None else h["cost"] for h in holdings)
    rate = 1.0
    if goal["currency"]:
        found = await rates.get(goal["currency"]) if rates else None
        if not found:
            return {**goal, "saved": None, "left": None, "share": None, "per_month": None, "months": None}
        rate = found[0]
    saved = round(saved_base / rate, 2)
    left = round(max(0.0, goal["amount"] - saved), 2)
    months = per_month = None
    if goal["due_date"]:
        today = await today_of(db, default_tz, user_id, now)
        months = max(1, math.ceil((date.fromisoformat(goal["due_date"]) - today).days / 30.4))
        per_month = round(left / months, 2)
    return {**goal, "saved": saved, "left": left, "share": max(0.0, min(1.0, saved / goal["amount"])),
            "months": months, "per_month": per_month}
