"""The diary: what a person says or types to the bot after the word «дневник».

A message goes to the diary only when it says so at its very start, or right after the person asked
to dictate. Everything else is left to the habits and the money records, as before.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from ..tz import user_tz
from . import store

MAX_ENTRY = 4000
WAIT = timedelta(minutes=10)
MOODS = ["😣", "😕", "😐", "🙂", "😌"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS path_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    at TEXT NOT NULL,
    text TEXT NOT NULL,
    mood INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS path_journal_wait (
    user_id INTEGER PRIMARY KEY,
    until TEXT NOT NULL
);
"""

_START = re.compile(
    r"^\W*(?P<verb>(?:за|до)пиши(?:те)?\s+|добавь(?:те)?\s+|записать\s+|новая\s+запись\s+|запись\s+)?"
    r"(?P<prep>в\s+)?(?:(?:мой|личный)\s+)?дневник(?:е)?(?![\w-])(?P<mark>\s*[:.,!\-—–]+)?\s*(?P<body>.*)$",
    re.IGNORECASE | re.DOTALL)
_PRICE = re.compile(r"\d[\d\s.,]*(?:лари|ларов|рубл\w*|доллар\w*|евро|сум\w*|тенге|gel|usd|₾|\$|€|₽)?\W*$", re.IGNORECASE)


def parse(text: str) -> str | None:
    """None: not for the diary. "": the person wants to dictate next. Otherwise the entry itself."""
    found = _START.match(text.strip())
    if not found:
        return None
    body = found["body"].strip()
    said_so = found["verb"] or found["prep"] or found["mark"]
    if not said_so and len(body.split()) <= 5 and _PRICE.search(body):
        return None            # «дневник школьный 12 лари» is something bought
    return body[:1].upper() + body[1:]


async def add(db, user_id: int, day: date, text: str, at: datetime, mood: int = 0) -> int:
    cur = await store._write(db, "INSERT INTO path_journal(user_id, day, at, text, mood) VALUES (?,?,?,?,?)",
                             (user_id, day.isoformat(), at.isoformat(timespec="seconds"), text[:MAX_ENTRY], mood))
    return cur.lastrowid


async def entries(db, user_id: int, limit: int = 3000) -> list[dict]:
    keys = ("id", "day", "at", "text", "mood")
    return [dict(zip(keys, r)) for r in await store._rows(
        db, f"SELECT {', '.join(keys)} FROM path_journal WHERE user_id=? ORDER BY at DESC, id DESC LIMIT ?",
        (user_id, limit))]


async def entry(db, user_id: int, entry_id: int) -> str | None:
    rows = await store._rows(db, "SELECT text FROM path_journal WHERE id=? AND user_id=?", (entry_id, user_id))
    return rows[0][0] if rows else None


async def update(db, user_id: int, entry_id: int, **fields) -> bool:
    if await entry(db, user_id, entry_id) is None:
        return False
    for column, value in fields.items():
        if column not in ("text", "mood"):
            raise KeyError(column)
        await store._write(db, f"UPDATE path_journal SET {column}=? WHERE id=? AND user_id=?",
                           (value, entry_id, user_id))
    return True


async def delete(db, user_id: int, entry_id: int) -> bool:
    cur = await store._write(db, "DELETE FROM path_journal WHERE id=? AND user_id=?", (entry_id, user_id))
    return cur.rowcount > 0


async def wait(db, user_id: int, now: datetime) -> None:
    await store._write(db, "INSERT INTO path_journal_wait(user_id, until) VALUES (?,?) "
                           "ON CONFLICT(user_id) DO UPDATE SET until=excluded.until",
                       (user_id, (now + WAIT).isoformat()))


async def waiting(db, user_id: int, now: datetime) -> bool:
    """Was the person asked to dictate, and is it still fresh? Asked once, answered once."""
    rows = await store._rows(db, "SELECT until FROM path_journal_wait WHERE user_id=?", (user_id,))
    if not rows:
        return False
    await stop_waiting(db, user_id)
    return datetime.fromisoformat(rows[0][0]) >= now


