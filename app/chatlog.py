"""Which messages of a chat are the conversation, so that today's can be wiped from the app.

Only what the person wrote and what the bot answered while handling it is remembered. Reports and
reminders are sent by the scheduler on its own, so they are never in the list and stay in the chat.
"""
from __future__ import annotations

from contextvars import ContextVar

from aiogram.types import Message

TALK: ContextVar[int | None] = ContextVar("talk", default=None)   # the chat being answered right now


def outgoing(db):
    """Session middleware: remember what is sent as an answer. Edits of old messages do not count."""
    async def middleware(make_request, bot, method):
        result = await make_request(bot, method)
        chat = TALK.get()
        if chat is not None and type(method).__name__.startswith("Send"):
            for message in result if isinstance(result, list) else [result]:
                if isinstance(message, Message) and message.chat.id == chat:
                    await db.chat_remember(chat, message.message_id)
        return result
    return middleware
