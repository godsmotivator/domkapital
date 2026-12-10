from app.db import Database
from tests.test_api import H, client  # noqa: F401  (fixture)


async def test_dollars_paid_keep_the_rate_of_the_day():
    db = Database(":memory:")
    await db.connect()
    today = [2.58]

    async def usd():
        return today[0]

    db.usd_rate = usd
    await db.add(5, 516, "sol", "Копилка", kind="saving", currency="SOL", orig_amount=3.52, rate=516 / 3.52)
    today[0] = 3.0
    assert (await db.usd_costs(5))["SOL"] == (200, 0)
    await db.add(5, 270, "usd", "Копилка", kind="saving", currency="USD", orig_amount=100, rate=2.7)
    assert (await db.usd_costs(5))["USD"] == (100, 0)                     # dollars stay dollars
    flipped = await db.add(5, 30, "кофе", "Продукты")
    assert (await db.get(5, flipped)).usd_rate is None
    await db.set_category(5, flipped, "Копилка")
    assert (await db.get(5, flipped)).usd_rate == 3.0
    await db.clear(5)
    assert (await db.usd_costs(5))["SOL"] == (200, 0)
    await db.close()


async def test_undo_delete_keeps_the_rate(client):
    c, db = client
    await c.post("/api/records", headers=H(), json={"amount": 2, "kind": "saving", "currency": "SOL", "rate": 100,
                                                    "usd_rate": 2.0})
    await c.post("/api/records", headers=H(), json={"amount": 50, "kind": "saving", "usd_rate": "junk"})
    holdings = (await (await c.get("/api/piggy", headers=H())).json())["holdings"]
    by_code = {h["code"]: h["cost_usd"] for h in holdings}
    assert by_code["SOL"] == 100 and by_code["GEL"] == 20       # no stored rate: today's 2.5
    rec = (await (await c.get("/api/records?kind=saving&period=all", headers=H())).json())["records"]
    assert 2.0 in [r["usd_rate"] for r in rec]
