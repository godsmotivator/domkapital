"""Progress over time, points and awards, all counted from what `store.overview` returns."""
from __future__ import annotations

from datetime import date, timedelta

from . import store

DAYS = 119           # seventeen weeks of the picture
LEVEL = 200          # points in one level


def day_share(rows: list[dict], day: date) -> tuple[int, int]:
    """(kept, planned) habits of one day. Weekly habits are not planned for any particular day."""
    kept = planned = 0
    for h in rows:
        if h["kind"] == "week" or day < h["first"] or not store.scheduled(h, day) or day in h["off"]:
            continue
        planned += 1
        kept += day in h["done_days"]
    return kept, planned


def summary(rows: list[dict], today: date) -> dict:
    history = []
    for back in range(DAYS - 1, -1, -1):
        day = today - timedelta(days=back)
        kept, planned = day_share(rows, day)
        history.append({"day": day.isoformat(), "kept": kept, "planned": planned})

    perfect = [bool(x["planned"] >= 2 and x["kept"] == x["planned"]) for x in history]
    run = longest = 0
    for ok in perfect:
        run = run + 1 if ok else 0
        longest = max(longest, run)

    total = sum(h["total"] for h in rows)
    best = max((h["best"] for h in rows if h["kind"] != "week"), default=0)
    water = next((h["total"] for h in rows if h["slug"] == "water"), 0)
    saved = sum(h["saved"] for h in rows)
    points = total * 10 + sum(perfect) * 20

    def award(icon: str, name: str, hint: str, have: float, need: float) -> dict:
        return {"icon": icon, "name": name, "hint": hint, "got": have >= need,
                "have": min(int(have), int(need)), "need": int(need)}

    awards = [
        award("👣", "Первый шаг", "Отметить привычку", total, 1),
        award("🔥", "Три дня подряд", "Цепочка из 3 дней", best, 3),
        award("⚡", "Неделя силы", "Цепочка из 7 дней", best, 7),
        award("🏔️", "Месяц без пропусков", "Цепочка из 30 дней", best, 30),
        award("👑", "Сто дней", "Цепочка из 100 дней", best, 100),
        award("🌟", "Идеальный день", "Всё запланированное за день", sum(perfect), 1),
        award("🌈", "Идеальная неделя", "7 идеальных дней подряд", longest, 7),
        award("💯", "Сотня", "100 отметок", total, 100),
        award("🚀", "Пятьсот", "500 отметок", total, 500),
        award("💧", "Водный баланс", "Норма воды 7 дней", water, 7),
        award("🧺", "Всё под рукой", "Выбрать 5 привычек", len(rows), 5),
        award("💰", "Бережливый", "Накопить экономию за 10 дней",
              sum(h["total"] for h in rows if h["money"] and h["price"]), 10),
    ]
    return {"history": history, "points": points, "level": points // LEVEL + 1, "into": points % LEVEL,
            "step": LEVEL, "total": total, "best": best, "perfect": sum(perfect), "saved": saved, "awards": awards}
