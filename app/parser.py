"""Local parser for simple phrases like «кофе 8» or «такси 12 и продукты 64».

Returns None when the phrase is not simple enough, so the caller can fall back to the LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .categories import categorize

_SPLIT = re.compile(r"\s*(?:(?<!\d),|,(?!\d)|;|\n|\s+и\s+|\s+\+\s+)\s*", re.IGNORECASE)
_NUM = r"\d+(?:[.,]\d{1,2})?"
# "кофе 8", "кофе 8.5 руб", "8 кофе", "кофе 1 200"
_PART = re.compile(
    rf"^(?:(?P<t1>[^\d]+?)\s+(?P<a1>\d+(?:[  ]\d{{3}})*(?:[.,]\d{{1,2}})?)|(?P<a2>{_NUM})\s+(?P<t2>[^\d]+?))"
    rf"\s*(?:р|руб|рублей|₽|\$|€|usd|eur)?\.?$",
    re.IGNORECASE,
)


_PAIRS = re.compile(rf"([^\d]+?)\s+({_NUM})(?:\s*(?:р|руб|рублей|₽))?\.?(?:\s+|$)", re.IGNORECASE)


@dataclass(frozen=True)
class Expense:
    amount: float
    description: str
    category: str


def _to_amount(raw: str) -> float:
    return float(raw.replace(" ", "").replace(" ", "").replace(",", "."))


def parse_simple(text: str) -> list[Expense] | None:
    text = text.strip()
    if not text or text.startswith("/"):
        return None
    result: list[Expense] = []
    for part in _SPLIT.split(text):
        part = part.strip()
        if not part:
            continue
        m = _PART.match(part)
        if not m:
            # «такси 12 продукты 64» — несколько пар «слово сумма» без разделителя
            pairs = _PAIRS.findall(part)
            if len(pairs) > 1 and _PAIRS.sub("", part).strip() == "":
                for desc, raw in pairs:
                    desc = desc.strip(" -—:")
                    if not desc:
                        return None
                    result.append(Expense(_to_amount(raw), desc.lower(), categorize(desc)))
                continue
            return None
        desc = (m.group("t1") or m.group("t2")).strip(" -—:")
        amount = _to_amount(m.group("a1") or m.group("a2"))
        if not desc or amount <= 0:
            return None
        result.append(Expense(amount, desc.lower(), categorize(desc)))
    return result or None
