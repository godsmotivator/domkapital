"""The path_* tables and the counting of streaks."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone, tzinfo

from .catalog import BY_SLUG, LOOK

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
CREATE TABLE IF NOT EXISTS path_skips (
    habit_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    PRIMARY KEY (habit_id, day)
);
CREATE TABLE IF NOT EXISTS path_sent (
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS path_snooze (
    user_id INTEGER NOT NULL,
    habit_id INTEGER NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (user_id, habit_id)
);
CREATE TABLE IF NOT EXISTS path_pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    created TEXT NOT NULL
);
"""

MAX_HABITS, MAX_GOALS, MAX_NAME, MAX_VALUE = 30, 20, 40, 1_000_000
_HABIT = ("id", "user_id", "slug", "name", "icon", "kind", "target", "unit", "price", "active",
          "color", "days", "part", "times", "every", "start", "finish", "created")

EVERY_DAY = "1111111"
# added after the first release: older databases get these columns on start
_NEW_COLUMNS = (
    ("path_habits", "color", "TEXT NOT NULL DEFAULT ''"),
    ("path_habits", "days", "TEXT NOT NULL DEFAULT '1111111'"),      # Monday first
    ("path_habits", "part", "TEXT"),                                  # NULL: as the catalog says
    ("path_habits", "times", "TEXT NOT NULL DEFAULT ''"),            # «09:00,13:00»
    ("path_habits", "every", "INTEGER NOT NULL DEFAULT 0"),          # minutes between reminders
    ("path_habits", "start", "TEXT NOT NULL DEFAULT '09:00'"),
    ("path_habits", "finish", "TEXT NOT NULL DEFAULT '21:00'"),
    ("path_habits", "created", "TEXT NOT NULL DEFAULT ''"),
    ("path_settings", "morning", "TEXT NOT NULL DEFAULT ''"),        # "" = no morning message
    ("path_settings", "evening", "TEXT NOT NULL DEFAULT '21:00'"),
    ("path_settings", "last_morning", "TEXT"),
)


async def migrate(conn) -> None:
    for table, column, kind in _NEW_COLUMNS:
        cur = await conn.execute(f"PRAGMA table_info({table})")
        if column not in [r[1] for r in await cur.fetchall()]:
            await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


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
    out = []
    for r in rows:
        h = dict(zip(_HABIT, r))
        part, color = LOOK.get(h["slug"], ("", "#0f9f7a"))
        h["color"] = h["color"] or color
        h["part"] = part if h["part"] is None else h["part"]
        out.append(h)
    return out


async def habit(db, user_id: int, habit_id: int) -> dict | None:
    return next((h for h in await habits(db, user_id) if h["id"] == habit_id), None)


async def add_habit(db, user_id: int, slug: str = "", name: str = "", icon: str = "⭐", kind: str = "check",
                    target: float = 1, unit: str = "") -> int | None:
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
        kind = "count" if kind == "count" else "check"
        values = (user_id, "", name, icon[:8] or "⭐", kind, target if kind == "count" else 1,
                  unit[:12] if kind == "count" else "")
    cur = await _write(db, "INSERT INTO path_habits(user_id, slug, name, icon, kind, target, unit, created) "
                           "VALUES (?,?,?,?,?,?,?,?)", (*values, datetime.now(timezone.utc).date().isoformat()))
    return cur.lastrowid


async def remove_habit(db, user_id: int, habit_id: int) -> bool:
    cur = await _write(db, "UPDATE path_habits SET active=0 WHERE id=? AND user_id=?", (habit_id, user_id))
    return cur.rowcount > 0


async def set_habit(db, user_id: int, habit_id: int, **fields) -> bool:
    """Change settings of a habit. Values are checked by the caller; only these columns may be written."""
    allowed = {"target", "price", "color", "days", "part", "times", "every", "start", "finish", "name", "icon", "unit"}
    if await habit(db, user_id, habit_id) is None:
        return False
    for column, value in fields.items():
        if column in allowed and value is not None:
            await _write(db, f"UPDATE path_habits SET {column}=? WHERE id=?", (value, habit_id))
    return True


async def set_skip(db, user_id: int, habit_id: int, day: date, on: bool) -> None:
    """A day off: it neither counts nor breaks the chain."""
    if on:
        await _write(db, "INSERT OR IGNORE INTO path_skips(habit_id, user_id, day) VALUES (?,?,?)",
                     (habit_id, user_id, day.isoformat()))
    else:
        await _write(db, "DELETE FROM path_skips WHERE habit_id=? AND user_id=? AND day=?",
                     (habit_id, user_id, day.isoformat()))


async def skips(db, habit_id: int) -> set[date]:
    return {date.fromisoformat(r[0]) for r in await _rows(db, "SELECT day FROM path_skips WHERE habit_id=?", (habit_id,))}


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


def scheduled(h: dict, day: date) -> bool:
    return h["days"][day.weekday()] == "1"


