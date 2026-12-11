"""Local parser for simple phrases like «кофе 8» or «такси 12 и продукты 64».

Also understands income («+5000 зарплата», «зарплата 5000») and a day prefix
(«вчера кофе 8»). Returns None when the phrase is not simple enough, so the caller
can fall back to the LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .categories import INCOME, SAVINGS, UNSAVINGS, categorize
from .currencies import extract_currency

_SPLIT = re.compile(r"\s*(?:(?<!\d),|,(?!\d)|;|\n|\s+и\s+|\s+\+\s+)\s*", re.IGNORECASE)
_NUM = r"\d+(?:[.,]\d{1,8})?"
_CURWORDS = r"(?:руб\w*|р|₽|\$|€|usd|eur|евро|долл\w*|лари|лар\w*|лап|ла|gel|₾)"
_CUR = rf"(?:\s*{_CURWORDS})?\.?"
# "кофе 8", "кофе 8.5 руб", "8 кофе", "кофе 1 200"
_PART = re.compile(
    rf"^(?:(?P<t1>[^\d]+?)\s+(?P<a1>\d+(?:[  ]\d{{3}})*(?:[.,]\d{{1,8}})?)|(?P<a2>{_NUM})\s+(?P<t2>[^\d]+?))"
    rf"{_CUR}$",
    re.IGNORECASE,
)
_PAIRS = re.compile(rf"([^\d]+?)\s+({_NUM})(?:\s*{_CURWORDS})?\.?(?:\s+|$)", re.IGNORECASE)
_BARE_PLUS = re.compile(rf"^\+\s*(?P<a>{_NUM}){_CUR}$", re.IGNORECASE)
_DAY = re.compile(r"^(сегодня|вчера|позавчера)\s+", re.IGNORECASE)
_DAYS = {"сегодня": 0, "вчера": 1, "позавчера": 2}
_INCOME_STEMS = ("зарплат", "заплата", "заплату", "заплаты", "заплате", "аванс", "доход", "получил", "пришл", "премия",
                 "премию", "вернули", "кэшбэк", "кешбэк", "кэшбек", "оклад", "получк", "стипенд", "пенси",
                 "подработк", "фриланс", "гонорар", "бонус", "дивиденд", "выигрыш")
_INCOME_EXACT = {"зп", "з/п"}


# --- numbers: «50 тысяч», «5к», «пятьдесят тысяч», «две тысячи пятьсот» -----------------
_UNITS = {"ноль": 0, "один": 1, "одна": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
          "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12,
          "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17,
          "восемнадцать": 18, "девятнадцать": 19, "полтора": 1.5, "полторы": 1.5}
_TENS = {"двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70,
         "восемьдесят": 80, "девяносто": 90}
_HUNDREDS = {"сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500, "шестьсот": 600,
             "семьсот": 700, "восемьсот": 800, "девятьсот": 900}
_WORD_VALUES = {**_UNITS, **_TENS, **_HUNDREDS}
_PUNCT = ".,;:!?"


def _scale_of(word: str) -> int | None:
    if word.startswith("тысяч"):
        return 1000
    if word.startswith("миллион"):
        return 1_000_000
    return None


def _num_str(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}"


def _rank(value: float) -> int:
    """Place of a number word: hundreds 3, tens 2, units 1. «Тринадцать» takes both tens and units."""
    if value >= 100:
        return 3
    if value >= 20:
        return 2
    return 1


def _words_to_digits(text: str) -> str:
    tokens = re.split(r"(\s+)", text)
    out: list[str] = []
    i = 0
    while i < len(tokens):
        word = tokens[i].lower().rstrip(_PUNCT)
        if tokens[i].strip() and (word in _WORD_VALUES or (_scale_of(word) and False)):
            total, current, last = 0.0, 0.0, i
            rank = 4  # words of one number go from hundreds down; «сорок два двадцать один» is two numbers
            j = i
            while j < len(tokens):
                w = tokens[j].lower().rstrip(_PUNCT)
                if tokens[j].strip() == "":
                    j += 1
                    continue
                if w in _WORD_VALUES:
                    value = _WORD_VALUES[w]
                    if _rank(value) >= rank:
                        break
                    rank = 1 if 10 <= value < 20 else _rank(value)
                    current += value
                elif _scale_of(w):
                    total += (current or 1) * _scale_of(w)
                    current = 0.0
                    rank = 4
                else:
                    break
                last = j
                j += 1
            trailing = tokens[last][len(tokens[last].rstrip(_PUNCT)):]
            out.append(_num_str(total + current) + trailing)
            i = last + 1
        else:
            out.append(tokens[i])
            i += 1
    return "".join(out)


_MULT = [
    (re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:миллион\w*|млн\b\.?)", re.IGNORECASE), 1_000_000),
    (re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:тысяч\w*|тыс\b\.?)", re.IGNORECASE), 1000),
    (re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)[кk]\b", re.IGNORECASE), 1000),
]


# --- fractions said aloud: «три с половиной», «3 запятая 5», «142 лари 21 тетри» ---------
_CHANGE = r"(?:тетри|копе\w+)"
_FRACTIONS = [
    (re.compile(r"(?<![\d.,])(\d+)\s+с\s+половиной", re.IGNORECASE), lambda m: f"{m[1]}.5"),
    (re.compile(r"(?<![\d.,])(\d+)\s+(?:запятая|точка)\s+(\d{1,2})(?!\d)", re.IGNORECASE), lambda m: f"{m[1]}.{m[2]}"),
    (re.compile(r"(?<![\d.,])(\d+)\s+цел\w+\s+(?:и\s+)?(\d)\s+десят\w+", re.IGNORECASE), lambda m: f"{m[1]}.{m[2]}"),
    (re.compile(rf"(?<![\d.,])(\d+)\s*(?:лари|лар\w*|₾)\s*(?:и\s+|,\s*)?(\d{{1,2}})\s*{_CHANGE}", re.IGNORECASE),
     lambda m: f"{m[1]}.{int(m[2]):02d} лари"),
    (re.compile(rf"(?<![\d.,])(\d{{1,2}})\s*{_CHANGE}", re.IGNORECASE), lambda m: f"{int(m[1]) / 100:.2f} лари"),
]
# in a voice message a second short number with nothing of its own is the fraction: «142, 21», «3 и 5»
_SPOKEN_FRACTION = re.compile(
    r"(?<![\d.,])(\d+)(?:\s*,\s*|\s+и\s+|\s+)(\d{1,2})"
    r"(?=\s*(?:$|[.!?;](?!\d)|,\s*[^\d\s]|(?:лари|лар(?![\wь])|доллар\w*|евро|руб\w*|₾|\$|€)(?!\w))|\s+и\s+[^\d\s])",
    re.IGNORECASE)


def _fractions(text: str) -> str:
    for rx, repl in _FRACTIONS:
        text = rx.sub(repl, text)
    return text


def normalize_speech(text: str) -> str:
    """A voice transcript with every sum written as one number."""
    return _SPOKEN_FRACTION.sub(lambda m: f"{m[1]}.{m[2]}", normalize_numbers(text))


def to_float_safe(raw: str) -> float:
    try:
        return float(raw.replace(" ", "").replace(",", "."))
    except ValueError:
        return 0.0


def normalize_numbers(text: str) -> str:
    text = _words_to_digits(text)
    for rx, mult in _MULT:
        text = rx.sub(lambda m: _num_str(float(m.group(1).replace(",", ".")) * mult), text)
    return _fractions(text)


# --- «потратил 500 на обед», «заплатил 300 за такси» ----------------------------------
_VERBS = {"потратил", "потратила", "купил", "купила", "заплатил", "заплатила", "оплатил", "оплатила",
          "отдал", "отдала", "истратил", "истратила", "взял", "взяла"}
_CONNECTORS = ("на ", "за ", "в ", "для ", "из ")
_LEAD_CONNECTORS = {"на", "за", "в", "для", "из"}
_MIDDLE = re.compile(rf"^(?P<pre>[^\d]*?)\s*(?P<a>{_NUM}){_CUR}\s+(?P<post>[^\d]+)$", re.IGNORECASE)


def _clean_desc(desc: str) -> str:
    words = desc.strip(" -—:.,").lower().split()
    while words and (words[0] in _VERBS or words[0] in _LEAD_CONNECTORS):
        words.pop(0)
    while words and words[-1] in _LEAD_CONNECTORS:
        words.pop()
    return " ".join(words)


@dataclass(frozen=True)
class Expense:
    amount: float
    description: str
    category: str
    kind: str = "expense"  # "expense" | "income" | "saving" | "unsave"
    days_ago: int = 0
    currency: str | None = None  # ISO code when not the base currency; `amount` is then in that currency
    rate: float | None = None    # base currency per 1 unit of `currency`, if the user named it


def _to_amount(raw: str) -> float:
    return float(raw.replace(" ", "").replace(" ", "").replace(",", ".").lstrip("+"))


def _is_income_text(desc: str) -> bool:
    return any(w.startswith(_INCOME_STEMS) or w in _INCOME_EXACT for w in desc.lower().split())


_UNSAVE = re.compile(r"(?:^|\s)(?:(?:из|с|со)\s+копил|снял\w*\s+(?:с\s+|из\s+)?копил|достал\w*\s+(?:с\s+|из\s+)?копил)", re.IGNORECASE)
_SAVE_STEMS = ("копилк", "отложил", "накопил", "накопление", "сбережен")


def _make(desc: str, raw_amount: str, plus: bool, days_ago: int, currency: str | None = None,
          rate: float | None = None) -> Expense | None:
    raw_desc = desc.lower()
    desc = _clean_desc(desc)
    amount = _to_amount(raw_amount)
    if not desc or amount <= 0:
        return None
    extra = dict(currency=currency, rate=rate)
    if _UNSAVE.search(raw_desc):
        return Expense(amount, "из копилки", UNSAVINGS, "unsave", days_ago, **extra)
    if any(w.startswith(_SAVE_STEMS) for w in desc.split()):
        return Expense(amount, "в копилку", SAVINGS, "saving", days_ago, **extra)
    if plus or _is_income_text(desc):
        return Expense(amount, desc, INCOME, "income", days_ago, **extra)
    return Expense(amount, desc, categorize(desc), "expense", days_ago, **extra)


def parse_simple(text: str) -> list[Expense] | None:
    text = text.strip()
    if not text or text.startswith("/"):
        return None
    text = normalize_numbers(text)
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
        part, cur_code, cur_rate, ok = extract_currency(part)
        if not ok:
            return None  # several currencies in one item: leave it to the LLM
        if cur_code == "GEL":
            cur_code = None  # the base currency is stored the usual way
        bp = _BARE_PLUS.match(part)
        if bp:
            result.append(Expense(_to_amount(bp.group("a")), "доход", INCOME, "income", days_ago, cur_code, cur_rate))
            continue
        plus = part.startswith("+")
        if plus:
            part = part[1:].strip()
        m = _PART.match(part)
        if not m:
            mid = _MIDDLE.match(part)
            if mid and mid.group("pre").strip() and mid.group("post").lower().startswith(_CONNECTORS):
                desc = _clean_desc(mid.group("post")) or _clean_desc(mid.group("pre"))
                e = _make(desc, mid.group("a"), plus, days_ago, cur_code, cur_rate) if desc else None
                if e is None:
                    return None
                result.append(e)
                continue
            # «такси 12 продукты 64» — несколько пар «слово сумма» без разделителя
            pairs = _PAIRS.findall(part)
            if len(pairs) > 1 and _PAIRS.sub("", part).strip() == "":
                for desc, raw in pairs:
                    e = _make(desc, raw, plus, days_ago, cur_code, cur_rate)
                    if e is None:
                        return None
                    result.append(e)
                continue
            return None
        e = _make(m.group("t1") or m.group("t2"), m.group("a1") or m.group("a2"), plus, days_ago, cur_code, cur_rate)
        if e is None:
            return None
        result.append(e)
    return result or None
