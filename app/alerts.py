"""Rate alerts: «напиши, когда SOL будет выше 200». Each one fires once."""
from __future__ import annotations

import re

from .currencies import CRYPTO, SYMBOLS, extract_currency

MAX_ALERTS = 20
_TRIGGER = re.compile(r"напиши|сообщи|сигнал|уведоми|предупреди|дай знать|когда|если", re.IGNORECASE)
_DIRECTION = re.compile(r"(?P<above>выше|больше|дороже|подним\w+ (?:до|выше)|вырастет (?:до|выше))|"
                        r"(?P<below>ниже|меньше|дешевле|упад[её]т(?: (?:до|ниже))?|опустится(?: (?:до|ниже))?)", re.IGNORECASE)
_PRICE = re.compile(r"(?P<n>\d[\d ]*(?:[.,]\d+)?)\s*(?P<k>тыс\w*|к(?![а-я]))?\s*(?P<q>\$|₾|€|доллар\w*|бакс\w*|usd|лари|gel|евро|eur)?",
                    re.IGNORECASE)


def _code(word: str) -> str | None:
    _, code, _, ok = extract_currency("1 " + word)
    return code if ok else None


def parse(text: str, base: str = "GEL") -> tuple[str, str, float, str] | None:
    """(code, «above»|«below», price, currency of the price), or None when it is not an alert."""
    if not _TRIGGER.search(text):
        return None
    way = _DIRECTION.search(text)
    if not way:
        return None
    code = next((c for c in map(_code, re.findall(r"[A-Za-zА-Яа-яЁё]+", text[:way.start()])) if c), None)
    price = _PRICE.search(text, way.end())
    if not code or not price:
        return None
    value = float(price["n"].replace(" ", "").replace(",", ".")) * (1000 if price["k"] else 1)
    q = (price["q"] or "").lower()
    quote = ("USD" if q.startswith(("$", "дол", "бакс", "usd")) else "EUR" if q.startswith(("€", "евро", "eur"))
             else base if q else "USD" if code in CRYPTO else base)
    if value <= 0 or quote == code:
        return None
    return code, "above" if way["above"] else "below", value, quote


async def prices(rates, base: str = "GEL") -> dict[str, float]:
    """Base currency per 1 unit of everything we know."""
    found = {r["code"]: r["value"] for r in await rates.board()} if rates else {}
    found[base] = 1.0
    return found


def price_in(found: dict[str, float], code: str, quote: str) -> float | None:
    return found[code] / found[quote] if found.get(code) and found.get(quote) else None


def number(v: float) -> str:
    text = f"{v:,.2f}" if abs(v) >= 1 else f"{v:.6g}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(",", " ")


def label(code: str, quote: str, direction: str, price: float) -> str:
    return f"{code} {'выше' if direction == 'above' else 'ниже'} {number(price)} {SYMBOLS.get(quote, quote)}"


def reached(direction: str, now: float, price: float) -> bool:
    return now >= price if direction == "above" else now <= price


async def due(db, rates, base: str = "GEL") -> list[tuple[int, int, str]]:
    """(account, alert id, message) for every alert whose price has been reached."""
    waiting = await db.all_alerts()
    if not waiting:
        return []
    found = await prices(rates, base)
    out = []
    for a in waiting:
        now = price_in(found, a["code"], a["quote"])
        if now is not None and reached(a["direction"], now, a["price"]):
            out.append((a["user_id"], a["id"], f"🔔 {label(a['code'], a['quote'], a['direction'], a['price'])}: сейчас "
                                               f"{number(now)} {SYMBOLS.get(a['quote'], a['quote'])}."))
    return out
