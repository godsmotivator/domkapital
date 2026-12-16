"""The shopping list: recognising «купить молоко, хлеб» in a chat message."""
from __future__ import annotations

import re

from .categories import categorize

MAX_NAME, MAX_ITEMS = 80, 100
_SHOW = re.compile(r"^(?:покажи )?(?:список(?: покупок)?|покупки|что купить)[\s.?!]*$", re.IGNORECASE)
# a bare «список, …» too, as it is said aloud; «список оплат» and «список долгов» are other lists
_EXPLICIT = re.compile(r"^(?:добавь |запиши )?(?:в список(?: покупок)?|в покупки|список(?: покупок)?)\s*[:\-—,.]?\s+"
                       r"(?!оплат|долг|дат|дел\b|команд|категор|привыч|расход|трат|доход)(?P<rest>.+)$",
                       re.IGNORECASE | re.DOTALL)
_BUY = re.compile(r"^(?:надо |нужно )?купить\s*[:\-—]?\s+(?P<rest>.+)$", re.IGNORECASE | re.DOTALL)


# «30 шт», «3 кг», «кг 5», «3,2%»: how much of a thing, not what it costs
_UNIT = r"(?:шт|штук[аи]?|кг|кило(?:грамм\w*)?|гр?|грамм\w*|л|литр\w*|мл|пач\w*|уп|упак\w*|бут\w*|банк[аи]|пуч\w*|десят\w*|буханк\w*)"
_QUANTITY = re.compile(rf"\d+(?:[.,]\d+)?\s*(?:%|{_UNIT}(?![а-яёa-z]))|(?<![а-яёa-z]){_UNIT}\.?\s*\d+(?:[.,]\d+)?(?!\d)",
                       re.IGNORECASE)
_MONEY = re.compile(r"\d|^\+|[₾$€₽£#]|(?<![а-яё])(?:лари|рубл|доллар|евро|купил|потратил|заплатил|оплатил|отдал|получил|"
                    r"зарплат|долг|занял|верн)", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-–—•*·]+|\d{1,2}[.)](?!\d))\s*")
_HEADER = re.compile(r"^(?:(?:надо |нужно )?купить|в список(?: покупок)?|список(?: покупок)?|покупки)\s*:?\s*$", re.IGNORECASE)


def split_items(text: str) -> list[str]:
    """«молоко, хлеб и яйца» or one thing per line -> names. A comma between digits is a decimal one."""
    lines = [_BULLET.sub("", line) for line in text.split("\n")]
    lines = [line for line in lines if line.strip() and not _HEADER.match(line.strip())]
    parts = [p for line in lines for p in re.split(r";|(?<!\d),|,(?!\d)", line)]
    if len(lines) == 1 and parts:  # in a column «красный и зеленый» is one line, one thing
        parts[-1:] = re.split(r"\s+и\s+", parts[-1])
    names = (" ".join(p.split()).strip(" .!")[:MAX_NAME] for p in parts)
    return [n for n in names if n]


def looks_like_list(text: str) -> list[str] | None:
    """A column or a comma-separated row of things with no prices in it: that is a shopping list."""
    names = split_items(text)
    in_column = sum(bool(line.strip()) for line in text.split("\n")) > 1
    if len(names) < (2 if in_column else 3) or any(len(n.split()) > 10 for n in names):
        return None
    priced = sum(bool(_MONEY.search(_QUANTITY.sub(" ", n))) for n in names)
    return None if priced else names


_GOODS = ("Продукты", "Дом и быт", "Красота и уход")
_VERB = re.compile(r"(?:[аиеуя]л[аи]?|[аиеуя]ть)(?:ся|сь)?(?![а-яё])", re.IGNORECASE)


def goods(text: str) -> list[str] | None:
    """«зелень, томатная паста»: two or more things one buys in a shop, no prices and nothing being told."""
    names = split_items(text)
    if len(names) < 2 or "?" in text or _VERB.search(text):
        return None
    if any(len(n.split()) > 4 or _MONEY.search(_QUANTITY.sub(" ", n)) or categorize(n) not in _GOODS for n in names):
        return None
    return names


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
    return looks_like_list(text) or goods(text)
