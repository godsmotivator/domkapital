"""Messages at the times a person chose: each habit's own, a morning plan and an evening check.

They have their own loop, once a minute, apart from the money scheduler. A reminder comes only
while the habit is still open that day, and once per chosen time.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from ..access import Access
from ..tz import user_tz
from . import meditation, onthisday, remind, store

log = logging.getLogger(__name__)
LATE = 30            # minutes: after a restart a reminder a little overdue is still sent, an old one is not
EVENING_FOR = 120    # the evening check is still useful within two hours of its time
INTERVAL = 60


def minutes(clock: str) -> int:
    hours, mins = clock.split(":")
    return int(hours) * 60 + int(mins)


def slots(h: dict) -> list[int]:
    """Minutes of the day at which this habit reminds."""
    found = {minutes(t) for t in h["times"].split(",") if t}
    if h["every"] >= 30:
        found.update(range(minutes(h["start"]), minutes(h["finish"]) + 1, h["every"]))
    return sorted(found)


def is_open(h: dict) -> bool:
    """Still to be done today."""
    if h["done"] or h["skipped"] or not h["today"]:
        return False
    return not (h["kind"] == "week" and h["week"] >= h["target"])


def _progress(h: dict) -> str:
    if h["kind"] == "count":
        return f" — {h['value']:g} из {h['target']:g} {h['unit']}"
    if h["kind"] == "week":
        return f" — {h['week']} из {h['target']:g} на неделе"
    return ""


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def message(rows: list[dict], day: str) -> tuple[str, InlineKeyboardMarkup]:
    lines = ["⏰ Пора:"] + [f"{h['icon']} {h['name']}{_progress(h)}" for h in rows]
    kb = [[_button(f"{h['icon']} +1 стакан" if h["slug"] == "water" else f"✅ {h['name'][:28]}",
                   f"pw:d:{h['id']}:{day}")] for h in rows]
    last = [_button("⏰ Через 30 минут", "pw:z:" + ",".join(str(h["id"]) for h in rows))]
    if len(rows) == 1:
        last.append(_button("🔕 Не напоминать", f"pw:nr:{rows[0]['id']}"))
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=[*kb, last])


async def _habit_reminders(bot, db, user_id: int, rows: list[dict], local: datetime, now: datetime) -> None:
    minute, day = local.hour * 60 + local.minute, local.date().isoformat()
    postponed = await store.snoozed(db, user_id, now)
    due, keys = [], []
    for h in rows:
        times = [s for s in slots(h) if 0 <= minute - s < LATE]
        key = f"{h['id']}:{day}:{times[-1]}" if times else ""
        fresh = bool(key) and not await store.sent(db, user_id, key)
        if (fresh or h["id"] in postponed) and is_open(h):
            due.append(h)
            if key:
                keys.append(key)
        elif h["id"] in postponed:
            await store.unsnooze(db, user_id, h["id"])   # done meanwhile
    if not due:
        return
    text, kb = message(due[:8], day)
    await bot.send_message(user_id, text, reply_markup=kb)
    for key in keys:
        await store.mark_sent(db, user_id, key, now)
    for h in due:
        await store.unsnooze(db, user_id, h["id"])


async def send_reminders(bot, db, settings, now: datetime) -> None:
    """Everything that is due this minute, only for people who still have access."""
    await meditation.ring(bot, db, settings, now)     # the bell needs no habits
    await remind.ring(bot, db, settings, now)
    await onthisday.ring(bot, db, settings, now)
    access = Access(db, settings.allowed_users)
    for user_id in await store.people(db):
        try:
            account, _ = await access.account(user_id)
            if account is None:
                continue
            tz = await user_tz(db, settings.timezone, account)
            local = now.astimezone(tz)
            day, minute = local.date().isoformat(), local.hour * 60 + local.minute
            rows = await store.overview(db, user_id, account, tz, local.date())
            prefs = await store.settings_of(db, user_id)
            await _habit_reminders(bot, db, user_id, rows, local, now)

            planned = [h for h in rows if is_open(h)]
            if (prefs["morning"] and 0 <= minute - minutes(prefs["morning"]) < EVENING_FOR
                    and prefs["last_morning"] != day and planned):
                names = "\n".join(f"{h['icon']} {h['name']}" for h in planned[:12])
                await bot.send_message(user_id, f"☀️ Доброе утро! Сегодня на пути:\n{names}",
                                       reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                                           _button("Открыть список", "pw:today")]]))
                await store.set_setting(db, user_id, "last_morning", day)

            if (prefs["remind"] and 0 <= minute - minutes(prefs["evening"]) < EVENING_FOR
                    and prefs["last_reminded"] != day and planned):
                names = "\n".join(f"{h['icon']} {h['name']}" for h in planned[:12])
                await bot.send_message(user_id, f"🧭 Мой путь: сегодня ещё не отмечено\n{names}",
                                       reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                                           _button("Отметить", "pw:today"), _button("Не напоминать", "pw:off")]]))
                await store.set_setting(db, user_id, "last_reminded", day)
        except Exception as e:   # one person's trouble must not stop the others
            log.warning("Could not send a path reminder: %s", e)


async def run_forever(bot, db, settings) -> None:
    while True:
        try:
            await send_reminders(bot, db, settings, datetime.now(timezone.utc))
        except Exception:
            log.exception("«Мой путь» reminders failed")
        await asyncio.sleep(INTERVAL)


def later(now: datetime) -> datetime:
    return now + timedelta(minutes=30)
