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
