from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (BufferedInputFile, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, MenuButtonWebApp, Message, WebAppInfo)
from aiohttp import web

from . import bills
from .api import make_app
from .categories import ALL_CATEGORIES, EXTRA_CATEGORIES, INCOME, SAVINGS, apply_custom, find_category
from .currencies import SYMBOLS
from .config import Settings, load_settings
from .db import Database
from .digest import build_digest
from .llm import LLMClient
from .parser import Expense, parse_simple
from .rates import RateService, convert, valuate
from .recurring import create_rules, describe, parse_command, run_due
from .scheduler import run_forever
from .tags import extract_meta
from .periods import PERIODS, period_range
from .tz import user_tz

log = logging.getLogger(__name__)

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


def bar(share: float, width: int = 10) -> str:
    filled = max(1, round(share * width)) if share > 0 else 0
    return "🟦" * filled + "⬜" * (width - filled)


def build_router(settings: Settings, db: Database, llm: LLMClient | None, rates: RateService | None = None) -> Router:
    router = Router()
    cur = settings.currency

    def allowed(user_id: int | None) -> bool:
        return not settings.allowed_users or (user_id is not None and user_id in settings.allowed_users)

    async def tz_of(user_id: int) -> ZoneInfo:
        return await user_tz(db, settings.timezone, user_id)

    def row_buttons(rec_id: int, label: str) -> list[InlineKeyboardButton]:
        short = label[:14]
        return [InlineKeyboardButton(text=f"↩️ {short}", callback_data=f"del:{rec_id}"),
                InlineKeyboardButton(text="🏷 Категория", callback_data=f"cat:{rec_id}")]

    async def budget_warning(user_id: int, category: str) -> str:
        limit = (await db.get_budgets(user_id)).get(category)
        if not limit:
            return ""
        tz = await tz_of(user_id)
        since, _, _ = period_range("month", datetime.now(timezone.utc), tz)
        spent = await db.spent_in_category(user_id, category, since)
        if spent >= limit:
            return f"\n🚨 Лимит «{category}» превышен: {fmt(spent)} из {fmt(limit)} {cur}"
        if spent >= limit * 0.8:
            return f"\n⚠️ «{category}»: потрачено {fmt(spent)} из {fmt(limit)} {cur} ({spent / limit * 100:.0f}%)"
        return ""

    def money(v: float, code: str | None = None) -> str:
        return f"{fmt(v)} {SYMBOLS.get(code, code) if code else cur}"

    async def save(msg: Message, items: list[Expense], tags: str = "", note: str = "") -> None:
        uid = msg.from_user.id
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
        for e, c in zip(items, converted):
            when = now - timedelta(days=e.days_ago)
            rec_id = await db.add(uid, c.amount, e.description, e.category, when, e.kind,
                                  c.currency, c.orig_amount, c.rate, tags=tags, note=note)
            icon, sign = {"income": ("💰", "+"), "saving": ("🐷", ""), "unsave": ("🐷", "")}.get(e.kind, ("✅", ""))
            day = {0: "", 1: " (вчера)", 2: " (позавчера)"}.get(e.days_ago, f" ({e.days_ago} дн. назад)")
            if c.currency:
                amount_txt = (f"{sign}{money(c.orig_amount, c.currency)} = {sign}{money(c.amount)} "
                              f"(курс {fmt(c.rate)}, {c.source})")
            else:
                amount_txt = f"{sign}{money(c.amount)}"
            lines.append(f"{icon} {e.description} — {amount_txt} ({e.category}){day}")
            if len(rows) < 8:
                rows.append(row_buttons(rec_id, e.description))
            if e.kind == "expense":
                w = await budget_warning(uid, e.category)
                if w and w not in warnings:
                    warnings.append(w)
        if len(items) > 1:
            sums = {k: sum(c.amount for e, c in zip(items, converted) if e.kind == k)
                    for k in ("expense", "income", "saving", "unsave")}
            names = {"expense": "расходы", "income": "доходы", "saving": "в копилку", "unsave": "из копилки"}
            parts = [f"{names[k]} {fmt(v)}" for k, v in sums.items() if v]
            lines.append(f"Итого: {', '.join(parts)} {cur}")
        if any(e.kind in ("saving", "unsave") for e in items):
            lines.append(f"🐷 В копилке теперь: {money(await db.savings_total(uid))}")
        if tags or note:
            lines.append(" ".join(f"#{t}" for t in tags.split()) + (f" 📝 {note}" if note else ""))
        await msg.answer("\n".join(lines) + "".join(warnings),
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

    async def handle_text(msg: Message, text: str) -> None:
        clean, tags, note = extract_meta(text)
        today = await bills.today_of(db, settings.timezone, msg.from_user.id)
        plan = bills.parse_bill(clean, today)
        if plan:
            await add_bill(msg, plan)
            return
        repeat = parse_command(clean)
        if repeat:
            clean = repeat[2]
        custom = await db.categories(msg.from_user.id)
        items = parse_simple(clean)
        if items is None and llm and clean:
            try:
                items = await llm.parse_expenses(clean, [c["name"] for c in custom])
            except Exception as e:  # LLMError, network errors
                log.warning("LLM parse failed: %s", e)
                await msg.answer("Не получилось разобрать сообщение. Попробуйте формат «кофе 8».")
                return
        if not items:
            await msg.answer("Не нашёл сумм. Пример: «кофе 8», «такси 12 и продукты 64», «+50000 зарплата».")
            return
        items = apply_custom(items, custom)
        if repeat:
            await add_rules(msg, repeat[0], repeat[1], items, tags, note)
        else:
            await save(msg, items, tags, note)

    async def add_bill(msg: Message, plan: dict) -> None:
        uid = msg.from_user.id
        custom = await db.categories(uid)
        items = parse_simple(plan["rest"])
        if items is None and llm and plan["rest"]:
            try:
                items = await llm.parse_expenses(plan["rest"], [c["name"] for c in custom])
            except Exception as e:
                log.warning("LLM parse failed (bill): %s", e)
        if not items or plan["due"] is None:
            await msg.answer("Чтобы добавить в список оплат, напишите что, сколько и когда:"+chr(10)+
                             "«оплатить интернет 50 15 числа», «оплатить свет 80 до 20.12», "
                             "«оплатить аренду 1200 5 числа каждый месяц».")
            return
        e = apply_custom(items[:1], custom)[0]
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
        if not allowed(msg.from_user.id):
            return
        text, kb = await bills_view(msg.from_user.id)
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("bpay:"))
    async def bill_pay_cb(cb: CallbackQuery) -> None:
        if not allowed(cb.from_user.id):
            return
        _, bill_id, due = cb.data.split(":")
        status, info = await bills.pay(db, rates, settings.timezone, cb.from_user.id, int(bill_id), due)
        if status != "ok":
            return await cb.answer("Не узнал курс, оплатите из приложения" if status == "no_rate" else "Уже отмечено")
        tail = f" Следующий срок {info['next']:%d.%m}." if info["next"] else ""
        await cb.message.answer(f"✅ Оплачено и записано: {info['name']} — {money(info['amount'])}.{tail}",
                                reply_markup=InlineKeyboardMarkup(
                                    inline_keyboard=[row_buttons(info["record_id"], info["name"])]))
        await cb.answer("Записал в расходы")

    @router.callback_query(F.data.startswith("bdel:"))
    async def bill_delete_cb(cb: CallbackQuery) -> None:
        if not allowed(cb.from_user.id):
            return
        ok = await db.delete_bill(cb.from_user.id, int(cb.data.split(":", 1)[1]))
        if ok:
            await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Убрано из списка" if ok else "Уже убрано")

    async def add_rules(msg: Message, period: str, day: int | None, items: list[Expense], tags: str, note: str) -> None:
        uid = msg.from_user.id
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
        if not allowed(msg.from_user.id):
            return
        text, kb = await rules_view(msg.from_user.id)
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("rdel:"))
    async def rule_delete_cb(cb: CallbackQuery) -> None:
        if not allowed(cb.from_user.id):
            return
        ok = await db.delete_recurring(cb.from_user.id, int(cb.data.split(":", 1)[1]))
        if ok:
            await cb.message.edit_reply_markup(reply_markup=None)
        await cb.answer("Больше не повторяется" if ok else "Уже отключено")

    @router.message(Command("week"))
    async def week_cmd(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        text = await build_digest(db, settings, msg.from_user.id)
        await msg.answer(text or "За эту и прошлую неделю записей нет.")

    @router.message(Command("digest"))
    async def digest_cmd(msg: Message, command: CommandObject) -> None:
        if not allowed(msg.from_user.id):
            return
        uid = msg.from_user.id
        arg = (command.args or "").strip().lower()
        if arg in ("on", "off", "вкл", "выкл"):
            await db.set_digest(uid, arg in ("on", "вкл"))
        enabled, _ = await db.digest_state(uid)
        await msg.answer("🗓 Итог недели по воскресеньям в 20:00: " + ("включён" if enabled else "выключен") +
                         chr(10) + "Изменить: /digest on или /digest off. Посмотреть сейчас: /week")

    @router.message(Command("tags"))
    async def tags_cmd(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        uid = msg.from_user.id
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
        if allowed(msg.from_user.id):
            await msg.answer(HELP)

    async def render_stats(user_id: int, period: str) -> tuple[str, InlineKeyboardMarkup]:
        tz = await tz_of(user_id)
        since, until, label = period_range(period, datetime.now(timezone.utc), tz)
        rows = await db.stats(user_id, since, until, "expense")
        totals = await db.totals(user_id, since, until)
        income, expense = totals.get("income", 0.0), totals.get("expense", 0.0)
        saved = totals.get("saving", 0.0) - totals.get("unsave", 0.0)
        lines = [f"📊 {PERIODS[period]} · {label}"]
        if not rows and not income and not saved:
            lines.append("\nЗаписей пока нет.")
        else:
            lines.append(f"\n💸 Расходы: {fmt(expense)} {cur}")
            if income:
                lines.append(f"💰 Доходы: {fmt(income)} {cur}")
                lines.append(f"📈 Баланс: {'+' if income >= expense else '−'}{fmt(abs(income - expense))} {cur}")
            if saved:
                lines.append(f"🐷 {'В копилку' if saved > 0 else 'Из копилки'}: {fmt(abs(saved))} {cur}")
            if rows:
                lines.append("")
                for c, s, n in rows:
                    lines.append(f"{c}: {fmt(s)} {cur} ({s / expense * 100:.0f}%)\n{bar(s / expense)}")
        kb = [[InlineKeyboardButton(text=("• " if k == period else "") + v, callback_data=f"stats:{k}")
               for k, v in PERIODS.items()]]
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb)

    @router.message(Command("stats"))
    async def stats(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        text, kb = await render_stats(msg.from_user.id, "month")
        await msg.answer(text, reply_markup=kb)

    @router.callback_query(F.data.startswith("stats:"))
    async def stats_cb(cb: CallbackQuery) -> None:
        if not allowed(cb.from_user.id):
            return
        period = cb.data.split(":", 1)[1]
        if period not in PERIODS:
            return await cb.answer()
        text, kb = await render_stats(cb.from_user.id, period)
        if cb.message.text != text:
            await cb.message.edit_text(text, reply_markup=kb)
        await cb.answer()

    @router.message(Command("last"))
    async def last(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        rows = await db.last(msg.from_user.id, 10)
        if not rows:
            await msg.answer("Записей пока нет.")
            return
        tz = await tz_of(msg.from_user.id)
        lines, kb = ["🕘 Последние записи:"], []
        for i, r in enumerate(rows, 1):
            when = datetime.fromisoformat(r.created_at).astimezone(tz).strftime("%d.%m %H:%M")
            sign = {"income": "+", "saving": "🐷 "}.get(r.kind, "−")
            orig = f" [{money(r.orig_amount, r.currency)}]" if r.currency else ""
            lines.append(f"{i}. {when} · {r.description} — {sign}{fmt(r.amount)} {cur}{orig} ({r.category})")
        buttons = [InlineKeyboardButton(text=f"❌ {i}", callback_data=f"del:{r.id}") for i, r in enumerate(rows, 1)]
        kb = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
        await msg.answer("\n".join(lines) + "\n\nНажмите ❌ с номером, чтобы удалить запись.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

    @router.message(Command("undo"))
    async def undo(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        r = await db.undo(msg.from_user.id)
        await msg.answer("Нечего отменять." if r is None else
                         f"↩️ Отменено: {r.description} — {fmt(r.amount)} {cur}")

    @router.message(Command("export"))
    async def export(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        data = await db.export_csv(msg.from_user.id, await tz_of(msg.from_user.id))
        await msg.answer_document(BufferedInputFile(data, filename="domkapital.csv"))

    @router.message(Command("piggy", "kopilka"))
    async def piggy(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        uid = msg.from_user.id
        total = await db.savings_total(uid)
        rows = [r for r in await db.search(uid, limit=200) if r.kind in ("saving", "unsave")][:8]
        tz = await tz_of(uid)
        lines = [f"🐷 В копилке: {money(total)}"]
        held = [h for h in await valuate(await db.holdings(uid), rates) if h["code"] != "GEL" or len(lines) > 99]
        if held:
            lines.append("\nСостав:")
            for h in held:
                line = f"{h['symbol']} {fmt(h['qty'])} {h['code']}"
                if h["rate"]:
                    sign = "+" if h["pnl"] >= 0 else "−"
                    line += (f" — сейчас {fmt(h['rate'])} {cur} за 1, стоит {fmt(h['value'])} {cur} "
                             f"(вложено {fmt(h['cost'])}, {sign}{fmt(abs(h['pnl']))})")
                else:
                    line += f" — курс недоступен, вложено {fmt(h['cost'])} {cur}"
                lines.append(line)
            lines.append("")
        for r in rows:
            when = datetime.fromisoformat(r.created_at).astimezone(tz).strftime("%d.%m")
            sign = "+" if r.kind == "saving" else "−"
            orig = f" [{money(r.orig_amount, r.currency)}]" if r.currency else ""
            lines.append(f"{when} {sign}{fmt(r.amount)} {cur}{orig}")
        lines.append("\nПополнить: «в копилку 100» или «копилка 50 usd по курсу 2.7». Снять: «из копилки 30».")
        await msg.answer("\n".join(lines))

    @router.message(Command("app"))
    async def app_cmd(msg: Message) -> None:
        if not allowed(msg.from_user.id):
            return
        if not settings.webapp_url:
            await msg.answer("Приложение пока не подключено.")
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📱 Открыть Domkapital", web_app=WebAppInfo(url=settings.webapp_url))]])
        await msg.answer("Приложение с графиками, лимитами и историей:", reply_markup=kb)

    @router.message(Command("tz"))
    async def tz_cmd(msg: Message, command: CommandObject) -> None:
        if not allowed(msg.from_user.id):
            return
        uid = msg.from_user.id
        if not command.args:
            tz = await tz_of(uid)
            await msg.answer(f"Ваш часовой пояс: {tz.key}\nСменить: /tz Europe/Moscow (или Asia/Dubai, Europe/Kyiv, Asia/Almaty...)")
            return
        try:
            tz = ZoneInfo(command.args.strip())
        except (ZoneInfoNotFoundError, ValueError):
            await msg.answer("Не знаю такой пояс. Формат: /tz Europe/Moscow")
            return
        await db.set_tz(uid, tz.key)
        await msg.answer(f"✅ Часовой пояс: {tz.key} (сейчас у вас {datetime.now(tz).strftime('%H:%M')})")

    @router.message(Command("budget"))
    async def budget(msg: Message, command: CommandObject) -> None:
        if not allowed(msg.from_user.id):
            return
        uid = msg.from_user.id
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
            await db.set_budget(uid, cat, amount)
            await msg.answer(f"✅ Лимит «{cat}»: {fmt(amount)} {cur} в месяц" if amount else f"Лимит «{cat}» убран.")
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
            lines.append(f"{c}: {fmt(spent)} из {fmt(limit)} {cur} ({spent / limit * 100:.0f}%)\n{bar(min(spent / limit, 1))}")
        await msg.answer("\n".join(lines))

    # --- buttons under records -------------------------------------------------
    @router.callback_query(F.data.startswith("del:"))
    async def delete_cb(cb: CallbackQuery) -> None:
        if not allowed(cb.from_user.id):
            return
        rec_id = int(cb.data.split(":", 1)[1])
        row = await db.delete(cb.from_user.id, rec_id)
        if row is None:
            return await cb.answer("Уже удалено")
        # drop this record's buttons from the message, keep the rest
        old = cb.message.reply_markup.inline_keyboard if cb.message.reply_markup else []
        kb = [r for r in old if not any(b.callback_data in (f"del:{rec_id}", f"cat:{rec_id}") for b in r)]
        await cb.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=kb) if kb else None)
        await cb.answer(f"Удалено: {row.description}")

    @router.callback_query(F.data.startswith("cat:"))
    async def category_cb(cb: CallbackQuery) -> None:
        if not allowed(cb.from_user.id):
            return
        rec_id = int(cb.data.split(":", 1)[1])
        if await db.get(cb.from_user.id, rec_id) is None:
            return await cb.answer("Запись не найдена")
        btns = [InlineKeyboardButton(text={INCOME: "💰 "}.get(c, "🐷 " if c in EXTRA_CATEGORIES else "") + c,
                                     callback_data=f"setc:{rec_id}:{i}")
                for i, c in enumerate([*ALL_CATEGORIES, *EXTRA_CATEGORIES])]
        btns += [InlineKeyboardButton(text=f"{c['icon']} {c['name']}", callback_data=f"setc:{rec_id}:c{c['id']}")
                 for c in await db.categories(cb.from_user.id)]
        kb = [btns[i:i + 2] for i in range(0, len(btns), 2)]
        await cb.message.answer("Выберите категорию:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
        await cb.answer()

    @router.callback_query(F.data.startswith("setc:"))
    async def set_category_cb(cb: CallbackQuery) -> None:
        if not allowed(cb.from_user.id):
            return
        _, rec_id, idx = cb.data.split(":")
        try:
            if idx.startswith("c"):  # the user's own category, by id
                cat = next(c["name"] for c in await db.categories(cb.from_user.id) if c["id"] == int(idx[1:]))
            else:
                cat = [*ALL_CATEGORIES, *EXTRA_CATEGORIES][int(idx)]
        except (ValueError, IndexError, StopIteration, RuntimeError):
            return await cb.answer()
        row = await db.get(cb.from_user.id, int(rec_id))
        if row is None or not await db.set_category(cb.from_user.id, row.id, cat):
            return await cb.answer("Запись не найдена")
        await cb.message.edit_text(f"🏷 {row.description} — {fmt(row.amount)} {cur} → {cat}")
        await cb.answer("Категория изменена")

    # --- voice and text --------------------------------------------------------
    @router.message(F.voice)
    async def voice(msg: Message, bot: Bot) -> None:
        if not allowed(msg.from_user.id):
            return
        if not llm:
            await msg.answer("Голос не настроен: задайте LLM_API_KEY на сервере.")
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
        await msg.answer(f"🎙 «{text}»")
        await handle_text(msg, text)

    @router.message(F.text & ~F.text.startswith("/"))
    async def text(msg: Message) -> None:
        if allowed(msg.from_user.id):
            await handle_text(msg, msg.text)

    return router


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    db = Database(settings.db_path)
    await db.connect()
    llm = LLMClient(settings.llm_api_key, settings.llm_base_url, settings.llm_model,
                    settings.whisper_model) if settings.llm_enabled else None
    log.info("Starting Domkapital (LLM %s)", "on" if llm else "off")
    bot = Bot(settings.bot_token)
    dp = Dispatcher()
    rates = RateService("GEL")
    dp.include_router(build_router(settings, db, llm, rates))
    runner = None
    if settings.webapp_url:
        runner = web.AppRunner(make_app(settings, db, llm, bot, rates))
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", settings.web_port).start()
        log.info("Mini App API on 127.0.0.1:%s, public URL %s", settings.web_port, settings.webapp_url)
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                text="Приложение", web_app=WebAppInfo(url=settings.webapp_url)))
        except Exception as e:
            log.warning("Could not set menu button: %s", e)
    jobs = asyncio.create_task(run_forever(bot, db, settings, rates))
    try:
        await dp.start_polling(bot)
    finally:
        jobs.cancel()
        if runner:
            await runner.cleanup()
        await db.close()
        await bot.session.close()


def main() -> None:
    asyncio.run(run())
