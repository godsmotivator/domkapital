"""The ready-made habits a new person picks from."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Habit:
    slug: str
    group: str
    icon: str
    name: str
    kind: str = "check"       # "check": done or not; "count": up to a target; "week": N days a week
    target: float = 1
    unit: str = ""
    step: float = 0           # one tap adds this much; 0 = the whole target
    money: bool = False       # the person may name what a day of it saves
    auto: str = ""            # ticks itself from the money records: "expense" | "saving"


HEALTH, ENERGY, MONEY = "Здоровье", "Энергия и голова", "Деньги"

CATALOG = [
    Habit("water", HEALTH, "💧", "Пить воду", "count", 8, "стак.", step=1),
    Habit("steps", HEALTH, "👟", "Шаги", "count", 8000, "шагов"),
    Habit("exercise", HEALTH, "🤸", "Зарядка", "count", 10, "мин"),
    Habit("workout", HEALTH, "🏋️", "Тренировка", "week", 3, "раза в неделю"),
    Habit("veggies", HEALTH, "🥦", "Овощи или фрукты"),
    Habit("nosugar", HEALTH, "🍬", "Без сладких напитков", money=True),
    Habit("nosmoke", HEALTH, "🚭", "Не курить", money=True),
    Habit("noalcohol", HEALTH, "🍷", "Без алкоголя", money=True),
    Habit("sleepearly", ENERGY, "🌙", "Лечь до 23:00"),
    Habit("sleep", ENERGY, "😴", "Спать 7 часов", "count", 7, "ч"),
    Habit("nophone", ENERGY, "📵", "Утро без телефона"),
    Habit("outdoor", ENERGY, "🌳", "На свежем воздухе", "count", 20, "мин"),
    Habit("read", ENERGY, "📖", "Читать", "count", 10, "стр."),
    Habit("calm", ENERGY, "🧘", "Тишина или дыхание", "count", 5, "мин"),
    Habit("plan", ENERGY, "🎯", "3 главных дела дня"),
    Habit("expenses", MONEY, "🧾", "Записать траты", auto="expense"),
    Habit("save", MONEY, "🐷", "Отложить в копилку", auto="saving"),
    Habit("noimpulse", MONEY, "🛑", "Без спонтанных покупок", money=True),
    Habit("homefood", MONEY, "🍱", "Еда из дома", money=True),
    Habit("learn", MONEY, "🎓", "Учиться ради дохода", "count", 20, "мин"),
]
BY_SLUG = {h.slug: h for h in CATALOG}
GROUPS = [HEALTH, ENERGY, MONEY]
