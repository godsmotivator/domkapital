from datetime import datetime, timezone

import pytest

from app.db import Database
from app.reconcile import parse_actual
from app.scheduler import tick
from tests.test_access import OWNER, SETTINGS, w  # noqa: F401  (fixture)
from tests.test_api import H, client  # noqa: F401  (fixture)


@pytest.mark.parametrize("text,total", [
    ("на руках 11", 11), ("У меня сейчас в кошельке 11 лари.", 11), ("сверка 40,5", 40.5), ("остаток: 0", 0),
    ("наличные 40, карта 25", 65), ("на карте 25 и наличными 40", 65), ("наличные 40 на карте 25₾", 65),
])
def test_parse_actual(text, total):
    assert parse_actual(text) == total


@pytest.mark.parametrize("text", ["дал жене 22", "на карте 100", "наличные 40", "баланс телефона 10 за месяц",
                                  "пополнил баланс 10", "кофе 8", "на руках 11 долларов"])
def test_other_phrases_are_not_a_check(text):
    assert parse_actual(text) is None


async def test_correction_counts_as_neither_spending_nor_income():
    db = Database(":memory:")
    await db.connect()
    await db.add(5, 100, "зарплата", "Доход", kind="income")
    diff, rec = await db.reconcile(5, 70)
    assert diff == -30 and await db.balance(5) == 70
    totals = await db.totals(5, "0001-01-01")
    assert "expense" not in totals and totals["income"] == 100
    await db.set_category(5, rec, "Доход")                       # cannot be turned into something else
    assert (await db.get(5, rec)).kind == "adjust"
    assert await db.adjust_to_expense(6, rec) is None            # another account
    assert await db.adjust_to_expense(5, rec) == 30 and await db.balance(5) == 70
    assert (await db.totals(5, "0001-01-01"))["expense"] == 30
    assert await db.adjust_to_expense(5, rec) is None
    assert (await db.reconcile(5, 70)) == (0, None)
    diff, rec = await db.reconcile(5, 80)
    assert diff == 10 and await db.adjust_to_expense(5, rec) is None and await db.balance(5) == 80
    await db.close()


async def test_reconcile_in_chat(w):
    await w.say(OWNER, "+100 зарплата")
    reply = (await w.say(OWNER, "наличные 40, карта 25"))[0]
    assert "на счету 65" in reply.text and "−35" in reply.text
    await w.press(OWNER, reply.reply_markup.inline_keyboard[0][0].callback_data)
    assert (await w.db.totals(5, "0001-01-01"))["expense"] == 35
    assert "на счету 70" in (await w.say(OWNER, "/balance 70"))[0].text.lower()
    assert "⚖️ +5" in (await w.say(OWNER, "/last"))[0].text


async def test_evening_reminder_only_when_the_day_is_empty(w):
    asked = lambda: sum("Сегодня ничего не записано" in t for t in w.session.to(5))
    await tick(w.bot, w.db, SETTINGS, None, datetime(2030, 1, 8, 18, tzinfo=timezone.utc))
    assert asked() == 0                                          # a new user is left alone
    await w.db.add(5, 8, "кофе", "Прочее", datetime(2030, 1, 7, 9, tzinfo=timezone.utc))
    day = datetime(2030, 1, 9, 18, tzinfo=timezone.utc)
    await tick(w.bot, w.db, SETTINGS, None, day)
    await tick(w.bot, w.db, SETTINGS, None, day)
    assert asked() == 1
    await w.press(OWNER, "evoff")
    await tick(w.bot, w.db, SETTINGS, None, datetime(2030, 1, 10, 18, tzinfo=timezone.utc))
    assert asked() == 1


async def test_reconcile_and_evening_setting_through_api(client):
    c, db = client
    assert (await c.post("/api/reconcile", headers=H(), json={"actual": -1})).status == 400
    assert (await c.post("/api/reconcile", headers=H(), json={})).status == 400
    r = await (await c.post("/api/reconcile", headers=H(), json={"actual": 12.5})).json()
    assert r == {"diff": 12.5, "balance": 12.5}
    rec = (await (await c.get("/api/records?period=all", headers=H())).json())["records"][0]
    assert (await c.patch(f"/api/records/{rec['id']}", headers=H(), json={"amount": 5})).status == 400
    assert (await (await c.get("/api/settings", headers=H())).json())["evening"] is True
    assert (await c.post("/api/settings", headers=H(), json={"evening": False})).status == 200
    assert (await (await c.get("/api/settings", headers=H())).json())["evening"] is False
