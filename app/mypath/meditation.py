"""Meditation: the diary of sittings and the mindfulness bell that rings during the day.

Both fill one «bowl of silence»: a minute of sitting or a bell answered with «я здесь» is one drop.
"""
from __future__ import annotations

import logging
import random
from datetime import date, datetime, timedelta, timezone

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from . import store

log = logging.getLogger(__name__)
LATE = 15                       # minutes: an older bell is not worth ringing
MAX_SECONDS, MIN_SECONDS = 4 * 3600, 30
BELL = {"on": 0, "mode": "random", "every": 60, "count": 4, "start": "10:00", "finish": "20:00", "days": "1111111"}
LEVELS = [(0, "Капля"), (50, "Родник"), (200, "Ручей"), (600, "Река"), (1500, "Озеро"), (4000, "Океан тишины")]
PHRASES = [
    "Сделайте один медленный вдох и выдох.", "Где сейчас ваше внимание?", "Расслабьте плечи и лицо.",
    "Почувствуйте стопы на полу.", "Что вы слышите прямо сейчас?", "Побудьте три вдоха ни о чём.",
    "Отпустите то, что сжали.", "Посмотрите вдаль на несколько секунд.", "Как вы на самом деле?",
    "Всё, что нужно сейчас, это один вдох.", "Заметьте что-то красивое рядом.", "Делайте следующее дело не спеша.",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS path_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    at TEXT NOT NULL,
    seconds INTEGER NOT NULL,
    mood INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS path_bell (
    user_id INTEGER PRIMARY KEY,
    "on" INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT 'random',
    every INTEGER NOT NULL DEFAULT 60,
    count INTEGER NOT NULL DEFAULT 4,
    start TEXT NOT NULL DEFAULT '10:00',
    finish TEXT NOT NULL DEFAULT '20:00',
    days TEXT NOT NULL DEFAULT '1111111',
    message_id INTEGER
);
CREATE TABLE IF NOT EXISTS path_moments (
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (user_id, day)
);
"""


def _minutes(clock: str) -> int:
    hours, mins = clock.split(":")
    return int(hours) * 60 + int(mins)


async def bell_of(db, user_id: int) -> dict:
    keys = [*BELL, "message_id"]
    rows = await store._rows(db, 'SELECT "on", mode, every, count, start, finish, days, message_id '
                                 "FROM path_bell WHERE user_id=?", (user_id,))
    return dict(zip(keys, rows[0])) if rows else {**BELL, "message_id": None}


async def set_bell(db, user_id: int, **fields) -> None:
    await store._write(db, "INSERT OR IGNORE INTO path_bell(user_id) VALUES (?)", (user_id,))
    for column, value in fields.items():
        if column not in BELL and column != "message_id":
            raise KeyError(column)
        await store._write(db, f'UPDATE path_bell SET "{column}"=? WHERE user_id=?', (value, user_id))


def bell_times(bell: dict, user_id: int, day: date) -> list[int]:
    """Minutes of the day at which the bell rings. Random ones are the same however often they are asked for."""
    start, finish = _minutes(bell["start"]), _minutes(bell["finish"])
    if finish < start or bell["days"][day.weekday()] != "1":
        return []
    if bell["mode"] == "every":
        return list(range(start, finish + 1, max(15, bell["every"])))
    count = max(1, min(bell["count"], 12))
    width = (finish - start + 1) / count      # one in each equal stretch, so they never bunch up
    dice = random.Random(f"{user_id}:{day.isoformat()}:{start}:{finish}:{count}")
    return sorted({min(finish, int(start + i * width + dice.random() * width)) for i in range(count)})


async def add_session(db, user_id: int, day: date, seconds: int, at: datetime) -> int:
    cur = await store._write(db, "INSERT INTO path_sessions(user_id, day, at, seconds) VALUES (?,?,?,?)",
                             (user_id, day.isoformat(), at.isoformat(timespec="seconds"), seconds))
    return cur.lastrowid


async def rate_session(db, user_id: int, session_id: int, mood: int, note: str) -> bool:
    cur = await store._write(db, "UPDATE path_sessions SET mood=?, note=? WHERE id=? AND user_id=?",
                             (mood, note, session_id, user_id))
    return cur.rowcount > 0


async def delete_session(db, user_id: int, session_id: int) -> bool:
    cur = await store._write(db, "DELETE FROM path_sessions WHERE id=? AND user_id=?", (session_id, user_id))
    return cur.rowcount > 0


async def moment(db, user_id: int, day: date) -> int:
    await store._write(db, "INSERT INTO path_moments(user_id, day, count) VALUES (?,?,1) "
                           "ON CONFLICT(user_id, day) DO UPDATE SET count=count+1", (user_id, day.isoformat()))
    return (await store._rows(db, "SELECT count FROM path_moments WHERE user_id=? AND day=?",
                              (user_id, day.isoformat())))[0][0]


async def view(db, user_id: int, today: date) -> dict:
    keys = ("id", "day", "at", "seconds", "mood", "note")
    sessions = [dict(zip(keys, r)) for r in await store._rows(
        db, f"SELECT {', '.join(keys)} FROM path_sessions WHERE user_id=? ORDER BY id DESC", (user_id,))]
    moments = {d: c for d, c in await store._rows(db, "SELECT day, count FROM path_moments WHERE user_id=?", (user_id,))}
    minutes: dict[str, int] = {}
    for s in sessions:   # half a minute or more is shown and counted as a whole one
        minutes[s["day"]] = minutes.get(s["day"], 0) + max(1, (s["seconds"] + 30) // 60)
    total = sum(minutes.values())
    drops = total + sum(moments.values())
    level = max(i for i, (need, _) in enumerate(LEVELS) if drops >= need)
    days = {date.fromisoformat(d) for d in minutes}
    week = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    return {
        "minutes": total, "sessions": len(sessions), "recent": sessions[:15],
        "streak": store.streak("check", 1, days, today), "best": store.best_streak("check", 1, days, today),
        "week": [{"day": d, "minutes": minutes.get(d, 0), "moments": moments.get(d, 0)} for d in week],
        "moments_today": moments.get(today.isoformat(), 0), "drops": drops, "level": LEVELS[level][1],
        "level_from": LEVELS[level][0], "level_to": LEVELS[level + 1][0] if level + 1 < len(LEVELS) else None,
        "next_level": LEVELS[level + 1][1] if level + 1 < len(LEVELS) else None,
    }


def message(settings, phrase: str, day: str) -> tuple[str, InlineKeyboardMarkup]:
    from ..access import app_url   # here, not at the top: db imports this module
    keys = [[InlineKeyboardButton(text="🙏 Я здесь", callback_data=f"pw:here:{day}")]]
    if settings.webapp_url:
        keys[0].append(InlineKeyboardButton(text="🧘 Минута тишины",
                                            web_app=WebAppInfo(url=app_url(settings) + "?go=meditate")))
    keys.append([InlineKeyboardButton(text="🔕 Выключить колокол", callback_data="pw:belloff")])
    return f"🔔 {phrase}", InlineKeyboardMarkup(inline_keyboard=keys)


async def ring(bot, db, settings, now: datetime) -> None:
    """The bells due this minute. The previous bell message is removed so the chat does not fill up."""
    from ..access import Access
    from ..tz import user_tz
    access = Access(db, settings.allowed_users)
    for (user_id,) in await store._rows(db, 'SELECT user_id FROM path_bell WHERE "on"=1'):
        try:
            account, _ = await access.account(user_id)
            if account is None:
                continue
            local = now.astimezone(await user_tz(db, settings.timezone, account))
            minute, day = local.hour * 60 + local.minute, local.date().isoformat()
            bell = await bell_of(db, user_id)
            due = [t for t in bell_times(bell, user_id, local.date()) if 0 <= minute - t < LATE]
            if not due or await store.sent(db, user_id, f"bell:{day}:{due[-1]}"):
                continue
            text, kb = message(settings, random.choice(PHRASES), day)
            sent = await bot.send_message(user_id, text, reply_markup=kb)
            await store.mark_sent(db, user_id, f"bell:{day}:{due[-1]}", now)
            if bell["message_id"]:
                try:
                    await bot.delete_message(user_id, bell["message_id"])
                except Exception as e:   # already deleted, or older than Telegram allows
                    log.debug("Old bell stays: %s", e)
            await set_bell(db, user_id, message_id=sent.message_id)
        except Exception as e:
            log.warning("Could not ring a bell: %s", e)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
