import sqlite3
from datetime import date, datetime, timezone

import pytest

from app.db import Database
from app.debts import match_repayment, parse_debt
from app.offsite import owner_copy
from app.outlook import goal_progress, upcoming
from app.scheduler import tick
from tests.test_access import OWNER, SETTINGS, w  # noqa: F401  (fixture)
from tests.test_api import H, client  # noqa: F401  (fixture)

TODAY = date(2026, 12, 10)  # Thursday


@pytest.mark.parametrize("text,direction,person,amount,moved,due", [
    ("дал в долг Гиоргию 100", "them", "Гиоргию", 100, True, None),
    ("Дал Гиоргию 100 в долг до пятницы.", "them", "Гиоргию", 100, True, date(2026, 12, 11)),
    ("одолжил Нино 50 лари до 20.12", "them", "Нино", 50, True, date(2026, 12, 20)),
    ("занял у Нино 200 до 20 числа", "me", "Нино", 200, True, date(2026, 12, 20)),
    ("взял в долг у банка 500", "me", "Банка", 500, True, None),
    ("одолжил у брата 3.50", "me", "Брата", 3.5, True, None),
    ("Гиоргий должен мне 100", "them", "Гиоргий", 100, False, None),
    ("мне должен Саша 40 долларов", "them", "Саша", 40, False, None),
    ("я должен Нино 70 до завтра", "me", "Нино", 70, False, date(2026, 12, 11)),
])
def test_parse_debt(text, direction, person, amount, moved, due):
    d = parse_debt(text, TODAY)
    assert (d["direction"], d["person"], d["amount"], d["moved"], d["due"]) == (direction, person, amount, moved, due)


@pytest.mark.parametrize("text", ["дал жене 22", "кофе 8", "взял кофе 5", "занял место 5 и 6", "долг 100",
                                  "оплатить долг 50 15 числа", "вернули кэшбэк 5",
                                  "я должен оплатить интернет 50"])
def test_ordinary_phrases_are_not_debts(text):
    assert parse_debt(text, TODAY) is None


def test_repayment_only_matches_an_open_debt():
    debts = [{"id": 1, "direction": "them", "person": "Гиоргию", "remaining": 100.0},
             {"id": 2, "direction": "me", "person": "Нино", "remaining": 200.0}]
    assert match_repayment("Гиоргий вернул 40", debts) == (debts[0], 40)
    assert match_repayment("Гиоргий вернул долг", debts) == (debts[0], 100)
    assert match_repayment("вернул долг Нино 500", debts) == (debts[1], 200)
    for text in ["вернули 50", "отдал жене 22", "Саша вернул 40", "вернул товар 30"]:
        assert match_repayment(text, debts) is None


async def test_balance_follows_debts_and_double_press_is_harmless():
    db = Database(":memory:")
    await db.connect()
    await db.add(5, 500, "зарплата", "Доход", kind="income")
    lent = await db.add_debt(5, "Гиоргию", 100, "them")
    await db.add_debt(5, "Нино", 200, "me")
    noted = await db.add_debt(5, "Саша", 40, "them", moved=False)
    assert await db.balance(5) == 600
    assert await db.repay_debt(5, lent, 30, 100) == 70 and await db.balance(5) == 630
    assert await db.repay_debt(5, lent, 30, 100) is None and await db.balance(5) == 630   # same button again
    assert await db.repay_debt(6, lent, 70, 70) is None                                   # another account
    assert await db.repay_debt(5, lent, 999, 70) == 0 and await db.balance(5) == 700
    assert [d["person"] for d in await db.list_debts(5)] == ["Нино", "Саша"]
    assert await db.delete_debt(5, noted) and await db.balance(5) == 700
    assert (await db.filtered_totals(5))["count"] == 1                                    # debts are not records
    await db.close()


async def test_upcoming_and_goal():
    db = Database(":memory:")
    await db.connect()

    class Rates:
        async def get(self, code):
            return (2.5, "t")

    now = datetime(2026, 12, 10, 8, tzinfo=timezone.utc)
    await db.add(5, 12, "зарплата", "Доход", kind="income")
    await db.add_bill(5, "интернет", 50, "Связь", "2026-12-13", "month")
    await db.add_bill(5, "подписка", 20, "Прочее", "2026-12-17", "month", "USD")
    await db.add_bill(5, "спорт", 10, "Прочее", "2026-12-11", "week")
    month = await upcoming(db, Rates(), "Etc/GMT-4", 5, days=30, now=now)
    assert month["total"] == 50 + 50 + 50 and month["free"] == 12 - 150        # weekly one counted 5 times
    await db.add(5, 500, "в копилку", "Копилка", kind="saving")
    assert await goal_progress(db, Rates(), "Etc/GMT-4", 5, now=now) is None
    await db.set_goal(5, 800, "USD", "2027-06-10")
    goal = await goal_progress(db, Rates(), "Etc/GMT-4", 5, now=now)
    assert (goal["saved"], goal["left"], goal["share"], goal["months"], goal["per_month"]) == (200, 600, 0.25, 6, 100)
    await db.close()


