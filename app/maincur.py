"""The main currency of an account: what sums are shown in and what a number without a currency means.

The ledger itself stays in lari, so changing the main currency never rewrites a record.
"""
import re
from dataclasses import dataclass, replace

LARI = re.compile(r"лари|(?<![а-яё])лар(?![а-яё])|₾|\bgel\b", re.IGNORECASE)
# offered as main: money people live on, not coins
CHOICES = ("GEL", "USD", "EUR", "CNY", "UZS", "RUB", "TRY", "UAH", "KZT", "AMD", "AZN", "GBP")


@dataclass(frozen=True)
class View:
    code: str = "GEL"
    symbol: str = "₾"
    rate: float = 1.0        # lari per one unit
    source: str = ""
    broken: str = ""         # the chosen currency whose rate is unknown right now (sums are shown in lari then)

    def show(self, lari: float) -> float:
        return lari if self.code == "GEL" else round(lari / self.rate, 2)

    def lari(self, value: float) -> float:
        return value if self.code == "GEL" else round(value * self.rate, 2)

    def text(self, lari: float) -> str:
        s = f"{self.show(lari):,.2f}".replace(",", " ").rstrip("0").rstrip(".")
        return f"{s} {self.symbol}"


async def view(db, rates, user_id: int, base_symbol: str = "₾") -> View:
    from .currencies import SYMBOLS
    code = await db.main_currency(user_id)
    if code == "GEL":
        return View(symbol=base_symbol)
    found = await rates.get(code) if rates else None
    if not found:
        return View(symbol=base_symbol, broken=code)
    return View(code, SYMBOLS[code], found[0], found[1])


def apply(items: list, code: str, text: str) -> list:
    """An item with no currency named is in the main currency, unless «лари» is said."""
    if code == "GEL" or LARI.search(text):
        return items
    return [e if e.currency else replace(e, currency=code) for e in items]
