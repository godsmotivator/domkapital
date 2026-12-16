from __future__ import annotations

import asyncio
import logging
import os
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (BufferedInputFile, CallbackQuery, ChatMemberUpdated, InlineKeyboardButton,
                           InlineKeyboardMarkup, MenuButtonCommands,
                           MenuButtonWebApp, Message, WebAppInfo)
from aiohttp import web

from . import alerts, ask, bills, debts, extras, shopchat, shopping
from .access import INVITE_DAYS, MODES, Access, app_url
from . import chatlog, maincur
from .api import make_app
from .categories import (UNSAVINGS, ALL_CATEGORIES, EXTRA_CATEGORIES, INCOME, OTHER, SAVINGS, apply_custom, apply_learned,
                         find_category, phrase_key)
from .currencies import SYMBOLS
from .config import Settings, load_settings
from .db import Database
from .digest import build_digest
from .llm import LLMClient, guess_unknown
from .mypath import chat as path_chat, journal as path_journal, reminders as path_reminders
from .mypath import memo as path_memo, onthisday as path_onthisday, remind as path_remind
from .parser import Expense, normalize_numbers, normalize_speech, parse_simple
from .rates import RateService, convert, valuate
from .recurring import create_rules, describe, parse_command, run_due
from .offsite import owner_copy
from .reconcile import parse_actual
from .outlook import goal_progress, piggy_worth
from .scheduler import BACKUP_CAPTION, run_forever
from .security import RateLimiter, private_files
from .tags import extract_meta
from .periods import PERIODS, period_range
from .tz import user_tz

log = logging.getLogger(__name__)
MAX_TEXT, MAX_VOICE_SECONDS, MAX_VOICE_BYTES = 1000, 180, 5 * 1024 * 1024
# (account id, role) of whoever sent the update being handled; set by the gate in build_router
ACCESS: ContextVar[tuple[int, str]] = ContextVar("access")


def acc() -> int:
    return ACCESS.get()[0]


async def set_app_button(bot: Bot, settings: Settings, chat_id: int, enabled: bool = True) -> None:
    """The «Приложение» button is shown only in the chats of people who have access."""
    if not settings.webapp_url:
        return
    button = MenuButtonWebApp(text="Приложение", web_app=WebAppInfo(url=app_url(settings))) if enabled \
        else MenuButtonCommands()
    try:
        await bot.set_chat_menu_button(chat_id=chat_id, menu_button=button)
    except Exception as e:  # e.g. the person has not opened the chat yet
        log.warning("Could not set the menu button: %s", e)

HELP = (
    "Привет! Я Domkapital — бот учёта расходов и доходов.\n\n"
    "Пишите текстом или голосом:\n"
    "• кофе 8\n• такси 12 и продукты 64\n• вчера обед 350\n• +50000 зарплата\n"
    "• в копилку 100 / из копилки 30\n• в копилку 0.01 btc (крипта, курс подставится сам)\n• куртка 50 usd по курсу 2.7 (в другой валюте, курс по желанию)\n\n"
    "Команды:\n"
    "/stats — статистика (сегодня, неделя, месяц, год)\n"
    "/last — последние записи, их можно удалить\n"
    "/undo — отменить последнюю запись\n"
    "/piggy — копилка\n"
    "/bills — список оплат (пример: «оплатить интернет 50 15 числа каждый месяц»)\n"
    "/repeat — повторяющиеся платежи (пример: «каждый месяц 5 числа аренда 1200»)\n"
    "/week — итог недели, /digest off — не присылать его по воскресеньям\n"
    "/tags — траты по тегам (пример: «такси 12 #отпуск (из аэропорта)»)\n"
    "/balance — сверить баланс (пример: «на руках 11» или «наличные 40, карта 25»)\n"
    "/signals — сигналы по курсу (пример: «напиши, когда SOL будет выше 200»)\n"
    "Можно просто спросить: «сколько ушло на такси в этом месяце?», «на чём сэкономить?»\n"
    "/list — список покупок (пример: «купить молоко, хлеб»; список без цен, в столбик или через запятую, добавится сам)\n"
    "/debts — долги (пример: «дал в долг Гиоргию 100 до пятницы», «занял у Нино 200»)\n"
    "/backup — копия ваших данных файлом (владельцу, и так приходит раз в неделю)\n"
    "/users — пригласить или отключить людей (только владелец)\n"
    "/path — «Мой путь»: привычки для здоровья, энергии и денег («сделал зарядку»)\n"
    "/diary — дневник: скажите «дневник» и говорите\n"
    "/reminders — напоминания: «напомни завтра в 10 позвонить маме»\n"
    "/ideas — идеи: «идея: …»; заметки: «заметка: …»\n"
    "/budget — лимиты по категориям (например: /budget продукты 20000)\n"
    "/tz — часовой пояс (например: /tz Europe/Moscow)\n"
    "/export — выгрузка в CSV (открывается в Excel)\n\n"
    "Под каждой записью есть кнопки: отменить и сменить категорию."
)


def fmt(amount: float) -> str:
    if 0 < abs(amount) < 1:  # crypto quantities: 0.00512 BTC
        return f"{amount:.8f}".rstrip("0").rstrip(".")
    s = f"{amount:,.2f}".replace(",", " ")
    return s.rstrip("0").rstrip(".") if "." in s else s


VIEW: ContextVar[maincur.View] = ContextVar("view", default=maincur.View())


def bar(share: float, width: int = 10) -> str:
    filled = max(1, round(share * width)) if share > 0 else 0
    return "🟦" * filled + "⬜" * (width - filled)