async def test_owner_copy_has_only_the_owners_data(tmp_path):
    db = Database(":memory:")
    await db.connect()
    await db.add(5, 1, "моё", "Прочее")
    await db.add(8, 2, "чужое", "Прочее")
    await db.add_member(8, 5, 8, "own", "Solo")
    await db.add_debt(8, "чужойдолг", 3, "them")
    data = await owner_copy(db, 5)
    assert "чужое".encode() not in data and "чужойдолг".encode() not in data and b"Solo" not in data
    path = tmp_path / "c.db"
    path.write_bytes(data)
    conn = sqlite3.connect(path)
    assert conn.execute("select description from expenses").fetchall() == [("моё",)]
    conn.close()
    await db.close()


async def test_weekly_copy_shortage_warning_and_debt_reminder_are_sent_once(w):
    from aiogram.methods import SendDocument
    await w.db.add_bill(5, "интернет", 50, "Связь", "2026-12-13", "month")
    await w.db.add_debt(5, "Гиоргию", 10, "them", due_date="2026-12-11", moved=False)
    now = datetime(2026, 12, 11, 8, tzinfo=timezone.utc)
    await tick(w.bot, w.db, SETTINGS, None, now)
    await tick(w.bot, w.db, SETTINGS, None, now)
    texts = w.session.to(5)
    assert sum("не хватает" in t for t in texts) == 1 and sum("Должны вернуть вам" in t for t in texts) == 1
    assert sum(isinstance(m, SendDocument) and m.chat_id == 5 for m in w.session.calls) == 1


async def test_debts_in_chat(w):
    await w.say(OWNER, "+500 зарплата")
    reply = (await w.say(OWNER, "дал в долг Гиоргию 100"))[0].text
    assert "вам должны 100" in reply and "На счету: 400" in reply
    reply = (await w.say(OWNER, "Гиоргий вернул 40"))[0].text
    assert "Осталось 60" in reply and "На счету: 440" in reply
    assert "Гиоргию — 60" in (await w.say(OWNER, "/debts"))[0].text
    assert [r.description for r in await w.db.last(5)] == ["зарплата"]


async def test_debts_and_goal_through_api(client):
    c, db = client
    assert (await c.post("/api/debts", headers=H(), json={"person": "", "amount": 5, "direction": "them"})).status == 400
    assert (await c.post("/api/debts", headers=H(), json={"person": "a", "amount": 5, "direction": "x"})).status == 400
    r = await c.post("/api/debts", headers=H(), json={"person": "Нино", "amount": 20, "direction": "me", "currency": "USD"})
    did = (await r.json())["id"]
    j = await (await c.get("/api/debts", headers=H())).json()
    assert j["i_owe"] == 50 and j["debts"][0]["symbol"] == "$"
    assert (await c.post(f"/api/debts/{did}/repay", headers=H(), json={"remaining": 20, "amount": 5})).status == 200
    assert (await c.post(f"/api/debts/{did}/repay", headers=H(), json={"remaining": 20})).status == 409
    assert (await c.delete(f"/api/debts/{did}", headers=H())).status == 200 and await db.balance(5) == 0
    assert (await c.put("/api/goal", headers=H(), json={"amount": 100})).status == 200
    assert (await (await c.get("/api/piggy", headers=H())).json())["goal"]["left"] == 100
    s = await (await c.get("/api/summary?period=day", headers=H())).json()
    assert s["upcoming"]["total"] == 0
    assert (await c.delete("/api/goal", headers=H())).status == 200


async def test_debt_buttons_and_backup_command(w):
    await w.say(OWNER, "дал в долг Гиоргию 100")
    debt = (await w.db.list_debts(5))[0]
    await w.press(OWNER, f"dpay:{debt['id']}:{debt['remaining']}")
    await w.press(OWNER, f"dpay:{debt['id']}:{debt['remaining']}")
    assert await w.db.balance(5) == 0 and not await w.db.list_debts(5)
    await w.say(OWNER, "занял у Нино 30")
    await w.press(OWNER, f"ddel:{(await w.db.list_debts(5))[0]['id']}")
    assert await w.db.balance(5) == 0
    await w.say(OWNER, "/backup")
