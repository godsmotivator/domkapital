from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import aiosqlite

from .categories import kind_for_category

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'expense',
    currency TEXT,
    orig_amount REAL,
    rate REAL
);
CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id, created_at);
CREATE TABLE IF NOT EXISTS user_settings (
    user_id INTEGER PRIMARY KEY,
    tz TEXT
);
CREATE TABLE IF NOT EXISTS budgets (
    user_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    limit_amount REAL NOT NULL,
    PRIMARY KEY (user_id, category)
);
"""


@dataclass(frozen=True)
class Row:
    id: int
    amount: float
    description: str
    category: str
    created_at: str
    kind: str = "expense"
    currency: str | None = None      # None = the base currency
    orig_amount: float | None = None
    rate: float | None = None        # base currency per 1 unit of `currency`


_COLS = "id, amount, description, category, created_at, kind, currency, orig_amount, rate"


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        await self._conn.executescript(SCHEMA)
        # migration: databases created by v1 have no `kind` column
        cur = await self._conn.execute("PRAGMA table_info(expenses)")
        cols = [r[1] for r in await cur.fetchall()]
        if "kind" not in cols:
            await self._conn.execute("ALTER TABLE expenses ADD COLUMN kind TEXT NOT NULL DEFAULT 'expense'")
        for col, typ in (("currency", "TEXT"), ("orig_amount", "REAL"), ("rate", "REAL")):
            if col not in cols:
                await self._conn.execute(f"ALTER TABLE expenses ADD COLUMN {col} {typ}")
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._conn is not None, "call connect() first"
        return self._conn

    # --- records -------------------------------------------------------------
    async def add(self, user_id: int, amount: float, description: str, category: str,
                  when: datetime | None = None, kind: str = "expense", currency: str | None = None,
                  orig_amount: float | None = None, rate: float | None = None) -> int:
        when = when or datetime.now(timezone.utc)
        cur = await self.conn.execute(
            "INSERT INTO expenses(user_id, amount, description, category, created_at, kind, currency, orig_amount, rate) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (user_id, amount, description, category, when.astimezone(timezone.utc).isoformat(timespec="seconds"), kind,
             currency, orig_amount, rate),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def get(self, user_id: int, rec_id: int) -> Row | None:
        cur = await self.conn.execute(
            f"SELECT {_COLS} FROM expenses WHERE id=? AND user_id=?", (rec_id, user_id))
        r = await cur.fetchone()
        return Row(*r) if r else None

    async def last(self, user_id: int, limit: int = 10) -> list[Row]:
        cur = await self.conn.execute(
            f"SELECT {_COLS} FROM expenses WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))
        return [Row(*r) for r in await cur.fetchall()]

    async def delete(self, user_id: int, rec_id: int) -> Row | None:
        row = await self.get(user_id, rec_id)
        if row:
            await self.conn.execute("DELETE FROM expenses WHERE id=? AND user_id=?", (rec_id, user_id))
            await self.conn.commit()
        return row

    async def undo(self, user_id: int) -> Row | None:
        rows = await self.last(user_id, 1)
        return await self.delete(user_id, rows[0].id) if rows else None

    async def set_category(self, user_id: int, rec_id: int, category: str) -> bool:
        """Change the category; picking «Доход» turns the record into income, any other into an expense."""
        kind = kind_for_category(category)
        cur = await self.conn.execute(
            "UPDATE expenses SET category=?, kind=? WHERE id=? AND user_id=?", (category, kind, rec_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    # --- statistics ----------------------------------------------------------
    async def stats(self, user_id: int, since_iso: str, until_iso: str = "9999-12-31",
                    kind: str = "expense") -> list[tuple[str, float, int]]:
        cur = await self.conn.execute(
            "SELECT category, SUM(amount), COUNT(*) FROM expenses "
            "WHERE user_id=? AND kind=? AND created_at>=? AND created_at<? "
            "GROUP BY category ORDER BY SUM(amount) DESC", (user_id, kind, since_iso, until_iso))
        return [(c, float(s), int(n)) for c, s, n in await cur.fetchall()]

    async def totals(self, user_id: int, since_iso: str, until_iso: str = "9999-12-31") -> dict[str, float]:
        cur = await self.conn.execute(
            "SELECT kind, SUM(amount) FROM expenses WHERE user_id=? AND created_at>=? AND created_at<? GROUP BY kind",
            (user_id, since_iso, until_iso))
        return {k: float(s) for k, s in await cur.fetchall()}

    async def spent_in_category(self, user_id: int, category: str, since_iso: str) -> float:
        cur = await self.conn.execute(
            "SELECT COALESCE(SUM(amount),0) FROM expenses WHERE user_id=? AND kind='expense' "
            "AND category=? AND created_at>=?", (user_id, category, since_iso))
        return float((await cur.fetchone())[0])

    async def savings_total(self, user_id: int, until_iso: str = "9999-12-31") -> float:
        """Money currently in the piggy bank: everything put aside minus everything taken back."""
        cur = await self.conn.execute(
            "SELECT COALESCE(SUM(CASE kind WHEN 'saving' THEN amount WHEN 'unsave' THEN -amount ELSE 0 END),0) "
            "FROM expenses WHERE user_id=? AND created_at<?", (user_id, until_iso))
        return float((await cur.fetchone())[0])

    async def holdings(self, user_id: int) -> list[tuple[str | None, float, float]]:
        """What the piggy bank holds, per currency: (code or None for the base currency, quantity, cost in base)."""
        cur = await self.conn.execute(
            "SELECT currency, SUM(CASE kind WHEN 'saving' THEN COALESCE(orig_amount, amount) "
            "ELSE -COALESCE(orig_amount, amount) END), "
            "SUM(CASE kind WHEN 'saving' THEN amount ELSE -amount END) "
            "FROM expenses WHERE user_id=? AND kind IN ('saving','unsave') GROUP BY currency", (user_id,))
        return [(c, float(q), float(cost)) for c, q, cost in await cur.fetchall() if abs(q) > 1e-9]

    # --- settings & budgets --------------------------------------------------
    async def get_tz(self, user_id: int) -> str | None:
        cur = await self.conn.execute("SELECT tz FROM user_settings WHERE user_id=?", (user_id,))
        r = await cur.fetchone()
        return r[0] if r else None

    async def set_tz(self, user_id: int, tz: str) -> None:
        await self.conn.execute(
            "INSERT INTO user_settings(user_id, tz) VALUES (?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET tz=excluded.tz", (user_id, tz))
        await self.conn.commit()

    async def set_budget(self, user_id: int, category: str, limit: float) -> None:
        if limit <= 0:
            await self.conn.execute("DELETE FROM budgets WHERE user_id=? AND category=?", (user_id, category))
        else:
            await self.conn.execute(
                "INSERT INTO budgets(user_id, category, limit_amount) VALUES (?,?,?) "
                "ON CONFLICT(user_id, category) DO UPDATE SET limit_amount=excluded.limit_amount",
                (user_id, category, limit))
        await self.conn.commit()

    async def get_budgets(self, user_id: int) -> dict[str, float]:
        cur = await self.conn.execute(
            "SELECT category, limit_amount FROM budgets WHERE user_id=? ORDER BY category", (user_id,))
        return {c: float(a) for c, a in await cur.fetchall()}

    # --- Mini App queries ------------------------------------------------------
    async def search(self, user_id: int, *, q: str = "", kind: str | None = None, category: str | None = None,
                     since: str = "0001-01-01", until: str = "9999-12-31", limit: int = 30,
                     offset: int = 0) -> list[Row]:
        sql = [f"SELECT {_COLS} FROM expenses WHERE user_id=? AND created_at>=? AND created_at<?"]
        args: list = [user_id, since, until]
        if kind == "saving":  # the piggy bank view: deposits and withdrawals
            sql.append("AND kind IN ('saving','unsave')")
        elif kind:
            sql.append("AND kind=?"); args.append(kind)
        if category:
            sql.append("AND category=?"); args.append(category)
        if q:
            esc = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            sql.append("AND (description LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')")
            args += [f"%{esc}%", f"%{esc}%"]
        sql.append("ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?")
        args += [limit, offset]
        cur = await self.conn.execute(" ".join(sql), args)
        return [Row(*r) for r in await cur.fetchall()]

    async def rows_in_range(self, user_id: int, since: str, until: str, kind: str = "expense") -> list[tuple[str, float]]:
        cur = await self.conn.execute(
            "SELECT created_at, amount FROM expenses WHERE user_id=? AND kind=? AND created_at>=? AND created_at<? "
            "ORDER BY created_at", (user_id, kind, since, until))
        return [(c, float(a)) for c, a in await cur.fetchall()]

    async def top(self, user_id: int, since: str, until: str, limit: int = 5) -> list[Row]:
        cur = await self.conn.execute(
            f"SELECT {_COLS} FROM expenses WHERE user_id=? AND kind='expense' AND created_at>=? AND created_at<? "
            "ORDER BY amount DESC LIMIT ?", (user_id, since, until, limit))
        return [Row(*r) for r in await cur.fetchall()]

    async def update_record(self, user_id: int, rec_id: int, *, amount: float | None = None,
                            description: str | None = None, category: str | None = None,
                            created_at: str | None = None, rate: float | None = None) -> bool:
        kind = None if category is None else kind_for_category(category)
        fields = {"amount": amount, "description": description, "category": category, "kind": kind,
                  "created_at": created_at}
        row = await self.get(user_id, rec_id) if (amount is not None or rate is not None) else None
        if row and row.currency and row.orig_amount:
            if rate is not None:  # a corrected rate re-prices the original sum
                fields["rate"] = rate
                fields["amount"] = round(row.orig_amount * rate, 2)
            elif amount is not None and row.rate:  # a corrected total keeps the rate, adjusts the original sum
                fields["orig_amount"] = round(amount / row.rate, 4)
        sets = [f"{k}=?" for k, v in fields.items() if v is not None]
        if not sets:
            return False
        args = [v for v in fields.values() if v is not None] + [rec_id, user_id]
        cur = await self.conn.execute(f"UPDATE expenses SET {', '.join(sets)} WHERE id=? AND user_id=?", args)
        await self.conn.commit()
        return cur.rowcount > 0

    # --- export --------------------------------------------------------------
    async def export_csv(self, user_id: int, tz: tzinfo = timezone.utc) -> bytes:
        cur = await self.conn.execute(
            "SELECT created_at, kind, amount, category, description, currency, orig_amount, rate FROM expenses "
            "WHERE user_id=? ORDER BY created_at, id", (user_id,))
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["date", "type", "amount", "category", "description", "currency", "original_amount", "rate"])
        names = {"income": "доход", "saving": "в копилку", "unsave": "из копилки"}
        for created, kind, amount, category, desc, currency, orig, rate in await cur.fetchall():
            local = datetime.fromisoformat(created).astimezone(tz).strftime("%Y-%m-%d %H:%M")
            w.writerow([local, names.get(kind, "расход"), amount, category, desc, currency or "", orig or "", rate or ""])
        return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel reads UTF-8
