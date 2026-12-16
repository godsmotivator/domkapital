"""The path_* tables and the counting of streaks."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone, tzinfo

from .catalog import BY_SLUG

SCHEMA = """
CREATE TABLE IF NOT EXISTS path_habits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    slug TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    icon TEXT NOT NULL,
    kind TEXT NOT NULL,
    target REAL NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    price REAL NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS path_log (
    habit_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (habit_id, day)
);
CREATE TABLE IF NOT EXISTS path_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    target REAL NOT NULL,
    current REAL NOT NULL DEFAULT 0,
    unit TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS path_settings (
    user_id INTEGER PRIMARY KEY,
    remind INTEGER NOT NULL DEFAULT 1,
    last_reminded TEXT
);
CREATE TABLE IF NOT EXISTS path_phrases (
    user_id INTEGER NOT NULL,
    phrase TEXT NOT NULL,
    habit_id INTEGER NOT NULL,          -- 0: the person said it is spending
    PRIMARY KEY (user_id, phrase)
);
CREATE TABLE IF NOT EXISTS path_pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    created TEXT NOT NULL
);
"""

MAX_HABITS, MAX_GOALS, MAX_NAME, MAX_VALUE = 30, 20, 40, 1_000_000
_HABIT = ("id", "user_id", "slug", "name", "icon", "kind", "target", "unit", "price", "active")


async def _rows(db, sql: str, args: tuple = ()) -> list:
    cur = await db.conn.execute(sql, args)
    return list(await cur.fetchall())


async def _write(db, sql: str, args: tuple = ()):
    cur = await db.conn.execute(sql, args)
    await db.conn.commit()
    return cur


async def habits(db, user_id: int) -> list[dict]:
    rows = await _rows(db, f"SELECT {', '.join(_HABIT)} FROM path_habits WHERE user_id=? AND active=1 ORDER BY id",
                       (user_id,))
    return [dict(zip(_HABIT, r)) for r in rows]


async def habit(db, user_id: int, habit_id: int) -> dict | None:
    return next((h for h in await habits(db, user_id) if h["id"] == habit_id), None)


async def add_habit(db, user_id: int, slug: str = "", name: str = "", icon: str = "⭐") -> int | None:
    """A habit from the catalog (by slug) or the person's own. Choosing again brings the history back."""
    active = await habits(db, user_id)
    if len(active) >= MAX_HABITS:
        return None
    if slug:
        spec = BY_SLUG.get(slug)
        if spec is None:
            return None
        old = await _rows(db, "SELECT id FROM path_habits WHERE user_id=? AND slug=?", (user_id, slug))
        if old:
            await _write(db, "UPDATE path_habits SET active=1 WHERE id=?", (old[0][0],))
            return old[0][0]
        values = (user_id, slug, spec.name, spec.icon, spec.kind, spec.target, spec.unit)
    else:
        name = " ".join(name.split())[:MAX_NAME]
        if not name:
            return None
        old = await _rows(db, "SELECT id, name FROM path_habits WHERE user_id=? AND slug=''", (user_id,))
        same = next((r[0] for r in old if r[1].lower() == name.lower()), None)
        if same:
            await _write(db, "UPDATE path_habits SET active=1 WHERE id=?", (same,))
            return same
        values = (user_id, "", name, icon[:8] or "⭐", "check", 1, "")
    cur = await _write(db, "INSERT INTO path_habits(user_id, slug, name, icon, kind, target, unit) VALUES (?,?,?,?,?,?,?)",
                       values)
    return cur.lastrowid


async def remove_habit(db, user_id: int, habit_id: int) -> bool:
    cur = await _write(db, "UPDATE path_habits SET active=0 WHERE id=? AND user_id=?", (habit_id, user_id))
    return cur.rowcount > 0


async def set_habit(db, user_id: int, habit_id: int, target: float | None = None, price: float | None = None) -> bool:
    ok = await habit(db, user_id, habit_id) is not None
    if ok and target is not None:
        await _write(db, "UPDATE path_habits SET target=? WHERE id=?", (target, habit_id))
    if ok and price is not None:
        await _write(db, "UPDATE path_habits SET price=? WHERE id=?", (price, habit_id))
    return ok


