from datetime import datetime, timezone
from app.db import Database


async def make():
    db = Database(":memory:")
    await db.connect()
    return db


async def test_add_last_undo():
    db = await make()
    await db.add(1, 8, "кофе", "Кафе и рестораны")
    await db.add(1, 12, "такси", "Транспорт")
    await db.add(2, 99, "чужое", "Прочее")
    assert [r.description for r in await db.last(1)] == ["такси", "кофе"]
    assert (await db.undo(1)).description == "такси"
    assert len(await db.last(1)) == 1
    assert len(await db.last(2)) == 1  # другой пользователь не затронут
    assert await db.undo(3) is None


async def test_stats_and_export():
    db = await make()
    await db.add(1, 8, "кофе", "Кафе и рестораны")
    await db.add(1, 64, "продукты", "Продукты")
    s = await db.stats(1, "2000-01-01")
    assert s[0][:2] == ("Продукты", 64.0)
    assert await db.stats(1, "2999-01-01") == []
    csv_bytes = await db.export_csv(1)
    assert "кофе" in csv_bytes.decode("utf-8-sig") and csv_bytes.startswith(b"\xef\xbb\xbf")


async def test_savings_total_and_rate_repricing(tmp_path):
    from datetime import datetime, timezone
    db = Database(str(tmp_path / "t.db"))
    await db.connect()
    await db.add(1, 100, "в копилку", "Копилка", kind="saving")
    await db.add(1, 40, "из копилки", "Из копилки", kind="unsave")
    rid = await db.add(1, 135, "куртка", "Одежда", kind="expense", currency="USD", orig_amount=50, rate=2.7)
    assert await db.savings_total(1) == 60 and await db.savings_total(2) == 0
    await db.update_record(1, rid, rate=3.0)
    r = await db.get(1, rid)
    assert (r.amount, r.rate, r.orig_amount) == (150.0, 3.0, 50.0)
    await db.update_record(1, rid, amount=300.0)       # fixing the total keeps the rate, moves the original
    r = await db.get(1, rid)
    assert (r.amount, r.rate, r.orig_amount) == (300.0, 3.0, 100.0)
    csv = (await db.export_csv(1)).decode("utf-8-sig")
    assert "USD" in csv and "в копилку" in csv
    await db.close()


async def test_opening_balance_counts_but_is_never_listed(tmp_path):
    db = Database(str(tmp_path / "o.db"))
    await db.connect()
    await db.add(1, 100, "зарплата", "Доход", kind="income")
    await db.add(1, 745, "начальный остаток", "Доход", kind="opening")
    assert await db.balance(1) == 845
    assert [r.description for r in await db.search(1)] == ["зарплата"]
    assert [r.description for r in await db.last(1)] == ["зарплата"]          # so /undo cannot remove it
    assert (await db.filtered_totals(1))["income"] == 100
    assert (await db.clear(1))["count"] == 1 and await db.balance(1) == 745   # clearing history keeps it
    assert "начальный остаток" in (await db.export_csv(1)).decode("utf-8-sig")
    await db.close()
