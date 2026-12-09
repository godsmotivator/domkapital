"""Local parser for simple phrases like «кофе 8» or «такси 12 и продукты 64».

Also understands income («+5000 зарплата», «зарплата 5000») and a day prefix
(«вчера кофе 8»). Returns None when the phrase is not simple enough, so the caller
can fall back to the LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .categories import INCOME, categorize

_SPLIT = re.compile(r"\s*(?:(?<!\d),|,(?!\d)|;|\n|\s+и\s+|\s+\+\s+)\s*", re.IGNORECASE)
_NUM = r"\d+(?:[.,]\d{1,2})?"
_CUR = r"(?:\s*(?:р|руб|рублей|₽|\$|€|usd|eur))?\.?"
# "кофе 8", "кофе 8.5 руб", "8 кофе", "кофе 1 200"
_PART = re.compile(
    rf"^(?:(?P<t1>[^\d]+?)\s+(?P<a1>\d+(?:[  ]\d{{3}})*(?:[.,]\d{{1,2}})?)|(?P<a2>{_NUM})\s+(?P<t2>[^\d]+?))"
    rf"{_CUR}$",
    re.IGNORECASE,
)
_PAIRS = re.compile(rf"([^\d]+?)\s+({_NUM})(?:\s*(?:р|руб|рублей|₽))?\.?(?:\s+|$)", re.IGNORECASE)
_BARE_PLUS = re.compile(rf"^\+\s*(?P<a>{_NUM}){_CUR}$", re.IGNORECASE)
_DAY = re.compile(r"^(сегодня|вчера|позавчера)\s+", re.IGNORECASE)
_DAYS = {"сегодня": 0, "вчера": 1, "позавчера": 2}
_INCOME_STEMS = ("зарплат", "аванс", "доход", "получил", "пришл", "премия", "премию", "вернули", "кэшбэк", "кешбэк")


@dataclass(frozen=True)
class Expense:
    amount: float
    description: str
    category: str
    kind: str = "expense"  # "expense" | "income"
    days_ago: int = 0


def _to_amount(raw: str) -> float:
    return float(raw.replace(" ", "").replace(" ", "").replace(",", ".").lstrip("+"))


def _is_income_text(desc: str) -> bool:
    return any(w.startswith(_INCOME_STEMS) for w in desc.lower().split())


def _make(desc: str, raw_amount: str, plus: bool, days_ago: int) -> Expense | None:
    desc = desc.strip(" -—:").lower()
    amount = _to_amount(raw_amount)
    if not desc or amount <= 0:
        return None
    if plus or _is_income_text(desc):
        return Expense(amount, desc, INCOME, "income", days_ago)
    return Expense(amount, desc, categorize(desc), "expense", days_ago)


def parse_simple(text: str) -> list[Expense] | None:
    text = text.strip()
    if not text or text.startswith("/"):
        return None
    base_days = 0
    m = _DAY.match(text)
    if m:  # «вчера кофе 8 и такси 5» — the day applies to the whole phrase
        base_days = _DAYS[m.group(1).lower()]
        text = text[m.end():]
    result: list[Expense] = []
    for part in _SPLIT.split(text):
        part = part.strip()
        if not part:
            continue
        days_ago = base_days
        dm = _DAY.match(part)  # «кофе 8 и вчера такси 5» — a day for a single item
        if dm:
            days_ago = _DAYS[dm.group(1).lower()]
            part = part[dm.end():]
        bp = _BARE_PLUS.match(part)
        if bp:
            result.append(Expense(_to_amount(bp.group("a")), "доход", INCOME, "income", days_ago))
            continue
        plus = part.startswith("+")
        if plus:
            part = part[1:].strip()
        m = _PART.match(part)
        if not m:
            # «такси 12 продукты 64» — несколько пар «слово сумма» без разделителя
            pairs = _PAIRS.findall(part)
            if len(pairs) > 1 and _PAIRS.sub("", part).strip() == "":
                for desc, raw in pairs:
                    e = _make(desc, raw, plus, days_ago)
                    if e is None:
                        return None
                    result.append(e)
                continue
            return None
        e = _make(m.group("t1") or m.group("t2"), m.group("a1") or m.group("a2"), plus, days_ago)
        if e is None:
            return None
        result.append(e)
    return result or None
