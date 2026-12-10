"""Background job: posts repeating payments and sends the weekly summary."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .access import Access
from .bills import due_reminders
from .security import daily_backup
from .config import Settings
from .db import Database
from .digest import due_digests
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
                bot, access, item["user_id"], f"🔁 По расписанию: {item['description']} — {sign}{item['amount']:g} "
                f"{settings.currency}\nСледующий раз {item['next']:%d.%m}. Список: /repeat", reply_markup=kb)
    for user_id, day, b in await due_reminders(db, rates, settings.timezone, now):
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Оплатил", callback_data=f"bpay:{b['id']}:{b['due_date']}")]])
        total = f"{b['base_amount']:g} {settings.currency}" if b["base_amount"] is not None else f"{b['amount']:g} {b['currency']}"
        if await _send(bot, access, user_id, f"⏰ Пора оплатить: {b['name']} — {total} ({b['when']}, "
                                            f"{b['due_date'][8:10]}.{b['due_date'][5:7]})", reply_markup=kb):
            await db.mark_reminded(b["id"], day)
    for user_id, week, text in await due_digests(db, settings, now):
        if await _send(bot, access, user_id, text):
            await db.mark_digest(user_id, week)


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
