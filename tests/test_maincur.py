"""The main currency: what a bare number means and what sums are shown in; the ledger stays in lari."""
from test_api import H, client  # noqa: F401
from test_bot import h  # noqa: F401

from app import extras


def test_words():
    assert extras.parse_main("основная валюта доллар") == "USD"
    assert extras.parse_main("Сделай основной валютой евро.") == "EUR"
    assert extras.parse_main("основная валюта лари") == "GEL"
    assert extras.parse_main("основная валюта биткоин") is None
    assert extras.parse_main("кофе 8") is None


async def test_chat(h):  # noqa: F811
    bot, db = h
    await bot.say("кофе 8")
    assert "Основная валюта: USD" in await bot.say("основная валюта доллар")
    answer = await bot.say("такси 10")                  # a bare number is dollars now (2.5 lari each)
    assert "10 $" in answer and "=" not in answer        # one sum, nothing to convert
    assert "12 $" in await bot.say("такси 30 лари")     # lari said aloud stays lari
    await bot.say("на руках 100")
    assert await db.balance(5) == 250
    assert "100 $" in await bot.say("/balance")
    await bot.say("/budget продукты 200")
    assert (await db.get_budgets(5))["Продукты"] == 500
    await bot.say("новый конверт отпуск 1000")
    assert (await db.envelopes(5))[0]["target"] == 2500
    await bot.say("дал в долг Гиоргию 40")
    assert (await db.list_debts(5))[0]["currency"] == "USD"
    assert "снова лари" in await bot.say("основная валюта лари")
    assert "150 ₾" in await bot.say("/balance")                  # 250 minus the 40 $ lent (100 lari)
    await bot.say("кофе 8")
    assert (await db.last(5, 1))[0].currency is None


async def test_lari_debt_returned_in_main_currency(h):  # noqa: F811
    bot, db = h
    await bot.say("дал в долг Гиоргию 100")
    await bot.say("основная валюта доллар")
    await bot.say("Гиоргий вернул 10")                  # 10 $ = 25 lari
    assert (await db.list_debts(5))[0]["remaining"] == 75
    await bot.say("Гиоргий вернул")
    assert await db.list_debts(5) == []


async def test_unknown_rate_writes_nothing(h):  # noqa: F811
    bot, db = h
    await db.set_main_currency(5, "KZT")                # the fake has no rate for it
    assert "курс" in await bot.say("кофе 8")
    assert "курс" in await bot.say("на руках 100")
    assert await db.balance(5) == 0


async def test_api(client):  # noqa: F811
    c, db = client
    get = lambda: c.get("/api/summary?period=day", headers=H())
    assert (await (await get()).json())["main"]["code"] == "GEL"
    assert (await c.post("/api/settings", json={"main": "BTC"}, headers=H())).status == 400
    r = await (await c.post("/api/settings", json={"main": "USD"}, headers=H())).json()
    assert r["main"]["rate"] == 2.5 and r["main"]["symbol"] == "$"
    assert (await c.post("/api/records", json={"text": "кофе 4"}, headers=H())).status == 200
    assert await db.balance(5) == -10
    assert (await (await get()).json())["main"]["code"] == "USD"
