from __future__ import annotations

import csv
import io
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import aiosqlite

from .categories import OTHER, kind_for_category, phrase_key
from .mypath.journal import SCHEMA as JOURNAL_SCHEMA
from .mypath.meditation import SCHEMA as MEDITATION_SCHEMA
from .mypath.memo import SCHEMA as MEMO_SCHEMA
from .mypath.onthisday import SCHEMA as MEMORY_SCHEMA
from .mypath.remind import SCHEMA as TASKS_SCHEMA
from .mypath.store import SCHEMA as PATH_SCHEMA, migrate as migrate_path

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
    rate REAL,
    tags TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id, created_at);
CREATE TABLE IF NOT EXISTS trash (
    batch TEXT NOT NULL,
    deleted_at TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    currency TEXT,
    orig_amount REAL,
    rate REAL
);
CREATE TABLE IF NOT EXISTS recurring (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    kind TEXT NOT NULL,
    currency TEXT,
    orig_amount REAL,
    rate REAL,
    tags TEXT,
    note TEXT,
    period TEXT NOT NULL,
    day INTEGER NOT NULL,
    next_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    icon TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    amount REAL NOT NULL,
    category TEXT NOT NULL,
    currency TEXT,
    rate REAL,
    due_date TEXT NOT NULL,
    period TEXT NOT NULL DEFAULT '',
    day INTEGER NOT NULL,
    last_reminded TEXT
);
CREATE TABLE IF NOT EXISTS debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    person TEXT NOT NULL,
    amount REAL NOT NULL,
    remaining REAL NOT NULL,
    currency TEXT,
    rate REAL,
    direction TEXT NOT NULL,
    due_date TEXT,
    created_at TEXT NOT NULL,
    last_reminded TEXT
);
CREATE TABLE IF NOT EXISTS debt_moves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    debt_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goals (
    user_id INTEGER PRIMARY KEY,
    amount REAL NOT NULL,
    currency TEXT,
    due_date TEXT
);
CREATE TABLE IF NOT EXISTS learned (
    user_id INTEGER NOT NULL,
    phrase TEXT NOT NULL,
    category TEXT NOT NULL,
    PRIMARY KEY (user_id, phrase)
);
CREATE TABLE IF NOT EXISTS chat_log (
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);
CREATE TABLE IF NOT EXISTS notices (
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS shopping (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS shopping_messages (
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, chat_id)
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    quote TEXT NOT NULL,
    direction TEXT NOT NULL,
    price REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS envelopes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    target REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    day INTEGER NOT NULL,
    month INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    user_id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    mode TEXT NOT NULL,
    name TEXT NOT NULL,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    token TEXT PRIMARY KEY,
    owner_id INTEGER NOT NULL,
    mode TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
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


def _cell(value: str | None) -> str:
    """A spreadsheet must never treat user text as a formula."""
    text = value or ""
    return "'" + text if text.lstrip()[:1] in ("=", "+", "-", "@") or text[:1] in (chr(9), chr(13)) else text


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
    tags: str = ""                   # space separated, lowercase
    note: str = ""
    usd_rate: float | None = None   # piggy bank moves: base currency per 1 dollar on that day
    envelope: int | None = None     # piggy bank moves: which envelope


_COLS = ("id, amount, description, category, created_at, kind, currency, orig_amount, rate, "
         "COALESCE(tags,''), COALESCE(note,''), usd_rate, envelope")
# everything a record consists of (what clearing moves to the trash and restore brings back)
_DATA = "user_id, amount, description, category, created_at, kind, currency, orig_amount, rate, tags, note, usd_rate, envelope"


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None
        self.usd_rate = None  # async () -> base currency per 1 dollar, or None; set by the application

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        await self._conn.executescript(SCHEMA)
        await self._conn.executescript(PATH_SCHEMA)  # «Мой путь»: its own tables only
        await migrate_path(self._conn)
        await self._conn.executescript(MEDITATION_SCHEMA)
        await self._conn.executescript(JOURNAL_SCHEMA)
        await self._conn.executescript(MEMO_SCHEMA + MEMORY_SCHEMA + TASKS_SCHEMA)
        # migration: databases created by v1 have no `kind` column
        cur = await self._conn.execute("PRAGMA table_info(expenses)")
        cols = [r[1] for r in await cur.fetchall()]
        if "kind" not in cols:
            await self._conn.execute("ALTER TABLE expenses ADD COLUMN kind TEXT NOT NULL DEFAULT 'expense'")
        for col, typ in (("currency", "TEXT"), ("orig_amount", "REAL"), ("rate", "REAL")):
            if col not in cols:
                await self._conn.execute(f"ALTER TABLE expenses ADD COLUMN {col} {typ}")
        for table, col, typ in (("expenses", "tags", "TEXT"), ("expenses", "note", "TEXT"), ("trash", "tags", "TEXT"),
                                ("trash", "note", "TEXT"), ("expenses", "usd_rate", "REAL"),
                                ("trash", "usd_rate", "REAL"), ("expenses", "envelope", "INTEGER"),
                                ("trash", "envelope", "INTEGER"), ("user_settings", "trip_name", "TEXT"),
                                ("user_settings", "trip_code", "TEXT"), ("user_settings", "trip_since", "TEXT"), ("user_settings", "main_cur", "TEXT"), ("events", "year", "INTEGER"), ("events", "kind", "TEXT"),
                                ("user_settings", "digest", "INTEGER NOT NULL DEFAULT 1"),
                                ("user_settings", "last_digest", "TEXT"),
                                ("user_settings", "evening", "INTEGER NOT NULL DEFAULT 1")):
            cur = await self._conn.execute(f"PRAGMA table_info({table})")
            if col not in [r[1] for r in await cur.fetchall()]:
                await self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        # SQLite lowers only ASCII; searching Russian notes needs Python's lower()
        await self._conn.create_function("ulower", 1, lambda v: v.lower() if isinstance(v, str) else v)
        limit = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
        await self._conn.execute("DELETE FROM trash WHERE deleted_at<?", (limit,))  # cleared history is kept 30 days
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
                  orig_amount: float | None = None, rate: float | None = None, tags: str = "", note: str = "",
                  usd_rate: float | None = None, envelope: int | None = None) -> int:
        if usd_rate is None and kind in ("saving", "unsave"):
            usd_rate = rate if currency == "USD" and rate else await self._usd_today()
        when = when or datetime.now(timezone.utc)
        cur = await self.conn.execute(
            f"INSERT INTO expenses({_DATA}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, amount, description, category, when.astimezone(timezone.utc).isoformat(timespec="seconds"), kind,
             currency, orig_amount, rate, tags, note, usd_rate, envelope),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def get(self, user_id: int, rec_id: int) -> Row | None:
        cur = await self.conn.execute(
            f"SELECT {_COLS} FROM expenses WHERE id=? AND user_id=?", (rec_id, user_id))
        r = await cur.fetchone()
        return Row(*r) if r else None

    async def last(self, user_id: int, limit: int = 10) -> list[Row]:
        only = "AND kind<>'opening' "
        cur = await self.conn.execute(
            f"SELECT {_COLS} FROM expenses WHERE user_id=? {only}ORDER BY id DESC LIMIT ?", (user_id, limit))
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
            "UPDATE expenses SET category=?, kind=? WHERE id=? AND user_id=? AND kind<>'adjust'",
            (category, kind, rec_id, user_id))
        await self.conn.commit()
        if cur.rowcount and kind in ("saving", "unsave"):
            await self._fill_usd_rate(user_id, rec_id)
        if cur.rowcount and kind == "expense":
            await self._learn(user_id, rec_id, category)
        return cur.rowcount > 0

    # --- corrections of categories: the next record with the same words gets the chosen one
    async def _learn(self, user_id: int, rec_id: int, category: str) -> None:
        row = await self.get(user_id, rec_id)
        phrase = phrase_key(row.description) if row else ""
        if not phrase or phrase == phrase_key(category):
            return
        await self.conn.execute("INSERT OR REPLACE INTO learned(user_id, phrase, category) VALUES (?,?,?)",
                                (user_id, phrase, category))
        await self.conn.commit()

    async def learned(self, user_id: int) -> dict[str, str]:
        cur = await self.conn.execute("SELECT phrase, category FROM learned WHERE user_id=?", (user_id,))
        return {p: c for p, c in await cur.fetchall()}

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

    async def usd_costs(self, user_id: int) -> dict[str | None, tuple[float, float]]:
        """Per currency: (dollars paid, as of the day of each move; base-currency part with no known dollar rate)."""
        cur = await self.conn.execute(
            "SELECT currency, "
            "SUM(CASE WHEN usd_rate>0 THEN (CASE kind WHEN 'saving' THEN amount ELSE -amount END)/usd_rate ELSE 0 END), "
            "SUM(CASE WHEN usd_rate>0 THEN 0 ELSE (CASE kind WHEN 'saving' THEN amount ELSE -amount END) END) "
            "FROM expenses WHERE user_id=? AND kind IN ('saving','unsave') GROUP BY currency", (user_id,))
        return {c: (float(dollars), float(rest)) for c, dollars, rest in await cur.fetchall()}

    async def _usd_today(self) -> float | None:
        return await self.usd_rate() if self.usd_rate else None

    async def _fill_usd_rate(self, user_id: int, rec_id: int) -> None:
        """A record turned into a piggy bank move gets the dollar rate it did not need before."""
        rate = await self._usd_today()
        if rate:
            await self.conn.execute("UPDATE expenses SET usd_rate=? WHERE id=? AND user_id=? AND usd_rate IS NULL",
                                    (rate, rec_id, user_id))
            await self.conn.commit()

    # --- repeating payments --------------------------------------------------
    async def add_recurring(self, user_id: int, *, amount: float, description: str, category: str, kind: str,
                            period: str, day: int, next_date: str, currency: str | None = None,
                            orig_amount: float | None = None, rate: float | None = None, tags: str = "",
                            note: str = "") -> int:
        cur = await self.conn.execute(
            "INSERT INTO recurring(user_id, amount, description, category, kind, currency, orig_amount, rate, tags, "
            "note, period, day, next_date) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, amount, description, category, kind, currency, orig_amount, rate, tags, note, period, day,
             next_date))
        await self.conn.commit()
        return cur.lastrowid

    async def list_recurring(self, user_id: int | None = None) -> list[dict]:
        keys = ("id", "user_id", "amount", "description", "category", "kind", "currency", "orig_amount", "rate",
                "tags", "note", "period", "day", "next_date")
        where, args = ("WHERE user_id=?", (user_id,)) if user_id is not None else ("", ())
        cur = await self.conn.execute(f"SELECT {', '.join(keys)} FROM recurring {where} ORDER BY next_date, id", args)
        return [dict(zip(keys, r)) for r in await cur.fetchall()]

    async def delete_recurring(self, user_id: int, rule_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM recurring WHERE id=? AND user_id=?", (rule_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def set_recurring_next(self, rule_id: int, next_date: str) -> None:
        await self.conn.execute("UPDATE recurring SET next_date=? WHERE id=?", (next_date, rule_id))
        await self.conn.commit()

    # --- tags ----------------------------------------------------------------
    async def tag_stats(self, user_id: int, since: str = "0001-01-01", until: str = "9999-12-31") -> list[tuple[str, float, int]]:
        """Expense totals per tag; a record with two tags counts in both."""
        cur = await self.conn.execute(
            "SELECT tags, amount FROM expenses WHERE user_id=? AND kind='expense' AND COALESCE(tags,'')<>'' "
            "AND created_at>=? AND created_at<?", (user_id, since, until))
        sums: dict[str, list] = {}
        for tags, amount in await cur.fetchall():
            for t in tags.split():
                entry = sums.setdefault(t, [0.0, 0])
                entry[0] += amount
                entry[1] += 1
        return sorted(((t, round(a, 2), n) for t, (a, n) in sums.items()), key=lambda x: -x[1])

    # --- weekly digest -------------------------------------------------------
    async def users(self) -> list[int]:
        cur = await self.conn.execute("SELECT DISTINCT user_id FROM expenses")
        return [r[0] for r in await cur.fetchall()]

    async def digest_state(self, user_id: int) -> tuple[bool, str | None]:
        cur = await self.conn.execute("SELECT digest, last_digest FROM user_settings WHERE user_id=?", (user_id,))
        r = await cur.fetchone()
        return (bool(r[0]), r[1]) if r else (True, None)

    async def set_digest(self, user_id: int, enabled: bool) -> None:
        await self.conn.execute(
            "INSERT INTO user_settings(user_id, digest) VALUES (?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET digest=excluded.digest", (user_id, int(enabled)))
        await self.conn.commit()

    async def mark_digest(self, user_id: int, week: str) -> None:
        await self.conn.execute(
            "INSERT INTO user_settings(user_id, last_digest) VALUES (?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET last_digest=excluded.last_digest", (user_id, week))
        await self.conn.commit()

    # --- main currency -------------------------------------------------------------
    async def main_currency(self, user_id: int) -> str:
        cur = await self.conn.execute("SELECT main_cur FROM user_settings WHERE user_id=?", (user_id,))
        r = await cur.fetchone()
        return r[0] if r and r[0] else "GEL"

    async def set_main_currency(self, user_id: int, code: str) -> None:
        await self.conn.execute(
            "INSERT INTO user_settings(user_id, main_cur) VALUES (?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET main_cur=excluded.main_cur", (user_id, code))
        await self.conn.commit()

    # --- matching the balance with real money ------------------------------------
    async def reconcile(self, user_id: int, actual: float) -> tuple[float, int | None]:
        """Make the balance equal to `actual`. Returns (correction, record id); the correction is a record of
        its own kind, signed, and counts neither as spending nor as income."""
        diff = round(actual - await self.balance(user_id), 2)
        if not diff:
            return 0.0, None
        return diff, await self.add(user_id, diff, "сверка баланса", "Сверка", kind="adjust")

    async def adjust_to_expense(self, user_id: int, rec_id: int) -> float | None:
        """«That was money I spent and did not write down»: a shortfall becomes an ordinary expense."""
        cur = await self.conn.execute(
            "UPDATE expenses SET kind='expense', amount=-amount, category=?, description=? "
            "WHERE id=? AND user_id=? AND kind='adjust' AND amount<0", (OTHER, "незаписанные траты", rec_id, user_id))
        await self.conn.commit()
        return (await self.get(user_id, rec_id)).amount if cur.rowcount else None

    # --- evening reminder --------------------------------------------------------
    async def has_records(self, user_id: int, since_iso: str = "0001-01-01") -> bool:
        cur = await self.conn.execute(
            "SELECT 1 FROM expenses WHERE user_id=? AND created_at>=? AND kind<>'opening' LIMIT 1",
            (user_id, since_iso))
        return await cur.fetchone() is not None

    async def evening_enabled(self, user_id: int) -> bool:
        cur = await self.conn.execute("SELECT evening FROM user_settings WHERE user_id=?", (user_id,))
        r = await cur.fetchone()
        return bool(r[0]) if r else True

    async def set_evening(self, user_id: int, enabled: bool) -> None:
        await self.conn.execute(
            "INSERT INTO user_settings(user_id, evening) VALUES (?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET evening=excluded.evening", (user_id, int(enabled)))
        await self.conn.commit()

    # --- invited people ----------------------------------------------------------
    _MEMBER = ("user_id", "owner_id", "account_id", "mode", "name", "added_at")

    async def list_members(self) -> list[dict]:
        cur = await self.conn.execute(f"SELECT {', '.join(self._MEMBER)} FROM members ORDER BY added_at, user_id")
        return [dict(zip(self._MEMBER, r)) for r in await cur.fetchall()]

    async def get_member(self, user_id: int) -> dict | None:
        return next((m for m in await self.list_members() if m["user_id"] == user_id), None)

    async def add_member(self, user_id: int, owner_id: int, account_id: int, mode: str, name: str) -> None:
        await self.conn.execute(
            "INSERT OR REPLACE INTO members(user_id, owner_id, account_id, mode, name, added_at) VALUES (?,?,?,?,?,?)",
            (user_id, owner_id, account_id, mode, name, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        await self.conn.commit()

    async def remove_member(self, owner_id: int, user_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM members WHERE user_id=? AND owner_id=?", (user_id, owner_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def add_invite(self, token: str, owner_id: int, mode: str, expires_at: str) -> None:
        await self.conn.execute("DELETE FROM invites WHERE expires_at<?",
                                (datetime.now(timezone.utc).isoformat(timespec="seconds"),))
        await self.conn.execute("INSERT INTO invites(token, owner_id, mode, expires_at) VALUES (?,?,?,?)",
                                (token, owner_id, mode, expires_at))
        await self.conn.commit()

    async def take_invite(self, token: str, now_iso: str) -> dict | None:
        """Return the invite and burn it: a link works once."""
        cur = await self.conn.execute("SELECT owner_id, mode, expires_at FROM invites WHERE token=?", (token,))
        r = await cur.fetchone()
        if not r:
            return None
        cur = await self.conn.execute("DELETE FROM invites WHERE token=?", (token,))
        await self.conn.commit()
        if cur.rowcount != 1 or r[2] < now_iso:
            return None
        return {"owner_id": r[0], "mode": r[1]}

    # --- bills to pay ----------------------------------------------------------
    _BILL = ("id", "user_id", "name", "amount", "category", "currency", "rate", "due_date", "period", "day",
             "last_reminded")

    async def add_bill(self, user_id: int, name: str, amount: float, category: str, due_date: str,
                       period: str = "", currency: str | None = None, rate: float | None = None) -> int:
        cur = await self.conn.execute(
            "INSERT INTO bills(user_id, name, amount, category, currency, rate, due_date, period, day) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (user_id, name, amount, category, currency, rate, due_date, period, int(due_date[8:10])))
        await self.conn.commit()
        return cur.lastrowid

    async def list_bills(self, user_id: int) -> list[dict]:
        cur = await self.conn.execute(
            f"SELECT {', '.join(self._BILL)} FROM bills WHERE user_id=? ORDER BY due_date, id", (user_id,))
        return [dict(zip(self._BILL, r)) for r in await cur.fetchall()]

    async def get_bill(self, user_id: int, bill_id: int) -> dict | None:
        return next((b for b in await self.list_bills(user_id) if b["id"] == bill_id), None)

    async def update_bill(self, user_id: int, bill_id: int, name: str, amount: float, category: str,
                          due_date: str, period: str, currency: str | None, rate: float | None) -> bool:
        cur = await self.conn.execute(
            "UPDATE bills SET name=?, amount=?, category=?, currency=?, rate=?, due_date=?, period=?, day=?, "
            "last_reminded=NULL WHERE id=? AND user_id=?",
            (name, amount, category, currency, rate, due_date, period, int(due_date[8:10]), bill_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def move_bill(self, user_id: int, bill_id: int, from_date: str, to_date: str) -> bool:
        cur = await self.conn.execute(
            "UPDATE bills SET due_date=?, last_reminded=NULL WHERE id=? AND user_id=? AND due_date=?",
            (to_date, bill_id, user_id, from_date))
        await self.conn.commit()
        return cur.rowcount > 0

    async def delete_bill(self, user_id: int, bill_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM bills WHERE id=? AND user_id=?", (bill_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def mark_reminded(self, bill_id: int, day: str) -> None:
        await self.conn.execute("UPDATE bills SET last_reminded=? WHERE id=?", (day, bill_id))
        await self.conn.commit()

    async def bill_users(self) -> list[int]:
        cur = await self.conn.execute("SELECT DISTINCT user_id FROM bills")
        return [r[0] for r in await cur.fetchall()]

    # --- own categories --------------------------------------------------------
    async def categories(self, user_id: int) -> list[dict]:
        cur = await self.conn.execute(
            "SELECT id, name, icon, keywords FROM categories WHERE user_id=? ORDER BY id", (user_id,))
        return [{"id": i, "name": n, "icon": ic, "keywords": k} for i, n, ic, k in await cur.fetchall()]

    async def add_category(self, user_id: int, name: str, icon: str, keywords: str = "") -> int:
        cur = await self.conn.execute(
            "INSERT INTO categories(user_id, name, icon, keywords) VALUES (?,?,?,?)", (user_id, name, icon, keywords))
        await self.conn.commit()
        return cur.lastrowid

    async def update_category(self, user_id: int, cat_id: int, name: str, icon: str, keywords: str) -> bool:
        """Renaming carries the records, limits and repeating payments over to the new name."""
        cur = await self.conn.execute("SELECT name FROM categories WHERE id=? AND user_id=?", (cat_id, user_id))
        row = await cur.fetchone()
        if not row:
            return False
        await self.conn.execute("UPDATE categories SET name=?, icon=?, keywords=? WHERE id=?",
                                (name, icon, keywords, cat_id))
        if row[0] != name:
            for table in ("expenses", "trash", "recurring", "budgets", "bills", "learned"):
                await self.conn.execute(f"UPDATE {table} SET category=? WHERE user_id=? AND category=?",
                                        (name, user_id, row[0]))
        await self.conn.commit()
        return True

    async def delete_category(self, user_id: int, cat_id: int) -> bool:
        """Records stay: they move to «Прочее»; the limit of the removed category goes away."""
        cur = await self.conn.execute("SELECT name FROM categories WHERE id=? AND user_id=?", (cat_id, user_id))
        row = await cur.fetchone()
        if not row:
            return False
        for table in ("expenses", "trash", "recurring", "bills"):
            await self.conn.execute(f"UPDATE {table} SET category=? WHERE user_id=? AND category=?",
                                    (OTHER, user_id, row[0]))
        await self.conn.execute("DELETE FROM budgets WHERE user_id=? AND category=?", (user_id, row[0]))
        await self.conn.execute("DELETE FROM learned WHERE user_id=? AND category=?", (user_id, row[0]))
        await self.conn.execute("DELETE FROM categories WHERE id=?", (cat_id,))
        await self.conn.commit()
        return True

    async def balance(self, user_id: int, until_iso: str = "9999-12-31") -> float:
        """Money on hand by that moment: income minus expenses minus what was moved into the piggy bank."""
        cur = await self.conn.execute(
            "SELECT COALESCE(SUM(CASE kind WHEN 'income' THEN amount WHEN 'unsave' THEN amount WHEN 'opening' THEN amount WHEN 'adjust' THEN amount ELSE -amount END),0) "
            "FROM expenses WHERE user_id=? AND created_at<?", (user_id, until_iso))
        records = float((await cur.fetchone())[0])
        cur = await self.conn.execute("SELECT COALESCE(SUM(amount),0) FROM debt_moves WHERE user_id=? AND at<?",
                                      (user_id, until_iso))
        return round(records + float((await cur.fetchone())[0]), 2)

    # --- debts: money lent or borrowed changes the balance but is neither expense nor income
    _DEBT = ("id", "user_id", "person", "amount", "remaining", "currency", "rate", "direction", "due_date",
             "created_at", "last_reminded")

    async def add_debt(self, user_id: int, person: str, amount: float, direction: str, currency: str | None = None,
                       rate: float | None = None, due_date: str | None = None, moved: bool = True) -> int:
        """`direction`: «them» they owe the user, «me» the user owes. `moved`: the money changed hands now."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        cur = await self.conn.execute(
            "INSERT INTO debts(user_id, person, amount, remaining, currency, rate, direction, due_date, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (user_id, person, amount, amount, currency, rate, direction, due_date, now))
        debt_id = cur.lastrowid
        if moved:
            base = round(amount * (rate or 1), 2)
            await self.conn.execute("INSERT INTO debt_moves(user_id, debt_id, amount, at) VALUES (?,?,?,?)",
                                    (user_id, debt_id, -base if direction == "them" else base, now))
        await self.conn.commit()
        return debt_id

    async def list_debts(self, user_id: int) -> list[dict]:
        """Open debts only, nearest due date first."""
        cur = await self.conn.execute(
            f"SELECT {', '.join(self._DEBT)} FROM debts WHERE user_id=? AND remaining>0.000001 "
            "ORDER BY due_date IS NULL, due_date, id", (user_id,))
        return [dict(zip(self._DEBT, r)) for r in await cur.fetchall()]

    async def repay_debt(self, user_id: int, debt_id: int, amount: float, expected: float) -> float | None:
        """Take `amount` off a debt whose remainder is still `expected` (so a double press does nothing).
        Returns the new remainder, or None when the debt is gone or has changed."""
        debt = next((d for d in await self.list_debts(user_id) if d["id"] == debt_id), None)
        if debt is None or abs(debt["remaining"] - expected) > 1e-6:
            return None
        amount = min(amount, debt["remaining"])
        left = round(debt["remaining"] - amount, 8)
        cur = await self.conn.execute("UPDATE debts SET remaining=?, last_reminded=NULL WHERE id=? AND user_id=? "
                                      "AND remaining=?", (left, debt_id, user_id, debt["remaining"]))
        if not cur.rowcount:
            return None
        base = round(amount * (debt["rate"] or 1), 2)
        await self.conn.execute("INSERT INTO debt_moves(user_id, debt_id, amount, at) VALUES (?,?,?,?)",
                                (user_id, debt_id, base if debt["direction"] == "them" else -base,
                                 datetime.now(timezone.utc).isoformat(timespec="seconds")))
        await self.conn.commit()
        return left

    async def delete_debt(self, user_id: int, debt_id: int) -> bool:
        """Remove a debt written by mistake: the balance returns to what it was without it."""
        cur = await self.conn.execute("DELETE FROM debts WHERE id=? AND user_id=?", (debt_id, user_id))
        if cur.rowcount:
            await self.conn.execute("DELETE FROM debt_moves WHERE debt_id=? AND user_id=?", (debt_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def mark_debt_reminded(self, debt_id: int, day: str) -> None:
        await self.conn.execute("UPDATE debts SET last_reminded=? WHERE id=?", (day, debt_id))
        await self.conn.commit()

    async def debt_users(self) -> list[int]:
        cur = await self.conn.execute("SELECT DISTINCT user_id FROM debts WHERE remaining>0.000001")
        return [r[0] for r in await cur.fetchall()]

    # --- shopping list
    async def shop_list(self, user_id: int) -> list[dict]:
        """Still to buy first, in the order they were written down."""
        cur = await self.conn.execute("SELECT id, name, done FROM shopping WHERE user_id=? ORDER BY done, id", (user_id,))
        return [{"id": i, "name": n, "done": bool(d)} for i, n, d in await cur.fetchall()]

    async def shop_add(self, user_id: int, names: list[str], limit: int = 100) -> list[str]:
        """Add what is not on the list yet; a bought item that is wanted again goes back to «to buy»."""
        added = []
        rows = {r["name"].casefold(): r for r in await self.shop_list(user_id)}
        count = len(rows)
        for name in names:
            old = rows.get(name.casefold())
            if old and not old["done"]:
                continue
            if old:
                await self.conn.execute("UPDATE shopping SET done=0 WHERE id=?", (old["id"],))
            elif count < limit:
                await self.conn.execute("INSERT INTO shopping(user_id, name) VALUES (?,?)", (user_id, name))
                count += 1
            else:
                continue
            rows[name.casefold()] = {"id": old["id"] if old else None, "done": False}
            added.append(name)
        await self.conn.commit()
        return added

    async def shop_mark(self, user_id: int, item_id: int, done: bool) -> bool:
        cur = await self.conn.execute("UPDATE shopping SET done=? WHERE id=? AND user_id=?",
                                      (int(done), item_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def shop_delete(self, user_id: int, item_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM shopping WHERE id=? AND user_id=?", (item_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def shop_clear_done(self, user_id: int) -> int:
        cur = await self.conn.execute("DELETE FROM shopping WHERE user_id=? AND done=1", (user_id,))
        await self.conn.commit()
        return cur.rowcount

    async def shop_remember_message(self, user_id: int, chat_id: int, message_id: int) -> int | None:
        """The list message to keep up to date in this chat; returns the one it replaces."""
        cur = await self.conn.execute("SELECT message_id FROM shopping_messages WHERE user_id=? AND chat_id=?",
                                      (user_id, chat_id))
        old = await cur.fetchone()
        await self.conn.execute("INSERT OR REPLACE INTO shopping_messages(user_id, chat_id, message_id) VALUES (?,?,?)",
                                (user_id, chat_id, message_id))
        await self.conn.commit()
        return old[0] if old and old[0] != message_id else None

    async def shop_messages(self, user_id: int) -> list[tuple[int, int]]:
        cur = await self.conn.execute("SELECT chat_id, message_id FROM shopping_messages WHERE user_id=?", (user_id,))
        return [(c, m) for c, m in await cur.fetchall()]

    async def shop_forget_message(self, user_id: int, chat_id: int) -> None:
        await self.conn.execute("DELETE FROM shopping_messages WHERE user_id=? AND chat_id=?", (user_id, chat_id))
        await self.conn.commit()

    # --- rate alerts (each one fires once and is gone)
    _ALERT = ("id", "user_id", "code", "quote", "direction", "price")

    async def add_alert(self, user_id: int, code: str, quote: str, direction: str, price: float, limit: int = 20) -> int | None:
        if len(await self.list_alerts(user_id)) >= limit:
            return None
        cur = await self.conn.execute("INSERT INTO alerts(user_id, code, quote, direction, price) VALUES (?,?,?,?,?)",
                                      (user_id, code, quote, direction, price))
        await self.conn.commit()
        return cur.lastrowid

    async def list_alerts(self, user_id: int) -> list[dict]:
        cur = await self.conn.execute(f"SELECT {', '.join(self._ALERT)} FROM alerts WHERE user_id=? ORDER BY id", (user_id,))
        return [dict(zip(self._ALERT, r)) for r in await cur.fetchall()]

    async def all_alerts(self) -> list[dict]:
        cur = await self.conn.execute(f"SELECT {', '.join(self._ALERT)} FROM alerts ORDER BY id")
        return [dict(zip(self._ALERT, r)) for r in await cur.fetchall()]

    async def delete_alert(self, user_id: int, alert_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM alerts WHERE id=? AND user_id=?", (alert_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def entries(self, user_id: int, since: str, until: str) -> list[dict]:
        """Every record of a period, for answering questions."""
        cur = await self.conn.execute(
            "SELECT amount, description, category, kind, created_at FROM expenses "
            "WHERE user_id=? AND created_at>=? AND created_at<? ORDER BY created_at, id", (user_id, since, until))
        names = ("amount", "description", "category", "kind", "created_at")
        return [dict(zip(names, r)) for r in await cur.fetchall()]

    # --- envelopes: named parts of the piggy bank; what is in one is counted from its records
    async def envelopes(self, user_id: int) -> list[dict]:
        cur = await self.conn.execute(
            "SELECT v.id, v.name, v.target, COALESCE(SUM(CASE e.kind WHEN 'saving' THEN e.amount "
            "WHEN 'unsave' THEN -e.amount END), 0) FROM envelopes v "
            "LEFT JOIN expenses e ON e.envelope=v.id AND e.user_id=v.user_id WHERE v.user_id=? GROUP BY v.id ORDER BY v.id",
            (user_id,))
        return [{"id": i, "name": n, "target": t, "saved": round(s, 2)} for i, n, t, s in await cur.fetchall()]

    async def add_envelope(self, user_id: int, name: str, target: float, limit: int = 20) -> int | None:
        rows = await self.envelopes(user_id)
        if len(rows) >= limit or any(r["name"].casefold() == name.casefold() for r in rows):
            return None
        cur = await self.conn.execute("INSERT INTO envelopes(user_id, name, target) VALUES (?,?,?)", (user_id, name, target))
        await self.conn.commit()
        return cur.lastrowid

    async def delete_envelope(self, user_id: int, env_id: int) -> bool:
        """The money stays in the piggy bank, only its label goes."""
        cur = await self.conn.execute("DELETE FROM envelopes WHERE id=? AND user_id=?", (env_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    # --- trip mode
    async def trip(self, user_id: int) -> dict | None:
        cur = await self.conn.execute("SELECT trip_name, trip_code, trip_since FROM user_settings WHERE user_id=?",
                                      (user_id,))
        row = await cur.fetchone()
        return {"name": row[0], "code": row[1], "since": row[2]} if row and row[0] else None

    async def set_trip(self, user_id: int, name: str | None, code: str | None = None, since: str | None = None) -> None:
        await self.conn.execute(
            "INSERT INTO user_settings(user_id, trip_name, trip_code, trip_since) VALUES (?,?,?,?) ON CONFLICT(user_id) "
            "DO UPDATE SET trip_name=excluded.trip_name, trip_code=excluded.trip_code, trip_since=excluded.trip_since",
            (user_id, name, code, since))
        await self.conn.commit()

    async def tagged(self, user_id: int, since: str) -> list[dict]:
        cur = await self.conn.execute(
            "SELECT amount, orig_amount, currency, category, COALESCE(tags,'') FROM expenses "
            "WHERE user_id=? AND kind='expense' AND created_at>=?", (user_id, since))
        names = ("amount", "orig_amount", "currency", "category", "tags")
        return [dict(zip(names, r)) for r in await cur.fetchall()]

    # --- dates to remember
    async def list_events(self, user_id: int) -> list[dict]:
        cur = await self.conn.execute("SELECT id, name, day, month, year, kind FROM events WHERE user_id=? ORDER BY id", (user_id,))
        return [{"id": i, "name": n, "day": d, "month": m, "year": y, "kind": k} for i, n, d, m, y, k in await cur.fetchall()]

    async def update_event(self, user_id: int, event_id: int, name: str, day: int, month: int, year: int | None,
                           kind: str | None = None) -> bool:
        cur = await self.conn.execute("UPDATE events SET name=?, day=?, month=?, year=?, kind=COALESCE(?, kind) WHERE id=? AND user_id=?",
                                      (name, day, month, year, kind, event_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def add_event(self, user_id: int, name: str, day: int, month: int, year: int | None = None,
                        kind: str | None = None, limit: int = 100) -> int | None:
        if len(await self.list_events(user_id)) >= limit:
            return None
        cur = await self.conn.execute("INSERT INTO events(user_id, name, day, month, year, kind) VALUES (?,?,?,?,?,?)",
                                      (user_id, name, day, month, year, kind))
        await self.conn.commit()
        return cur.lastrowid

    async def delete_event(self, user_id: int, event_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM events WHERE id=? AND user_id=?", (event_id, user_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def event_owners(self) -> list[int]:
        cur = await self.conn.execute("SELECT DISTINCT user_id FROM events")
        return [r[0] for r in await cur.fetchall()]

    # --- piggy bank goal and one-time notices
    async def get_goal(self, user_id: int) -> dict | None:
        cur = await self.conn.execute("SELECT amount, currency, due_date FROM goals WHERE user_id=?", (user_id,))
        r = await cur.fetchone()
        return {"amount": r[0], "currency": r[1], "due_date": r[2]} if r else None

    async def set_goal(self, user_id: int, amount: float, currency: str | None, due_date: str | None) -> None:
        await self.conn.execute("INSERT OR REPLACE INTO goals(user_id, amount, currency, due_date) VALUES (?,?,?,?)",
                                (user_id, amount, currency, due_date))
        await self.conn.commit()

    async def delete_goal(self, user_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM goals WHERE user_id=?", (user_id,))
        await self.conn.commit()
        return cur.rowcount > 0

    # --- the conversation with the bot, to wipe today's on request (Telegram allows it for 48 hours)
    async def chat_remember(self, chat_id: int, message_id: int) -> None:
        now = datetime.now(timezone.utc)
        await self.conn.execute("INSERT OR IGNORE INTO chat_log(chat_id, message_id, at) VALUES (?,?,?)",
                                (chat_id, message_id, now.isoformat(timespec="seconds")))
        await self.conn.execute("DELETE FROM chat_log WHERE at<?",
                                ((now - timedelta(days=3)).isoformat(timespec="seconds"),))
        await self.conn.commit()

    async def chat_since(self, chat_id: int, since_iso: str) -> list[int]:
        cur = await self.conn.execute("SELECT message_id FROM chat_log WHERE chat_id=? AND at>=? ORDER BY message_id",
                                      (chat_id, since_iso))
        return [r[0] for r in await cur.fetchall()]

    async def chat_forget(self, chat_id: int, message_ids: list[int]) -> None:
        await self.conn.executemany("DELETE FROM chat_log WHERE chat_id=? AND message_id=?",
                                    [(chat_id, i) for i in message_ids])
        await self.conn.commit()

    async def noticed(self, user_id: int, key: str) -> bool:
        cur = await self.conn.execute("SELECT 1 FROM notices WHERE user_id=? AND key=?", (user_id, key))
        return await cur.fetchone() is not None

    async def mark_noticed(self, user_id: int, key: str) -> None:
        await self.conn.execute("INSERT OR IGNORE INTO notices(user_id, key) VALUES (?,?)", (user_id, key))
        await self.conn.commit()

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
    @staticmethod
    def _where(user_id: int, *, q: str = "", kind: str | None = None, category: str | None = None,
               since: str = "0001-01-01", until: str = "9999-12-31", min_amount: float | None = None,
               max_amount: float | None = None, transfers: bool = False) -> tuple[str, list]:
        sql = ["WHERE user_id=? AND created_at>=? AND created_at<?"]
        args: list = [user_id, since, until]
        if kind == "saving":  # the piggy bank view: deposits and withdrawals
            sql.append("AND kind IN ('saving','unsave')")
        elif kind:
            sql.append("AND kind=?"); args.append(kind)
        elif transfers:  # history lists piggy bank moves too
            sql.append("AND kind<>'opening'")
        else:  # clearing must not touch the piggy bank or the opening balance
            sql.append("AND kind NOT IN ('saving','unsave','opening')")
        if category:
            sql.append("AND category=?"); args.append(category)
        if min_amount is not None:
            sql.append("AND amount>=?"); args.append(min_amount)
        if max_amount is not None:
            sql.append("AND amount<=?"); args.append(max_amount)
        if q.startswith("#") and len(q) > 1:  # exact tag
            sql.append("AND (' ' || COALESCE(tags,'') || ' ') LIKE ?")
            args.append(f"% {q[1:].lower()} %")
        elif q:
            esc = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            cols = ("description", "category", "tags", "note")
            sql.append("AND (" + " OR ".join(f"ulower({c}) LIKE ? ESCAPE '\\'" for c in cols) + ")")
            args += [f"%{esc}%"] * len(cols)
        return " ".join(sql), args

    async def search(self, user_id: int, *, limit: int = 30, offset: int = 0, **filters) -> list[Row]:
        where, args = self._where(user_id, transfers=True, **filters)
        cur = await self.conn.execute(
            f"SELECT {_COLS} FROM expenses {where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            [*args, limit, offset])
        return [Row(*r) for r in await cur.fetchall()]

    async def filtered_totals(self, user_id: int, transfers: bool = True, **filters) -> dict:
        """Count and money totals of everything the filters match (for the bar above the history list)."""
        where, args = self._where(user_id, transfers=transfers, **filters)
        cur = await self.conn.execute(f"SELECT kind, COUNT(*), SUM(amount) FROM expenses {where} GROUP BY kind", args)
        out = {"count": 0, "expense": 0.0, "income": 0.0, "saving": 0.0, "unsave": 0.0}
        for k, n, a in await cur.fetchall():
            out["count"] += int(n); out[k] = float(a)
        return out

    # --- clearing history (kept in the trash for 30 days so it can be undone) --------
    async def clear(self, user_id: int, since: str = "0001-01-01", until: str = "9999-12-31",
                    dry_run: bool = False) -> dict:
        where, args = self._where(user_id, since=since, until=until)
        info = await self.filtered_totals(user_id, transfers=False, since=since, until=until)
        if dry_run or not info["count"]:
            return {**info, "batch": None}
        batch = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        await self.conn.execute(
            f"INSERT INTO trash(batch, deleted_at, {_DATA}) SELECT ?, ?, {_DATA} FROM expenses {where}",
            [batch, now, *args])
        await self.conn.execute(f"DELETE FROM expenses {where}", args)
        await self.conn.commit()
        return {**info, "batch": batch}

    async def restore(self, user_id: int, batch: str) -> int:
        cur = await self.conn.execute(
            f"INSERT INTO expenses({_DATA}) SELECT {_DATA} FROM trash WHERE batch=? AND user_id=? ORDER BY created_at",
            (batch, user_id))
        n = cur.rowcount
        await self.conn.execute("DELETE FROM trash WHERE batch=? AND user_id=?", (batch, user_id))
        await self.conn.commit()
        return max(n, 0)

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
                            created_at: str | None = None, rate: float | None = None, tags: str | None = None,
                            note: str | None = None, orig: float | None = None) -> bool:
        kind = None if category is None else kind_for_category(category)
        fields = {"amount": amount, "description": description, "category": category, "kind": kind,
                  "created_at": created_at, "tags": tags, "note": note}
        row = await self.get(user_id, rec_id) if (amount is not None or rate is not None or orig is not None) else None
        if row and row.currency and row.orig_amount:
            if orig is not None:  # another quantity: the total follows the rate
                fields["orig_amount"], rate = orig, rate if rate is not None else row.rate
            if rate is not None:  # a corrected rate re-prices the original sum
                fields["rate"] = rate
                fields["amount"] = round((orig if orig is not None else row.orig_amount) * rate, 2)
                if row.currency == "USD":
                    fields["usd_rate"] = rate
            elif amount is not None and row.rate:  # a corrected total keeps the rate, adjusts the original sum
                fields["orig_amount"] = round(amount / row.rate, 4)
        sets = [f"{k}=?" for k, v in fields.items() if v is not None]
        if not sets:
            return False
        args = [v for v in fields.values() if v is not None] + [rec_id, user_id]
        cur = await self.conn.execute(f"UPDATE expenses SET {', '.join(sets)} WHERE id=? AND user_id=?", args)
        await self.conn.commit()
        if cur.rowcount and kind in ("saving", "unsave"):
            await self._fill_usd_rate(user_id, rec_id)
        if cur.rowcount and kind == "expense":
            await self._learn(user_id, rec_id, category)
        return cur.rowcount > 0

    # --- export --------------------------------------------------------------
    async def backup_to(self, path: str) -> None:
        """Consistent copy of the live database."""
        target = sqlite3.connect(path, check_same_thread=False)
        try:
            await self.conn.backup(target)
        finally:
            target.close()

    async def export_csv(self, user_id: int, tz: tzinfo = timezone.utc, since: str = "0001-01-01",
                         until: str = "9999-12-31") -> bytes:
        cur = await self.conn.execute(
            "SELECT created_at, kind, amount, category, description, currency, orig_amount, rate, tags, note FROM expenses "
            "WHERE user_id=? AND created_at>=? AND created_at<? ORDER BY created_at, id", (user_id, since, until))
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["date", "type", "amount", "category", "description", "currency", "original_amount", "rate", "tags", "note"])
        names = {"income": "доход", "saving": "в копилку", "unsave": "из копилки", "opening": "начальный остаток",
                 "adjust": "сверка баланса"}
        for created, kind, amount, category, desc, currency, orig, rate, tags, note in await cur.fetchall():
            local = datetime.fromisoformat(created).astimezone(tz).strftime("%Y-%m-%d %H:%M")
            w.writerow([local, names.get(kind, "расход"), amount, _cell(category), _cell(desc), currency or "", orig or "", rate or "",
                        _cell(tags), _cell(note)])
        return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel reads UTF-8