def streak(kind: str, target: float, done: set[date], today: date, days: str = EVERY_DAY,
           off: set[date] = frozenset()) -> int:
    """Days in a row (weeks for a weekly habit). An unfinished today, a day off and a day the habit is
    not planned for do not break it."""
    if kind == "week":
        week, count = week_start(today), 0
        full = lambda w: sum(w + timedelta(days=i) in done for i in range(7)) >= target
        if not full(week):
            week -= timedelta(days=7)
        while full(week):
            count, week = count + 1, week - timedelta(days=7)
        return count
    count = 0
    for back in range(400):
        day = today - timedelta(days=back)
        if day in done:
            count += 1
        elif back and day not in off and days[day.weekday()] == "1":
            break
    return count


def best_streak(kind: str, target: float, done: set[date], today: date, days: str = EVERY_DAY,
                off: set[date] = frozenset()) -> int:
    if not done:
        return 0
    best = run = 0
    if kind == "week":
        week = week_start(min(done))
        while week <= today:
            full = sum(week + timedelta(days=i) in done for i in range(7)) >= target
            run = run + 1 if full else 0 if week < week_start(today) else run
            best, week = max(best, run), week + timedelta(days=7)
        return best
    day = min(done)
    while day <= today:
        if day in done:
            run += 1
        elif day != today and day not in off and days[day.weekday()] == "1":
            run = 0
        best, day = max(best, run), day + timedelta(days=1)
    return best


def rate(h: dict, done: set[date], off: set[date], first: date, today: date) -> int | None:
    """Share of planned days kept over the last 30, in percent."""
    since = max(first, today - timedelta(days=29))
    days = [since + timedelta(days=i) for i in range((today - since).days + 1)]
    if h["kind"] == "week":
        planned = h["target"] * len(days) / 7
        return min(100, round(sum(d in done for d in days) / planned * 100)) if planned >= 1 else None
    planned = [d for d in days if scheduled(h, d) and d not in off and (d != today or d in done)]
    return round(sum(d in done for d in planned) / len(planned) * 100) if planned else None


async def overview(db, user_id: int, account_id: int, tz: tzinfo, today: date) -> list[dict]:
    """Every chosen habit with today's value, its history and its chains."""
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
        off = await skips(db, h["id"])
        first = min([date.fromisoformat(h["created"]) if h["created"] else today, *values, *done])
        week = sum(week_start(today) + timedelta(days=i) in done for i in range(7))
        out.append({**h, "value": values.get(today, 0.0), "values": values, "done": today in done, "done_days": done,
                    "off": off, "first": first, "week": week, "today": scheduled(h, today), "skipped": today in off,
                    "streak": streak(h["kind"], h["target"], done, today, h["days"], off),
                    "best": best_streak(h["kind"], h["target"], done, today, h["days"], off),
                    "rate": rate(h, done, off, first, today), "total": total,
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


_SETTINGS = {"remind": 1, "morning": "", "evening": "21:00", "last_reminded": None, "last_morning": None}


async def settings_of(db, user_id: int) -> dict:
    rows = await _rows(db, f"SELECT {', '.join(_SETTINGS)} FROM path_settings WHERE user_id=?", (user_id,))
    return dict(zip(_SETTINGS, rows[0])) if rows else dict(_SETTINGS)


async def set_setting(db, user_id: int, column: str, value) -> None:
    if column not in _SETTINGS:
        raise KeyError(column)
    await _write(db, f"INSERT INTO path_settings(user_id, {column}) VALUES (?,?) "
                     f"ON CONFLICT(user_id) DO UPDATE SET {column}=excluded.{column}", (user_id, value))


async def sent(db, user_id: int, key: str) -> bool:
    return bool(await _rows(db, "SELECT 1 FROM path_sent WHERE user_id=? AND key=?", (user_id, key)))


async def mark_sent(db, user_id: int, key: str, now: datetime) -> None:
    await _write(db, "DELETE FROM path_sent WHERE at<?", ((now - timedelta(days=3)).isoformat(),))
    await _write(db, "INSERT OR IGNORE INTO path_sent(user_id, key, at) VALUES (?,?,?)", (user_id, key, now.isoformat()))


async def snooze(db, user_id: int, habit_id: int, at: datetime) -> None:
    await _write(db, "INSERT OR REPLACE INTO path_snooze(user_id, habit_id, at) VALUES (?,?,?)",
                 (user_id, habit_id, at.isoformat()))


async def snoozed(db, user_id: int, now: datetime) -> set[int]:
    """Habits whose postponed reminder has come due."""
    return {r[0] for r in await _rows(db, "SELECT habit_id FROM path_snooze WHERE user_id=? AND at<=?",
                                      (user_id, now.isoformat()))}


async def unsnooze(db, user_id: int, habit_id: int) -> None:
    await _write(db, "DELETE FROM path_snooze WHERE user_id=? AND habit_id=?", (user_id, habit_id))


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
