"""Exchange rates: official National Bank of Georgia rates for GEL, open.er-api.com otherwise."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .currencies import CRYPTO, SYMBOLS

import httpx

log = logging.getLogger(__name__)
NBG_URL = "https://nbg.gov.ge/gw/api/ct/monetarypolicy/currencies/en/json"
COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
ER_URL = "https://open.er-api.com/v6/latest/{base}"


class RateService:
    """`get(code)` -> (base per 1 unit of `code`, source label) or None. Cached for `ttl` seconds."""

    def __init__(self, base: str = "GEL", ttl: int = 3600, client_factory=None) -> None:
        self.base = base
        self.ttl = ttl
        self._cache: dict[str, tuple[float, float, str]] = {}
        self._client_factory = client_factory or (lambda: httpx.AsyncClient(timeout=10))
        self._board: tuple[float, list[dict]] | None = None

    async def get(self, code: str) -> tuple[float, str] | None:
        code = code.upper()
        if code == self.base:
            return 1.0, "базовая валюта"
        hit = self._cache.get(code)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1], hit[2]
        result = None
        try:
            async with self._client_factory() as client:
                if code in CRYPTO:
                    result = await self._crypto(client, code)
                elif self.base == "GEL":
                    result = await self._nbg(client, code)
                if result is None:
                    result = await self._er(client, code)
        except Exception as e:  # network down, bad JSON, ...
            log.warning("rate lookup failed for %s: %s", code, e)
        if result is None:
            return (hit[1], hit[2] + " (устарел)") if hit else None
        self._cache[code] = (time.time(), *result)
        return result

    async def board(self, ttl: int = 600) -> list[dict]:
        """Every known currency at once for the «Курс» page: [{code, value (base per unit), change, source}].
        One request per source; `change` is the 24 hour move in percent, known for crypto only."""
        if self._board and time.time() - self._board[0] < ttl:
            return self._board[1]
        fiat = [c for c in SYMBOLS if c not in CRYPTO and c != self.base]
        found: dict[str, tuple[float, str, float | None]] = {}
        try:
            async with self._client_factory() as client:
                if self.base == "GEL":
                    r = await client.get(NBG_URL)
                    if r.status_code == 200:
                        for day in r.json():
                            for c in day.get("currencies", []):
                                if c.get("code") in fiat and c.get("rate"):
                                    found[c["code"]] = (float(c["rate"]) / float(c.get("quantity") or 1), "курс НБГ", None)
                if any(c not in found for c in fiat):
                    r = await client.get(ER_URL.format(base=self.base))
                    per_base = r.json().get("rates", {}) if r.status_code == 200 else {}
                    for code in fiat:
                        if code not in found and per_base.get(code):
                            found[code] = (1.0 / float(per_base[code]), "рыночный курс", None)
        except Exception as e:
            log.warning("currency board failed: %s", e)
        try:
            usd = (found.get("USD") or await self.get("USD") or (None,))[0] if self.base != "USD" else 1.0
            if usd:
                async with self._client_factory() as client:
                    r = await client.get(COINGECKO_URL, params={"ids": ",".join(CRYPTO.values()),
                                                                "vs_currencies": "usd", "include_24hr_change": "true"})
                    data = r.json() if r.status_code == 200 else {}
                for code, name in CRYPTO.items():
                    price = data.get(name, {}).get("usd")
                    if price:
                        change = data[name].get("usd_24h_change")
                        found[code] = (float(price) * usd, "курс CoinGecko",
                                       None if change is None else round(float(change), 2))
        except Exception as e:
            log.warning("crypto board failed: %s", e)
        now = time.time()
        old = {row["code"]: row for row in self._board[1]} if self._board else {}
        rows = []
        for code in SYMBOLS:
            if code in found:
                value, source, change = found[code]
                self._cache[code] = (now, value, source)  # the piggy bank shows the same price
                rows.append({"code": code, "value": value, "source": source, "change": change})
            elif code in old:
                rows.append(old[code])
        if rows:
            # after a partial failure try again in a minute rather than keeping the gaps for ten
            complete = len(found) >= len(SYMBOLS) - 1
            self._board = (now if complete else now - ttl + 60, rows)
        return rows

    async def _nbg(self, client, code: str) -> tuple[float, str] | None:
        r = await client.get(NBG_URL, params={"currencies": code})
        if r.status_code != 200:
            return None
        for day in r.json():
            for c in day.get("currencies", []):
                if c.get("code") == code and c.get("rate"):
                    return float(c["rate"]) / float(c.get("quantity") or 1), "курс НБГ"
        return None

    async def _crypto(self, client, code: str) -> tuple[float, str] | None:
        """Price in USD from CoinGecko, converted to the base currency through the USD rate."""
        r = await client.get(COINGECKO_URL, params={"ids": CRYPTO[code], "vs_currencies": "usd"})
        if r.status_code != 200:
            return None
        usd = r.json().get(CRYPTO[code], {}).get("usd")
        base_per_usd = await self.get("USD")
        if not usd or base_per_usd is None:
            return None
        return float(usd) * base_per_usd[0], "курс CoinGecko"

    async def _er(self, client, code: str) -> tuple[float, str] | None:
        r = await client.get(ER_URL.format(base=self.base))
        if r.status_code != 200:
            return None
        per_base = r.json().get("rates", {}).get(code)
        return (1.0 / float(per_base), "рыночный курс") if per_base else None


@dataclass(frozen=True)
class Converted:
    amount: float                 # in the base currency, what statistics use
    currency: str | None          # ISO code of the original, None = base currency
    orig_amount: float | None
    rate: float | None
    source: str                   # «ваш курс», «курс НБГ», ...


async def convert(e, rates: "RateService | None") -> Converted | None:
    """Turn a parsed record into base-currency money. None = the rate could not be found."""
    if not e.currency:
        return Converted(e.amount, None, None, None, "")
    if e.rate:
        rate, source = e.rate, "ваш курс"
    else:
        found = await rates.get(e.currency) if rates else None
        if found is None:
            return None
        rate, source = found
    return Converted(round(e.amount * rate, 2), e.currency, e.amount, rate, source)


async def valuate(holdings, rates: "RateService | None") -> list[dict]:
    """Add today's price to piggy holdings: value now and profit/loss against what was paid."""
    out = []
    for code, qty, cost in holdings:
        if code is None:
            out.append({"code": "GEL", "symbol": SYMBOLS["GEL"], "qty": qty, "cost": cost, "rate": 1.0,
                        "value": qty, "pnl": 0.0, "source": "", "crypto": False})
            continue
        found = await rates.get(code) if rates else None
        rate, source = found if found else (None, "курс недоступен")
        value = qty * rate if rate else None
        out.append({"code": code, "symbol": SYMBOLS.get(code, code), "qty": qty, "cost": cost, "rate": rate,
                    "value": value, "pnl": (value - cost) if value is not None else None, "source": source,
                    "crypto": code in CRYPTO})
    return sorted(out, key=lambda h: -(h["value"] if h["value"] is not None else h["cost"]))
