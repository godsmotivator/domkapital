"""Attacks on the bot and the Mini App: each one must be refused."""
import json
from datetime import date, datetime, timezone

import pytest
from aiogram.methods import LeaveChat
from aiogram.types import Chat, ChatMemberMember, ChatMemberUpdated, ChatMemberLeft, Update, Voice, Message

from app.access import app_path
from app.api import validate_init_data
from app.db import Database
from app.security import Alarm, RateLimiter, daily_backup
from tests.test_access import OWNER, w  # noqa: F401  (fixture)
from tests.test_api import H, TOKEN, client, init_data  # noqa: F401  (fixture)


@pytest.mark.parametrize("forged", [
    "hash=я", "hash=" + "0" * 64, "user=%7B%22id%22%3A5%7D", "x" * 10000, "hash=1&hash=2", "=&=&=", "%ff%fe",
])
def test_forged_signatures_are_refused_without_crashing(forged):
    assert validate_init_data(forged, TOKEN) is None


def test_old_future_foreign_and_replayed_fields():
    good = init_data()
    assert validate_init_data(good, TOKEN)["id"] == 5
    assert validate_init_data(good, "999:OTHER") is None
    assert validate_init_data(good + "&user=%7B%22id%22%3A1%7D", TOKEN) is None
    assert validate_init_data(good, TOKEN, now=datetime.now().timestamp() + 2 * 86400) is None   # expired
    assert validate_init_data(good, TOKEN, now=datetime.now().timestamp() - 3600) is None        # from the future


def test_rate_limiter_and_alarm():
    t = [0.0]
    limit = RateLimiter(3, 10, max_keys=4, clock=lambda: t[0])
    assert [limit.allow("a") for _ in range(4)] == [True, True, True, False]
    t[0] = 11
    assert limit.allow("a")
    for i in range(100):
        limit.allow(i)
    assert len(limit._hits) <= 4
    alarm = Alarm(threshold=3, clock=lambda: t[0])
    assert [alarm.hit() for _ in range(6)] == [False, False, True, False, False, False]


async def test_flood_of_forged_requests_is_throttled_but_the_owner_still_gets_in(client):
    c, _ = client
    codes = [(await c.get("/api/summary", headers=H(tamper=True))).status for _ in range(40)]
    assert codes.count(401) == 30 and codes.count(429) == 10
    assert (await c.get("/api/summary", headers=H())).status == 200


async def test_security_headers_everywhere(client):
    c, _ = client
    for path in ("/", app_path(TOKEN), "/nothing"):
        h = (await c.get(path)).headers
        assert "default-src 'none'" in h["Content-Security-Policy"] and "unsafe-eval" not in h["Content-Security-Policy"]
        assert "sha256-" in h["Content-Security-Policy"] and h["X-Content-Type-Options"] == "nosniff"
        assert h["Strict-Transport-Security"] and h["Server"] == "web"


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/records", {"amount": 5, "category": ["x"]}),
    ("POST", "/api/records", {"amount": 5, "category": "Продукты", "date": "0001-01-01"}),
    ("PATCH", "/api/records/1", {"category": {"a": 1}}),
    ("POST", "/api/clear", {"to": "9999-12-31"}),
    ("POST", "/api/settings", {"timezone": "x" * 3000}),
    ("POST", "/api/recurring", {"record_id": 10 ** 30, "period": "month"}),
    ("POST", "/api/bills", {"name": "a", "amount": 1, "due_date": "2026-12-20", "category": []}),
])
async def test_inputs_that_used_to_break_the_server(client, method, path, body):
    c, _ = client
    await c.post("/api/records", headers=H(), json={"text": "кофе 8"})
    assert (await c.request(method, path, headers=H(), json=body)).status < 500


async def test_oversized_body_is_refused(client):
    c, _ = client
    r = await c.post("/api/records", headers=H(), data=json.dumps({"text": "a" * 100_000}))
    assert r.status == 413


async def test_spreadsheet_formulas_are_neutralised():
    db = Database(":memory:")
    await db.connect()
    await db.add(5, 1, '=HYPERLINK("http://evil")', "+cmd", note="@SUM(1)", tags="-2")
    text = (await db.export_csv(5)).decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "'+cmd" in text and "'@SUM" in text and "'-2" in text
    await db.close()


async def test_daily_backup_and_rotation(tmp_path):
    path = tmp_path / "data" / "x.db"
    path.parent.mkdir()
    db = Database(str(path))
    await db.connect()
    await db.add(5, 7, "кофе", "Прочее")
    for day in range(1, 18):
        await daily_backup(db, str(path), date(2026, 12, day), keep=14)
    assert await daily_backup(db, str(path), date(2026, 12, 17)) is None
    copies = sorted((path.parent / "backups").glob("*.db"))
    assert len(copies) == 14 and copies[-1].name.endswith("2026-12-17.db")
    copy = Database(str(copies[-1]))
    await copy.connect()
    assert (await copy.last(5))[0].amount == 7
    await copy.close()
    await db.close()


async def test_bot_leaves_groups_and_limits_long_messages(w):
    reply = await w.say(OWNER, "кофе 8 " + "а" * 2000)
    assert "Слишком длинное" in reply[0].text and await w.db.last(5) == []
    group = Chat(id=-100, type="supergroup", title="x")
    me = ChatMemberMember(user=OWNER)
    event = ChatMemberUpdated(chat=group, from_user=OWNER, date=datetime.now(timezone.utc),
                              old_chat_member=ChatMemberLeft(user=OWNER), new_chat_member=me)
    await w.dp.feed_update(w.bot, Update(update_id=999, my_chat_member=event))
    assert any(isinstance(m, LeaveChat) and m.chat_id == -100 for m in w.session.calls)


async def test_message_flood_is_dropped(w):
    answers = [len(await w.say(OWNER, "/help")) for _ in range(70)]
    assert sum(answers) == 60


async def test_one_ledger_cannot_touch_another(client):
    c, db = client
    await db.add_member(8, 5, 8, "own", "Solo")
    rec = await db.add(5, 100, "секрет", "Прочее")
    bill = await db.add_bill(5, "аренда", 10, "Жильё", "2026-12-20")
    cat = await db.add_category(5, "Моя", "x", "")
    other = H(user_id=8)
    attempts = [
        ("PATCH", f"/api/records/{rec}", {"amount": 1}), ("DELETE", f"/api/records/{rec}", None),
        ("PATCH", f"/api/bills/{bill}", {"name": "x", "amount": 1, "due_date": "2026-12-20"}),
        ("DELETE", f"/api/bills/{bill}", None), ("POST", f"/api/bills/{bill}/pay", {"due": "2026-12-20"}),
        ("DELETE", f"/api/categories/{cat}", None), ("POST", "/api/recurring", {"record_id": rec, "period": "month"}),
    ]
    for method, path, body in attempts:
        assert (await c.request(method, path, headers=other, json=body)).status in (400, 404, 409), path
    assert (await c.post("/api/clear", headers=other, json={})).status == 200  # wipes only their own
    assert [r.amount for r in await db.last(5)] == [100]
    assert len(await db.list_bills(5)) == 1 and len(await db.categories(5)) == 1 and not await db.list_recurring(5)
    assert (await (await c.get("/api/records?q=секрет", headers=other)).json())["records"] == []


async def test_bot_refuses_to_start_open_to_everyone(monkeypatch):
    from app import bot as bot_module
    from app.config import Settings
    monkeypatch.setattr(bot_module, "load_settings", lambda: Settings(bot_token="1:x", db_path=":memory:"))
    with pytest.raises(RuntimeError, match="ALLOWED_USERS"):
        await bot_module.run()
