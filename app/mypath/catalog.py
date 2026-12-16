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

# the part of the day a habit belongs to ("" = any time) and its colour, until the person picks their own
PARTS = {"morning": "🌅 Утро", "day": "☀️ День", "evening": "🌙 Вечер", "": "🕘 В любое время"}
LOOK = {
    "water": ("", "#2f8fff"), "steps": ("day", "#ff8a1f"), "exercise": ("morning", "#22a355"),
    "workout": ("", "#e5484d"), "veggies": ("day", "#5ab031"), "nosugar": ("", "#e8559a"),
    "nosmoke": ("", "#6b7280"), "noalcohol": ("evening", "#a0459b"), "sleepearly": ("evening", "#5b5bd6"),
    "sleep": ("morning", "#4655c8"), "nophone": ("morning", "#c2410c"), "outdoor": ("day", "#0f9f7a"),
    "read": ("evening", "#b7791f"), "calm": ("morning", "#0891b2"), "plan": ("morning", "#7c5cff"),
    "expenses": ("evening", "#64748b"), "save": ("evening", "#db2777"), "noimpulse": ("", "#dc2626"),
    "homefood": ("day", "#ca8a04"), "learn": ("evening", "#2563eb"),
}
COLORS = ["#0f9f7a", "#2f8fff", "#7c5cff", "#e8559a", "#e5484d", "#ff8a1f", "#ca8a04", "#22a355", "#0891b2", "#6b7280"]
GROUPS = [HEALTH, ENERGY, MONEY]
