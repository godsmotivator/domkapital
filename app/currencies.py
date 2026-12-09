"""Currencies: recognising «5 usd», «$5», «100 евро», «по курсу 2.7» in free text."""
from __future__ import annotations

import re

SYMBOLS = {"GEL": "₾", "USD": "$", "EUR": "€", "GBP": "£", "RUB": "₽", "TRY": "₺", "UAH": "₴",
           "KZT": "₸", "AMD": "֏", "AZN": "₼",
           "BTC": "₿", "ETH": "Ξ", "USDT": "USDT", "USDC": "USDC", "TON": "TON", "SOL": "SOL", "BNB": "BNB",
           "XRP": "XRP", "LTC": "Ł", "DOGE": "DOGE"}
CRYPTO = {"BTC": "bitcoin", "ETH": "ethereum", "USDT": "tether", "USDC": "usd-coin", "TON": "the-open-network",
          "SOL": "solana", "BNB": "binancecoin", "XRP": "ripple", "LTC": "litecoin", "DOGE": "dogecoin"}
SYMBOL_TO_CODE = {v: k for k, v in SYMBOLS.items()}
BASE_BY_SYMBOL = {"₾": "GEL", "$": "USD", "€": "EUR", "₽": "RUB", "£": "GBP"}

# code -> (symbol, words). Words are matched only right after a number.
_TOKENS = {
    "GEL": ("₾", r"gel|лари|лар\w*|лап|ла"),
    "USD": (r"\$", r"usd|доллар\w*|бакс\w*"),
    "EUR": ("€", r"eur|евро"),
    "GBP": ("£", r"gbp|фунт\w*"),
    "RUB": ("₽", r"rub|руб\w*|р"),
    "TRY": ("₺", r"try|лир\w*"),
    "UAH": ("₴", r"uah|грн|гривн\w*"),
    "KZT": ("₸", r"kzt|тенге"),
    "AMD": ("֏", r"amd|драм\w*"),
    "AZN": ("₼", r"azn|манат\w*"),
    "BTC": ("₿", r"btc|биткоин\w*|биткойн\w*|битк\w*"),
    "ETH": ("Ξ", r"eth|эфир\w*|эфириум\w*"),
    "USDT": ("USDT", r"usdt|тезер\w*"),
    "USDC": ("USDC", r"usdc"),
    "TON": ("TON", r"ton|тонкоин\w*"),
    "SOL": ("SOL", r"sol|солан\w*"),
    "BNB": ("BNB", r"bnb"),
    "XRP": ("XRP", r"xrp|рипл\w*"),
    "LTC": ("Ł", r"ltc|лайткоин\w*"),
    "DOGE": ("DOGE", r"doge|догикоин\w*|доге"),
}
NUM = r"\d+(?:[.,]\d+)?"

_COMPILED: dict[str, list[re.Pattern]] = {}
for _code, (_sym, _words) in _TOKENS.items():
    _COMPILED[_code] = [
        re.compile(rf"{_sym}\s*(?P<n>{NUM})", re.IGNORECASE),                        # $5
        re.compile(rf"(?P<n>{NUM})\s*{_sym}", re.IGNORECASE),                        # 5$
        re.compile(rf"(?P<n>{NUM})\s*(?:{_words})(?![\w])", re.IGNORECASE),          # 5 usd, 5 долларов
    ]

_RATE_PATTERNS = [
    re.compile(rf"\s*(?:по\s+курсу|по\s+курс\w*|курс\w*|@)\s*:?\s*(?P<r>{NUM})(?![\d])", re.IGNORECASE),
    re.compile(rf"\s*по\s+(?P<r>{NUM})(?![\d])", re.IGNORECASE),
]


def to_float(raw: str) -> float:
    return float(raw.replace(" ", "").replace(" ", "").replace(",", "."))


def extract_currency(part: str) -> tuple[str, str | None, float | None, bool]:
    """Strip currency marks and «по курсу N» out of `part`.

    Returns (cleaned_part, currency_code | None, rate | None, ok). `ok` is False when the text
    mentions several different currencies, which is too ambiguous for the local parser.
    """
    found: list[str] = []

    def keep_number(code: str):
        def repl(m: re.Match) -> str:
            found.append(code)
            return m.group("n")
        return repl

    for code, patterns in _COMPILED.items():
        for rx in patterns:
            part = rx.sub(keep_number(code), part)
    codes = set(found)
    if len(codes) > 1:
        return part, None, None, False
    if not codes:
        return part, None, None, True
    rate = None
    for rx in _RATE_PATTERNS:
        m = rx.search(part)
        if m:
            rate = to_float(m.group("r"))
            part = (part[:m.start()] + part[m.end():]).strip()
            break
    if rate is not None and rate <= 0:
        return part, None, None, False
    return part.strip(), next(iter(codes)), rate, True
