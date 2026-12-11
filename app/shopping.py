"""The shopping list: recognising «купить молоко, хлеб» in a chat message."""
from __future__ import annotations

import re

MAX_NAME, MAX_ITEMS = 80, 100
_SHOW = re.compile(r"^(?:покажи )?(?:список(?: покупок)?|покупки|что купить)[\s.?!]*$", re.IGNORECASE)
_EXPLICIT = re.compile(r"^(?:добавь |запиши )?(?:в список(?: покупок)?|в покупки|список покупок)\s*[:\-—,]?\s+(?P<rest>.+)$",
                       re.IGNORECASE | re.DOTALL)
_BUY = re.compile(r"^(?:надо |нужно )?купить\s*[:\-—]?\s+(?P<rest>.+)$", re.IGNORECASE | re.DOTALL)


def split_items(text: str) -> list[str]:
    """«молоко, хлеб и яйца» -> three items."""
    parts = re.split(r"[,;\n]+|\s+и\s+", text)
    names = (" ".join(p.split()).strip(" .!")[:MAX_NAME] for p in parts)
    return [n for n in names if n]


def parse(text: str) -> list[str] | None:
    """Items to add, [] to show the list, None when the message is about something else."""
    text = text.strip()
    if _SHOW.match(text):
        return []
    found = _EXPLICIT.match(text)
    if found:
        return split_items(found["rest"]) or None
    found = _BUY.match(text)
    # «купить молоко 5» may well be an expense or a plan with a price: leave numbers alone
    if found and not any(c.isdigit() for c in found["rest"]):
        return split_items(found["rest"]) or None
    return None
