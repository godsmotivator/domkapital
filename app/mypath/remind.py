"""One-off and repeating reminders about things to do: «напомни завтра в 10 позвонить маме».

Payments stay where they were, in the list of bills: a phrase about paying with a sum in it is not
taken here. Only a message that begins with «напомни» (a day or a time may come before it) is ours.
"""
from __future__ import annotations

import calendar
import logging
import re
from datetime import date, datetime, time, timedelta, timezone

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from ..parser import normalize_numbers
from ..tz import user_tz
from . import store

log = logging.getLogger(__name__)
MAX_TEXT, MAX_TASKS = 500, 200
KEEP_SENT = timedelta(days=7)       # a reminder that came and was not answered stays in the app this long
KEEP_DONE = timedelta(days=90)      # ticked things
PERIODS = {"": "", "day": "каждый день", "week": "каждую неделю", "month": "каждый месяц", "year": "каждый год"}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
          "ноября", "декабря"]
WEEKDAY_NAMES = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS path_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    at TEXT NOT NULL DEFAULT '',        -- UTC; '' while the person has not said when
    period TEXT NOT NULL DEFAULT '',
    dom INTEGER NOT NULL DEFAULT 0,     -- day of the month a monthly one keeps to
    sent INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS path_done (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    task_id INTEGER NOT NULL DEFAULT 0,
    text TEXT NOT NULL,
    day TEXT NOT NULL,                  -- the person's own day it was ticked
    done_at TEXT NOT NULL,              -- UTC
    at TEXT NOT NULL DEFAULT '',        -- what the reminder had, to bring it back
    period TEXT NOT NULL DEFAULT ''
);
"""


def _rx(pattern: str) -> re.Pattern:
    return re.compile(r"(?<![а-яёa-z])(?:" + pattern + r")(?![а-яёa-z])", re.IGNORECASE)


_ASK = _rx(r"(?:поставь(?:те)?\s+|сделай(?:те)?\s+|создай(?:те)?\s+)?напоминани[ея]|напомни(?:те|ть)?|напоминай(?:те)?")
_POLITE = re.compile(r"^(?:\s*[,:—–-]?\s*(?:мне|пожалуйста)(?![а-яё]))*\s*[,:.—–-]?\s*", re.IGNORECASE)
_PAYING = re.compile(r"(?<![а-яё])(?:(?:за|о|у|про|до)?плат(?!ь)|оплач|взнос|сч[её]т(?:а|у|ов)?(?![а-яё]))", re.IGNORECASE)
_INFINITIVE = re.compile(r"^[а-яё]+(?:ть|ти|чь)(?:ся)?(?![а-яё])", re.IGNORECASE)

_EVERY_WEEKDAY = _rx(r"кажд(?:ый|ую|ое)\s+(понедельник|вторник|сред[уа]|четверг|пятниц[уа]|суббот[уа]|воскресенье)")
_REPEATS = [("day", _rx(r"каждый\s+день|ежедневно|каждое\s+утро|каждый\s+вечер")),
            ("week", _rx(r"каждую\s+неделю|еженедельно")),
            ("month", _rx(r"каждый\s+месяц|ежемесячно|каждого\s+месяца")),
            ("year", _rx(r"каждый\s+год|ежегодно"))]
_AFTER = _rx(r"через\s+(?:(\d+(?:[.,]\d+)?)\s*)?(полчаса|пол\s+часа|полтора\s+часа|минут[уы]?|мин|час(?:а|ов)?|"
             r"день|дня|дней|недел[юиь]|месяц(?:а|ев)?)")
_NOT_A_TIME = r"(?!\s*(?:-?го|числ|раз|лари|руб|долл|евро|" + "|".join(MONTHS) + r"))"
_PART = r"(утра|дня|вечера|ночи)"
_CLOCKS = [
    re.compile(r"(?<![\d.:])(?:(?:в|во|на|к)\s+)?([01]?\d|2[0-3]):([0-5]\d)(?![\d:])(?:\s*" + _PART + r")?", re.IGNORECASE),
    _rx(r"(?:в|во|к)\s+([01]?\d|2[0-3])\.(00|1[3-9]|[2-5]\d)(?:\s*" + _PART + r")?"),
    _rx(r"(?:в|во|к)\s+([01]?\d|2[0-3])(?![\d.,:/])" + _NOT_A_TIME +
        r"(?:\s*(?:часов|часа|час|ч))?(?:\s+([0-5]\d)(?:\s*минут)?(?!\d)" + _NOT_A_TIME + r")?(?:\s*" + _PART + r")?"),
]
_NAMED = [(_rx(r"в\s+полдень"), 12), (_rx(r"в\s+полночь"), 0), (_rx(r"в\s+час\s+дня"), 13), (_rx(r"в\s+час\s+ночи"), 1)]
_DAYTIME = [(_rx(r"утром|с\s+утра"), 9, "утра"), (_rx(r"дн[её]м|в\s+обед"), 13, "дня"),
            (_rx(r"вечером"), 19, "вечера"), (_rx(r"ночью"), 23, "ночи")]


def _cut(text: str, m: re.Match) -> str:
    return (text[:m.start()] + " " + text[m.end():]).strip()


def _tidy(text: str) -> str:
    text = " ".join(text.split()).strip(" ,.;:—–-!")
    text = re.sub(r"^(?:о\s+том,?\s+)?что(?:бы)?\s+(?:надо\s+|нужно\s+)?|^(?:надо|нужно)\s+", "", text, flags=re.IGNORECASE)
    return (text[:1].upper() + text[1:])[:MAX_TEXT]


def _half_day(hour: int, part: str) -> int:
    if part in ("вечера", "дня") and hour < 12 and (part == "вечера" or hour <= 6):
        return hour + 12
    if part == "ночи" and hour == 12:
        return 0
    return hour


def _clock(text: str) -> tuple[time | None, bool, str]:
    """(time of day, was the half of the day said, the text without it)."""
    said = next(((hour, part, m) for rx, hour, part in _DAYTIME if (m := rx.search(text))), None)
    for rx, hour in _NAMED:
        if m := rx.search(text):
            return time(hour), True, _cut(text, m)
    for rx in _CLOCKS:
        if m := rx.search(text):
            hour, minute = int(m[1]), int(m[2] or 0)
            part = (m[3] or "").lower()
            text = _cut(text, m)
            if said:
                part = part or said[1]
                text = _DAYTIME_ANY.sub(" ", text).strip()
            if part:
                return time(_half_day(hour, part), minute), True, text
            if 1 <= hour <= 6:      # «в 5» is five in the afternoon far more often than at night
                hour += 12
            return time(hour, minute), False, text
    if said:
        return time(said[0]), True, _cut(text, said[2])
    return None, False, text


_DAYTIME_ANY = _rx(r"утром|с\s+утра|дн[её]м|вечером|ночью")


def _later_month(d: date, months: int, day: int) -> date:
    year, month = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(year, month + 1, min(day, calendar.monthrange(year, month + 1)[1]))


def following(at: datetime, period: str, dom: int) -> datetime:
    """The next time of a repeating reminder, keeping the clock time the person chose."""
    day = at.date()
    if period == "day":
        day += timedelta(days=1)
    elif period == "week":
        day += timedelta(days=7)
    else:
        day = _later_month(day, 1 if period == "month" else 12, dom or day.day)
    return datetime.combine(day, at.time(), at.tzinfo)


def parse(text: str, now: datetime) -> dict | None:
    """None: not a reminder of ours. Otherwise {what, at, period}; `at` is None when no time was said.

    `now` is the person's own clock.
    """
    from .. import bills   # here, not at the top: db imports this module
    text = " ".join(str(text).split()).rstrip(".!")
    found = _ASK.search(text)
    if not found:
        return None
    before, after = text[:found.start()], text[found.end():]
    after = after[_POLITE.match(after).end():]
    period_said = "напоминай" in found[0].lower()
    if before.strip():   # only a day or a time may stand in front of «напомни»
        rest = _AFTER.sub(" ", normalize_numbers(before))
        for rx in [*(r for _, r in _REPEATS), _EVERY_WEEKDAY]:
            rest = rx.sub(" ", rest)
        rest = _clock(rest)[2]
        rest = bills.find_date(rest, now.date())[1]
        if re.sub(r"(?<![а-яё])(?:пожалуйста|а|и|ещ[её])(?![а-яё])|\W", "", rest, flags=re.IGNORECASE):
            return None
    said = normalize_numbers(f"{before} {after}".strip())

    period, weekday = "", None
    if m := _EVERY_WEEKDAY.search(said):
        period, said = "week", _cut(said, m)
        stem = m[1].lower()[:3]
        weekday = next(i for i, name in enumerate(WEEKDAY_NAMES) if name.startswith(stem))
    for name, rx in _REPEATS:
        if not period and (m := rx.search(said)):
            # «каждое утро» and «каждый вечер» also name the time of day
            extra = " утром" if "утро" in m[0].lower() else " вечером" if "вечер" in m[0].lower() else ""
            period, said = name, _cut(said, m) + extra

    after_delta, after_day = None, None
    if m := _AFTER.search(said):
        unit, n = m[2].lower(), float((m[1] or "1").replace(",", "."))
        said = _cut(said, m)
        if unit.startswith("пол"):
            after_delta = timedelta(minutes=90 if unit.startswith("полтора") else 30)
        elif unit.startswith("мин"):
            after_delta = timedelta(minutes=n)
        elif unit.startswith("час"):
            after_delta = timedelta(hours=n)
        elif unit.startswith(("д",)):
            after_day = now.date() + timedelta(days=min(int(n), 3660))
        elif unit.startswith("нед"):
            after_day = now.date() + timedelta(weeks=min(int(n), 520))
        else:
            after_day = _later_month(now.date(), min(int(n), 120), now.day)
    clock, sure, said = _clock(said)
    due, said = bills.find_date(said, now.date())
    due = due or after_day
    what = _tidy(said)

    # money stays with the bills: «напомни оплатить интернет 50 15 числа», «напомни интернет 50»
    has_number, paying = bool(re.search(r"\d", what)), bool(_PAYING.search(what))
    if paying and has_number:
        return None
    if clock is None and after_delta is None and (paying or (has_number and not _INFINITIVE.match(what))):
        return None

    if after_delta is not None:
        return {"what": what, "at": (now + min(after_delta, timedelta(days=3660))).replace(second=0, microsecond=0),
                "period": period}
    if weekday is not None:
        due = now.date() + timedelta(days=(weekday - now.weekday()) % 7)
    if clock is None and due is None and not period and not period_said:
        return {"what": what, "at": None, "period": ""}

    day = due or now.date()
    at = datetime.combine(day, clock or time(9), now.tzinfo)
    if at <= now:
        if day == now.date() and clock and not sure and not period and weekday is None and clock.hour < 12 and at + timedelta(hours=12) > now:
            at += timedelta(hours=12)        # «сегодня в 9», said at noon
        elif weekday is not None:
            at = datetime.combine(day + timedelta(days=7), at.time(), now.tzinfo)
        elif period:
            at = following(at, period, at.day)
        elif due is None:
            at = datetime.combine(day + timedelta(days=1), at.time(), now.tzinfo)
        else:
            return {"what": what, "at": None, "period": ""}
    return {"what": what, "at": at, "period": period}


def utc(at: datetime) -> str:
    return at.astimezone(timezone.utc).isoformat(timespec="seconds")


def when(at: datetime, now: datetime) -> str:
    days = (at.date() - now.date()).days
    named = f"{at.day} {MONTHS[at.month - 1]}" + (f" {at.year}" if at.year != now.year else "")
    head = {0: "сегодня", 1: f"завтра, {named},", 2: f"послезавтра, {named},"}.get(days, named)
    return f"{head} в {at:%H:%M}"


_KEYS = ("id", "user_id", "text", "at", "period", "dom", "sent")


async def get(db, user_id: int, task_id: int) -> dict | None:
    rows = await store._rows(db, f"SELECT {', '.join(_KEYS)} FROM path_tasks WHERE id=? AND user_id=?",
                             (task_id, user_id))
    return dict(zip(_KEYS, rows[0])) if rows else None


async def tasks(db, user_id: int) -> list[dict]:
    """Waiting ones first, the soonest at the top; those without a time and those already sent after them."""
    rows = await store._rows(db, f"SELECT {', '.join(_KEYS)} FROM path_tasks WHERE user_id=? "
                                 "ORDER BY sent, at='', at LIMIT ?", (user_id, MAX_TASKS))
    return [dict(zip(_KEYS, r)) for r in rows]


async def add(db, user_id: int, text: str, at: datetime | None, period: str = "") -> int | None:
    """None: there are too many already."""
    rows = await store._rows(db, "SELECT COUNT(*) FROM path_tasks WHERE user_id=? AND sent=0", (user_id,))
    if rows[0][0] >= MAX_TASKS:
        return None
    cur = await store._write(db, "INSERT INTO path_tasks(user_id, text, at, period, dom) VALUES (?,?,?,?,?)",
                             (user_id, text[:MAX_TEXT], utc(at) if at else "", period, at.day if at else 0))
    return cur.lastrowid


async def change(db, user_id: int, task_id: int, text: str, at: datetime | None, period: str) -> bool:
    cur = await store._write(db, "UPDATE path_tasks SET text=?, at=?, period=?, dom=?, sent=0 WHERE id=? AND user_id=?",
                             (text[:MAX_TEXT], utc(at) if at else "", period, at.day if at else 0, task_id, user_id))
    return cur.rowcount > 0


async def delete(db, user_id: int, task_id: int) -> bool:
    cur = await store._write(db, "DELETE FROM path_tasks WHERE id=? AND user_id=?", (task_id, user_id))
    return cur.rowcount > 0


async def _log_done(db, row: dict, now: datetime, at: str) -> None:
    await store._write(db, "INSERT INTO path_done(user_id, task_id, text, day, done_at, at, period) VALUES (?,?,?,?,?,?,?)",
                       (row["user_id"], row["id"], row["text"], now.date().isoformat(), utc(now), at, row["period"]))


async def done(db, user_id: int, task_id: int, now: datetime) -> bool:
    """Ticked in the app. A repeating one can be ticked on its own day, before it has rung: that ring is skipped."""
    row = await get(db, user_id, task_id)
    if row is None:
        return False
    if row["period"]:
        if not row["at"]:
            return False
        at = datetime.fromisoformat(row["at"]).astimezone(now.tzinfo)
        if at.date() != now.date():
            return False
        await store._write(db, "UPDATE path_tasks SET at=? WHERE id=? AND user_id=?",
                           (utc(following(at, row["period"], row["dom"])), task_id, user_id))
    else:
        await delete(db, user_id, task_id)
    await _log_done(db, row, now, row["at"])
    return True


async def finished(db, user_id: int, limit: int = 100) -> list[dict]:
    keys = ("id", "task_id", "text", "day", "done_at", "at", "period")
    return [dict(zip(keys, r)) for r in await store._rows(
        db, f"SELECT {', '.join(keys)} FROM path_done WHERE user_id=? ORDER BY done_at DESC, id DESC LIMIT ?",
        (user_id, limit))]


async def undone(db, user_id: int, done_id: int, now: datetime) -> bool:
    """A tick taken back: the thing returns to where it was."""
    rows = await store._rows(db, "SELECT task_id, text, at, period FROM path_done WHERE id=? AND user_id=?",
                             (done_id, user_id))
    if not rows:
        return False
    task_id, text, at, period = rows[0]
    then = datetime.fromisoformat(at).astimezone(now.tzinfo) if at else None
    if period:
        if then and then > now:     # the skipped ring is wanted again; a passed one is not sent twice
            await store._write(db, "UPDATE path_tasks SET at=? WHERE id=? AND user_id=?", (at, task_id, user_id))
    else:
        cur = await store._write(db, "INSERT INTO path_tasks(user_id, text, at, period, dom, sent) VALUES (?,?,?,?,?,?)",
                                 (user_id, text, at, "", then.day if then else 0, int(bool(then and then <= now))))
        if not cur.rowcount:
            return False
    await store._write(db, "DELETE FROM path_done WHERE id=? AND user_id=?", (done_id, user_id))
    return True


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _open(settings) -> list[InlineKeyboardButton]:
    if not settings.webapp_url:
        return []
    from ..access import app_url   # here, not at the top: db imports this module
    return [InlineKeyboardButton(text="⏰ Все напоминания", web_app=WebAppInfo(url=app_url(settings) + "?go=remind"))]


async def ring(bot, db, settings, now: datetime) -> None:
    """Send what is due. A late reminder is still sent: better late than never."""
    from ..access import Access   # here, not at the top: db imports this module
    await store._write(db, "DELETE FROM path_tasks WHERE sent=1 AND at<?", (utc(now - KEEP_SENT),))
    await store._write(db, "DELETE FROM path_done WHERE done_at<?", (utc(now - KEEP_DONE),))
    due = await store._rows(db, f"SELECT {', '.join(_KEYS)} FROM path_tasks WHERE sent=0 AND at<>'' AND at<=? "
                                "ORDER BY at LIMIT 100", (utc(now),))
    access = Access(db, settings.allowed_users)
    for row in (dict(zip(_KEYS, r)) for r in due):
        try:
            account, _ = await access.account(row["user_id"])
            if account is None:
                continue
            keys = [_button("✅ Готово", f"rm:ok:{row['id']}"), _button("⏰ +1 час", f"rm:h:{row['id']}"),
                    _button("📅 Завтра в 9", f"rm:t:{row['id']}")]
            await bot.send_message(row["user_id"], f"⏰ Напоминаю:\n{row['text']}",
                                   reply_markup=InlineKeyboardMarkup(inline_keyboard=[keys]))
            if row["period"]:
                tz = await user_tz(db, settings.timezone, account)
                at = datetime.fromisoformat(row["at"]).astimezone(tz)
                while at <= now:      # after a long pause one message is enough, not one for every missed day
                    at = following(at, row["period"], row["dom"])
                await store._write(db, "UPDATE path_tasks SET at=? WHERE id=?", (utc(at), row["id"]))
            else:
                await store._write(db, "UPDATE path_tasks SET sent=1 WHERE id=?", (row["id"],))
        except Exception as e:   # one person's trouble must not stop the others
            log.warning("Could not send a reminder: %s", e)


class RemindChat:
    """`account` comes from the bot: whose ledger this is, and so whose clock."""

    def __init__(self, db, settings, account) -> None:
        self.db, self.settings, self.account = db, settings, account

    async def now(self) -> datetime:
        return datetime.now(timezone.utc).astimezone(await user_tz(self.db, self.settings.timezone, self.account()))

    async def listing(self, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
        now = await self.now()
        rows = [t for t in await tasks(self.db, user_id) if not t["sent"]]
        if not rows:
            return ("⏰ Напоминаний пока нет.\nСкажите, например: «напомни завтра в 10 позвонить маме».",
                    InlineKeyboardMarkup(inline_keyboard=[_open(self.settings)] if _open(self.settings) else []))
        lines, keys = ["⏰ Напоминания"], []
        for i, t in enumerate(rows[:15], 1):
            at = when(datetime.fromisoformat(t["at"]).astimezone(now.tzinfo), now) if t["at"] else "без времени"
            every = f", {PERIODS[t['period']]}" if t["period"] else ""
            lines.append(f"{i}. {t['text'][:100]} — {at}{every}")
            keys.append(_button(f"❌ {i}", f"rm:del:{t['id']}"))
        kb = [keys[i:i + 5] for i in range(0, len(keys), 5)]
        if _open(self.settings):
            kb.append(_open(self.settings))
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb)

    async def saved(self, user_id: int, task_id: int) -> tuple[str, InlineKeyboardMarkup]:
        t, now = await get(self.db, user_id, task_id), await self.now()
        at = datetime.fromisoformat(t["at"]).astimezone(now.tzinfo)
        every = f"\nПовторяется {PERIODS[t['period']]}." if t["period"] else ""
        kb = [[_button("❌ Отменить", f"rm:del:{task_id}")]]
        if _open(self.settings):
            kb[0] += _open(self.settings)
        return f"⏰ Напомню {when(at, now)}:\n{t['text']}{every}", InlineKeyboardMarkup(inline_keyboard=kb)

    async def take(self, msg: Message, text: str) -> bool:
        """True: the message was about a reminder and nothing else should look at it."""
        user_id = msg.from_user.id
        if " ".join(text.lower().split()).strip(" .!?") in ("напоминания", "мои напоминания"):
            body, kb = await self.listing(user_id)
            await msg.answer(body, reply_markup=kb)
            return True
        found = parse(text, await self.now())
        if found is None:
            return False
        if not found["what"]:
            await msg.answer("⏰ О чём напомнить? Например: «напомни завтра в 10 позвонить маме».")
            return True
        task_id = await add(self.db, user_id, found["what"], found["at"], found["period"])
        if task_id is None:
            await msg.answer("⏰ Напоминаний уже очень много. Уберите лишние: «мои напоминания».")
            return True
        if found["at"] is None:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [_button("Через час", f"rm:w:{task_id}:h"), _button("Вечером в 19", f"rm:w:{task_id}:e")],
                [_button("Завтра в 9", f"rm:w:{task_id}:m"), _button("✖️ Не надо", f"rm:del:{task_id}")]])
            await msg.answer(f"⏰ Когда напомнить?\n{found['what']}\n"
                             "Или скажите целиком: «напомни в пятницу в 15:00 …».", reply_markup=kb)
            return True
        body, kb = await self.saved(user_id, task_id)
        await msg.answer(body, reply_markup=kb)
        return True


def register(router: Router, chat: RemindChat) -> None:
    db = chat.db

    @router.message(F.text.regexp(r"^/reminders(@\w+)?$"))
    async def command(msg: Message) -> None:
        body, kb = await chat.listing(msg.from_user.id)
        await msg.answer(body, reply_markup=kb)

    @router.callback_query(F.data.startswith("rm:"))
    async def buttons(cb: CallbackQuery) -> None:
        user_id = cb.from_user.id
        _, action, *args = cb.data.split(":")
        row = await get(db, user_id, int(args[0])) if args else None
        if row is None:
            return await cb.answer("Этого напоминания уже нет")
        now = await chat.now()
        tomorrow = datetime.combine(now.date() + timedelta(days=1), time(9), now.tzinfo)
        if action == "del":
            await delete(db, user_id, row["id"])
            await cb.message.edit_text(f"🗑 Напоминание убрано: {row['text']}")
        elif action == "ok":
            await _log_done(db, row, now, "" if row["period"] else row["at"])
            if not row["period"]:
                await delete(db, user_id, row["id"])
            await cb.message.edit_text(f"✅ Сделано: {row['text']}")
        elif action in ("h", "t"):
            at = now + timedelta(hours=1) if action == "h" else tomorrow
            if row["period"]:       # the series goes on as it was; only this one time is postponed
                await add(db, user_id, row["text"], at)
            else:
                await change(db, user_id, row["id"], row["text"], at, "")
            await cb.message.edit_text(f"⏰ Отложил, напомню {when(at, now)}:\n{row['text']}")
        elif action == "w" and len(args) == 2:
            evening = datetime.combine(now.date(), time(19), now.tzinfo)
            at = {"h": now + timedelta(hours=1), "m": tomorrow,
                  "e": evening if evening > now else evening + timedelta(days=1)}.get(args[1], tomorrow)
            await change(db, user_id, row["id"], row["text"], at, "")
            body, kb = await chat.saved(user_id, row["id"])
            await cb.message.edit_text(body, reply_markup=kb)
        await cb.answer()
