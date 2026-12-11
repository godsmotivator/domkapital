from datetime import date, datetime, timezone

import pytest

from app import extras
from app.db import Database
from app.parser import Expense
from tests.test_access import OWNER, w  # noqa: F401  (fixture)
from tests.test_api import H, client  # noqa: F401  (fixture)


@pytest.mark.parametrize("text,want", [
    ("новый конверт отпуск 2000", ("envelope_new", "отпуск", 2000.0)),
    ("создай конверт на телефон", ("envelope_new", "на телефон", 0.0)),
    ("в конверт отпуск 100", ("envelope_move", "отпуск", 100.0, True)),
    ("из конверта отпуск 50 лари", ("envelope_move", "отпуск", 50.0, False)),
    ("поездка Ташкент сум", ("trip_start", "Ташкент", "UZS")),
    ("поездка в Стамбул лиры", ("trip_start", "Стамбул", "TRY")),
    ("поездка", ("trip_status",)),
    ("конец поездки", ("trip_end",)),
    ("день рождения мамы 18 декабря", ("event", "День рождения мамы", 18, 12, None, "birthday")),
    ("др Нино 5.03", ("event", "День рождения Нино", 5, 3, None, "birthday")),
    ("праздник годовщина 12.05", ("event", "Годовщина", 12, 5, None, "holiday")),
    ("годовщина свадьбы 12.05.2015", ("event", "Годовщина свадьбы", 12, 5, 2015, "date")),
    ("дата переезд 3 сентября", ("event", "Переезд", 3, 9, None, "date")),
    ("день рождения мамы 18 декабря 1970 года", ("event", "День рождения мамы", 18, 12, 1970, "birthday")),
    ("др бабушки 6.03.1950", ("event", "День рождения бабушки", 6, 3, 1950, "birthday")),
])
def test_phrases(text, want):
    assert extras.parse(text) == want


@pytest.mark.parametrize("text", ["кофе 8", "поездка на такси 20", "поездка в горы", "день рождения мамы 100",
                                  "подарок на день рождения 50", "в копилку 100", "др Нино 40.13", "др Нино 29.02.2001", "др Нино 5.03.2999"])
def test_other_messages(text):
    assert extras.parse(text) is None


def test_trip_changes_only_expenses_without_currency():
    items = [Expense(50000, "обед", "Продукты", "expense"), Expense(100, "зарплата", "Доход", "income"),
             Expense(5, "такси", "Транспорт", "expense", 0, "USD")]
    trip = {"name": "Ташкент", "code": "UZS", "since": ""}
    assert [e.currency for e in extras.apply_trip(items, trip, "обед 50000")] == ["UZS", None, "USD"]
    assert [e.currency for e in extras.apply_trip(items, trip, "обед 20 лари")] == [None, None, "USD"]
    assert extras.add_tag("отпуск", "ташкент") == "отпуск ташкент" == extras.add_tag("отпуск ташкент", "ташкент")


def test_next_date():
    today = date(2026, 12, 11)
    assert extras.next_date(18, 12, today) == date(2026, 12, 18)
    assert extras.next_date(5, 3, today) == date(2027, 3, 5)
    assert extras.next_date(29, 2, today) == date(2027, 2, 28)


async def test_envelopes_count_their_own_records():
    db = Database(":memory:")
    await db.connect()
    env = await db.add_envelope(1, "Отпуск", 2000)
    assert await db.add_envelope(1, "отпуск", 1) is None
    await db.add(1, 100, "в конверт", "Копилка", None, "saving", envelope=env)
    rec = await db.add(1, 30, "из конверта", "Из копилки", None, "unsave", envelope=env)
    assert (await db.envelopes(1))[0]["saved"] == 70 and (await db.get(1, rec)).envelope == env
    assert await db.envelopes(2) == [] and not await db.delete_envelope(2, env)


