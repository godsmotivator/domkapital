"""Currencies: recognising «5 usd», «$5», «100 евро», «по курсу 2.7» in free text."""
from __future__ import annotations

import re

SYMBOLS = {"GEL": "₾", "USD": "$", "EUR": "€", "CNY": "¥", "UZS": "сўм", "RUB": "₽", "TRY": "₺", "UAH": "₴",
           "KZT": "₸", "AMD": "֏", "AZN": "₼", "GBP": "£",
           "BTC": "₿", "ETH": "Ξ", "USDT": "USDT", "USDC": "USDC", "TON": "TON", "SOL": "SOL", "BNB": "BNB",
           "XRP": "XRP", "LTC": "Ł", "DOGE": "DOGE"}
CRYPTO = {"BTC": "bitcoin", "ETH": "ethereum", "USDT": "tether", "USDC": "usd-coin", "TON": "the-open-network",
          "SOL": "solana", "BNB": "binancecoin", "XRP": "ripple", "LTC": "litecoin", "DOGE": "dogecoin"}
NAMES = {"GEL": "Грузинский лари", "USD": "Доллар США", "EUR": "Евро", "GBP": "Фунт стерлингов", "CNY": "Китайский юань",
         "RUB": "Российский рубль", "TRY": "Турецкая лира", "UAH": "Украинская гривна", "KZT": "Казахстанский тенге",
         "AMD": "Армянский драм", "AZN": "Азербайджанский манат", "UZS": "Узбекский сум", "BTC": "Bitcoin", "ETH": "Ethereum",
         "USDT": "Tether", "USDC": "USD Coin", "TON": "Toncoin", "SOL": "Solana", "BNB": "BNB", "XRP": "XRP",
         "LTC": "Litecoin", "DOGE": "Dogecoin"}
SYMBOL_TO_CODE = {v: k for k, v in SYMBOLS.items()}
BASE_BY_SYMBOL = {"₾": "GEL", "$": "USD", "€": "EUR", "₽": "RUB", "£": "GBP", "¥": "CNY"}

# code -> (symbol, words). Words are matched only right after a number.
_TOKENS = {
    "GEL": ("₾", r"gel|лари|лар\w*|лап|ла"),
    "USD": (r"\$", r"usd|доллар\w*|бакс\w*"),
    "EUR": ("€", r"eur|евро"),
    "GBP": ("£", r"gbp|фунт\w*"),
    "CNY": ("¥", r"cny|rmb|юан\w*|yuan"),
    "RUB": ("₽", r"rub|руб\w*|р"),
    "TRY": ("₺", r"try|лир\w*"),
    "UAH": ("₴", r"uah|грн|гривн\w*"),
    "KZT": ("₸", r"kzt|тенге"),
    "AMD": ("֏", r"amd|драм\w*"),
    "AZN": ("₼", r"azn|манат\w*"),
    "UZS": ("сўм", r"uzs|сўм|сум(?:ов|а|ы)?"),  # «сумма», «сумка» stay words: (?!\w) follows
    "BTC": ("₿", r"btc|бит[кг]о?[ий]н\w*|битк\w*|биток|биткаин\w*|биткой"),
    "ETH": ("Ξ", r"eth|эфир\w*|эфириум\w*|этериум\w*|ефириум\w*"),
    "USDT": ("USDT", r"usdt|тезер\w*|тезар\w*|теза[ео]р\w*|юсдт"),
    "USDC": ("USDC", r"usdc|юсдс"),
    "TON": ("TON", r"ton|тон\s?коин\w*|тонкойн\w*"),
    "SOL": ("SOL", r"sol|[сc][оа]ла+н\w*|солон[ау]"),
    "BNB": ("BNB", r"bnb|бнб"),
    "XRP": ("XRP", r"xrp|рипп?л\w*"),
    "LTC": ("Ł", r"ltc|лайт\s?ко[ий]н\w*"),
    "DOGE": ("DOGE", r"doge|дог[еи]\s?ко[ий]н\w*|додж\s?ко[ий]н\w*|доге"),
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


def crypto_named(word: str) -> str | None:
    """«салана» -> SOL: the whole text is nothing but the name of a coin."""
    cleaned, code, _, ok = extract_currency("1 " + word.strip(" .,!?"))
    return code if ok and code in CRYPTO and cleaned.strip() == "1" else None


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
