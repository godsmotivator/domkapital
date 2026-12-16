"""Ideas and notes: what a person says or types after the word «идея» or «заметка».

The same rule as for the diary: a message is taken only when it says so at its very start, or right
after the person asked to dictate.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from ..tz import user_tz
from . import store

MAX_MEMO = 4000
WAIT = timedelta(minutes=10)
KINDS = {"idea": ("💡", "идею"), "note": ("📝", "заметку")}

SCHEMA = """
CREATE TABLE IF NOT EXISTS path_memos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    day TEXT NOT NULL,
    at TEXT NOT NULL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS path_memo_wait (
    user_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    until TEXT NOT NULL
);
"""

_START = re.compile(
    r"^\W*(?P<verb>(?:за|до)пиши(?:те)?\s+|добавь(?:те)?\s+|сохрани(?:те)?\s+|записать\s+|нов(?:ая|ую)\s+)?"
    r"(?P<prep>в\s+)?(?P<kind>идея|идею|идеи|заметка|заметку|заметки)(?![\w-])"
    r"(?P<mark>\s*[:.,!\-—–]+)?\s*(?P<body>.*)$",
    re.IGNORECASE | re.DOTALL)
_PRICE = re.compile(r"\d[\d\s.,]*(?:лари|ларов|рубл\w*|доллар\w*|евро|сум\w*|тенге|gel|usd|₾|\$|€|₽)?\W*$", re.IGNORECASE)
_SHOW = {"идеи": "idea", "мои идеи": "idea", "заметки": "note", "мои заметки": "note"}


def parse(text: str) -> tuple[str, str] | None:
    """None: not ours. (kind, ""): the person wants to dictate next. Otherwise (kind, the text)."""
    found = _START.match(text.strip())
    if not found:
        return None
    body = found["body"].strip()
    said_so = found["verb"] or found["prep"] or found["mark"]
    if not said_so and len(body.split()) <= 5 and _PRICE.search(body):
        return None            # «идея подарка 50 лари» may well be money
    kind = "idea" if found["kind"].lower().startswith("иде") else "note"
    return kind, body[:1].upper() + body[1:]


async def add(db, user_id: int, kind: str, day: date, text: str, at: datetime) -> int:
    cur = await store._write(db, "INSERT INTO path_memos(user_id, kind, day, at, text) VALUES (?,?,?,?,?)",
                             (user_id, kind, day.isoformat(), at.isoformat(timespec="seconds"), text[:MAX_MEMO]))
    return cur.lastrowid


async def memos(db, user_id: int, limit: int = 2000) -> list[dict]:
    keys = ("id", "kind", "day", "at", "text", "done")
    return [dict(zip(keys, r)) for r in await store._rows(
        db, f"SELECT {', '.join(keys)} FROM path_memos WHERE user_id=? ORDER BY done, at DESC, id DESC LIMIT ?",
        (user_id, limit))]


async def get(db, user_id: int, memo_id: int) -> str | None:
    rows = await store._rows(db, "SELECT text FROM path_memos WHERE id=? AND user_id=?", (memo_id, user_id))
    return rows[0][0] if rows else None


async def update(db, user_id: int, memo_id: int, **fields) -> bool:
    if await get(db, user_id, memo_id) is None:
        return False
    for column, value in fields.items():
        if column not in ("text", "done", "kind"):
            raise KeyError(column)
        await store._write(db, f"UPDATE path_memos SET {column}=? WHERE id=? AND user_id=?", (value, memo_id, user_id))
    return True


async def delete(db, user_id: int, memo_id: int) -> bool:
    cur = await store._write(db, "DELETE FROM path_memos WHERE id=? AND user_id=?", (memo_id, user_id))
    return cur.rowcount > 0


async def wait(db, user_id: int, kind: str, now: datetime) -> None:
    await store._write(db, "INSERT INTO path_memo_wait(user_id, kind, until) VALUES (?,?,?) "
                           "ON CONFLICT(user_id) DO UPDATE SET kind=excluded.kind, until=excluded.until",
                       (user_id, kind, (now + WAIT).isoformat()))


async def waiting(db, user_id: int, now: datetime) -> str | None:
    """The kind the person was asked to dictate, if that is still fresh. Asked once, answered once."""
    rows = await store._rows(db, "SELECT kind, until FROM path_memo_wait WHERE user_id=?", (user_id,))
    if not rows:
        return None
    await stop_waiting(db, user_id)
    return rows[0][0] if datetime.fromisoformat(rows[0][1]) >= now else None


async def stop_waiting(db, user_id: int) -> None:
    await store._write(db, "DELETE FROM path_memo_wait WHERE user_id=?", (user_id,))


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


class MemoChat:
    def __init__(self, db, settings, account) -> None:
        self.db, self.settings, self.account = db, settings, account

    def _open(self) -> list[InlineKeyboardButton]:
        if not self.settings.webapp_url:
            return []
        from ..access import app_url   # here, not at the top: db imports this module
        return [InlineKeyboardButton(text="💡 Открыть", web_app=WebAppInfo(url=app_url(self.settings) + "?go=ideas"))]

    async def listing(self, user_id: int, kind: str) -> tuple[str, InlineKeyboardMarkup]:
        rows = [m for m in await memos(self.db, user_id) if m["kind"] == kind and not m["done"]]
        icon, word = KINDS[kind]
        title = "Идеи" if kind == "idea" else "Заметки"
        lines = [f"{icon} {title}: {len(rows)}"] + [f"• {m['text'][:200]}" for m in rows[:15]]
        if not rows:
            lines = [f"{icon} Пока пусто. Скажите «{'идея' if kind == 'idea' else 'заметка'}: …»."]
        opener = self._open()
        return "\n".join(lines)[:3900], InlineKeyboardMarkup(inline_keyboard=[opener] if opener else [])

    async def take(self, msg: Message, text: str) -> bool:
        """True: the message is an idea or a note and nothing else should look at it."""
        user_id = msg.from_user.id
        now = datetime.now(timezone.utc)
        show = _SHOW.get(" ".join(text.lower().split()).strip(" .!?"))
        if show:
            body, kb = await self.listing(user_id, show)
            await msg.answer(body, reply_markup=kb)
            return True
        found, dictated = parse(text), False
        if found is None:
            kind = await waiting(self.db, user_id, now)
            if not kind:
                return False
            said = text.strip()
            found, dictated = (kind, said[:1].upper() + said[1:]), True
        kind, body = found
        icon, word = KINDS[kind]
        if not body:
            await wait(self.db, user_id, kind, now)
            await msg.answer(f"{icon} Слушаю. Наговорите или напишите одним сообщением, я сохраню {word}.",
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[[_button("✖️ Отмена", "mm:x")]]))
            return True
        await stop_waiting(self.db, user_id)
        today = now.astimezone(await user_tz(self.db, self.settings.timezone, self.account())).date()
        memo_id = await add(self.db, user_id, kind, today, body, now)
        kb = [[_button("🗑 Удалить", f"mm:d:{memo_id}"), *self._open()]]
        if dictated and len(body) <= 100 and re.search(r"\d", body):
            kb.append([_button("💸 Это трата", f"mm:$:{memo_id}")])
        await msg.answer(f"{icon} Сохранил {word}.", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
        return True


def register(router: Router, chat: MemoChat, money) -> None:
    """The buttons under a saved one. `money(msg, text)` records an ordinary expense."""
    db = chat.db

    @router.message(F.text.regexp(r"^/ideas(@\w+)?$"))
    async def command(msg: Message) -> None:
        body, kb = await chat.listing(msg.from_user.id, "idea")
        await msg.answer(body, reply_markup=kb)

    @router.callback_query(F.data.startswith("mm:"))
    async def buttons(cb: CallbackQuery) -> None:
        user_id = cb.from_user.id
        _, action, *args = cb.data.split(":")
        if action == "x":
            await stop_waiting(db, user_id)
            await cb.message.edit_text("Хорошо, ничего не записываю.")
        elif action == "d" and args:
            if not await delete(db, user_id, int(args[0])):
                return await cb.answer("Этой записи уже нет")
            await cb.message.edit_text("🗑 Удалено.")
        elif action == "$" and args:
            text = await get(db, user_id, int(args[0]))
            if text is None:
                return await cb.answer("Этой записи уже нет")
            await delete(db, user_id, int(args[0]))
            await cb.message.edit_text("Убрал из записей и записываю как трату.")
            await money(cb.message, text)
        await cb.answer()