async def stop_waiting(db, user_id: int) -> None:
    await store._write(db, "DELETE FROM path_journal_wait WHERE user_id=?", (user_id,))


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


class JournalChat:
    """`account` comes from the bot: whose ledger this is, and so whose clock."""

    def __init__(self, db, settings, account) -> None:
        self.db, self.settings, self.account = db, settings, account

    def saved_keys(self, entry_id: int, money: bool) -> InlineKeyboardMarkup:
        kb = [[_button(face, f"jr:m:{entry_id}:{i}") for i, face in enumerate(MOODS, 1)]]
        last = [_button("🗑 Удалить", f"jr:d:{entry_id}")]
        if self.settings.webapp_url:
            from ..access import app_url   # here, not at the top: db imports this module
            last.append(InlineKeyboardButton(text="📔 Открыть", web_app=WebAppInfo(url=app_url(self.settings) + "?go=diary")))
        kb.append(last)
        if money:   # it was taken as the dictated entry; if it was a purchase, one press fixes that
            kb.append([_button("💸 Это трата, а не дневник", f"jr:$:{entry_id}")])
        return InlineKeyboardMarkup(inline_keyboard=kb)

    async def take(self, msg: Message, text: str) -> bool:
        """True: the message is the diary's and nothing else should look at it."""
        user_id = msg.from_user.id
        now = datetime.now(timezone.utc)
        body = parse(text)
        dictated = False
        if body is None:
            if not await waiting(self.db, user_id, now):
                return False
            body, dictated = text.strip(), True
        elif not body:
            await wait(self.db, user_id, now)
            await msg.answer("📔 Слушаю. Наговорите или напишите одним сообщением, я сохраню его в дневник.",
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[[_button("✖️ Отмена", "jr:x")]]))
            return True
        else:
            await stop_waiting(self.db, user_id)
        today = now.astimezone(await user_tz(self.db, self.settings.timezone, self.account())).date()
        entry_id = await add(self.db, user_id, today, body, now)
        long = "" if len(body) <= MAX_ENTRY else f" Сохранил первые {MAX_ENTRY} знаков."
        await msg.answer(f"📔 Записал в дневник.{long} Как настроение?",
                         reply_markup=self.saved_keys(entry_id, dictated and bool(re.search(r"\d", body)) and len(body) <= 100))
        return True


def register(router: Router, chat: JournalChat, money) -> None:
    """The buttons under a saved entry. `money(msg, text)` records an ordinary expense."""
    db = chat.db

    @router.callback_query(F.data.startswith("jr:"))
    async def buttons(cb: CallbackQuery) -> None:
        user_id = cb.from_user.id
        _, action, *args = cb.data.split(":")
        if action == "x":
            await stop_waiting(db, user_id)
            await cb.message.edit_text("📔 Хорошо, ничего не записываю.")
        elif action == "m" and len(args) == 2:
            if not await update(db, user_id, int(args[0]), mood=max(1, min(5, int(args[1])))):
                return await cb.answer("Этой записи уже нет")
            await cb.message.edit_text(f"📔 Записал в дневник. Настроение: {MOODS[int(args[1]) - 1]}")
        elif action == "d" and args:
            if not await delete(db, user_id, int(args[0])):
                return await cb.answer("Этой записи уже нет")
            await cb.message.edit_text("🗑 Запись из дневника удалена.")
        elif action == "$" and args:
            text = await entry(db, user_id, int(args[0]))
            if text is None:
                return await cb.answer("Этой записи уже нет")
            await delete(db, user_id, int(args[0]))
            await cb.message.edit_text("📔 Убрал из дневника и записываю как трату.")
            await money(cb.message, text)
        await cb.answer()