async def test_chat(w):  # noqa: F811
    assert "Создал конверт" in (await w.say(OWNER, "новый конверт отпуск 2000"))[0].text
    assert "100" in (await w.say(OWNER, "в конверт отпуск 100"))[0].text
    assert "только" in (await w.say(OWNER, "из конверта отпуск 500"))[0].text
    assert "Не нашёл конверт" in (await w.say(OWNER, "в конверт дача 5"))[0].text
    assert "Запомнил" in (await w.say(OWNER, "др мамы 18 декабря"))[0].text
    assert "началась" in (await w.say(OWNER, "поездка Ташкент сум"))[0].text
    assert (await w.db.trip(5))["code"] == "UZS"
    assert "закончена" in (await w.say(OWNER, "конец поездки"))[0].text
    assert await w.db.trip(5) is None


async def test_api(client):  # noqa: F811
    c, db = client
    assert (await c.post("/api/envelopes", json={"name": "Отпуск", "target": 500}, headers=H())).status == 200
    env = (await (await c.get("/api/envelopes", headers=H())).json())["envelopes"][0]
    url = f"/api/envelopes/{env['id']}/move"
    assert (await c.post(url, json={"amount": 40, "put": True}, headers=H())).status == 200
    assert (await c.post(url, json={"amount": 50, "put": False}, headers=H())).status == 409
    assert (await c.post("/api/trip", json={"name": "Ташкент", "code": "GEL"}, headers=H())).status == 400
    assert (await c.post("/api/trip", json={"name": "Ташкент", "code": "UZS"}, headers=H())).status == 200
    trip = (await (await c.get("/api/summary?period=day", headers=H())).json())["trip"]
    assert trip["name"] == "Ташкент" and trip["spent"] == 0
    today = (await (await c.get("/api/summary?period=day", headers=H())).json())["today"]
    body = {"amount": 7, "kind": "expense", "category": "Продукты", "date": today}   # as the form sends it
    assert (await c.post("/api/records", json=body, headers=H())).status == 200
    assert (await (await c.get("/api/summary?period=day", headers=H())).json())["trip"]["spent"] == 7
    assert (await c.post("/api/events", json={"name": "Мама", "day": 31, "month": 2}, headers=H())).status == 400
    assert (await c.post("/api/events", json={"name": "Мама", "day": 18, "month": 12}, headers=H())).status == 200
    assert (await (await c.get("/api/events", headers=H())).json())["events"][0]["name"] == "Мама"


def test_age():
    assert extras.exact_age(date(1970, 12, 18), date(2026, 12, 11)) == (55, 11, 23)
    assert extras.exact_age(date(2000, 1, 31), date(2026, 3, 1)) == (26, 1, 1)
    assert [extras.years_word(n) for n in (1, 2, 5, 11, 21, 112)] == ["год", "года", "лет", "лет", "год", "лет"]
    row = {"id": 1, "name": "Мама", "day": 18, "month": 12, "year": 1970}
    view = extras.event_view([row], date(2026, 12, 11))[0]
    assert view["turns"] == "56 лет" and view["age"] == "55 лет 11 мес. 23 дн."
    assert extras.event_view([{**row, "year": None}], date(2026, 12, 11))[0]["turns"] == ""


async def test_edit_event(client):  # noqa: F811
    c, db = client
    body = {"name": "Мама", "day": 18, "month": 12}
    eid = (await (await c.post("/api/events", json=body, headers=H())).json())["id"]
    url = f"/api/events/{eid}"
    assert (await c.put(url, json={**body, "year": 1970}, headers=H())).status == 200
    assert (await c.put(url, json={**body, "year": 1800}, headers=H())).status == 400
    assert (await c.put("/api/events/999", json=body, headers=H())).status == 404
    got = (await (await c.get("/api/events", headers=H())).json())["events"][0]
    assert got["year"] == 1970 and got["age"]


async def test_sections(client):  # noqa: F811
    c, db = client
    await db.add_event(5, "День рождения Гаи", 14, 2)   # saved before there were sections
    await db.add_event(5, "Годовщина свадьбы", 12, 5)
    assert (await c.post("/api/events", json={"name": "Новый год", "day": 1, "month": 1, "kind": "holiday"}, headers=H())).status == 200
    got = {e["name"]: e["kind"] for e in (await (await c.get("/api/events", headers=H())).json())["events"]}
    assert got == {"День рождения Гаи": "birthday", "Годовщина свадьбы": "date", "Новый год": "holiday"}
