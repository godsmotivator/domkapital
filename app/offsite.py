"""A weekly copy of the owner's data sent to the owner's own Telegram chat.

Only that owner's account goes into the file: people with a separate ledger stay private.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from .db import Database


async def owner_copy(db: Database, owner_id: int) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "copy.db"
        await db.backup_to(str(path))
        conn = sqlite3.connect(path)
        try:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                                 "AND name NOT LIKE 'sqlite_%'")]
            for table in tables:
                columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
                if table in ("members", "invites") or "user_id" not in columns:
                    conn.execute(f"DELETE FROM {table}")
                else:
                    conn.execute(f"DELETE FROM {table} WHERE user_id<>?", (owner_id,))
            conn.commit()
            conn.execute("VACUUM")  # deleted rows must not stay inside the file
        finally:
            conn.close()
        return path.read_bytes()
