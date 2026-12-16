"""Everything a person wrote in «Мой путь», as one table for Excel. Only their own rows."""
from __future__ import annotations

import csv
import io
from datetime import datetime, tzinfo

from ..db import _cell
from . import journal, memo, remind, store


async def csv_of(db, user_id: int, tz: tzinfo) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["раздел", "дата", "время", "текст", "значение"])

    def local(stamp: str) -> datetime:
        return datetime.fromisoformat(stamp).astimezone(tz)

    def row(section: str, day: str, clock: str, text: str, value="") -> None:
        w.writerow([section, day, clock, _cell(text), value])

    for e in reversed(await journal.entries(db, user_id, 100_000)):
        row("дневник", e["day"], f"{local(e['at']):%H:%M}", e["text"], journal.MOODS[e["mood"] - 1] if e["mood"] else "")
    for m in sorted(await memo.memos(db, user_id, 100_000), key=lambda m: m["at"]):
        row("идея" if m["kind"] == "idea" else "заметка", m["day"], f"{local(m['at']):%H:%M}", m["text"],
            "сделано" if m["done"] else "")
    for t in await remind.tasks(db, user_id):
        at = local(t["at"]) if t["at"] else None
        row("напоминание", at.date().isoformat() if at else "", f"{at:%H:%M}" if at else "", t["text"],
            remind.PERIODS[t["period"]])
    for d in reversed(await remind.finished(db, user_id, 100_000)):
        row("сделанное дело", d["day"], f"{local(d['done_at']):%H:%M}", d["text"])
    for day, name, value in await store._rows(
            db, "SELECT l.day, h.name, l.value FROM path_log l JOIN path_habits h ON h.id=l.habit_id "
                "WHERE l.user_id=? AND l.value>0 ORDER BY l.day, h.name", (user_id,)):
        row("привычка", day, "", name, f"{value:g}".replace(".", ","))
    for day, at, seconds, note in await store._rows(
            db, "SELECT day, at, seconds, note FROM path_sessions WHERE user_id=? ORDER BY at", (user_id,)):
        row("медитация", day, f"{local(at):%H:%M}", note, f"{max(1, (seconds + 30) // 60)} мин")
    return ("﻿" + buf.getvalue()).encode("utf-8")   # the mark at the start lets Excel read Russian
