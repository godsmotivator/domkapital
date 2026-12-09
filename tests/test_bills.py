from datetime import date, datetime, timezone

import pytest

from app.bills import due_reminders, next_due, parse_bill, pay, view
from app.db import Database

TODAY = date(2026, 12, 10)  # Thursday


@pytest.mark.parametrize("text,rest,due,period", [
    ("оплатить интернет 50 15 числа", "интернет 50", date(2026, 12, 15), ""),
    ("Оплатить свет 80 до 20.12.", "свет 80", date(2026, 12, 20), ""),
    ("напомни оплатить аренду 1200 5 числа каждый месяц", "аренду 1200", date(2027, 1, 5), "month"),
    ("счёт за воду 30 завтра", "воду 30", date(2026, 12, 11), ""),
    ("заплатить налог 200 25 января", "налог 200", date(2027, 1, 25), ""),
    ("оплатить домен 40 $ ежегодно", "домен 40 $", date(2026, 12, 10), "year"),
    ("оплатить садик 300 в понедельник", "садик 300", date(2026, 12, 14), ""),
    ("напомни о оплате кредита 500 до 1", "кредита 500", date(2027, 1, 1), ""),
    ("оплатить интернет 50", "интернет 50", None, ""),
])
def test_parse_bill(text, rest, due, period):
    got = parse_bill(text, TODAY)
    assert (got["rest"], got["due"], got["period"]) == (rest, due, period)


@pytest.mark.parametrize("text", ["кофе 8", "заплатил 300 за такси", "оплатил интернет 50", "оплата интернета 50",
                                  "счет в кафе 25"])
def test_ordinary_expenses_are_not_bills(text):
    assert parse_bill(text, TODAY) is None


def test_next_due():
    assert next_due("month", 31, date(2027, 1, 31)) == date(2027, 2, 28)
    assert next_due("year", 29, date(2028, 2, 29)) == date(2029, 2, 28)
    assert next_due("week", 1, date(2026, 12, 10)) == date(2026, 12, 17)


async def test_pay_records_once_and_moves_date():
    db = Database(":memory:")
    await db.connect()
    now = datetime(2026, 12, 10, 8, tzinfo=timezone.utc)
    rent = await db.add_bill(5, "аренда", 1200, "Жильё", "2026-12-11", "month")
    once = await db.add_bill(5, "налог", 200, "Прочее", "2026-12-08")
    rows = await view(db, None, "Etc/GMT-4", 5, now)
    assert [(b["name"], b["days_left"]) for b in rows] == [("налог", -2), ("аренда", 1)]
    # reminders: after 10:00 local, once a day
    assert len(await due_reminders(db, None, "Etc/GMT-4", now)) == 2
    assert await due_reminders(db, None, "Etc/GMT-4", now.replace(hour=2)) == []
    await db.mark_reminded(rent, "2026-12-10")
    assert [b["name"] for _, _, b in await due_reminders(db, None, "Etc/GMT-4", now)] == ["налог"]

    status, info = await pay(db, None, "Etc/GMT-4", 5, rent, "2026-12-11", now=now)
    assert status == "ok" and info["next"] == date(2027, 1, 11)
    assert (await pay(db, None, "Etc/GMT-4", 5, rent, "2026-12-11", now=now))[0] == "gone"  # double press
    assert (await pay(db, None, "Etc/GMT-4", 5, once, "2026-12-08", amount=250, now=now))[0] == "ok"
    assert sorted(r.amount for r in await db.last(5)) == [250, 1200]
    assert [b["name"] for b in await db.list_bills(5)] == ["аренда"]
    await db.close()
