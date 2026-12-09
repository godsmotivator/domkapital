"""Background job: posts repeating payments and sends the weekly summary."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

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
