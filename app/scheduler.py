"""Background job: posts repeating payments and sends the weekly summary."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .bills import due_reminders
from .config import Settings
from .db import Database
from .digest import due_digests
from .recurring import run_due

log = logging.getLogger(__name__)
INTERVAL = 300  # seconds


async def tick(bot: Bot, db: Database, settings: Settings, rates, now=None) -> None:
    for item in await run_due(db, rates, settings.timezone, now):
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="↩️ Отменить", callback_data=f"del:{item['record_id']}")]])
        sign = "+" if item["kind"] == "income" else ""
        try:
            await bot.send_message(
                item["user_id"], f"🔁 По расписанию: {item['description']} — {sign}{item['amount']:g} "
                f"{settings.currency}\nСледующий раз {item['next']:%d.%m}. Список: /repeat", reply_markup=kb)
        except Exception as e:  # the record is saved anyway
            log.warning("Could not notify about a recurring payment: %s", e)
    for user_id, day, b in await due_reminders(db, rates, settings.timezone, now):
        if settings.allowed_users and user_id not in settings.allowed_users:
            continue
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Оплатил", callback_data=f"bpay:{b['id']}:{b['due_date']}")]])
        total = f"{b['base_amount']:g} {settings.currency}" if b["base_amount"] is not None else f"{b['amount']:g} {b['currency']}"
        try:
            await bot.send_message(user_id, f"⏰ Пора оплатить: {b['name']} — {total} ({b['when']}, "
                                            f"{b['due_date'][8:10]}.{b['due_date'][5:7]})", reply_markup=kb)
        except Exception as e:
            log.warning("Could not send a bill reminder: %s", e)
            continue
        await db.mark_reminded(b["id"], day)
    for user_id, week, text in await due_digests(db, settings, now):
        try:
            await bot.send_message(user_id, text)
        except Exception as e:
            log.warning("Could not send the weekly summary: %s", e)
            continue
        await db.mark_digest(user_id, week)


async def run_forever(bot: Bot, db: Database, settings: Settings, rates) -> None:
    while True:
        try:
            await tick(bot, db, settings, rates)
        except Exception:
            log.exception("Scheduler tick failed")
        await asyncio.sleep(INTERVAL)
