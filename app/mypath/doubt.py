"""Phrases nobody taught us that look like something done rather than something bought.

«Отжался 30 раз» must not quietly become an expense of 30. Such a part is held back and the person
is asked; the answer is remembered for this wording. It is consulted only at the very end of the
money flow (debts, bills, shopping and the rest have had their say) and only for people with habits.
"""
from __future__ import annotations

import re

from ..categories import OTHER, categorize, match_custom, phrase_key
from ..currencies import extract_currency
from ..parser import normalize_numbers

# verbs that describe an activity: enough on their own
_DID = re.compile(r"(?<![а-я])(?:по)?(?:отжал|отжим|присед|присел|подтяг|подтянул|качал|пробежал|пробежк|бегал|прошел|прошла|"
                  r"прошагал|нашагал|проплыл|плавал|гулял|спал|читал|прочитал|медитир|дышал|тренировал|занимал|прыгал|"
                  r"планк|растяг|растянул)")
# a number counted in something that is not money
_COUNTED = re.compile(r"\d\s*(?:раз[а]?|повтор\w*|подход\w*|шаг\w*|км|километр\w*|метр\w*|мин|минут\w*|час\w*|ч|стр|"
                      r"страниц\w*|калори\w*|ккал)(?![а-яa-z])")
# words that only ever go with money
_PAID = re.compile(r"(?<![а-я])(?:куп|потрат|заплат|оплат|отдал|получ|заработ|стоил|взял|снял|зарплат|за |лари|руб)")


def normal(text: str) -> str:
    return " ".join(normalize_numbers(text.lower().replace("ё", "е")).split()).strip(" .!…")


def key_of(part: str) -> str:
    """The wording without its numbers and day: «отжался 30 раз» and «вчера отжался 50 раз» are one."""
    words = re.sub(r"\d+(?:[.,]\d+)?|(?<![а-я])(?:сегодня|вчера|позавчера|я|уже|еще)(?![а-я])", " ", normal(part))
    return " ".join(words.split())[:80]


def number_in(part: str) -> float | None:
    found = re.search(r"\d+(?:[.,]\d+)?", normal(part))
    return float(found[0].replace(",", ".")) if found else None


def suspicious(part: str, custom: list[dict], learned: dict) -> bool:
    t = normal(part)
    if not t or t.startswith("+") or _PAID.search(t):
        return False
    _, currency, _, ok = extract_currency(t)
    if currency or not ok:
        return False
    did, counted = _DID.search(t), _COUNTED.search(t)
    if did:
        return True
    if not counted:
        return False
    # «парковка 2 часа 5» is a known kind of spending: leave it to the money records
    words = re.sub(r"\d+(?:[.,]\d+)?", " ", t).strip()
    return categorize(words) == OTHER and not match_custom(words, custom) and phrase_key(words) not in learned
