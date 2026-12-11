from datetime import datetime, timezone

import pytest

from app import alerts, ask
from app.db import Database
from app.scheduler import tick
from tests.test_access import OWNER, SETTINGS, w  # noqa: F401  (fixture)
from tests.test_api import H, client  # noqa: F401  (fixture)


@pytest.mark.parametrize("text,want", [
    ("напиши, когда SOL будет выше 200", ("SOL", "above", 200, "USD")),
    ("Когда доллар упадёт ниже 2,65 напиши", ("USD", "below", 2.65, "GEL")),
    ("сообщи если биткоин будет дороже 100 тыс долларов", ("BTC", "above", 100000, "USD")),
    ("сигнал: евро ниже 3 лари", ("EUR", "below", 3, "GEL")),
])
def test_alert_phrases(text, want):
    assert alerts.parse(text) == want


@pytest.mark.parametrize("text", ["кофе 8", "доллар 100", "когда я платил за интернет", "если что, хлеб, сыр, молоко",
                                  "купил SOL дороже 200"])
def test_not_alerts(text):
    assert alerts.parse(text) is None


@pytest.mark.parametrize("text,intent,period,category,words", [
    ("сколько ушло на такси в этом месяце?", "total", "month", None, ["такс"]),
    ("Когда я последний раз платил за интернет?", "last", "all", None, ["интерн"]),
    ("На чём можно сэкономить?", "save", "month", None, []),
    ("сколько потратил на продукты за прошлый месяц", "total", "last_month", "Продукты", []),
    ("на что ушли деньги вчера?", "breakdown", "yesterday", None, ["ушли"]),
])
def test_local_reading_of_questions(text, intent, period, category, words):
    assert ask.is_question(text)
    spec = ask.local_spec(text)
    assert (spec["intent"], spec["period"], spec["category"]) == (intent, period, category)
    if intent != "breakdown":
        assert spec["words"] == words


def test_model_answer_is_checked():
    assert ask.clean_spec({"intent": "drop table"}) is None and ask.clean_spec([]) is None
    spec = ask.clean_spec({"intent": "total", "period": "century", "category": "чужая", "words": "x", "month": 40})
    assert (spec["period"], spec["category"], spec["words"], spec["month"]) == ("month", None, [], None)


async def test_questions_in_chat(w):  # noqa: F811
    await w.say(OWNER, "такси 12")
    await w.say(OWNER, "такси 8")
    await w.say(OWNER, "продукты 30")
    assert "20" in (await w.say(OWNER, "сколько ушло на такси?"))[0].text
    assert "8" in (await w.say(OWNER, "когда я последний раз брал такси?"))[0].text
    assert "Продукты" in (await w.say(OWNER, "на чём сэкономить?"))[0].text
    assert "Не нашёл" in (await w.say(OWNER, "сколько на кино?"))[0].text
    assert (await w.db.totals(5, "0001-01-01"))["expense"] == 50          # questions wrote nothing


class Rates:
    def __init__(self):
        self.sol = 540.0

    async def board(self):
        return [{"code": "USD", "value": 2.7}, {"code": "SOL", "value": self.sol}]


class Bot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append(text)

    async def send_document(self, *args, **kwargs):
        pass


async def test_alert_fires_once():
    db = Database(":memory:")
    await db.connect()
    await db.add_alert(5, "SOL", "USD", "above", 220)
    rates, bot = Rates(), Bot()
    noon = datetime(2026, 12, 11, 8, tzinfo=timezone.utc)
    await tick(bot, db, SETTINGS, rates, noon)
    assert not [t for t in bot.sent if "SOL" in t]
    rates.sol = 600.0
    await tick(bot, db, SETTINGS, rates, noon)
    await tick(bot, db, SETTINGS, rates, noon)
    assert [t for t in bot.sent if "SOL" in t] == ["🔔 SOL выше 220 $: сейчас 222.22 $."]
    assert await db.list_alerts(5) == []


async def test_alerts_through_api(client):  # noqa: F811
    c, db = client
    assert (await c.post("/api/alerts", json={"code": "XXX", "quote": "GEL", "price": 1}, headers=H())).status == 400
    assert (await c.post("/api/alerts", json={"code": "USD", "quote": "GEL", "price": -1}, headers=H())).status == 400
    assert (await (await c.get("/api/alerts", headers=H())).json()) == {"alerts": []}


def test_a_named_thing_is_not_widened_to_its_category():
    local = ask.local_spec("когда я последний раз платил за интернет?")
    model = ask.clean_spec({"intent": "last", "period": "all", "category": "Связь"})
    assert ask.merge(model, local)["words"] == ["интерн"] and ask.merge(model, local)["category"] is None
    assert ask.merge(None, local) == local
