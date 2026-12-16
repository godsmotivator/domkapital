"""«В этот день»: the person's own diary entry from a month, half a year or years ago, sent back to them."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from ..tz import user_tz
from . import journal, store

log = logging.getLogger(__name__)
HOUR, UNTIL = 10, 22          # sent from ten in the morning; a restart does not wake anyone at night
YOUNG = 31                    # days: while the diary is this new, «a week ago» is shown too
SHOWN = 600                   # characters of one entry in the chat

SCHEMA = """
CREATE TABLE IF NOT EXISTS path_memory (
    user_id INTEGER PRIMARY KEY,
    off INTEGER NOT NULL DEFAULT 0,
    last TEXT NOT NULL DEFAULT ''
);
"""


def _back(today: date, months: int) -> date | None:
    year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
    try:
        return date(year, month + 1, today.day)
    except ValueError:        # there was no 31 November
        return None


def _years(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} год"
    return f"{n} года" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else f"{n} лет"


def pick(entries: list[dict], today: date) -> list[tuple[str, dict]]:
    """(«месяц назад», entry) for every entry written on a round date before today, the oldest first."""
    if not entries:
        return []
    by_day: dict[str, list[dict]] = {}
    for e in reversed(entries):
        by_day.setdefault(e["day"], []).append(e)
    first = date.fromisoformat(min(by_day))
    wanted = [(f"{_years(n)} назад" if n > 1 else "год назад", _back(today, 12 * n))
              for n in range(today.year - first.year, 0, -1)]
    wanted += [("полгода назад", _back(today, 6)), ("месяц назад", _back(today, 1))]
    if (today - first).days < YOUNG:
        wanted.append(("неделю назад", today - timedelta(days=7)))
    return [(label, e) for label, day in wanted if day for e in by_day.get(day.isoformat(), [])[:3]]


async def is_on(db, user_id: int) -> bool:
    rows = await store._rows(db, "SELECT off FROM path_memory WHERE user_id=?", (user_id,))
    return not (rows and rows[0][0])


async def switch(db, user_id: int, on: bool) -> None:
    await store._write(db, "INSERT INTO path_memory(user_id, off) VALUES (?,?) "
                           "ON CONFLICT(user_id) DO UPDATE SET off=excluded.off", (user_id, int(not on)))


async def _sent(db, user_id: int) -> str:
    rows = await store._rows(db, "SELECT last FROM path_memory WHERE user_id=?", (user_id,))
    return rows[0][0] if rows else ""


def message(found: list[tuple[str, dict]], settings) -> tuple[str, InlineKeyboardMarkup]:
    from .remind import MONTHS
    parts = ["🕰 В этот день"]
    for label, e in found:
        day = date.fromisoformat(e["day"])
        face = f" {journal.MOODS[e['mood'] - 1]}" if e["mood"] else ""
        text = e["text"] if len(e["text"]) <= SHOWN else e["text"][:SHOWN].rstrip() + "…"
        parts.append(f"{label.capitalize()}, {day.day} {MONTHS[day.month - 1]}{face}\n{text}")
    body = "\n\n".join(parts)
    keys = [InlineKeyboardButton(text="🔕 Не присылать", callback_data="od:off")]
    if settings.webapp_url:
        from ..access import app_url   # here, not at the top: db imports this module
        keys.insert(0, InlineKeyboardButton(text="📔 Дневник", web_app=WebAppInfo(url=app_url(settings) + "?go=diary")))
    return body[:4000], InlineKeyboardMarkup(inline_keyboard=[keys])


async def ring(bot, db, settings, now: datetime) -> None:
    from ..access import Access   # here, not at the top: db imports this module
    access = Access(db, settings.allowed_users)
    for (user_id,) in await store._rows(db, "SELECT DISTINCT user_id FROM path_journal"):
        try:
            account, _ = await access.account(user_id)
            if account is None or not await is_on(db, user_id):
                continue
            local = now.astimezone(await user_tz(db, settings.timezone, account))
            day = local.date().isoformat()
            if not HOUR <= local.hour < UNTIL or await _sent(db, user_id) == day:
                continue
            found = pick(await journal.entries(db, user_id), local.date())
            if not found:
                continue
            body, kb = message(found[:4], settings)
            await bot.send_message(user_id, body, reply_markup=kb)
            await store._write(db, "INSERT INTO path_memory(user_id, last) VALUES (?,?) "
                                   "ON CONFLICT(user_id) DO UPDATE SET last=excluded.last", (user_id, day))
        except Exception as e:   # one person's trouble must not stop the others
            log.warning("Could not send «on this day»: %s", e)


def register(router: Router, db) -> None:
    @router.callback_query(F.data == "od:off")
    async def off(cb: CallbackQuery) -> None:
        await switch(db, cb.from_user.id, False)
        await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Больше не буду. Включить снова можно в приложении: «Настройки»", show_alert=True)
