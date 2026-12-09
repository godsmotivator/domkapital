from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import aiosqlite

from app.categories import find_category
from app.db import Database
from app.periods import period_range

NOW = datetime(2026, 12, 9, 22, 30, tzinfo=timezone.utc)  # Dec 10, 02:30 in UTC+4


def test_period_uses_user_timezone():
    tz = ZoneInfo("Etc/GMT-4")
    start, _, label = period_range("today", NOW, tz)
    assert start == "2026-12-09T20:00:00+00:00" and label == "10.12.2026"
    assert period_range("month", NOW, tz)[0] == "2026-11-30T20:00:00+00:00"
    assert period_range("week", NOW, tz)[0].startswith("2026-12-06T20:00:00")  # Monday Dec 7 local
    assert period_range("year", NOW, tz)[0] == "2025-12-31T20:00:00+00:00"


def test_find_category():
    assert find_category("прод") == "Продукты"
    assert find_category("КАФЕ") == "Кафе и рестораны"
    assert find_category("zzz") is None and find_category("") is None


async def test_income_totals_and_budgets_and_tz():
    db = Database(":memory:")
    await db.connect()
    await db.add(1, 100, "кофе", "Кафе и рестораны")
    await db.add(1, 5000, "зарплата", "Доход", kind="income")
    t = await db.totals(1, "2000-01-01")
    assert t == {"expense": 100.0, "income": 5000.0}
    assert await db.stats(1, "2000-01-01") == [("Кафе и рестораны", 100.0, 1)]  # income not in expenses
    await db.set_budget(1, "Продукты", 500)
    await db.set_budget(1, "Продукты", 700)
    assert await db.get_budgets(1) == {"Продукты": 700.0}
    await db.set_budget(1, "Продукты", 0)
    assert await db.get_budgets(1) == {}
    assert await db.get_tz(1) is None
    await db.set_tz(1, "Europe/Moscow"); await db.set_tz(1, "Asia/Dubai")
    assert await db.get_tz(1) == "Asia/Dubai"
    r = await db.last(1, 1)
    assert await db.set_category(1, r[0].id, "Прочее") and not await db.set_category(2, r[0].id, "Прочее")


async def test_migration_from_v1(tmp_path):
    path = str(tmp_path / "old.db")
    async with aiosqlite.connect(path) as c:  # v1 schema without `kind`
        await c.execute("CREATE TABLE expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
                        " amount REAL NOT NULL, description TEXT NOT NULL, category TEXT NOT NULL, created_at TEXT NOT NULL)")
        await c.execute("INSERT INTO expenses(user_id, amount, description, category, created_at) "
                        "VALUES (1, 12, 'такси', 'Транспорт', '2026-12-09T08:00:00+00:00')")
        await c.commit()
    db = Database(path)
    await db.connect()
    rows = await db.last(1)
    assert rows[0].description == "такси" and rows[0].kind == "expense"
    await db.close()
    db2 = Database(path)  # second start must not fail
    await db2.connect()
    await db2.close()
