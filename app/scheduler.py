"""Background job: posts repeating payments and sends the weekly summary."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone

from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from . import debts
from .access import Access
from .bills import due_reminders
from .offsite import owner_copy
from .outlook import upcoming
from .tz import user_tz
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
    moment = now or datetime.now(timezone.utc)
    for user_id, day, d in await debts.due_reminders(db, settings.timezone, moment):
        mine = d["direction"] == "me"
        total = f"{_n(d['remaining'])} {d['currency'] or settings.currency}"
        late = "сегодня" if d["due_date"] == day else f"срок был {date.fromisoformat(d['due_date']):%d.%m}"
        text = (f"🤝 Пора вернуть долг: {d['person']}, {total} ({late})" if mine
                else f"🤝 Должны вернуть вам: {d['person']}, {total} ({late})")
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="✅ Отдал" if mine else "✅ Вернули", callback_data=f"dpay:{d['id']}:{d['remaining']}")]])
        if await _send(bot, access, user_id, text, reply_markup=kb):
            await db.mark_debt_reminded(d["id"], day)
    await shortages(bot, db, settings, access, rates, moment)
    await offsite_backups(bot, db, settings, moment)
    for user_id, week, text in await due_digests(db, settings, now):
        if await _send(bot, access, user_id, text):
            await db.mark_digest(user_id, week)


def _n(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").rstrip("0").rstrip(".")


async def shortages(bot: Bot, db: Database, settings: Settings, access: Access, rates, now: datetime) -> None:
    """Warn once when the coming week's payments are bigger than the balance."""
    for user_id in sorted(set(await db.bill_users()) | set(await db.debt_users())):
        if now.astimezone(await user_tz(db, settings.timezone, user_id)).hour < 10:
            continue
        ahead = await upcoming(db, rates, settings.timezone, user_id, days=7, now=now)
        if ahead["free"] >= 0 or not ahead["total"]:
            continue
        key = "short:" + ",".join(ahead["keys"])
        if await db.noticed(user_id, key):
            continue
        cur = settings.currency
        if await _send(bot, access, user_id,
                       f"⚠️ Денег на ближайшие оплаты не хватает.\nНужно за 7 дней: {_n(ahead['total'])} {cur}, "
                       f"на счету: {_n(ahead['balance'])} {cur}.\nНе хватает: {_n(-ahead['free'])} {cur}."):
            await db.mark_noticed(user_id, key)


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
