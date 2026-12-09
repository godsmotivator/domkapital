"""Exchange rates: official National Bank of Georgia rates for GEL, open.er-api.com otherwise."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)
NBG_URL = "https://nbg.gov.ge/gw/api/ct/monetarypolicy/currencies/en/json"
ER_URL = "https://open.er-api.com/v6/latest/{base}"


class RateService:
    """`get(code)` -> (base per 1 unit of `code`, source label) or None. Cached for `ttl` seconds."""

    def __init__(self, base: str = "GEL", ttl: int = 3600, client_factory=None) -> None:
        self.base = base
        self.ttl = ttl
        self._cache: dict[str, tuple[float, float, str]] = {}
        self._client_factory = client_factory or (lambda: httpx.AsyncClient(timeout=10))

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
                if self.base == "GEL":
                    result = await self._nbg(client, code)
                if result is None:
                    result = await self._er(client, code)
        except Exception as e:  # network down, bad JSON, ...
            log.warning("rate lookup failed for %s: %s", code, e)
        if result is None:
            return (hit[1], hit[2] + " (устарел)") if hit else None
        self._cache[code] = (time.time(), *result)
        return result

    async def _nbg(self, client, code: str) -> tuple[float, str] | None:
        r = await client.get(NBG_URL, params={"currencies": code})
        if r.status_code != 200:
            return None
        for day in r.json():
            for c in day.get("currencies", []):
                if c.get("code") == code and c.get("rate"):
                    return float(c["rate"]) / float(c.get("quantity") or 1), "курс НБГ"
        return None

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