def build_router(settings: Settings, db: Database, llm: LLMClient | None, rates: RateService | None = None) -> Router:
    router = Router()
    cur = settings.currency

    access = Access(db, settings.allowed_users)

    async def join(message: Message) -> None:
        user = message.from_user
        name = " ".join(filter(None, [user.first_name, user.last_name])) + (f" @{user.username}" if user.username else "")
        info = await access.join(message.text.split(maxsplit=1)[1].strip(), user.id, name)
        if info is None:
            return  # strangers and dead links get no answer at all
        await message.answer(f"✅ Вам открыт доступ ({MODES[info['mode']]})." + chr(10) * 2 + HELP)
        await set_app_button(message.bot, settings, user.id)
        try:
            await message.bot.send_message(info["owner_id"], f"👤 {name} присоединился: {MODES[info['mode']]}." +
                                           chr(10) + "Список и отключение: /users")
        except Exception as e:
            log.warning("Could not tell the owner about a new member: %s", e)

    async def gate(handler, event, data):
        """Nothing runs for people without access, and nothing at all outside private chats."""
        message = event if isinstance(event, Message) else event.message
        user = event.from_user
        if user is None or message is None or message.chat.type != "private":
            return None
        account, role = await access.account(user.id)
        if account is None:
            if isinstance(event, Message) and (event.text or "").startswith("/start "):
                await join(event)
            return None
        if not per_user.allow(user.id):
            return None
        token = ACCESS.set((account, role))
        talk = chatlog.TALK.set(message.chat.id)
        if isinstance(event, Message):
            await db.chat_remember(message.chat.id, event.message_id)
        VIEW.set(await maincur.view(db, rates, account, cur))
        try:
            return await handler(event, data)
        finally:
            ACCESS.reset(token)
            chatlog.TALK.reset(talk)

    per_user = RateLimiter(60, 60)                              # any message or button
    llm_minute, llm_day = RateLimiter(20, 60), RateLimiter(300, 86400)  # paid/limited recognition

    def llm_allowed(account_id: int) -> bool:
        return llm_minute.allow(account_id) and llm_day.allow(account_id)

    @router.my_chat_member()
    async def stay_private(update: ChatMemberUpdated) -> None:
        """The bot works in private chats only: it leaves any group or channel it is dragged into."""
        if update.chat.type != "private" and update.new_chat_member.status not in ("left", "kicked"):
            try:
                await update.bot.leave_chat(update.chat.id)
            except Exception as e:
                log.warning("Could not leave a chat: %s", e)

    router.message.outer_middleware(gate)
    router.callback_query.outer_middleware(gate)

    async def tz_of(user_id: int) -> ZoneInfo:
        return await user_tz(db, settings.timezone, user_id)

    def row_buttons(rec_id: int, label: str) -> list[InlineKeyboardButton]:
        short = label[:14]
        return [InlineKeyboardButton(text=f"↩️ {short}", callback_data=f"del:{rec_id}"),
                InlineKeyboardButton(text="🏷 Категория", callback_data=f"cat:{rec_id}")]

    async def category_keyboard(user_id: int, rec_id: int) -> InlineKeyboardMarkup:
        btns = [InlineKeyboardButton(text={INCOME: "💰 "}.get(c, "🐷 " if c in EXTRA_CATEGORIES else "") + c,
                                     callback_data=f"setn:{rec_id}:{c}")
                for c in [*ALL_CATEGORIES, *EXTRA_CATEGORIES]]
        btns += [InlineKeyboardButton(text=f"{c['icon']} {c['name']}", callback_data=f"setc:{rec_id}:c{c['id']}")
                 for c in await db.categories(user_id)]
        return InlineKeyboardMarkup(inline_keyboard=[btns[i:i + 2] for i in range(0, len(btns), 2)])

    async def budget_warning(user_id: int, category: str) -> str:
        limit = (await db.get_budgets(user_id)).get(category)
        if not limit:
            return ""
        tz = await tz_of(user_id)
        since, _, _ = period_range("month", datetime.now(timezone.utc), tz)
        spent = await db.spent_in_category(user_id, category, since)
        if spent >= limit:
            return f"\n🚨 Лимит «{category}» превышен: {money(spent)} из {money(limit)}"
        if spent >= limit * 0.8:
            return f"\n⚠️ «{category}»: потрачено {money(spent)} из {money(limit)} ({spent / limit * 100:.0f}%)"
        return ""

    def money(v: float, code: str | None = None) -> str:
        if code:
            return f"{fmt(v)} {SYMBOLS.get(code, code)}"
        shown = VIEW.get()
        return f"{fmt(shown.show(v))} {shown.symbol}"

    async def typed(msg: Message, value: float, text: str = "") -> float | None:
        """A sum the user named without a currency, in lari; None (with an answer) when the rate is unknown."""
        shown = VIEW.get()
        if maincur.LARI.search(text):
            return value
        if shown.broken:
            await msg.answer(f"Не смог узнать курс {shown.broken}, поэтому ничего не записал. Попробуйте чуть позже.")
            return None
        return shown.lari(value)

    async def save(msg: Message, items: list[Expense], tags: str = "", note: str = "") -> None:
        uid = acc()
        now = datetime.now(timezone.utc)
        converted = []
        for e in items:
            c = await convert(e, rates)
            if c is None:
                await msg.answer(f"Не смог узнать курс {e.currency}. Напишите его сами, например: "
                                 f"«{e.description} {fmt(e.amount)} {e.currency} по курсу 2.7». Ничего не записал.")
                return
            converted.append(c)
        lines: list[str] = []
        rows: list[list[InlineKeyboardButton]] = []
        warnings: list[str] = []
        unsure: list[tuple[int, str]] = []
        known = await db.learned(uid)
        for e, c in zip(items, converted):
            when = now - timedelta(days=e.days_ago)
            rec_id = await db.add(uid, c.amount, e.description, e.category, when, e.kind,
                                  c.currency, c.orig_amount, c.rate, tags=tags, note=note)
            icon, sign = {"income": ("💰", "+"), "saving": ("🐷", ""), "unsave": ("🐷", "")}.get(e.kind, ("✅", ""))
            day = {0: "", 1: " (вчера)", 2: " (позавчера)"}.get(e.days_ago, f" ({e.days_ago} дн. назад)")
            if c.currency and c.currency == VIEW.get().code:
                amount_txt = f"{sign}{money(c.orig_amount, c.currency)}"
            elif c.currency:
                unit = "" if VIEW.get().code == "GEL" else f" {cur}"
                amount_txt = (f"{sign}{money(c.orig_amount, c.currency)} = {sign}{money(c.amount)} "
                              f"(курс {fmt(c.rate)}{unit}, {c.source})")
            else:
                amount_txt = f"{sign}{money(c.amount)}"
            lines.append(f"{icon} {e.description} — {amount_txt} ({e.category}){day}")
            if len(rows) < 8:
                rows.append(row_buttons(rec_id, e.description))
            if e.kind == "expense" and e.category == OTHER and phrase_key(e.description) not in known:
                unsure.append((rec_id, e.description))
            if e.kind == "expense":
                w = await budget_warning(uid, e.category)
                if w and w not in warnings:
                    warnings.append(w)
        if len(items) > 1:
            sums = {k: sum(c.amount for e, c in zip(items, converted) if e.kind == k)
                    for k in ("expense", "income", "saving", "unsave")}
            names = {"expense": "расходы", "income": "доходы", "saving": "в копилку", "unsave": "из копилки"}
            parts = [f"{names[k]} {money(v)}" for k, v in sums.items() if v]
            lines.append(f"Итого: {', '.join(parts)}")
        if any(e.kind in ("saving", "unsave") for e in items):
            lines.append(f"🐷 В копилке теперь: {money(await db.savings_total(uid))}")
        if tags or note:
            lines.append(" ".join(f"#{t}" for t in tags.split()) + (f" 📝 {note}" if note else ""))
        await msg.answer("\n".join(lines) + "".join(warnings),
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        if unsure:  # ask once rather than bury it in «Прочее»; the answer is remembered
            rec_id, name = unsure[0]
            await msg.answer(f"🤔 Не понял, куда записать «{name}». Выберите категорию — запомню.",
                             reply_markup=await category_keyboard(uid, rec_id))

    def main_code() -> str:
        shown = VIEW.get()
        return shown.broken or shown.code   # a missing rate stops the record instead of writing it in lari

    def match_debt(text: str, rows: list[dict]) -> tuple[dict, float] | None:
        """A debt kept in lari is spoken about in the main currency, like every other sum."""
        shown = VIEW.get()
        if shown.code == "GEL" or maincur.LARI.search(text):
            return debts.match_repayment(text, rows)
        rows = [d if d["currency"] else {**d, "remaining": shown.show(d["remaining"]), "lari": d["remaining"]} for d in rows]
        found = debts.match_repayment(text, rows)
        if not found or "lari" not in found[0]:
            return found
        debt, amount = found
        whole = debt["lari"]
        paid = whole if amount >= debt["remaining"] else min(shown.lari(amount), whole)
        return {**debt, "remaining": whole}, paid

    async def own_words(msg: Message, raw: str) -> bool:
        """Reminders, ideas and notes: they begin with their own word, and are never money."""
        user_id = msg.from_user.id
        if path_journal.parse(raw) is not None:
            await path_memo.stop_waiting(db, user_id)
            return False
        try:
            if await remind.take(msg, raw):
                await path_memo.stop_waiting(db, user_id)
                await path_journal.stop_waiting(db, user_id)
                return True
            if await memo.take(msg, raw):
                await path_journal.stop_waiting(db, user_id)
                return True
        except Exception:
            log.exception("Reminders or notes failed")
            if path_memo.parse(raw) is not None or path_remind.parse(raw, datetime.now(timezone.utc)) is not None:
                await msg.answer("Не получилось сохранить. Попробуйте ещё раз.")
                return True
        return False

    async def handle_text(msg: Message, text: str, said: str = "") -> None:
        if await own_words(msg, said or text):
            return
        try:  # the diary first: an entry may be long, and its numbers are not money
            if await diary.take(msg, said or text):
                return
        except Exception:
            log.exception("The diary failed")
            if path_journal.parse(said or text) is not None:   # meant for the diary: never an expense
                await msg.answer("📔 Не получилось сохранить запись. Попробуйте ещё раз.")
                return
        if len(text) > MAX_TEXT:
            await msg.answer(f"Слишком длинное сообщение. Уложитесь в {MAX_TEXT} знаков.")
            return
        try:  # «Мой путь» takes only whole habit phrases; a fault there must never stop the money records
            text = await path.take(msg, text)
        except Exception:
            log.exception("«Мой путь» failed, the message goes to the money records")
        if text is None:
            return
        await handle_money(msg, text, check=True)

    async def handle_money(msg: Message, text: str, check: bool = False) -> None:
        clean, tags, note = extract_meta(text)
        today = await bills.today_of(db, settings.timezone, acc())
        special = extras.parse(normalize_numbers(text))
        if special:
            await do_extra(msg, special, text)
            return
        alert = alerts.parse(normalize_numbers(text), "GEL")
        if alert:
            await add_alert(msg, *alert)
            return
        if ask.is_question(text) and shopping.parse(text) != []:
            await reply_question(msg, text)
            return
        wanted = shopping.parse(text)
        if wanted is not None:
            await show_list(msg, wanted)
            return
        actual = parse_actual(normalize_numbers(clean))
        if actual is not None:
            actual = await typed(msg, actual, clean)
            if actual is not None:
                await reconcile(msg, actual)
            return
        repaid = match_debt(clean, await db.list_debts(acc()))
        if repaid:
            await repay(msg, repaid[0], repaid[1], repaid[0]["remaining"])
            return
        loan = debts.parse_debt(normalize_numbers(clean), today)
        if loan:
            await add_loan(msg, {**loan, "text": clean})
            return
        plan = bills.parse_bill(clean, today)
        if plan:
            await add_bill(msg, plan)
            return
        repeat = parse_command(clean)
        if repeat:
            clean = repeat[2]
        if check and not repeat:  # «отжался 30 раз» is asked about, not written as spending
            try:
                clean = await path.check(msg, clean)
            except Exception:
                log.exception("«Мой путь» could not check a message")
            if not clean:
                return
        custom = await db.categories(acc())
        items = parse_simple(clean)
        if items is None and llm and clean:
            if not llm_allowed(acc()):
                await msg.answer("Слишком много запросов подряд. Подождите немного или напишите коротко: «кофе 8».")
                return
            try:
                items = await llm.parse_expenses(clean, [c["name"] for c in custom])
            except Exception as e:  # LLMError, network errors
                log.warning("LLM parse failed: %s", e)
                await msg.answer("Не получилось разобрать сообщение. Попробуйте формат «кофе 8».")
                return
        if not items:
            await msg.answer("Не нашёл сумм. Пример: «кофе 8», «такси 12 и продукты 64», «+50000 зарплата».")
            return
        learned = await db.learned(acc())
        items = apply_learned(apply_custom(items, custom), learned)
        if llm and any(e.kind == "expense" and e.category == OTHER for e in items) and llm_allowed(acc()):
            items = await guess_unknown(llm, items, [c["name"] for c in custom], learned)
        trip = await db.trip(acc())
        if trip and not repeat and any(e.kind == "expense" for e in items):
            items = extras.apply_trip(items, trip, text)
            tags = extras.add_tag(tags, extras.trip_tag(trip["name"]))
        items = maincur.apply(items, main_code(), text)
        if repeat:
            await add_rules(msg, repeat[0], repeat[1], items, tags, note)
        else:
            await save(msg, items, tags, note)

    async def show_list(msg: Message, names: list[str]) -> None:
        uid = acc()
        added = await db.shop_add(uid, names, shopping.MAX_ITEMS) if names else []
        body, keys = shopchat.view(await db.shop_list(uid))
        if names:
            head = "Добавил в список: " + ", ".join(added) if added else "Это уже есть в списке."
            body = head[:1000] + chr(10) + body
            await shopchat.sync(db, msg.bot, uid)  # other people's list messages learn about it too
        sent = await msg.answer(body, reply_markup=keys)
        if keys and getattr(sent, "message_id", None):
            await follow(msg.bot, uid, sent.chat.id, sent.message_id)

    async def follow(bot, uid: int, chat_id: int, message_id: int) -> None:
        old = await db.shop_remember_message(uid, chat_id, message_id)
        if old:  # one live list per chat: the older one loses its buttons
            try:
                await bot.edit_message_reply_markup(chat_id=chat_id, message_id=old, reply_markup=None)
            except TelegramAPIError:
                pass

    @router.message(Command("list"))
    async def list_cmd(msg: Message, command: CommandObject) -> None:
        await show_list(msg, shopping.split_items(command.args or ""))

    @router.callback_query(F.data.startswith("shop:"))
    async def shop_cb(cb: CallbackQuery) -> None:
        raw = cb.data.split(":", 1)[1]
        ok = raw.isdigit() and await db.shop_mark(acc(), int(raw), True)
        await cb.answer("Отметил" if ok else "Этого уже нет в списке")
        await follow(cb.bot, acc(), cb.message.chat.id, cb.message.message_id)
        await shopchat.sync(db, cb.bot, acc())

    async def do_extra(msg: Message, what: tuple, text: str = "") -> None:
        uid, kind = acc(), what[0]
        if kind == "main":
            await db.set_main_currency(uid, what[1])
            VIEW.set(await maincur.view(db, rates, uid, cur))
            await msg.answer(f"💱 Основная валюта: {what[1]}. Суммы без названия валюты считаю в ней и всё показываю в ней. "
                             "Если платите в лари, напишите «лари». Прежние записи не меняются, они пересчитываются по сегодняшнему курсу."
                             if what[1] != "GEL" else "💱 Основная валюта снова лари.")
        elif kind == "envelope_new":
            _, name, target = what
            if target:
                target = await typed(msg, target, text)
                if target is None:
                    return
            if await db.add_envelope(uid, name, target) is None:
                await msg.answer("Такой конверт уже есть или их слишком много.")
                return
            goal = f", цель {money(target)}" if target else ""
            await msg.answer(f"✉️ Создал конверт «{name}»{goal}. Пополнить: «в конверт {name} 100».")
        elif kind == "envelope_move":
            _, name, amount, put = what
            amount = await typed(msg, amount, text)
            if amount is None:
                return
            rows = await db.envelopes(uid)
            env = next((r for r in rows if r["name"].casefold() == name.casefold()), None)
            if not env or amount <= 0:
                have = ", ".join(r["name"] for r in rows) or "пока ни одного"
                await msg.answer(f"Не нашёл конверт «{name}». Есть: {have}. Создать: «новый конверт {name} 1000».")
                return
            if not put and amount > env["saved"]:
                await msg.answer(f"В конверте «{env['name']}» только {money(env['saved'])}.")
                return
            rec_id = await db.add(uid, amount, f"{'в конверт' if put else 'из конверта'}: {env['name']}",
                                  SAVINGS if put else UNSAVINGS, None, "saving" if put else "unsave", envelope=env["id"])
            now = env["saved"] + (amount if put else -amount)
            of = f" из {money(env['target'])}" if env["target"] else ""
            await msg.answer(f"✉️ {env['name']}: {money(now)}{of}.", reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="↩️ Отменить", callback_data=f"del:{rec_id}")]]))
        elif kind == "trip_start":
            _, name, code = what
            name = name[:1].upper() + name[1:]
            await db.set_trip(uid, name, code, datetime.now(timezone.utc).isoformat(timespec="seconds"))
            await msg.answer(f"✈️ Поездка «{name}» началась. Суммы без валюты теперь считаю как {code}. "
                             "Если платите в лари, напишите «лари». Вернётесь — «конец поездки».")
        elif kind in ("trip_end", "trip_status"):
            trip = await db.trip(uid)
            if not trip:
                await msg.answer("Сейчас поездки нет. Начать: «поездка Ташкент сум».")
                return
            report = extras.trip_report(trip, await extras.trip_totals(db, uid, trip), money,
                                        lambda v: money(v, trip["code"]))
            if kind == "trip_end":
                await db.set_trip(uid, None)
                report += chr(10) + f"Поездка закончена, суммы снова в {VIEW.get().symbol}."
            await msg.answer(report)
        elif kind == "event":
            _, name, day, month, year, section = what
            if await db.add_event(uid, name, day, month, year, section) is None:
                await msg.answer("Дат уже слишком много, уберите лишние в приложении.")
                return
            await msg.answer(f"{extras.KINDS[section]} Запомнил: {name}, {day:02d}.{month:02d}{f'.{year}' if year else ''}. Напомню за неделю и в сам день.")

    async def reply_question(msg: Message, text: str) -> None:
        uid = acc()
        custom = [c["name"] for c in await db.categories(uid)]
        spec = None
        if llm and llm_allowed(uid):
            try:
                spec = ask.clean_spec(await llm.parse_question(text[:300], custom), custom)
            except Exception as e:  # LLMError, network errors: the local reading will do
                log.warning("question parse failed: %s", e)
        spec = ask.merge(spec, ask.local_spec(text, custom))
        if spec["intent"] == "balance":
            await msg.answer(f"💰 На счету: {money(await db.balance(uid))}")
            return
        tz = await user_tz(db, settings.timezone, uid)
        since, until, title, before = ask.span(spec, datetime.now(timezone.utc), tz)
        rows = await db.entries(uid, since, until)
        earlier = await db.entries(uid, *before) if before else []
        await msg.answer(ask.answer(spec, rows, earlier, title, money, tz))

    async def add_alert(msg: Message, code: str, direction: str, price: float, quote: str) -> None:
        uid = acc()
        now = alerts.price_in(await alerts.prices(rates), code, quote)
        sym = SYMBOLS.get(quote, quote)
        if now is None:
            await msg.answer(f"Не получилось узнать курс {code}. Попробуйте чуть позже.")
            return
        if alerts.reached(direction, now, price):
            await msg.answer(f"Сейчас {code} уже {alerts.number(now)} {sym}, это условие выполняется. Назовите другую цену.")
            return
        alert_id = await db.add_alert(uid, code, quote, direction, price, alerts.MAX_ALERTS)
        if alert_id is None:
            await msg.answer(f"Сигналов уже {alerts.MAX_ALERTS}. Уберите лишние: /signals")
            return
        await msg.answer(f"🔔 Напишу, когда {alerts.label(code, quote, direction, price)}. Сейчас {alerts.number(now)} {sym}.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                             InlineKeyboardButton(text="↩️ Отменить", callback_data=f"alrm:{alert_id}")]]))

    @router.message(Command("signals"))
    async def signals_cmd(msg: Message) -> None:
        rows = await db.list_alerts(acc())
        if not rows:
            await msg.answer("Сигналов по курсу нет. Напишите, например: «напиши, когда SOL будет выше 200».")
            return
        buttons = [[InlineKeyboardButton(text="✕ " + alerts.label(a["code"], a["quote"], a["direction"], a["price"]),
                                         callback_data=f"alrm:{a['id']}")] for a in rows]
        await msg.answer("🔔 Жду курс. Нажмите, чтобы убрать:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

    @router.callback_query(F.data.startswith("alrm:"))
    async def alert_cb(cb: CallbackQuery) -> None:
        raw = cb.data.split(":", 1)[1]
        ok = raw.isdigit() and await db.delete_alert(acc(), int(raw))
        await cb.answer("Сигнал убран" if ok else "Этого сигнала уже нет")
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass

    async def reconcile(msg: Message, actual: float) -> None:
        uid = acc()
        diff, rec_id = await db.reconcile(uid, actual)
        if rec_id is None:
            await msg.answer(f"⚖️ Всё сходится: на счету {money(actual)}.")
            return
        buttons = [InlineKeyboardButton(text="↩️ Отменить", callback_data=f"del:{rec_id}")]
        if diff < 0:
            buttons.insert(0, InlineKeyboardButton(text="🧾 Это были траты", callback_data=f"adjx:{rec_id}"))
        sign = "+" if diff > 0 else "−"
        await msg.answer(f"⚖️ Сверил: на счету {money(actual)}. Было {money(round(actual - diff, 2))}, "
                         f"поправка {sign}{money(abs(diff))}.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[buttons]))

    @router.message(Command("balance"))
    async def balance_cmd(msg: Message, command: CommandObject) -> None:
        numbers = (command.args or "").replace(",", ".").split()
        try:
            total = sum(float(n) for n in numbers)
        except ValueError:
            total = -1
        if numbers and 0 <= total < 1e12:
            actual = await typed(msg, round(total, 2))
            if actual is not None:
                await reconcile(msg, actual)
            return
        await msg.answer(f"На счету: {money(await db.balance(acc()))}" + chr(10) +
                         "Чтобы свериться, напишите, сколько есть на самом деле: «на руках 11» или "
                         "«наличные 40, карта 25».")

    @router.callback_query(F.data.startswith("adjx:"))
    async def adjust_expense_cb(cb: CallbackQuery) -> None:
        amount = await db.adjust_to_expense(acc(), int(cb.data.split(":", 1)[1]))
        if amount is not None:
            await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Уже изменено" if amount is None else f"Записал расход {money(amount)}")

    @router.callback_query(F.data == "evoff")
    async def evening_off_cb(cb: CallbackQuery) -> None:
        await db.set_evening(acc(), False)
        await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Больше не напомню. Включить снова можно в приложении: «Ещё»", show_alert=True)

    async def balance_line(uid: int) -> str:
        return f"На счету: {money(await db.balance(uid))}"

    async def add_loan(msg: Message, loan: dict) -> None:
        uid = acc()
        if not loan["currency"] and main_code() != "GEL" and not maincur.LARI.search(loan.get("text", "")):
            loan = {**loan, "currency": main_code()}
        rate = loan["rate"]
        if loan["currency"] and rate is None:
            found = await rates.get(loan["currency"]) if rates else None
            if not found:
                await msg.answer(f"Не смог узнать курс {loan['currency']}. Напишите его: «… по курсу 2.7».")
                return
            rate = found[0]
        debt_id = await db.add_debt(uid, loan["person"], loan["amount"], loan["direction"], loan["currency"], rate,
                                    loan["due"].isoformat() if loan["due"] else None, loan["moved"])
        total = money(loan["amount"], loan["currency"])
        head = (f"🤝 Долг записан: {loan['person']}, вам должны {total}" if loan["direction"] == "them"
                else f"🤝 Долг записан: {loan['person']}, вы должны {total}")
        lines = [head]
        if loan["due"]:
            lines.append(f"Вернуть до {loan['due']:%d.%m}, напомню в этот день.")
        lines.append(await balance_line(uid) if loan["moved"] else
                     "Баланс не менял: напишите «дал в долг…» или «занял у…», если деньги прошли сейчас.")
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Вернули" if loan["direction"] == "them" else "✅ Отдал",
                                 callback_data=f"dpay:{debt_id}:{float(loan['amount'])}"),
            InlineKeyboardButton(text="❌ Удалить", callback_data=f"ddel:{debt_id}")]])
        await msg.answer(chr(10).join(lines), reply_markup=kb)

    async def repay(msg: Message, debt: dict, amount: float, expected: float) -> bool:
        left = await db.repay_debt(acc(), debt["id"], amount, expected)
        if left is None:
            return False
        done = "вернул(а) вам" if debt["direction"] == "them" else "получил(а) от вас"
        rest = f"Осталось {money(left, debt['currency'])}." if left else "Долг закрыт."
        await msg.answer(f"🤝 {debt['person']} {done} {money(amount, debt['currency'])}. {rest}" + chr(10) +
                         await balance_line(acc()))
        return True

    async def debts_view(uid: int) -> tuple[str, InlineKeyboardMarkup | None]:
        rows = await debts.view(db, rates, settings.timezone, uid)
        if not rows:
            return ("Долгов нет." + chr(10) + "Записать: «дал в долг Гиоргию 100 до пятницы», «занял у Нино 200».",
                    None)
        lines, kb = [], []
        for direction, title in (("them", "Вам должны:"), ("me", "Вы должны:")):
            part = [d for d in rows if d["direction"] == direction]
            if not part:
                continue
            lines.append(title)
            for d in part:
                i = len(kb) + 1
                due = f", до {datetime.fromisoformat(d['due_date']):%d.%m} ({d['when']})" if d["due_date"] else ""
                lines.append(f"{i}. {d['person']} — {money(d['remaining'], d['currency'])}{due}")
                kb.append([InlineKeyboardButton(text=f"✅ {i}. {d['person'][:18]}",
                                                callback_data=f"dpay:{d['id']}:{d['remaining']}"),
                           InlineKeyboardButton(text="❌", callback_data=f"ddel:{d['id']}")])
            lines.append("")
        return chr(10).join(lines).strip(), InlineKeyboardMarkup(inline_keyboard=kb[:20])

    @router.message(Command("debts"))
    async def debts_cmd(msg: Message) -> None:
        text, kb = await debts_view(acc())
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("dpay:"))
    async def debt_pay_cb(cb: CallbackQuery) -> None:
        _, debt_id, expected = cb.data.split(":")
        debt = next((d for d in await db.list_debts(acc()) if d["id"] == int(debt_id)), None)
        if debt is None or not await repay(cb.message, debt, float(expected), float(expected)):
            return await cb.answer("Уже отмечено")
        await cb.answer("Отметил")

    @router.callback_query(F.data.startswith("ddel:"))
    async def debt_delete_cb(cb: CallbackQuery) -> None:
        ok = await db.delete_debt(acc(), int(cb.data.split(":", 1)[1]))
        if ok:
            await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Долг удалён, баланс пересчитан" if ok else "Уже удалён")

    @router.message(Command("backup"))
    async def backup_cmd(msg: Message) -> None:
        if ACCESS.get()[1] != "owner":
            return
        await msg.answer_document(BufferedInputFile(await owner_copy(db, acc()), filename="domkapital.db"),
                                  caption=BACKUP_CAPTION)

    async def add_bill(msg: Message, plan: dict) -> None:
        uid = acc()
        custom = await db.categories(uid)
        items = parse_simple(plan["rest"])
        if items is None and llm and plan["rest"] and llm_allowed(uid):
            try:
                items = await llm.parse_expenses(plan["rest"], [c["name"] for c in custom])
            except Exception as e:
                log.warning("LLM parse failed (bill): %s", e)
        if not items or plan["due"] is None:
            await msg.answer("Чтобы добавить в список оплат, напишите что, сколько и когда:"+chr(10)+
                             "«оплатить интернет 50 15 числа», «оплатить свет 80 до 20.12», "
                             "«оплатить аренду 1200 5 числа каждый месяц».")
            return
        e = maincur.apply(apply_custom(items[:1], custom), main_code(), plan["rest"])[0]
        bill_id = await db.add_bill(uid, e.description, e.amount, e.category, plan["due"].isoformat(),
                                    plan["period"], e.currency, e.rate)
        days = (plan["due"] - await bills.today_of(db, settings.timezone, uid)).days
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Уже оплатил", callback_data=f"bpay:{bill_id}:{plan['due'].isoformat()}"),
            InlineKeyboardButton(text="❌ Убрать", callback_data=f"bdel:{bill_id}")]])
        await msg.answer(f"📅 В список оплат: {e.description} — {money(e.amount, e.currency)}"+chr(10)+
                         f"Срок: {plan['due']:%d.%m} ({bills.when_text(days)}), {bills.PERIODS[plan['period']]}."+chr(10)+
                         "Напомню за день и в день оплаты. Список: /bills", reply_markup=kb)

    async def bills_view(uid: int) -> tuple[str, InlineKeyboardMarkup | None]:
        rows = await bills.view(db, rates, settings.timezone, uid)
        if not rows:
            return ("Список оплат пуст."+chr(10)+"Добавить: «оплатить интернет 50 15 числа», "
                    "«оплатить аренду 1200 5 числа каждый месяц».", None)
        lines, kb = ["📅 Нужно оплатить:"], []
        for i, b in enumerate(rows[:20], 1):
            mark = "🔴" if b["days_left"] < 0 else "🟡" if b["days_left"] <= 3 else "⚪"
            d = datetime.fromisoformat(b["due_date"]).strftime("%d.%m")
            amount = money(b["amount"], b["currency"])
            lines.append(f"{mark} {i}. {d} · {b['name']} — {amount} ({b['when']})")
            kb.append([InlineKeyboardButton(text=f"✅ {i}. {b['name'][:18]}",
                                            callback_data=f"bpay:{b['id']}:{b['due_date']}"),
                       InlineKeyboardButton(text="❌", callback_data=f"bdel:{b['id']}")])
        known = [b["base_amount"] for b in rows if b["base_amount"] is not None and b["days_left"] <= 30]
        if known:
            lines.append(chr(10)+f"В ближайшие 30 дней: {money(sum(known))}")
        return chr(10).join(lines), InlineKeyboardMarkup(inline_keyboard=kb)

    @router.message(Command("bills", "pay"))
    async def bills_cmd(msg: Message) -> None:
        text, kb = await bills_view(acc())
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("bpay:"))
    async def bill_pay_cb(cb: CallbackQuery) -> None:
        _, bill_id, due = cb.data.split(":")
        status, info = await bills.pay(db, rates, settings.timezone, acc(), int(bill_id), due)
        if status != "ok":
            return await cb.answer("Не узнал курс, оплатите из приложения" if status == "no_rate" else "Уже отмечено")
        tail = f" Следующий срок {info['next']:%d.%m}." if info["next"] else ""
        await cb.message.answer(f"✅ Оплачено и записано: {info['name']} — {money(info['amount'])}.{tail}",
                                reply_markup=InlineKeyboardMarkup(
                                    inline_keyboard=[row_buttons(info["record_id"], info["name"])]))
        await cb.answer("Записал в расходы")

    @router.callback_query(F.data.startswith("bdel:"))
    async def bill_delete_cb(cb: CallbackQuery) -> None:
        ok = await db.delete_bill(acc(), int(cb.data.split(":", 1)[1]))
        if ok:
            await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Убрано из списка" if ok else "Уже убрано")

    async def add_rules(msg: Message, period: str, day: int | None, items: list[Expense], tags: str, note: str) -> None:
        uid = acc()
        rules = await create_rules(db, rates, settings.timezone, uid, period, day, items, tags, note)
        if rules is None:
            await msg.answer("Не смог узнать курс. Добавьте «по курсу …». Ничего не записал.")
            return
        today = datetime.now(await tz_of(uid)).date()
        lines, kb = [], []
        for r in rules:
            lines.append(f"🔁 {r['description']} — {money(r['amount'])}, {describe(r['period'], r['day'])}")
            lines.append("Первый раз сегодня." if r["first"] == today else f"Первый раз {r['first']:%d.%m}.")
            kb.append([InlineKeyboardButton(text=f"❌ Не повторять: {r['description'][:20]}",
                                            callback_data=f"rdel:{r['id']}")])
        await msg.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
        # a payment that falls today is posted at once
        for item in await run_due(db, rates, settings.timezone, user_id=uid):
            await msg.answer(f"✅ Записал за сегодня: {item['description']} — {money(item['amount'])}",
                             reply_markup=InlineKeyboardMarkup(
                                 inline_keyboard=[row_buttons(item["record_id"], item["description"])]))

    async def rules_view(uid: int) -> tuple[str, InlineKeyboardMarkup | None]:
        rules = await db.list_recurring(uid)
        if not rules:
            return ("Повторяющихся платежей нет."+chr(10)+"Добавить: «каждый месяц 5 числа аренда 1200», "
                    "«еженедельно спортзал 30», «каждую пятницу в копилку 100».", None)
        lines, kb = ["🔁 Повторяющиеся платежи:"], []
        for i, r in enumerate(rules, 1):
            when = datetime.fromisoformat(r["next_date"]).strftime("%d.%m")
            lines.append(f"{i}. {r['description']} — {money(r['amount'])}, {describe(r['period'], r['day'])} "
                         f"(следующий {when})")
            kb.append(InlineKeyboardButton(text=f"❌ {i}", callback_data=f"rdel:{r['id']}"))
        lines.append(chr(10) + "Нажмите ❌ с номером, чтобы отключить. Уже записанное останется.")
        return chr(10).join(lines), InlineKeyboardMarkup(inline_keyboard=[kb[i:i + 5] for i in range(0, len(kb), 5)])

    @router.message(Command("repeat"))
    async def repeat_cmd(msg: Message) -> None:
        text, kb = await rules_view(acc())
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("rdel:"))
    async def rule_delete_cb(cb: CallbackQuery) -> None:
        ok = await db.delete_recurring(acc(), int(cb.data.split(":", 1)[1]))
        if ok:
            await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Больше не повторяется" if ok else "Уже отключено")

    @router.message(Command("week"))
    async def week_cmd(msg: Message) -> None:
        text = await build_digest(db, settings, acc(), rates=rates)
        await msg.answer(text or "За эту и прошлую неделю записей нет.")

    @router.message(Command("digest"))
    async def digest_cmd(msg: Message, command: CommandObject) -> None:
        uid = acc()
        arg = (command.args or "").strip().lower()
        if arg in ("on", "off", "вкл", "выкл"):
            await db.set_digest(uid, arg in ("on", "вкл"))
        enabled, _ = await db.digest_state(uid)
        await msg.answer("🗓 Итог недели по воскресеньям в 20:00: " + ("включён" if enabled else "выключен") +
                         chr(10) + "Изменить: /digest on или /digest off. Посмотреть сейчас: /week")

    @router.message(Command("tags"))
    async def tags_cmd(msg: Message) -> None:
        uid = acc()
        since, until, label = period_range("month", datetime.now(timezone.utc), await tz_of(uid))
        rows = await db.tag_stats(uid, since, until)
        if not rows:
            await msg.answer("В этом месяце трат с тегами нет. Пример: «такси 12 #отпуск».")
            return
        await msg.answer(chr(10).join([f"🏷 Траты по тегам · {label}"] +
                                      [f"#{t}: {money(a)} ({n})" for t, a, n in rows[:20]]))

    # --- commands --------------------------------------------------------------
    @router.message(Command("start", "help"))
    async def start(msg: Message) -> None:
        await msg.answer(HELP)

    async def render_stats(user_id: int, period: str) -> tuple[str, InlineKeyboardMarkup]:
        tz = await tz_of(user_id)
        since, until, label = period_range(period, datetime.now(timezone.utc), tz)
        rows = await db.stats(user_id, since, until, "expense")
        totals = await db.totals(user_id, since, until)
        income, expense = totals.get("income", 0.0), totals.get("expense", 0.0)
        lines = [f"📊 {PERIODS[period]} · {label}"]
        if not rows and not income:
            lines.append("\nЗаписей пока нет.")
        else:
            lines.append(f"\n💸 Расходы: {money(expense)}")
            if income:
                lines.append(f"💰 Доходы: {money(income)}")
                lines.append(f"📈 Баланс: {'+' if income >= expense else '−'}{money(abs(income - expense))}")
            if rows:
                lines.append("")
                for c, s, n in rows:
                    lines.append(f"{c}: {money(s)} ({s / expense * 100:.0f}%)\n{bar(s / expense)}")
        kb = [[InlineKeyboardButton(text=("• " if k == period else "") + v, callback_data=f"stats:{k}")
               for k, v in PERIODS.items()]]
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb)

    @router.message(Command("stats"))
    async def stats(msg: Message) -> None:
        text, kb = await render_stats(acc(), "month")
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("stats:"))
    async def stats_cb(cb: CallbackQuery) -> None:
        period = cb.data.split(":", 1)[1]
        if period not in PERIODS:
            return await cb.answer()
        text, kb = await render_stats(acc(), period)
        if cb.message.text != text:
            await cb.message.edit_text(text, reply_markup=kb)
        await cb.answer()

    @router.message(Command("last"))
    async def last(msg: Message) -> None:
        rows = await db.last(acc(), 10)
        if not rows:
            await msg.answer("Записей пока нет.")
            return
        tz = await tz_of(acc())
        lines, kb = ["🕘 Последние записи:"], []
        for i, r in enumerate(rows, 1):
            when = datetime.fromisoformat(r.created_at).astimezone(tz).strftime("%d.%m %H:%M")
            sign = {"income": "+", "saving": "🐷 −", "unsave": "🐷 +", "adjust": "⚖️ +" if r.amount > 0 else "⚖️ −"}.get(r.kind, "−")
            orig = f" [{money(r.orig_amount, r.currency)}]" if r.currency else ""
            lines.append(f"{i}. {when} · {r.description} — {sign}{money(abs(r.amount))}{orig} ({r.category})")
        buttons = [InlineKeyboardButton(text=f"❌ {i}", callback_data=f"del:{r.id}") for i, r in enumerate(rows, 1)]
        kb = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
        await msg.answer("\n".join(lines) + "\n\nНажмите ❌ с номером, чтобы удалить запись.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

    @router.message(Command("undo"))
    async def undo(msg: Message) -> None:
        r = await db.undo(acc())
        await msg.answer("Нечего отменять." if r is None else
                         f"↩️ Отменено: {r.description} — {money(abs(r.amount))}")

    @router.message(Command("export"))
    async def export(msg: Message) -> None:
        data = await db.export_csv(acc(), await tz_of(acc()))
        await msg.answer_document(BufferedInputFile(data, filename="domkapital.csv"))

    @router.message(Command("piggy", "kopilka"))
    async def piggy(msg: Message) -> None:
        uid = acc()
        total = piggy_worth(await valuate(await db.holdings(uid), rates))
        rows = await db.search(uid, limit=8, kind="saving")
        tz = await tz_of(uid)
        lines = [f"🐷 В копилке: {money(total)}"]
        goal = await goal_progress(db, rates, settings.timezone, uid)
        if goal and goal["saved"] is not None:
            unit = goal["currency"]
            line = f"🎯 Цель {money(goal['amount'], unit)}: {goal['share'] * 100:.0f}%, осталось {money(goal['left'], unit)}"
            if goal["per_month"] and goal["left"]:
                line += f" (по {money(goal['per_month'], unit)} в месяц)"
            lines.append(line)
        held = [h for h in await valuate(await db.holdings(uid), rates) if h["code"] != "GEL" or len(lines) > 99]
        if held:
            lines.append("\nСостав:")
            for h in held:
                name = h["code"] if h["symbol"] == h["code"] else f"{h['symbol']} {h['code']}"
                line = f"{fmt(h['qty'])} {name}"
                if h["rate"]:
                    sign = "+" if h["pnl"] >= 0 else "−"
                    line += (f" — сейчас {money(h['rate'])} за 1, стоит {money(h['value'])} "
                             f"(вложено {money(h['cost'])}, {sign}{money(abs(h['pnl']))})")
                else:
                    line += f" — курс недоступен, вложено {money(h['cost'])}"
                lines.append(line)
            lines.append("")
        for r in rows:
            when = datetime.fromisoformat(r.created_at).astimezone(tz).strftime("%d.%m")
            sign = "+" if r.kind == "saving" else "−"
            orig = f" [{money(r.orig_amount, r.currency)}]" if r.currency else ""
            lines.append(f"{when} {sign}{money(r.amount)}{orig}")
        lines.append("\nПополнить: «в копилку 100» или «копилка 50 usd по курсу 2.7». Снять: «из копилки 30».")
        await msg.answer("\n".join(lines))

    async def users_view(owner_id: int) -> tuple[str, InlineKeyboardMarkup]:
        members = [m for m in await db.list_members() if m["owner_id"] == owner_id]
        lines = ["👥 Пользователи бота:", "Вы — владелец."]
        kb = []
        for i, m in enumerate(members, 1):
            lines.append(f"{i}. {m['name']} — {MODES[m['mode']]}")
            kb.append([InlineKeyboardButton(text=f"❌ Отключить: {m['name'][:24]}", callback_data=f"mdel:{m['user_id']}")])
        kb.append([InlineKeyboardButton(text="➕ В мой счёт", callback_data="inv:shared"),
                   InlineKeyboardButton(text="➕ Отдельный счёт", callback_data="inv:own")])
        return chr(10).join(lines), InlineKeyboardMarkup(inline_keyboard=kb)

    @router.message(Command("users"))
    async def users_cmd(msg: Message) -> None:
        if ACCESS.get()[1] != "owner":
            return
        text, kb = await users_view(msg.from_user.id)
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("inv:"))
    async def invite_cb(cb: CallbackQuery) -> None:
        mode = cb.data.split(":", 1)[1]
        if ACCESS.get()[1] != "owner" or mode not in MODES:
            return await cb.answer()
        payload = await access.invite(cb.from_user.id, mode)
        me = await cb.bot.me()
        await cb.message.answer(
            f"Приглашение ({MODES[mode]}). Перешлите эту ссылку нужному человеку:" + chr(10) +
            f"https://t.me/{me.username}?start={payload}" + chr(10) * 2 +
            f"Ссылка срабатывает один раз и действует {INVITE_DAYS} дней. Никому другому её не отправляйте.")
        await cb.answer()

    @router.callback_query(F.data.startswith("mdel:"))
    async def member_delete_cb(cb: CallbackQuery) -> None:
        if ACCESS.get()[1] != "owner":
            return await cb.answer()
        user_id = int(cb.data.split(":", 1)[1])
        if not await db.remove_member(cb.from_user.id, user_id):
            return await cb.answer("Уже отключён")
        await set_app_button(cb.bot, settings, user_id, enabled=False)
        text, kb = await users_view(cb.from_user.id)
        await cb.message.edit_text(text, reply_markup=kb)
        await cb.answer("Доступ отключён")

    @router.message(Command("app"))
    async def app_cmd(msg: Message) -> None:
        if not settings.webapp_url:
            await msg.answer("Приложение пока не подключено.")
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📱 Открыть Domkapital", web_app=WebAppInfo(url=app_url(settings)))]])
        await msg.answer("Приложение с графиками, лимитами и историей:", reply_markup=kb)

    @router.message(Command("tz"))
    async def tz_cmd(msg: Message, command: CommandObject) -> None:
        uid = acc()
        if not command.args:
            tz = await tz_of(uid)
            await msg.answer(f"Ваш часовой пояс: {tz.key}\nСменить: /tz Europe/Moscow (или Asia/Dubai, Europe/Kyiv, Asia/Almaty...)")
            return
        try:
            tz = ZoneInfo(command.args.strip()[:64])
        except (ZoneInfoNotFoundError, ValueError, OSError):
            await msg.answer("Не знаю такой пояс. Формат: /tz Europe/Moscow")
            return
        await db.set_tz(uid, tz.key)
        await msg.answer(f"✅ Часовой пояс: {tz.key} (сейчас у вас {datetime.now(tz).strftime('%H:%M')})")

    @router.message(Command("budget"))
    async def budget(msg: Message, command: CommandObject) -> None:
        uid = acc()
        args = (command.args or "").strip()
        if args:
            parts = args.rsplit(None, 1)
            cat = find_category(parts[0]) if len(parts) == 2 else None
            if cat is None and len(parts) == 2:
                cat = next((c["name"] for c in await db.categories(uid)
                            if c["name"].lower().startswith(parts[0].strip().lower())), None)
            try:
                amount = float(parts[1].replace(",", ".").replace(" ", "")) if len(parts) == 2 else None
            except ValueError:
                amount = None
            if cat is None or amount is None or amount < 0:
                await msg.answer("Формат: /budget продукты 20000\nУбрать лимит: /budget продукты 0\n"
                                 f"Категории: {', '.join(ALL_CATEGORIES)}")
                return
            if amount:
                amount = await typed(msg, amount)
                if amount is None:
                    return
            await db.set_budget(uid, cat, amount)
            await msg.answer(f"✅ Лимит «{cat}»: {money(amount)} в месяц" if amount else f"Лимит «{cat}» убран.")
            return
        budgets = await db.get_budgets(uid)
        if not budgets:
            await msg.answer("Лимитов пока нет. Задать: /budget продукты 20000\n"
                             "Я предупрежу, когда потрачено 80% и когда лимит превышен.")
            return
        tz = await tz_of(uid)
        since, _, _ = period_range("month", datetime.now(timezone.utc), tz)
        lines = ["🎯 Лимиты на месяц:"]
        for c, limit in budgets.items():
            spent = await db.spent_in_category(uid, c, since)
            lines.append(f"{c}: {money(spent)} из {money(limit)} ({spent / limit * 100:.0f}%)\n{bar(min(spent / limit, 1))}")
        await msg.answer("\n".join(lines))

    # --- buttons under records -------------------------------------------------
    @router.callback_query(F.data.startswith("del:"))
    async def delete_cb(cb: CallbackQuery) -> None:
        rec_id = int(cb.data.split(":", 1)[1])
        row = await db.delete(acc(), rec_id)
        if row is None:
            return await cb.answer("Уже удалено")
        # drop this record's buttons from the message, keep the rest
        old = cb.message.reply_markup.inline_keyboard if cb.message.reply_markup else []
        kb = [r for r in old if not any(b.callback_data in (f"del:{rec_id}", f"cat:{rec_id}") for b in r)]
        await cb.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=kb) if kb else None)
        await cb.answer(f"Удалено: {row.description}")

    @router.callback_query(F.data.startswith("cat:"))
    async def category_cb(cb: CallbackQuery) -> None:
        rec_id = int(cb.data.split(":", 1)[1])
        if await db.get(acc(), rec_id) is None:
            return await cb.answer("Запись не найдена")
        await cb.message.answer("Выберите категорию:", reply_markup=await category_keyboard(acc(), rec_id))
        await cb.answer()

    @router.callback_query(F.data.startswith("setc:") | F.data.startswith("setn:"))
    async def set_category_cb(cb: CallbackQuery) -> None:
        kind, rec_id, idx = cb.data.split(":", 2)
        try:
            if kind == "setc" and idx.startswith("c"):  # the user's own category, by id
                cat = next(c["name"] for c in await db.categories(acc()) if c["id"] == int(idx[1:]))
            elif kind == "setn" and idx in [*ALL_CATEGORIES, *EXTRA_CATEGORIES]:
                cat = idx
            else:  # a button from before the list of categories changed
                return await cb.answer("Список обновился: нажмите «Категория» ещё раз")
        except (ValueError, StopIteration, RuntimeError):
            return await cb.answer()
        row = await db.get(acc(), int(rec_id))
        if row is None or not await db.set_category(acc(), row.id, cat):
            return await cb.answer("Запись не найдена")
        await cb.message.edit_text(f"🏷 {row.description} — {money(row.amount)} → {cat}")
        await cb.answer("Категория изменена")

    path = path_chat.PathChat(db, settings, acc)
    path_chat.register(router, path, handle_money)
    diary = path_journal.JournalChat(db, settings, acc)
    path_journal.register(router, diary, handle_money)
    remind = path_remind.RemindChat(db, settings, acc)
    path_remind.register(router, remind)
    memo = path_memo.MemoChat(db, settings, acc)
    path_memo.register(router, memo, handle_money)
    path_onthisday.register(router, db)

    @router.message(Command("diary", "dnevnik"))
    async def diary_cmd(msg: Message, command: CommandObject) -> None:
        await diary.take(msg, "дневник: " + command.args if command.args else "дневник")

    # --- voice and text --------------------------------------------------------
    @router.message(F.voice)
    async def voice(msg: Message, bot: Bot) -> None:
        if not llm:
            await msg.answer("Голос не настроен: задайте LLM_API_KEY на сервере.")
            return
        if msg.voice.duration > MAX_VOICE_SECONDS or (msg.voice.file_size or 0) > MAX_VOICE_BYTES:
            await msg.answer(f"Голосовое слишком длинное. До {MAX_VOICE_SECONDS // 60} минут.")
            return
        if not llm_allowed(acc()):
            await msg.answer("Слишком много запросов подряд. Подождите немного.")
            return
        try:
            f = await bot.get_file(msg.voice.file_id)
            buf = await bot.download_file(f.file_path)
            text = await llm.transcribe(buf.read())
        except Exception as e:
            log.warning("Transcription failed: %s", e)
            await msg.answer("Не удалось распознать голос.")
            return
        if not text:
            await msg.answer("Не расслышал, попробуйте ещё раз.")
            return
        await msg.answer(f"🎙 «{text[:3900]}»")
        await handle_text(msg, normalize_speech(text), said=text)  # «142, 21» is one sum

    @router.message(F.text & ~F.text.startswith("/"))
    async def text(msg: Message) -> None:
        await handle_text(msg, msg.text)

    return router


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    os.umask(0o077)
    settings = load_settings()
    if not settings.allowed_users:  # an empty list would open the bot to the whole world
        raise RuntimeError("ALLOWED_USERS is empty: refusing to start (see .env.example)")
    private_files(settings.db_path)
    db = Database(settings.db_path)
    await db.connect()
    llm = LLMClient(settings.llm_api_key, settings.llm_base_url, settings.llm_model,
                    settings.whisper_model) if settings.llm_enabled else None
    log.info("Starting Domkapital (LLM %s)", "on" if llm else "off")
    bot = Bot(settings.bot_token)
    bot.session.middleware(chatlog.outgoing(db))
    dp = Dispatcher()
    rates = RateService("GEL")

    async def usd_rate() -> float | None:
        found = await rates.get("USD")
        return found[0] if found else None

    db.usd_rate = usd_rate  # piggy bank moves remember the dollar rate of their day
    dp.include_router(build_router(settings, db, llm, rates))
    runner = None
    if settings.webapp_url:
        runner = web.AppRunner(make_app(settings, db, llm, bot, rates))
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", settings.web_port).start()
        log.info("Mini App API on 127.0.0.1:%s, public URL %s", settings.web_port, settings.webapp_url)
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())  # strangers see no app button
        except Exception as e:
            log.warning("Could not reset the default menu button: %s", e)
        for chat_id in await Access(db, settings.allowed_users).everyone():
            await set_app_button(bot, settings, chat_id)
    jobs = asyncio.create_task(run_forever(bot, db, settings, rates))
    path_jobs = asyncio.create_task(path_reminders.run_forever(bot, db, settings))
    try:
        await dp.start_polling(bot)
    finally:
        jobs.cancel()
        path_jobs.cancel()
        if runner:
            await runner.cleanup()
        await db.close()
        await bot.session.close()


def main() -> None:
    asyncio.run(run())
