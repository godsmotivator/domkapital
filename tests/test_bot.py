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


class FakeRates:
    """Pretends the market rate is 2.5 lari per unit, except for a missing currency."""
    async def get(self, code):
        return None if code == "KZT" else (2.5, "курс НБГ")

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
        self.dp.include_router(build_router(settings, db, None, FakeRates()))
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
    assert "кофе — 8 ₾ (Кафе и рестораны)" in await bot.say("кофе 8")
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


async def test_foreign_currency_with_given_rate(h):
    bot, db = h
    reply = await bot.say("куртка 50 usd по курсу 2.7")
    assert "135" in reply and "2.7" in reply and "ваш курс" in reply
    r = (await db.last(5, 1))[0]
    assert (r.amount, r.currency, r.orig_amount, r.rate) == (135.0, "USD", 50.0, 2.7)


async def test_foreign_currency_uses_market_rate_when_none_given(h):
    bot, db = h
    reply = await bot.say("кофе $4")
    assert "10" in reply and "курс НБГ" in reply
    r = (await db.last(5, 1))[0]
    assert (r.amount, r.currency, r.rate) == (10.0, "USD", 2.5)
    assert r.category == "Кафе и рестораны"


async def test_unknown_rate_saves_nothing(h):
    bot, db = h
    reply = await bot.say("такси 1000 тенге")
    assert "курс" in reply and "Ничего не записал" in reply
    assert await db.last(5, 1) == []


async def test_piggy_bank_flow(h):
    bot, db = h
    await bot.say("в копилку 100")
    reply = await bot.say("копилка 50 usd по курсу 2")
    assert "В копилке теперь: 200" in reply
    reply = await bot.say("из копилки 30")
    assert "В копилке теперь: 170" in reply
    assert await db.savings_total(5) == 170.0
    # piggy money is neither an expense nor income
    totals = await db.totals(5, "0001-01-01")
    assert "expense" not in totals and "income" not in totals
    assert "В копилке: 195" in await bot.say("/piggy")  # 70 lari + 50 $ at today's 2.5
    stats = await bot.say("/stats")
    assert "🐷" not in stats and "копилк" not in stats.lower()   # the piggy bank is shown only by /piggy
    assert "из копилки" in await bot.say("/last")                 # transfers are listed among the records


async def test_piggy_category_button_flips_record(h):
    bot, db = h
    await bot.say("штука 5")
    rec = (await db.last(5, 1))[0]
    await bot.press(f"setc:{rec.id}:12")   # ALL_CATEGORIES has 11 entries; then Доход, Копилка, Из копилки
    assert (await db.get(5, rec.id)).kind == "saving"


async def test_crypto_in_piggy_with_holdings(h):
    bot, db = h
    reply = await bot.say("в копилку 0.01 btc по курсу 130000")
    assert "1 300" in reply and "0.01" in reply
    await bot.say("копилка 0.5 eth")
    r = (await db.last(5, 1))[0]
    assert (r.currency, r.orig_amount, r.rate, r.amount) == ("ETH", 0.5, 2.5, 1.25)
    hold = {c: (q, cost) for c, q, cost in await db.holdings(5)}
    assert hold["BTC"] == (0.01, 1300.0) and hold["ETH"] == (0.5, 1.25)
    out = await bot.say("/piggy")
    assert "BTC" in out and "вложено 1 300" in out and "ETH" in out


async def test_tags_note_and_repeat_commands(h):
    bot, db = h
    reply = await bot.say("такси 12 #отпуск (из аэропорта)")
    assert "#отпуск" in reply and "из аэропорта" in reply
    row = (await db.last(5, 1))[0]
    assert (row.description, row.tags, row.note) == ("такси", "отпуск", "из аэропорта")
    await bot.say("ежемесячно интернет 50")
    assert len(await db.list_recurring(5)) == 1
    assert [r.description for r in await db.last(5, 2)] == ["интернет", "такси"]   # due today -> posted
    assert "интернет" in await bot.say("/repeat")
    rule = (await db.list_recurring(5))[0]
    await bot.press(f"rdel:{rule['id']}")
    assert await db.list_recurring(5) == []
    assert "#отпуск" in await bot.say("/tags")
    assert "Итог недели" in await bot.say("/week")
    assert "выключен" in await bot.say("/digest off")


async def test_own_category_in_chat_and_picker(h):
    bot, db = h
    cid = await db.add_category(5, "Питомцы", "🐶", "корм")
    assert "Питомцы" in await bot.say("корм 25")
    await bot.say("штука 5")
    rec = (await db.last(5, 1))[0]
    await bot.press(f"setc:{rec.id}:c{cid}")
    assert (await db.get(5, rec.id)).category == "Питомцы"


async def test_bills_in_chat(h):
    bot, db = h
    reply = await bot.say("оплатить интернет 50 15 числа каждый месяц")
    assert "список оплат" in reply and "50" in reply
    assert await db.last(5, 1) == []                    # nothing is spent yet
    assert "интернет" in await bot.say("/bills")
    b = (await db.list_bills(5))[0]
    await bot.press(f"bpay:{b['id']}:{b['due_date']}")
    assert (await db.last(5, 1))[0].amount == 50
    assert (await db.list_bills(5))[0]["due_date"] > b["due_date"]
    await bot.press(f"bdel:{b['id']}")
    assert await db.list_bills(5) == []
    assert "когда" in await bot.say("оплатить свет 80")   # no date -> a hint, not an expense


async def test_todays_conversation_can_be_wiped_but_notices_stay(h):
    from aiohttp.test_utils import TestClient, TestServer
    from aiogram.methods import DeleteMessages
    from app import chatlog
    from app.api import make_app
    from test_api import H, TOKEN

    harness, db = h
    harness.session.middleware(chatlog.outgoing(db))
    await harness.say("кофе 8")
    await harness.bot.send_message(CHAT.id, "Итог недели")  # sent by the scheduler, outside any conversation
    remembered = await db.chat_since(CHAT.id, "2000-01-01")
    assert 1 in remembered and len(remembered) == 2            # what was written and what was answered

    app = make_app(Settings(bot_token=TOKEN, allowed_users=frozenset({5})), db, None, harness.bot, FakeRates())
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        r = await client.post("/api/chat/clear", headers=H())
        assert (r.status, await r.json()) == (200, {"deleted": 2})
        [wiped] = [m for m in harness.session.calls if isinstance(m, DeleteMessages)]
        assert wiped.chat_id == 5 and wiped.message_ids == remembered
        assert await (await client.post("/api/chat/clear", headers=H())).json() == {"deleted": 0}
        assert await db.last(5)                                # the record itself stays
    finally:
        await client.close()