async def value_of(db, habit_id: int, day: date) -> float:
    rows = await _rows(db, "SELECT value FROM path_log WHERE habit_id=? AND day=?", (habit_id, day.isoformat()))
    return rows[0][0] if rows else 0.0


async def set_value(db, user_id: int, habit_id: int, day: date, value: float) -> None:
    value = max(0.0, min(float(value), MAX_VALUE))
    if value:
        await _write(db, "INSERT INTO path_log(habit_id, user_id, day, value) VALUES (?,?,?,?) "
                         "ON CONFLICT(habit_id, day) DO UPDATE SET value=excluded.value",
                     (habit_id, user_id, day.isoformat(), value))
    else:
        await _write(db, "DELETE FROM path_log WHERE habit_id=? AND user_id=? AND day=?",
                     (habit_id, user_id, day.isoformat()))


async def apply_mark(db, user_id: int, h: dict, day: date, value: float | None) -> tuple[float, float]:
    """What a phrase said, written down. Returns (before, after)."""
    before = await value_of(db, h["id"], day)
    if h["kind"] != "count":
        after = 1.0
    elif value is None:
        after = max(before, h["target"])
    elif h["slug"] in ("steps", "sleep"):   # a total is reported, not one more portion
        after = max(before, value)
    else:
        after = before + value
    await set_value(db, user_id, h["id"], day, after)
    return before, after


async def money_days(db, account_id: int, kind: str, tz: tzinfo, since: date) -> set[date]:
    """Days on which the ledger has a record of this kind. Read only."""
    start = datetime.combine(since, time(), tzinfo=tz).astimezone(timezone.utc).isoformat(timespec="seconds")
    rows = await _rows(db, "SELECT created_at FROM expenses WHERE user_id=? AND kind=? AND created_at>=?",
                       (account_id, kind, start))
    return {datetime.fromisoformat(r[0]).astimezone(tz).date() for r in rows}


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def streak(kind: str, target: float, done: set[date], today: date) -> int:
    """Days in a row (weeks for a weekly habit). An unfinished today or this week does not break it."""
    if kind == "week":
        week, count = week_start(today), 0
        full = lambda w: sum(w + timedelta(days=i) in done for i in range(7)) >= target
        if not full(week):
            week -= timedelta(days=7)
        while full(week):
            count, week = count + 1, week - timedelta(days=7)
        return count
    day = today if today in done else today - timedelta(days=1)
    count = 0
    while day in done:
        count, day = count + 1, day - timedelta(days=1)
    return count


async def overview(db, user_id: int, account_id: int, tz: tzinfo, today: date) -> list[dict]:
    """Every chosen habit with today's value, the days it was done and the streak."""
    out = []
    since = today - timedelta(days=400)
    auto: dict[str, set[date]] = {}
    for h in await habits(db, user_id):
        rows = await _rows(db, "SELECT day, value FROM path_log WHERE habit_id=? AND day>=? AND day<=?",
                           (h["id"], since.isoformat(), today.isoformat()))
        values = {date.fromisoformat(d): v for d, v in rows}
        need = h["target"] if h["kind"] == "count" else 1
        done = {d for d, v in values.items() if v >= need}
        spec = BY_SLUG.get(h["slug"])
        if spec and spec.auto:
            if spec.auto not in auto:
                auto[spec.auto] = await money_days(db, account_id, spec.auto, tz, since)
            done |= auto[spec.auto]
        total = (await _rows(db, "SELECT COUNT(*) FROM path_log WHERE habit_id=? AND value>=?", (h["id"], need)))[0][0]
        if spec and spec.auto:
            total = len(done)
        week = sum(week_start(today) + timedelta(days=i) in done for i in range(7))
        out.append({**h, "value": values.get(today, 0.0), "done": today in done, "days": done, "week": week,
                    "streak": streak(h["kind"], h["target"], done, today), "total": total,
                    "money": bool(spec and spec.money), "auto": bool(spec and spec.auto),
                    "step": (spec.step if spec else 0) or h["target"], "saved": h["price"] * total})
    return out


