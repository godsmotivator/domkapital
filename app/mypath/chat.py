"""«Мой путь» in the chat: marking by phrase or button, choosing habits, the evening reminder."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..tz import user_tz
from . import doubt, meditation, phrases, reminders, store
from .catalog import CATALOG, GROUPS

log = logging.getLogger(__name__)
OPEN_WORDS = {"мой путь", "привычки", "мои привычки"}


def _n(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").rstrip("0").rstrip(".")


def _days_word(n: int, weeks: bool = False) -> str:
    one, few, many = ("неделя", "недели", "недель") if weeks else ("день", "дня", "дней")
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def line(h: dict) -> str:
    out = f"{'✅' if h['done'] else '⬜'} {h['icon']} {h['name']}"
    if h["kind"] == "count":
        out += f": {_n(h['value'])} из {_n(h['target'])} {h['unit']}"
    elif h["kind"] == "week":
        out += f": {h['week']} из {_n(h['target'])} на этой неделе"
    if h["streak"] > 1:
        out += f" · 🔥 {h['streak']} {_days_word(h['streak'], h['kind'] == 'week')}"
    return out


class PathChat:
    """`account` and `money` come from the bot: whose ledger this is, and the money flow itself."""

    def __init__(self, db, settings, account) -> None:
        self.db, self.settings, self.account = db, settings, account

    async def today(self) -> tuple[date, object]:
        tz = await user_tz(self.db, self.settings.timezone, self.account())
        return datetime.now(timezone.utc).astimezone(tz).date(), tz

    async def today_view(self, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
        today, tz = await self.today()
        rows = await store.overview(self.db, user_id, self.account(), tz, today)
        if not rows:
            return ("🧭 Мой путь\n\nЗдесь привычки, которые прибавляют здоровья, энергии и денег. "
                    "Выберите для начала 3–5.",
                    InlineKeyboardMarkup(inline_keyboard=[[_button("➕ Выбрать привычки", "pw:cat")]]))
        rows = [h for h in rows if (h["today"] and not h["skipped"]) or h["done"]]
        if not rows:
            return ("🧭 Мой путь\n\nНа сегодня ничего не запланировано. Отдыхайте.",
                    InlineKeyboardMarkup(inline_keyboard=[[_button("➕ Привычки", "pw:cat")]]))
        done = sum(h["done"] for h in rows)
        text = "\n".join([f"🧭 Мой путь · сегодня {done} из {len(rows)}", "", *(line(h) for h in rows), "",
                          "Отмечайте кнопками или говорите: «сделал зарядку», «прошёл 8000 шагов»."])
        keys = [_button(f"{'✅' if h['done'] else '⬜'} {h['icon']} {h['name'][:18]}", f"pw:t:{h['id']}") for h in rows]
        kb = [keys[i:i + 2] for i in range(0, len(keys), 2)]
        kb.append([_button("➕ Привычки", "pw:cat")])
        return text, InlineKeyboardMarkup(inline_keyboard=kb)

    async def catalog_view(self, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
        chosen = {h["slug"] for h in await store.habits(self.db, user_id)}
        kb = []
        for group in GROUPS:
            kb.append([_button(f"— {group} —", "pw:none")])
            keys = [_button(f"{'✅' if h.slug in chosen else h.icon} {h.name}", f"pw:p:{h.slug}")
                    for h in CATALOG if h.group == group]
            kb += [keys[i:i + 2] for i in range(0, len(keys), 2)]
        kb.append([_button("Готово", "pw:today")])
        return ("Нажмите на привычку, чтобы добавить или убрать её. Свою можно добавить в приложении.",
                InlineKeyboardMarkup(inline_keyboard=kb))

    async def take(self, msg: Message, text: str) -> str | None:
        """Handle the habit part of a message. Returns what is left for the money flow (None: nothing)."""
        user_id = msg.from_user.id
        if phrases.clean(text) in OPEN_WORDS:
            body, kb = await self.today_view(user_id)
            await msg.answer(body, reply_markup=kb)
            return None
        chosen = await store.habits(self.db, user_id)
        found = phrases.find(text, chosen)
        if found is None:
            return text
        if found.ask_water:
            n = found.ask_water
            await msg.answer(f"«Вода {n}» — это покупка или выпитая вода?", reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[_button(f"💸 Трата {n}", f"pw:money:{n}"), _button(f"💧 Стаканы: {n}", f"pw:w:{n}")]]))
            return None
        # from here the habit phrase is ours: even if writing it down fails, it must not become an expense
        try:
            await self.record(msg, user_id, found.marks)
        except Exception:
            log.exception("Could not record a habit")
            await msg.answer("🧭 Не получилось отметить привычку. Отметьте её кнопкой: /path")
        return found.rest or None

    async def check(self, msg: Message, text: str) -> str:
        """The last look before something is written as money. Returns what may go there ("" = nothing)."""
        user_id = msg.from_user.id
        chosen = await store.habits(self.db, user_id)
        if not chosen:
            return text
        custom = await self.db.categories(self.account())
        learned = await self.db.learned(self.account())
        money, marks, ask = [], [], []
        first_day = ""
        for i, piece in enumerate(p for p in phrases._SPLIT.split(text.strip()) if p.strip(" .!…")):
            piece = piece.strip()
            said = phrases._DAY.search(phrases.clean(piece))
            if i == 0 and said:
                first_day = said[1]
            day = said[1] if said else first_day
            own = f"{day} {piece}" if day and not said else piece
            known = await store.phrase_habit(self.db, user_id, doubt.key_of(piece))
            habit = next((h for h in chosen if h["id"] == known), None)
            if habit:
                marks.append((own, habit))
            elif known != 0 and doubt.suspicious(piece, custom, learned):
                ask.append(own)
            else:
                money.append((i, piece))
        if not marks and not ask:
            return text
        for own, habit in marks:
            await self.apply_learned(msg, user_id, own, habit)
        for own in ask[:3]:
            await self.question(msg, user_id, own, chosen)
        left = ", ".join(p for _, p in money)
        if money and money[0][0] > 0 and first_day and not phrases._DAY.search(phrases.clean(money[0][1])):
            left = f"{first_day} {left}"   # the day was said once, for the whole message
        return left

    async def question(self, msg: Message, user_id: int, text: str, chosen: list[dict]) -> None:
        pid = await store.hold(self.db, user_id, text)
        keys = [_button(f"{h['icon']} {h['name'][:18]}", f"pw:q:{pid}:{h['id']}") for h in chosen]
        kb = [keys[i:i + 2] for i in range(0, len(keys), 2)]
        last = [_button("✖️ Не записывать", f"pw:q:{pid}:x")]
        if doubt.number_in(text) is not None:
            last.insert(0, _button("💸 Это трата", f"pw:q:{pid}:m"))
        await msg.answer(f"🤔 «{text}» — это привычка или трата? Пока ничего не записал.\n"
                         "Отвечу так же в следующий раз на такие слова.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[*kb, last]))

    async def apply_learned(self, msg: Message, user_id: int, text: str, habit: dict) -> None:
        """Mark a habit by a wording the person explained earlier."""
        n = doubt.number_in(text)
        unit = habit["unit"][:3]
        counts = habit["slug"] in ("steps", "water") or (unit and unit in doubt.normal(text))
        said = phrases._DAY.search(phrases.clean(text))
        mark = phrases.Mark(habit["id"], n if habit["kind"] == "count" and counts else None,
                            phrases._DAYS[said[1]] if said else 0)
        pid = await store.hold(self.db, user_id, text)
        await self.record(msg, user_id, [mark], forget=pid)

    async def record(self, msg: Message, user_id: int, marks: list[phrases.Mark], forget: int = 0) -> None:
        today, tz = await self.today()
        by_id = {h["id"]: h for h in await store.habits(self.db, user_id)}
        written, undo = [], []
        for m in marks:
            day = today - timedelta(days=m.days_ago)
            before, _ = await store.apply_mark(self.db, user_id, by_id[m.habit_id], day, m.value)
            written.append((m.habit_id, m.days_ago))
            undo.append([_button(f"↩️ Отменить: {by_id[m.habit_id]['name'][:20]}",
                                 f"pw:u:{m.habit_id}:{day.isoformat()}:{before:g}")])
        now = {h["id"]: h for h in await store.overview(self.db, user_id, self.account(), tz, today)}
        lines = ["🧭 Мой путь"]
        for habit_id, ago in dict.fromkeys(written):
            h = now[habit_id]
            when = {0: "", 1: " (за вчера)", 2: " (за позавчера)"}[ago]
            lines.append((line(h) if not ago else f"✅ {h['icon']} {h['name']}") + when)
        if forget:
            undo.append([_button("🙅 Это не привычка, забыть слова", f"pw:f:{forget}")])
        await msg.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=undo[:8]))


def register(router: Router, chat: PathChat, money) -> None:
    """Buttons and the /path command. `money(msg, text)` records an ordinary expense, without asking again."""
    db = chat.db

    async def show(cb: CallbackQuery, view: tuple[str, InlineKeyboardMarkup]) -> None:
        try:
            await cb.message.edit_text(view[0], reply_markup=view[1])
        except TelegramBadRequest:   # nothing changed
            pass

    @router.message(Command("path", "put"))
    async def path_cmd(msg: Message) -> None:
        body, kb = await chat.today_view(msg.from_user.id)
        await msg.answer(body, reply_markup=kb)

    @router.callback_query(F.data.startswith("pw:"))
    async def buttons(cb: CallbackQuery) -> None:
        user_id = cb.from_user.id
        _, action, *args = cb.data.split(":")
        if action == "today":
            await show(cb, await chat.today_view(user_id))
        elif action == "cat":
            await show(cb, await chat.catalog_view(user_id))
        elif action == "p" and args:
            old = next((h for h in await store.habits(db, user_id) if h["slug"] == args[0]), None)
            if old:
                await store.remove_habit(db, user_id, old["id"])
            elif await store.add_habit(db, user_id, slug=args[0]) is None:
                return await cb.answer("Не получилось добавить")
            await show(cb, await chat.catalog_view(user_id))
        elif action == "t" and args:
            h = await store.habit(db, user_id, int(args[0]))
            if h is None:
                return await cb.answer("Эта привычка уже убрана")
            today, _ = await chat.today()
            value = await store.value_of(db, h["id"], today)
            need = h["target"] if h["kind"] == "count" else 1
            if value >= need:
                after = 0
            else:
                after = value + 1 if h["slug"] == "water" else need
            await store.set_value(db, user_id, h["id"], today, after)
            await show(cb, await chat.today_view(user_id))
        elif action == "u" and len(args) == 3:
            h = await store.habit(db, user_id, int(args[0]))
            if h is None:
                return await cb.answer("Эта привычка уже убрана")
            await store.set_value(db, user_id, h["id"], date.fromisoformat(args[1]), float(args[2]))
            await cb.message.edit_text(f"↩️ Отменено: {h['icon']} {h['name']}")
        elif action == "q" and len(args) == 2:
            text = await store.held(db, user_id, int(args[0]), take=True)
            if text is None:
                return await cb.answer("Уже отвечено")
            await cb.message.edit_reply_markup(reply_markup=None)
            if args[1] == "m":
                await store.learn_phrase(db, user_id, doubt.key_of(text), 0)
                await money(cb.message, text)
            elif args[1] == "x":
                await cb.message.edit_text(f"✖️ Не записано: «{text}»")
            else:
                h = await store.habit(db, user_id, int(args[1]))
                if h is None:
                    return await cb.answer("Эта привычка уже убрана")
                await store.learn_phrase(db, user_id, doubt.key_of(text), h["id"])
                await chat.apply_learned(cb.message, user_id, text, h)
        elif action == "f" and args:
            text = await store.held(db, user_id, int(args[0]), take=True)
            if text is None:
                return await cb.answer("Уже забыто")
            await store.forget_phrase(db, user_id, doubt.key_of(text))
            await cb.message.edit_reply_markup(reply_markup=None)
            return await cb.answer("Забыл. Отметку можно снять в /path")
        elif action == "money" and args:
            await cb.message.edit_reply_markup(reply_markup=None)
            await money(cb.message, f"вода {int(args[0])}")
        elif action == "w" and args:
            water = next((h for h in await store.habits(db, user_id) if h["slug"] == "water"), None)
            if water is None:
                return await cb.answer("Эта привычка уже убрана")
            await cb.message.edit_reply_markup(reply_markup=None)
            await chat.record(cb.message, user_id, [phrases.Mark(water["id"], int(args[0]))])
        elif action == "d" and len(args) == 2:     # «done» under a reminder, for the day it was sent
            h = await store.habit(db, user_id, int(args[0]))
            if h is None:
                return await cb.answer("Эта привычка уже убрана")
            day = date.fromisoformat(args[1])
            await store.apply_mark(db, user_id, h, day, 1 if h["slug"] == "water" else None)
            value = await store.value_of(db, h["id"], day)
            note = f"{value:g} из {h['target']:g}" if h["kind"] == "count" else "отмечено"
            if h["slug"] != "water" or value >= h["target"]:
                old = cb.message.reply_markup.inline_keyboard if cb.message.reply_markup else []
                left = [r for r in old if r[0].callback_data != cb.data]
                if any(r[0].callback_data.startswith("pw:d:") for r in left):
                    await cb.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=left))
                else:
                    await cb.message.edit_text(f"✅ {h['icon']} {h['name']}: {note}")
            return await cb.answer(f"{h['name']}: {note}")
        elif action == "z" and args:
            now = datetime.now(timezone.utc)
            for habit_id in args[0].split(",")[:8]:
                if await store.habit(db, user_id, int(habit_id)):
                    await store.snooze(db, user_id, int(habit_id), reminders.later(now))
            await cb.message.edit_reply_markup(reply_markup=None)
            return await cb.answer("Напомню через 30 минут")
        elif action == "nr" and args:
            await store.set_habit(db, user_id, int(args[0]), times="", every=0)
            await cb.message.edit_reply_markup(reply_markup=None)
            return await cb.answer("Напоминания для этой привычки выключены")
        elif action == "here" and args:            # an answered bell is one drop in the bowl
            today, _ = await chat.today()
            count = await meditation.moment(db, user_id, today)
            await cb.message.edit_text(f"🙏 Вы здесь. Мгновений осознанности сегодня: {count}")
        elif action == "belloff":
            await meditation.set_bell(db, user_id, on=0)
            await cb.message.edit_reply_markup(reply_markup=None)
            return await cb.answer("Колокол выключен. Включить можно в приложении.")
        elif action == "off":
            await store.set_setting(db, user_id, "remind", 0)
            await cb.message.edit_reply_markup(reply_markup=None)
            return await cb.answer("Больше не напомню. Включить можно в приложении.")
        await cb.answer()
