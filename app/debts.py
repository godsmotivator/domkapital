"""Debts: who owes whom. Chat phrases, repayment, reminders.

Lent money leaves the balance and comes back when returned; it is never an expense or income.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from .bills import find_date, today_of, when_text
from .currencies import extract_currency
from .db import Database
from .tz import user_tz

_G = r"(?:а|и|ы)?"  # дал, дала, дали
_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d{1,8})?(?![\w.,]*\d)")
_DEBTWORD = r"(?:в\s+долг)"
_PATTERNS = [  # (direction, money moved now, pattern); the first match wins
    ("me", True, rf"^(?:я\s+)?(?:занял{_G}|одолжил{_G}|взял{_G}\s+{_DEBTWORD}|{_DEBTWORD}\s+взял{_G})\s+(?:{_DEBTWORD}\s+)?у\s+(?P<p>.+)$"),
    ("me", True, rf"^(?:я\s+)?взял{_G}\s+у\s+(?P<p>.+?)\s+{_DEBTWORD}$"),
    ("them", True, rf"^(?:я\s+)?дал{_G}\s+{_DEBTWORD}\s+(?P<p>.+)$"),
    ("them", True, rf"^(?:я\s+)?дал{_G}\s+(?P<p>.+?)\s+{_DEBTWORD}$"),
    ("them", True, rf"^(?:я\s+)?(?:одолжил{_G}|занял{_G})\s+(?:{_DEBTWORD}\s+)?(?P<p>.+?)(?:\s+{_DEBTWORD})?$"),
    ("me", False, r"^я\s+(?:ещ[её]\s+)?долж(?:ен|на|ны)\s+(?P<p>.+)$"),
    ("them", False, r"^мне\s+долж(?:ен|на|ны)\s+(?P<p>.+)$"),
    ("them", False, r"^мне\s+(?P<p>.+?)\s+долж(?:ен|на|ны)$"),
    ("them", False, r"^(?P<p>.+?)\s+(?:мне\s+)?долж(?:ен|на|ны)(?:\s+мне)?$"),
    ("me", False, r"^долж(?:ен|на|ны)\s+(?P<p>.+)$"),
]
_REPAY = [  # (direction, pattern): «Гиоргий вернул 50» is them, «вернул долг Нино» is me
    ("me", rf"^(?:я\s+)?(?:вернул{_G}|отдал{_G}(?=\s+долг))\s*(?:долг\w*)?\s*(?P<p>.*)$"),
    ("them", rf"^(?P<p>.+?)\s+(?:вернул{_G}|отдал{_G})\s*(?:мне\s*)?(?:долг\w*)?\s*(?:мне)?$"),
]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" ,.!;:—-")


def _take_amount(text: str) -> tuple[str, float | None, str | None, float | None]:
    """Cut the single number (with its currency) out of the phrase."""
    cleaned, code, rate, ok = extract_currency(text)
    numbers = list(_NUMBER.finditer(cleaned))
    if not ok or len(numbers) != 1:
        return cleaned, None, None, None
    m = numbers[0]
    rest = cleaned[:m.start()] + " " + cleaned[m.end():]
    return rest, float(m.group().replace(",", ".")), None if code == "GEL" else code, rate


def parse_debt(text: str, today: date) -> dict | None:
    """«дал в долг Гиоргию 100 до пятницы» -> {direction, person, amount, currency, rate, due, moved}."""
    text = _clean(text)
    due = None
    m = re.search(r"(?<!\w)(?:вернуть\s+|отдать\s+|верн[её]т\s+|отдаст\s+)?(?:до|к)\s+.+$", text, re.IGNORECASE)
    if m:
        due, rest = find_date(m.group(), today)
        if due:
            rest = re.sub(r"(?<!\w)(?:вернуть|отдать|верн[её]т|отдаст)(?!\w)", "", rest, flags=re.IGNORECASE)
            text = _clean(text[:m.start()] + " " + rest)
    rest, amount, code, rate = _take_amount(text)
    if amount is None or amount <= 0:
        return None
    rest = _clean(rest)
    for direction, moved, pattern in _PATTERNS:
        m = re.match(pattern, rest, re.IGNORECASE)
        if m:
            person = _clean(re.sub(rf"(?<!\w)(?:{_DEBTWORD}|мне)(?!\w)", "", m.group("p"), flags=re.IGNORECASE))
            if (not person or len(person) > 40 or any(ch.isdigit() for ch in person)
                    or person.split()[0].lower().endswith(("ть", "ти"))):  # «я должен оплатить…»
                return None
            return {"direction": direction, "person": person[0].upper() + person[1:], "amount": amount,
                    "currency": code, "rate": rate, "due": due, "moved": moved}
    return None


def _same_person(a: str, b: str) -> bool:
    """«Гиоргию» is «Гиоргий»: compare the words without their endings."""
    def stems(name: str) -> list[str]:
        return [w[:max(3, len(w) - 2)] for w in name.lower().split()]
    return any(x.startswith(y) or y.startswith(x) for x in stems(a) for y in stems(b))


def match_repayment(text: str, debts: list[dict]) -> tuple[dict, float] | None:
    """(debt, amount) when the phrase returns an open debt; otherwise it is an ordinary record."""
    rest, amount, _, _ = _take_amount(_clean(text))
    rest = _clean(rest)
    for direction, pattern in _REPAY:
        m = re.match(pattern, rest, re.IGNORECASE)
        if not m:
            continue
        person = _clean(m.group("p"))
        found = [d for d in debts if d["direction"] == direction and person and _same_person(person, d["person"])]
        if found:
            return found[0], min(amount or found[0]["remaining"], found[0]["remaining"])
    return None


async def view(db: Database, rates, default_tz: str, user_id: int, now: datetime | None = None) -> list[dict]:
    today = await today_of(db, default_tz, user_id, now)
    out = []
    for d in await db.list_debts(user_id):
        days = (date.fromisoformat(d["due_date"]) - today).days if d["due_date"] else None
        rate = d["rate"] or 1
        out.append({**d, "base_remaining": round(d["remaining"] * rate, 2), "days_left": days,
                    "when": "" if days is None else when_text(days)})
    return out


async def due_reminders(db: Database, default_tz: str, now: datetime | None = None,
                        hour: int = 10) -> list[tuple[int, str, dict]]:
    """On the due date and for a week after it, once a day."""
    now = now or datetime.now(timezone.utc)
    out = []
    for user_id in await db.debt_users():
        local = now.astimezone(await user_tz(db, default_tz, user_id))
        if local.hour < hour:
            continue
        day = local.date().isoformat()
        for d in await db.list_debts(user_id):
            if d["due_date"] and -7 <= (date.fromisoformat(d["due_date"]) - local.date()).days <= 0 \
                    and d["last_reminded"] != day:
                out.append((user_id, day, d))
    return out
