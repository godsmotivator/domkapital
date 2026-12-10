"""Matching the app's balance with the money actually held: «на руках 11», «наличные 40 карта 25»."""
from __future__ import annotations

import re

_N = r"(\d+(?:[.,]\d{1,2})?)\s*(?:₾|лари|gel)?"
_PRE = r"^(?:у меня\s+)?(?:сейчас\s+)?"
_TOTAL = re.compile(_PRE + r"(?:на руках|в кошельке|сверка|сверить(?:\s+баланс)?|баланс|остаток)\s*[:=—-]?\s*" + _N + r"$",
                    re.IGNORECASE)
_CASH = r"(?:наличны(?:е|ми|х)|наличка|кэш)\s*[:=—-]?\s*" + _N
_CARD = r"(?:на\s+)?карт(?:а|е|у|ой)\s*[:=—-]?\s*" + _N
_SPLIT = [re.compile(_PRE + a + r"\s*(?:,|;|\+|\s+и)?\s*" + b + "$", re.IGNORECASE)
          for a, b in ((_CASH, _CARD), (_CARD, _CASH))]


def parse_actual(text: str) -> float | None:
    """The sum the user says they hold, or None when the phrase is about something else."""
    text = re.sub(r"\s+", " ", text).strip(" .!")
    for pattern in [_TOTAL, *_SPLIT]:
        m = pattern.match(text)
        if m:
            return round(sum(float(g.replace(",", ".")) for g in m.groups()), 2)
    return None
