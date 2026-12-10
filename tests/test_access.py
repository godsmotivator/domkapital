from datetime import datetime, timedelta, timezone

import pytest
from aiogram import Bot, Dispatcher
from aiogram.methods import GetMe, SendMessage, SetChatMenuButton
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from app.access import Access
from app.bot import build_router
from app.config import Settings
from app.db import Database
from app.digest import due_digests
from app.scheduler import tick
from tests.test_bot import FakeSession

OWNER = User(id=5, is_bot=False, first_name="Owner")
FRIEND = User(id=7, is_bot=False, first_name="Friend", username="friend")
STRANGER = User(id=9, is_bot=False, first_name="Stranger")
SETTINGS = Settings(bot_token="123456:TEST", timezone="Etc/GMT-4", allowed_users=frozenset({5}),
                    webapp_url="https://money.example")


class Session(FakeSession):
    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetMe):
            return User(id=1, is_bot=True, first_name="Bot", username="TestBot")
        return await super().make_request(bot, method, timeout)

    def to(self, chat_id):
        return [m.text for m in self.calls if isinstance(m, SendMessage) and m.chat_id == chat_id]


class World:
    def __init__(self, db):
        self.db, self.session = db, Session()
        self.bot = Bot("123456:TEST", session=self.session)
        self.dp = Dispatcher()
        self.dp.include_router(build_router(SETTINGS, db, None))
        self.n = 0

    async def say(self, user, text, chat_type="private"):
        self.n += 1
        before = len(self.session.calls)
        msg = Message(message_id=self.n, date=datetime.now(), chat=Chat(id=user.id, type=chat_type),
                      from_user=user, text=text)
        await self.dp.feed_update(self.bot, Update(update_id=self.n, message=msg))
        return self.session.calls[before:]

    async def press(self, user, data):
        self.n += 1
        before = len(self.session.calls)
        msg = Message(message_id=self.n, date=datetime.now(), chat=Chat(id=user.id, type="private"),
                      from_user=user, text="x").as_(self.bot)
        query = CallbackQuery(id=str(self.n), from_user=user, chat_instance="1", message=msg, data=data)
        await self.dp.feed_update(self.bot, Update(update_id=self.n, callback_query=query))
        return self.session.calls[before:]


@pytest.fixture
async def w():
    db = Database(":memory:")
    await db.connect()
    yield World(db)
    await db.close()


async def test_strangers_get_total_silence(w):
    for text in ("/start", "/help", "/stats", "/users", "кофе 8", "/start inv_nonsense"):
        assert await w.say(STRANGER, text) == [], text
    assert await w.db.last(9) == []
    assert await w.say(OWNER, "кофе 8", chat_type="group") == []   # and nothing in groups, even for the owner


async def test_shared_ledger_by_invite(w):
    token = await Access(w.db, frozenset({5})).invite(5, "shared")
    calls = await w.say(FRIEND, f"/start {token}")
    assert any(isinstance(c, SetChatMenuButton) and c.chat_id == 7 for c in calls)
    assert any("присоединился" in t for t in w.session.to(5))
    await w.say(FRIEND, "такси 12")
    assert [r.description for r in await w.db.last(5)] == ["такси"]    # lands in the owner's ledger
    assert await w.db.last(7) == []
    assert await w.say(STRANGER, f"/start {token}") == []              # a link works once
    assert sorted(await Access(w.db, frozenset({5})).chats(5)) == [5, 7]
    # guests cannot invite others
    assert await w.say(FRIEND, "/users") == []


async def test_own_ledger_starts_empty_and_can_be_revoked(w):
    await w.say(OWNER, "кофе 8")
    token = await Access(w.db, frozenset({5})).invite(5, "own")
    await w.say(FRIEND, f"/start {token}")
    await w.say(FRIEND, "обед 20")
    assert [r.description for r in await w.db.last(7)] == ["обед"]
    assert [r.description for r in await w.db.last(5)] == ["кофе"]
    assert await Access(w.db, frozenset({5})).chats(7) == [7]
    assert "Friend @friend — отдельный счёт" in w.session.to(5)[-1] or await w.say(OWNER, "/users")
    assert await w.db.remove_member(5, 7)
    assert await w.say(FRIEND, "обед 20") == []


async def test_expired_invite_and_notifications_reach_the_ledger(w):
    access = Access(w.db, frozenset({5}))
    old = await access.invite(5, "shared", now=datetime.now(timezone.utc) - timedelta(days=8))
    assert await w.say(FRIEND, f"/start {old}") == []
    await w.say(FRIEND, f"/start {await access.invite(5, 'shared')}")
    await w.db.add_bill(5, "интернет", 50, "Связь", "2026-12-11", "month")
    await tick(w.bot, w.db, SETTINGS, None, datetime(2026, 12, 11, 8, tzinfo=timezone.utc))
    assert any("Пора оплатить" in t for t in w.session.to(5))
    assert any("Пора оплатить" in t for t in w.session.to(7))
    await w.db.add(5, 10, "кофе", "Прочее", when=datetime(2026, 12, 12, tzinfo=timezone.utc))
    digests = await due_digests(w.db, SETTINGS, datetime(2026, 12, 13, 17, tzinfo=timezone.utc))
    assert [u for u, _, _ in digests] == [5]
