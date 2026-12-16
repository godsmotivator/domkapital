"""Background job: posts repeating payments and sends the weekly summary."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone

from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from .maincur import view as main_view
from .mypath.chat import send_reminders as path_reminders
from . import alerts, debts
from .access import Access
from .bills import due_reminders
from .offsite import owner_copy
from .tz import user_tz
from .security import daily_backup
from .config import Settings
from .db import Database
from .digest import due_digests, due_evenings
from .extras import due_events
from .recurring import run_due

log = logging.getLogger(__name__)
INTERVAL = 300  # seconds


async def _send(bot: Bot, access: Access, account_id: int, text: str, **kwargs) -> bool:
    """Tell everybody who shares this ledger; True if at least one message went out."""
    sent = False
    for chat_id in await access.chats(account_id):
        try:
            await bot.send_message(chat_id, text, **kwargs)
            sent = True
        except Exception as e:
            log.warning("Could not send a notification: %s", e)
    return sent


async def tick(bot: Bot, db: Database, settings: Settings, rates, now=None) -> None:
    access = Access(db, settings.allowed_users)
    for item in await run_due(db, rates, settings.timezone, now):
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="↩️ Отменить", callback_data=f"del:{item['record_id']}")]])
        sign = "+" if item["kind"] == "income" else ""
        await _send(
                bot, access, item["user_id"], f"🔁 По расписанию: {item['description']} — {sign}"
                f"{(await main_view(db, rates, item['user_id'], settings.currency)).text(item['amount'])}\nСледующий раз {item['next']:%d.%m}. Список: /repeat", reply_markup=kb)
    for user_id, day, b in await due_reminders(db, rates, settings.timezone, now):
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Оплатил", callback_data=f"bpay:{b['id']}:{b['due_date']}")]])
        total = ((await main_view(db, rates, user_id, settings.currency)).text(b["base_amount"])
                 if b["base_amount"] is not None and not b["currency"] else f"{b['amount']:g} {b['currency'] or settings.currency}")
        if await _send(bot, access, user_id, f"⏰ Пора оплатить: {b['name']} — {total} ({b['when']}, "
                                            f"{b['due_date'][8:10]}.{b['due_date'][5:7]})", reply_markup=kb):
            await db.mark_reminded(b["id"], day)
    moment = now or datetime.now(timezone.utc)
    for user_id, day, d in await debts.due_reminders(db, settings.timezone, moment):
        mine = d["direction"] == "me"
        total = (f"{_n(d['remaining'])} {d['currency']}" if d["currency"]
                 else (await main_view(db, rates, user_id, settings.currency)).text(d["remaining"]))
        late = "сегодня" if d["due_date"] == day else f"срок был {date.fromisoformat(d['due_date']):%d.%m}"
        text = (f"🤝 Пора вернуть долг: {d['person']}, {total} ({late})" if mine
                else f"🤝 Должны вернуть вам: {d['person']}, {total} ({late})")
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="✅ Отдал" if mine else "✅ Вернули", callback_data=f"dpay:{d['id']}:{d['remaining']}")]])
        if await _send(bot, access, user_id, text, reply_markup=kb):
            await db.mark_debt_reminded(d["id"], day)
    for user_id, alert_id, text in await alerts.due(db, rates):
        if await _send(bot, access, user_id, text):
            await db.delete_alert(user_id, alert_id)
    for user_id, key, text in await due_events(db, settings, moment):
        if await _send(bot, access, user_id, text):
            await db.mark_noticed(user_id, key)
    await offsite_backups(bot, db, settings, moment)
    for user_id, key in await due_evenings(db, settings, moment):
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Не напоминать", callback_data="evoff")]])
        if await _send(bot, access, user_id, EVENING_TEXT, reply_markup=kb):
            await db.mark_noticed(user_id, key)
    for user_id, week, text in await due_digests(db, settings, now, rates):
        if await _send(bot, access, user_id, text):
            await db.mark_digest(user_id, week)
    try:  # last and on its own: nothing about money waits for it
        await path_reminders(bot, db, settings, moment)
    except Exception:
        log.exception("«Мой путь» reminders failed")


def _n(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").rstrip("0").rstrip(".")


async def offsite_backups(bot: Bot, db: Database, settings: Settings, now: datetime) -> None:
    """Once a week every owner gets a copy of their data, so it survives the loss of the server."""
    for owner in sorted(settings.allowed_users):
        local = now.astimezone(await user_tz(db, settings.timezone, owner))
        key = "backup:{}-W{:02d}".format(*local.isocalendar()[:2])
        if local.hour < 10 or await db.noticed(owner, key):
            continue
        try:
            await bot.send_document(owner, BufferedInputFile(await owner_copy(db, owner),
                                    filename=f"domkapital-{local:%Y-%m-%d}.db"), caption=BACKUP_CAPTION)
        except Exception as e:
            log.warning("Could not send the weekly copy: %s", e)
            continue
        await db.mark_noticed(owner, key)


EVENING_TEXT = ("🌙 Сегодня ничего не записано. Были траты? Напишите или скажите их сюда, например «кофе 8».\n"
                "Заодно можно свериться: «на руках 40, на карте 25».")


BACKUP_CAPTION = ("💾 Копия ваших данных на случай, если с сервером что-то случится. Открывать её не нужно, "
                  "просто не удаляйте. Присылается раз в неделю, вручную: /backup")


async def run_forever(bot: Bot, db: Database, settings: Settings, rates) -> None:
    while True:
        try:
            await tick(bot, db, settings, rates)
        except Exception:
            log.exception("Scheduler tick failed")
        try:
            if await daily_backup(db, settings.db_path, datetime.now(timezone.utc).date()):
                log.info("Daily backup saved")
        except Exception:
            log.exception("Backup failed")
        await asyncio.sleep(INTERVAL)
