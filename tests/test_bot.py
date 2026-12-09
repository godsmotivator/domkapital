"""End-to-end tests: real aiogram Dispatcher + router, fake Telegram session."""
from datetime import datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage, SendDocument
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from app.bot import build_router
from app.config import Settings
from app.db import Database

USER = User(id=5, is_bot=False, first_name="T")
CHAT = Chat(id=5, type="private")


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def close(self): ...

    async def stream_content(self, *a, **k):
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, (SendMessage, SendDocument)):
            return Message(message_id=len(self.calls) + 100, date=datetime.now(), chat=CHAT,
                           text=getattr(method, "text", None))
        return True

    def texts(self):
        return [m.text for m in self.calls if isinstance(m, SendMessage)]


class Harness:
    def __init__(self, db, settings):
        self.session = FakeSession()
        self.bot = Bot("123456:TEST", session=self.session)
        self.dp = Dispatcher()
        self.dp.include_router(build_router(settings, db, None))
        self.n = 0

    def msg(self, text, user=USER):
        return Message(message_id=1, date=datetime.now(), chat=CHAT, from_user=user, text=text)

    async def say(self, text, user=USER):
        self.n += 1
        await self.dp.feed_update(self.bot, Update(update_id=self.n, message=self.msg(text, user)))
        return self.session.texts()[-1] if self.session.texts() else None

    async def press(self, data):
        self.n += 1
        cb = CallbackQuery(id=str(self.n), from_user=USER, chat_instance="x", data=data, message=self.msg("x"))
        await self.dp.feed_update(self.bot, Update(update_id=self.n, callback_query=cb))


@pytest.fixture
async def h():
    db = Database(":memory:")
    await db.connect()
    yield Harness(db, Settings(bot_token="123456:TEST", timezone="Etc/GMT-4")), db
    await db.close()


async def test_expense_income_and_stats(h):
    bot, db = h
    assert "кофе — 8 ₽ (Кафе и рестораны)" in await bot.say("кофе 8")
    assert "💰" in await bot.say("+50000 зарплата")
    out = await bot.say("/stats")
    assert "Расходы: 8" in out and "Доходы: 50 000" in out and "Баланс" in out
    assert "вчера" in await bot.say("вчера обед 350")
    assert len(await db.last(5, 10)) == 3


async def test_multiple_and_unparsable(h):
    bot, db = h
    out = await bot.say("такси 12 и продукты 64")
    assert "Итого: расходы 76" in out
    assert "Не нашёл сумм" in await bot.say("привет как дела")


async def test_undo_last_export_and_delete_button(h):
    bot, db = h
    await bot.say("кофе 8")
    await bot.say("чай 3")
    assert "чай" in await bot.say("/last")
    assert "Отменено: чай" in await bot.say("/undo")
    rec = (await db.last(5, 1))[0]
    await bot.press(f"del:{rec.id}")
    assert await db.last(5) == []
    await bot.say("/export")
    assert any(isinstance(c, SendDocument) for c in bot.session.calls)


async def test_change_category_button(h):
    bot, db = h
    await bot.say("штука 5")
    rec = (await db.last(5, 1))[0]
    assert rec.category == "Прочее"
    await bot.press(f"setc:{rec.id}:0")  # index 0 = Продукты
    assert (await db.get(5, rec.id)).category == "Продукты"


async def test_budget_warning_and_tz(h):
    bot, db = h
    assert "Лимит «Продукты»" in await bot.say("/budget продукты 100")
    assert "85%" in await bot.say("продукты 85")
    assert "превышен" in await bot.say("продукты 50")
    assert "Продукты" in await bot.say("/budget")
    assert "часовой пояс: Etc/GMT-4" in await bot.say("/tz")
    assert "✅" in await bot.say("/tz Europe/Moscow")
    assert await db.get_tz(5) == "Europe/Moscow"
    assert "Не знаю" in await bot.say("/tz Mars/Base")


async def test_access_restriction():
    db = Database(":memory:")
    await db.connect()
    bot = Harness(db, Settings(bot_token="123456:TEST", allowed_users=frozenset({999})))
    await bot.say("кофе 8")
    assert await db.last(5) == [] and bot.session.texts() == []
    await db.close()


async def test_bonus_is_income_and_category_button_can_flip_kind(h):
    bot, db = h
    await bot.say("бонус 50")
    rec = (await db.last(5, 1))[0]
    assert rec.kind == "income" and rec.category == "Доход"
    await bot.say("штука 5")
    rec = (await db.last(5, 1))[0]
    assert rec.kind == "expense"
    await bot.press(f"setc:{rec.id}:11")  # last index = «Доход»
    flipped = await db.get(5, rec.id)
    assert (flipped.kind, flipped.category) == ("income", "Доход")
    await bot.press(f"setc:{rec.id}:0")   # back to Продукты
    assert (await db.get(5, rec.id)).kind == "expense"
