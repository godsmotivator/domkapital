from datetime import date, datetime, timedelta, timezone

import pytest

from app.config import Settings
from app.db import Database
from app.digest import build_digest, due_digests
from app.parser import Expense
from app.recurring import create_rules, describe, first_date, next_after, parse_command, rule_from_record, run_due
from app.tags import extract_meta, normalize_tags

SETTINGS = Settings(bot_token="1:x", timezone="Etc/GMT-4")


@pytest.fixture
async def db():
    d = Database(":memory:")
    await d.connect()
    yield d
    await d.close()


def at(y, m, d, h=12):
    return datetime(y, m, d, h, tzinfo=timezone.utc)


def test_extract_meta():
    assert extract_meta("такси 12 #Отпуск (из аэропорта)") == ("такси 12", "отпуск", "из аэропорта")
    assert extract_meta("кофе 8 тег работа") == ("кофе 8", "работа", "")
    assert extract_meta("кофе 8") == ("кофе 8", "", "")
    assert normalize_tags("#a, b a") == "a b"


@pytest.mark.parametrize("text,expected", [
    ("каждый месяц 5 числа аренда 1200", ("month", 5, "аренда 1200")),
    ("5 числа каждого месяца аренда 1200", ("month", 5, "аренда 1200")),
    ("ежемесячно интернет 50", ("month", None, "интернет 50")),
    ("каждый месяц 50 интернет", ("month", None, "50 интернет")),
    ("еженедельно спортзал 30", ("week", None, "спортзал 30")),
    ("Каждую пятницу в копилку 100.", ("week", 4, "в копилку 100")),
    ("кофе 8", None),
])
def test_parse_command(text, expected):
    assert parse_command(text) == expected


def test_dates():
    assert next_after("month", 31, date(2027, 1, 31)) == date(2027, 2, 28)
    assert next_after("month", 31, date(2027, 2, 28)) == date(2027, 3, 31)  # the 31st is not lost
    assert next_after("month", 5, date(2026, 12, 5)) == date(2027, 1, 5)
    assert first_date("month", 5, date(2026, 12, 10)) == (5, date(2027, 1, 5))
    assert first_date("month", None, date(2026, 12, 10)) == (10, date(2026, 12, 10))
    assert first_date("week", 4, date(2026, 12, 10)) == (4, date(2026, 12, 11))
    assert describe("week", 4) == "каждую пятницу" and describe("month", 5) == "каждый месяц 5-го"


async def test_rules_post_once_and_catch_up(db):
    items = [Expense(1200, "аренда", "Жильё")]
    await create_rules(db, None, "Etc/GMT-4", 5, "month", None, items, tags="дом", note="квартира", now=at(2026, 12, 10))
    assert len(await run_due(db, None, "Etc/GMT-4", at(2026, 12, 10))) == 1
    assert await run_due(db, None, "Etc/GMT-4", at(2026, 12, 10, 18)) == []       # no doubles
    assert len(await run_due(db, None, "Etc/GMT-4", at(2027, 2, 15))) == 2        # January and February were missed
    rows = await db.search(5, q="#дом")
    assert len(rows) == 3 and rows[0].note == "квартира"
    assert (await db.list_recurring(5))[0]["next_date"] == "2027-03-10"


async def test_foreign_rule_uses_rate_of_the_day(db):
    class Rates:
        rate = 2.5
        async def get(self, code):
            return self.rate, "курс НБГ"
    r = Rates()
    await create_rules(db, r, "Etc/GMT-4", 5, "month", None,
                       [Expense(10, "подписка", "Развлечения", currency="USD")], now=at(2026, 12, 10))
    await run_due(db, r, "Etc/GMT-4", at(2026, 12, 10))
    r.rate = 3.0
    await run_due(db, r, "Etc/GMT-4", at(2027, 1, 10))
    assert sorted(x.amount for x in await db.last(5)) == [25.0, 30.0]


async def test_repeat_an_old_record_does_not_backfill(db):
    rid = await db.add(5, 40, "спортзал", "Здоровье", when=at(2026, 9, 3))
    await rule_from_record(db, "Etc/GMT-4", 5, rid, "month", now=at(2026, 12, 10))
    assert (await db.list_recurring(5))[0]["next_date"] == "2027-01-03"
    assert await run_due(db, None, "Etc/GMT-4", at(2026, 12, 10)) == []


async def test_weekly_digest(db):
    sunday_evening = at(2026, 12, 13, 17)  # 21:00 local
    await db.add(5, 100, "обед", "Кафе и рестораны", when=at(2026, 12, 8))
    await db.add(5, 50, "обед", "Кафе и рестораны", when=at(2026, 12, 1))
    await db.add(5, 300, "зарплата", "Доход", when=at(2026, 12, 9), kind="income")
    text = await build_digest(db, SETTINGS, 5, sunday_evening)
    assert "100 ₾ (▲ 100%)" in text and "Доходы: 300" in text and "обед" in text
    assert [u for u, _, _ in await due_digests(db, SETTINGS, sunday_evening)] == [5]
    assert await due_digests(db, SETTINGS, sunday_evening - timedelta(hours=3)) == []   # too early
    await db.mark_digest(5, "2026-W50")
    assert await due_digests(db, SETTINGS, sunday_evening) == []                        # once a week
    await db.mark_digest(5, "x")
    await db.set_digest(5, False)
    assert await due_digests(db, SETTINGS, sunday_evening) == []


async def test_tags_survive_clear_and_restore(db):
    await db.add(5, 12, "такси", "Транспорт", tags="отпуск", note="Из аэропорта")
    assert len(await db.search(5, q="из аэро")) == 1       # Cyrillic search ignores case
    assert await db.tag_stats(5) == [("отпуск", 12.0, 1)]
    res = await db.clear(5)
    await db.restore(5, res["batch"])
    row = (await db.last(5, 1))[0]
    assert (row.tags, row.note) == ("отпуск", "Из аэропорта")
