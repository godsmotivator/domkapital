"""Progress towards the piggy bank goal."""
from __future__ import annotations

import math
from datetime import date, datetime

from .bills import today_of
from .db import Database
from .rates import valuate


def piggy_worth(holdings: list[dict]) -> float:
    """The piggy bank at today's rates; what has no rate right now counts as what was paid for it."""
    return round(sum(h["value"] if h["value"] is not None else h["cost"] for h in holdings), 2)


async def goal_progress(db: Database, rates, default_tz: str, user_id: int, now: datetime | None = None) -> dict | None:
    """The goal in its own currency, with the piggy bank valued at today's rates."""
    goal = await db.get_goal(user_id)
    if goal is None:
        return None
    holdings = await valuate(await db.holdings(user_id), rates)
    saved_base = piggy_worth(holdings)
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
