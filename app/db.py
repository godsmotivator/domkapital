from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id, created_at);
"""


@dataclass(frozen=True)
class Row:
    id: int
    amount: float
    description: str
    category: str
    created_at: str


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._conn is not None, "call connect() first"
        return self._conn

    async def add(self, user_id: int, amount: float, description: str, category: str,
                  when: datetime | None = None) -> int:
        when = when or datetime.now(timezone.utc)
        cur = await self.conn.execute(
            "INSERT INTO expenses(user_id, amount, description, category, created_at) VALUES (?,?,?,?,?)",
            (user_id, amount, description, category, when.isoformat(timespec="seconds")),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def last(self, user_id: int, limit: int = 10) -> list[Row]:
        cur = await self.conn.execute(
            "SELECT id, amount, description, category, created_at FROM expenses "
            "WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))
        return [Row(*r) for r in await cur.fetchall()]

    async def undo(self, user_id: int) -> Row | None:
        rows = await self.last(user_id, 1)
        if not rows:
            return None
        await self.conn.execute("DELETE FROM expenses WHERE id=? AND user_id=?", (rows[0].id, user_id))
        await self.conn.commit()
        return rows[0]

    async def stats(self, user_id: int, since_iso: str) -> list[tuple[str, float, int]]:
        cur = await self.conn.execute(
            "SELECT category, SUM(amount), COUNT(*) FROM expenses "
            "WHERE user_id=? AND created_at>=? GROUP BY category ORDER BY SUM(amount) DESC",
            (user_id, since_iso))
        return [(c, float(s), int(n)) for c, s, n in await cur.fetchall()]

    async def export_csv(self, user_id: int) -> bytes:
        cur = await self.conn.execute(
            "SELECT created_at, amount, category, description FROM expenses "
            "WHERE user_id=? ORDER BY id", (user_id,))
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", "amount", "category", "description"])
        w.writerows(await cur.fetchall())
        return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel reads UTF-8