async def goals(db, user_id: int) -> list[dict]:
    keys = ("id", "name", "target", "current", "unit")
    return [dict(zip(keys, r)) for r in
            await _rows(db, f"SELECT {', '.join(keys)} FROM path_goals WHERE user_id=? ORDER BY id", (user_id,))]


async def add_goal(db, user_id: int, name: str, target: float, unit: str) -> int | None:
    if len(await goals(db, user_id)) >= MAX_GOALS:
        return None
    cur = await _write(db, "INSERT INTO path_goals(user_id, name, target, unit) VALUES (?,?,?,?)",
                       (user_id, name, target, unit))
    return cur.lastrowid


async def move_goal(db, user_id: int, goal_id: int, add: float) -> bool:
    cur = await _write(db, "UPDATE path_goals SET current=MAX(0, MIN(current+?, ?)) WHERE id=? AND user_id=?",
                       (add, MAX_VALUE * 1000, goal_id, user_id))
    return cur.rowcount > 0


async def delete_goal(db, user_id: int, goal_id: int) -> bool:
    cur = await _write(db, "DELETE FROM path_goals WHERE id=? AND user_id=?", (goal_id, user_id))
    return cur.rowcount > 0


async def remind_on(db, user_id: int) -> bool:
    rows = await _rows(db, "SELECT remind FROM path_settings WHERE user_id=?", (user_id,))
    return bool(rows[0][0]) if rows else True


async def set_remind(db, user_id: int, on: bool) -> None:
    await _write(db, "INSERT INTO path_settings(user_id, remind) VALUES (?,?) "
                     "ON CONFLICT(user_id) DO UPDATE SET remind=excluded.remind", (user_id, int(on)))


async def reminded(db, user_id: int) -> str:
    rows = await _rows(db, "SELECT last_reminded FROM path_settings WHERE user_id=?", (user_id,))
    return (rows[0][0] or "") if rows else ""


async def mark_reminded(db, user_id: int, day: date) -> None:
    await _write(db, "INSERT INTO path_settings(user_id, last_reminded) VALUES (?,?) "
                     "ON CONFLICT(user_id) DO UPDATE SET last_reminded=excluded.last_reminded",
                 (user_id, day.isoformat()))


async def people(db) -> list[int]:
    return [r[0] for r in await _rows(db, "SELECT DISTINCT user_id FROM path_habits WHERE active=1")]


# --- wordings the person explained, and questions waiting for an answer -------------------
async def phrase_habit(db, user_id: int, phrase: str) -> int | None:
    rows = await _rows(db, "SELECT habit_id FROM path_phrases WHERE user_id=? AND phrase=?", (user_id, phrase))
    return rows[0][0] if rows else None


async def learn_phrase(db, user_id: int, phrase: str, habit_id: int) -> None:
    await _write(db, "INSERT INTO path_phrases(user_id, phrase, habit_id) VALUES (?,?,?) "
                     "ON CONFLICT(user_id, phrase) DO UPDATE SET habit_id=excluded.habit_id", (user_id, phrase, habit_id))


async def forget_phrase(db, user_id: int, phrase: str) -> None:
    await _write(db, "DELETE FROM path_phrases WHERE user_id=? AND phrase=?", (user_id, phrase))


async def hold(db, user_id: int, text: str) -> int:
    now = datetime.now(timezone.utc)
    await _write(db, "DELETE FROM path_pending WHERE created<?", ((now - timedelta(days=7)).isoformat(),))
    cur = await _write(db, "INSERT INTO path_pending(user_id, text, created) VALUES (?,?,?)",
                       (user_id, text, now.isoformat()))
    return cur.lastrowid


async def held(db, user_id: int, pending_id: int, take: bool = False) -> str | None:
    rows = await _rows(db, "SELECT text FROM path_pending WHERE id=? AND user_id=?", (pending_id, user_id))
    if rows and take:   # an answer counts once, however many times the button is pressed
        cur = await _write(db, "DELETE FROM path_pending WHERE id=?", (pending_id,))
        if not cur.rowcount:
            return None
    return rows[0][0] if rows else None
