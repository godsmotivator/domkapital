"""Which chat messages are about habits.

The rule that protects the money records: a part of a message belongs to «Мой путь» only when the
WHOLE part is a habit phrase, and only for habits this person has chosen. Anything else is left for
the ordinary money parser, untouched.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .. import shopping
from ..parser import normalize_numbers

_SPLIT = re.compile(r"\s*(?:(?<!\d),|,(?!\d)|;|\n|\s+и\s+)\s*", re.IGNORECASE)
_DAY = re.compile(r"(?<![а-я])(сегодня|вчера|позавчера)(?![а-я])")
_DAYS = {"сегодня": 0, "вчера": 1, "позавчера": 2}
# words that say nothing about which habit it is; dropped wherever they stand
_FILLER = re.compile(r"(?<![а-я])(?:я|уже|еще|только что|утром|вечером|днем|потом|около|примерно|где-то|почти)(?![а-я])")

_N = r"(?P<n>\d+(?:[.,]\d+)?)"
_MIN = r"(?:мин|минут[уы]?)"
_HOURS = r"(?:ч|час|часа|часов)"
_DID = r"(?:сделал[а]?|выполнил[а]?)"
_WAS = r"(?:был[а]?|провел[а]?)"
_STEPPED = r"прошел|прошла|нашагал[а]?|сделал[а]?|набрал[а]?|насчитал[а]?"

# slug -> (phrases that may be one part of a longer message, words that count only as the whole message)
_RULES: dict[str, tuple[list[str], list[str]]] = {
    "water": ([rf"(?:выпил[а]?|попил[а]?) (?:{_N} )?стакан(?:а|ов)?(?: воды)?", rf"(?:выпил[а]?|попил[а]?) воды",
               rf"(?:{_N} )?стакан(?:а|ов)? воды"], []),
    "steps": ([rf"(?:(?:{_STEPPED}) )?{_N} шаг(?:а|ов)?(?: (?:{_STEPPED}))?", rf"шаг(?:и|ов) {_N}"], []),
    "exercise": ([rf"{_DID} зарядку(?: {_N} {_MIN})?", rf"зарядка {_N} {_MIN}", rf"{_N} {_MIN} зарядки"],
                 [r"зарядка(?: сделана)?"]),
    "workout": ([rf"(?:{_DID}|провел[а]?) тренировку", rf"(?:потренировал(?:ся|ась)|позанимал(?:ся|ась) спортом)",
                 rf"(?:был[а]?|сходил[а]?|ходил[а]?) (?:в спортзале?|в зале?|на тренировк[еу])",
                 rf"(?:пробежал[а]?|проплыл[а]?) {_N} (?:км|километр(?:а|ов)?|метр(?:а|ов)?)"], [r"тренировка"]),
    "veggies": ([r"(?:съел[а]?|поел[а]?) (?:овощи|овощей|фрукты|фруктов|салат)"], []),
    "nosugar": ([r"без (?:сладкого|сахара|сладких напитков)", r"не (?:ел[а]?|пил[а]?) сладк(?:ого|ое)"], []),
    "nosmoke": ([r"не курил[а]?", r"без сигарет", r"день без курения"], []),
    "noalcohol": ([r"не пил[а]? алкоголь", r"без алкоголя", r"день без алкоголя"], []),
    "sleepearly": ([r"(?:лег|легла)(?: спать)? (?:до 23(?::00)?|вовремя|рано)",
                    r"(?:лег|легла)(?: спать)? в (?:21|22)(?::\d\d)?"], []),
    "sleep": ([rf"(?:спал[а]?|поспал[а]?) {_N} {_HOURS}", r"выспал(?:ся|ась)"], []),
    "nophone": ([r"утро без телефона", r"утром без телефона"], []),
    "outdoor": ([rf"(?:погулял[а]?|гулял[а]?)(?: {_N} {_MIN})?", rf"{_WAS} на (?:улице|воздухе)(?: {_N} {_MIN})?",
                 rf"прогулка {_N} {_MIN}"], [r"прогулка"]),
    "read": ([rf"(?:прочитал[а]?|читал[а]?) {_N} (?:стр|страниц[уы]?)", rf"(?:почитал[а]?|прочитал[а]? главу)"],
             [r"чтение"]),
    "calm": ([rf"(?:помедитировал[а]?|подышал[а]?)(?: {_N} {_MIN})?", rf"медитация {_N} {_MIN}"],
             [r"медитация"]),
    "plan": ([r"(?:составил[а]?|написал[а]?|выбрал[а]?) (?:план на день|3 (?:главных )?дела(?: дня| на день)?)",
              r"запланировал[а]? день"], []),
    "expenses": ([r"(?:записал[а]?|внес(?:ла)?) (?:все )?(?:траты|расходы)"], []),
    "noimpulse": ([r"без (?:спонтанных|импульсивных|лишних) покупок"], []),
    "homefood": ([r"(?:взял[а]?|брал[а]?) еду из дома", r"еда из дома", r"поел[а]? домашнее"], []),
    "learn": ([rf"(?:учил(?:ся|ась)|позанимал(?:ся|ась)|поучил(?:ся|ась))(?: {_N} {_MIN})?"], []),
}
_COMPILED = {slug: ([re.compile(p + "$") for p in parts], [re.compile(p + "$") for p in whole])
             for slug, (parts, whole) in _RULES.items()}
_WATER_OR_MONEY = re.compile(r"^вод[аыу] (?P<n>[1-9]|1[0-2])$")


@dataclass(frozen=True)
class Mark:
    habit_id: int
    value: float | None     # None = the whole target
    days_ago: int = 0


@dataclass(frozen=True)
class Found:
    marks: list[Mark]
    rest: str               # what is left for the money parser; "" when nothing is
    ask_water: int = 0      # «вода 2»: a purchase or two glasses?


def clean(text: str) -> str:
    text = " ".join(text.lower().replace("ё", "е").split())
    return text.strip(" .!…")


def _match(part: str, habits: list[dict], alone: bool) -> tuple[int, float | None] | None:
    for h in habits:
        if h["slug"]:
            parts, whole = _COMPILED.get(h["slug"], ([], []))
            for rx in [*parts, *(whole if alone else [])]:
                m = rx.match(part)
                if m:
                    n = m.groupdict().get("n")
                    value = float(n.replace(",", ".")) if n else None
                    if h["slug"] == "water" and value is None:
                        value = 1
                    if h["slug"] == "workout":
                        value = None   # kilometres are not days
                    return h["id"], value
        else:   # the person's own habit: its name, or «сделал <name>»
            name = clean(h["name"])
            if name and (re.match(rf"{_DID} {re.escape(name)}$", part) or (alone and part == name)):
                return h["id"], None
    return None


def find(text: str, habits: list[dict]) -> Found | None:
    """None = nothing here for «Мой путь»: the message goes on exactly as it was."""
    if not habits:
        return None
    whole = clean(text)
    if shopping._EXPLICIT.match(text.strip()) or shopping._BUY.match(text.strip()):
        return None
    water = next((h for h in habits if h["slug"] == "water"), None)
    asked = _WATER_OR_MONEY.match(whole)
    if water and asked:
        return Found([], "", int(asked["n"]))

    pieces = [p for p in _SPLIT.split(text.strip()) if p.strip(" .!…")]
    marks: list[Mark] = []
    rest: list[tuple[int, str]] = []
    shared_day = 0
    for i, piece in enumerate(pieces):
        part = clean(normalize_numbers(piece))
        days = shared_day
        day = _DAY.search(part)
        if day:
            days = _DAYS[day[1]]
            part = part[:day.start()] + part[day.end():]
            if i == 0:
                shared_day = days
        part = " ".join(_FILLER.sub(" ", part).split())
        found = _match(part, habits, alone=len(pieces) == 1)
        if found:
            marks.append(Mark(found[0], found[1], days))
        else:
            rest.append((i, piece.strip()))
    if not marks:
        return None
    left = ", ".join(p for _, p in rest)
    # «вчера зарядка…, такси 12»: the day was said once, at the start, and the money part keeps it
    if rest and rest[0][0] > 0 and shared_day and not _DAY.search(clean(rest[0][1])):
        left = f"{'вчера' if shared_day == 1 else 'позавчера'} {left}"
    return Found(marks, left)
