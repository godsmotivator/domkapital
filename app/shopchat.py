"""The shopping list as a chat message with a button per thing, kept up to date from either side."""
from __future__ import annotations

import asyncio
import logging

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .db import Database

log = logging.getLogger(__name__)
_locks: dict[int, asyncio.Lock] = {}


def view(items: list[dict]) -> tuple[str, InlineKeyboardMarkup | None]:
    left = [i for i in items if not i["done"]]
    if not items:
        return "🛒 Список пуст. Напишите: «купить молоко, хлеб».", None
    if not left:
        return "🛒 Всё куплено. Сумму можно записать в приложении, кнопка «Покупки».", None
    rows = [[InlineKeyboardButton(text=f"✓ {i['name']}", callback_data=f"shop:{i['id']}")] for i in left[:40]]
    return f"🛒 Купить: {len(left)}. Нажмите на товар, когда положите в корзину.", InlineKeyboardMarkup(inline_keyboard=rows)


async def sync(db: Database, bot, user_id: int) -> None:
    """Redraw every chat's list message of this account after the list changed anywhere."""
    if bot is None:
        return
    # one at a time and read inside the lock: quick taps must not leave an older list on screen
    async with _locks.setdefault(user_id, asyncio.Lock()):
        messages = await db.shop_messages(user_id)
        if not messages:
            return
        body, keys = view(await db.shop_list(user_id))
        for chat_id, message_id in messages:
            try:
                await bot.edit_message_text(text=body, chat_id=chat_id, message_id=message_id, reply_markup=keys,
                                            request_timeout=5)
            except TelegramBadRequest as e:
                if "not modified" not in str(e):  # the message was deleted from the chat
                    await db.shop_forget_message(user_id, chat_id)
            except TelegramForbiddenError:
                await db.shop_forget_message(user_id, chat_id)
            except TelegramAPIError as e:  # network trouble: the next change redraws it
                log.warning("shopping message not updated: %s", e)
