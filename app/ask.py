"""Questions about one's own records: «сколько ушло на такси в этом месяце?».

The language model (when there is one) only turns the question into a small query; every number is
counted here, from the records, and the records themselves are never sent anywhere.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, tzinfo

from .categories import ALL_CATEGORIES
from .periods import MONTHS_GEN, period_range

INTENTS = ("total", "last", "biggest", "breakdown", "save", "savings", "balance")
PERIODS = ("today", "yesterday", "week", "last_week", "month", "last_month", "year", "all")
_START = re.compile(r"^(?:а |и |скажи,? |покажи,? )?(?:сколько|скока|когда|на что|на ч[её]м|куда|где (?:мне |можно )?сэкономить|"
                    r"как (?:мне |можно )?сэкономить|какие (?:траты|расходы|доходы)|как(?:ой|ая) (?:сам|мой|моя)|траты на|расходы на)\b",
                    re.IGNORECASE)
_MONTHS = ["январ", "феврал", "март", "апрел", "ма[йея]", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр"]
_ALIASES = {"еду": "Продукты", "еда": "Продукты", "кафе": "Кафе и рестораны", "ресторан": "Кафе и рестораны",
            "квартир": "Жильё", "лекарств": "Здоровье"}
_SKIP = set("""сколько скока когда на что чем чём куда где как мне можно сэкономить я мы у меня за в во с по из и а же ли
уже всего вообще это этот эту эти этом эта прошлый прошлом прошлую прошлой прошлая последний последнее раз
месяц месяце месяца неделя неделю неделе недели год году года день сегодня вчера время все всё ушло уходит идет идёт
потратил потратила потратили тратил трачу тратим платил платила платили заплатил оплатил оплачивал покупал купил брал
деньги денег лари рублей траты трат расходы расходов расход доход доходы доходов заработал получил было был были
какие какой какая самый самая самое большой большая крупный крупная дорогой дорогая покажи скажи мой моя мои""".split())


def is_question(text: str) -> bool:
    return bool(_START.match(text.strip()))


def _norm(text: str) -> str:
    return text.lower().replace("ё", "е")


def local_spec(text: str, custom: list[str] | None = None) -> dict:
    """Read the question without any model: the words people usually use."""
    t = _norm(text)

    def has(rx: str) -> bool:
        return re.search(rx, t) is not None

    intent = ("save" if has(r"эконом") else "balance" if has(r"на счет|баланс|сколько (?:у меня )?(?:денег|осталось)")
              else "savings" if has(r"копилк|накопил|отложил") else "last" if has(r"когда")
              else "biggest" if has(r"сам\w+ (?:больш|крупн|дорог)") else "breakdown" if has(r"на что|на чем|куда")
              else "total")
    kind = "income" if has(r"заработал|получил|доход|зарплат") else "expense"
    period = ("today" if has(r"сегодня") else "yesterday" if has(r"вчера")
              else "last_week" if has(r"прошл\w+ недел") else "week" if has(r"недел")
              else "last_month" if has(r"прошл\w+ месяц") else "month" if has(r"месяц")
              else "year" if has(r"\bгод") else "all" if has(r"все время|всего за") or intent == "last" else "month")
    month = next((n + 1 for n, stem in enumerate(_MONTHS) if has(rf"\b{stem}\w{{0,2}}\b")), None)
    category, words = None, []
    names = [*(custom or []), *ALL_CATEGORIES]
    for word in re.findall(r"[а-яa-z]{2,}", t):
        if word in _SKIP or any(re.match(stem, word) for stem in _MONTHS):
            continue
        stem = word[:max(4, len(word) - 2)]
        found = next((c for c in names if len(word) > 3 and _norm(c).startswith(stem)), None)
        found = found or next((c for alias, c in _ALIASES.items() if word.startswith(alias)), None)
        if found and not category:
            category = found
        elif not found:
            words.append(stem)
    return {"intent": intent, "kind": kind, "period": period, "month": month, "category": category, "words": words[:3]}


def clean_spec(data, custom: list[str] | None = None) -> dict | None:
    """Accept the model's query only if every field is one of the known values."""
    if not isinstance(data, dict) or data.get("intent") not in INTENTS:
        return None
    month = data.get("month")
    words = data.get("words") if isinstance(data.get("words"), list) else []
    return {"intent": data["intent"], "kind": "income" if data.get("kind") == "income" else "expense",
            "period": data.get("period") if data.get("period") in PERIODS else "month",
            "month": month if isinstance(month, int) and 1 <= month <= 12 else None,
            "category": data.get("category") if data.get("category") in [*ALL_CATEGORIES, *(custom or [])] else None,
            "words": [_norm(str(w))[:20] for w in words if str(w).strip()][:3]}


def merge(model: dict | None, local: dict) -> dict:
    """The model likes to widen «интернет» to the whole «Связь»: keep the thing that was actually asked about."""
    if not model:
        return local
    if model["category"] and not model["words"] and local["words"] and not local["category"]:
        return {**model, "category": None, "words": local["words"]}
    return model


def span(spec: dict, now: datetime, tz: tzinfo) -> tuple[str, str, str, tuple[str, str] | None]:
    """(since, until, how to call it, the month before for comparison)."""
    period, month = spec["period"], spec["month"]
    if month:
        here = now.astimezone(tz).month
        name, offset = "month", month - here if month <= here else month - here - 12
    else:
        name, offset = {"today": ("day", 0), "yesterday": ("day", -1), "week": ("week", 0), "last_week": ("week", -1),
                        "month": ("month", 0), "last_month": ("month", -1), "year": ("year", 0), "all": ("all", 0)}[period]
    since, until, label = period_range(name, now, tz, offset)
    title = None if month else {"today": "сегодня", "yesterday": "вчера", "week": "за эту неделю",
                                "last_week": "за прошлую неделю", "all": "за всё время"}.get(period)
    before = period_range(name, now, tz, offset - 1)[:2] if name == "month" else None
    return since, until, title or "за " + label, before


def _day(iso: str, tz: tzinfo) -> str:
    d = datetime.fromisoformat(iso).astimezone(tz)
    return f"{d.day} {MONTHS_GEN[d.month - 1]}"


def _pick(rows: list[dict], spec: dict) -> list[dict]:
    category, words = spec["category"], spec["words"]
    if not category and not words:
        return rows
    return [r for r in rows if r["category"] == category
            or any(w in _norm(r["description"]) or w in _norm(r["category"]) for w in words)]


def _grouped(rows: list[dict], key: str) -> list[tuple[str, float, int]]:
    total, count = defaultdict(float), defaultdict(int)
    for r in rows:
        total[r[key]] += r["amount"]
        count[r[key]] += 1
    return sorted(((k, total[k], count[k]) for k in total), key=lambda x: -x[1])


def answer(spec: dict, rows: list[dict], before: list[dict], title: str, money, tz: tzinfo) -> str:
    """`rows`: every record of the period as {amount, description, category, kind, created_at}."""
    intent, kind = spec["intent"], spec["kind"]
    if intent == "savings":
        put = sum(r["amount"] for r in rows if r["kind"] == "saving")
        taken = sum(r["amount"] for r in rows if r["kind"] == "unsave")
        return f"🐷 Копилка {title}: отложено {money(put)}, снято {money(taken)}."
    if intent == "save":                     # advice is about spending as a whole
        spec = {**spec, "category": None, "words": [], "kind": "expense"}
        kind = "expense"
    what = spec["category"] or " ".join(spec["words"])
    named = f" «{what}»" if what else ""
    noun = "доходов" if kind == "income" else "расходов"
    mine = _pick([r for r in rows if r["kind"] == kind], spec)
    if not mine:
        return f"Не нашёл {noun}{named} {title}."
    total = sum(r["amount"] for r in mine)
    if intent == "last":
        r = max(reversed(mine), key=lambda r: r["created_at"])  # of two at once the later written
        return f"🕓 Последний раз{named}: {_day(r['created_at'], tz)}, {money(r['amount'])} ({r['description']})."
    if intent == "biggest":
        top = sorted(mine, key=lambda r: -r["amount"])[:3]
        return f"🔝 Самые крупные{named} {title}:\n" + "\n".join(
            f"• {money(r['amount'])} — {r['description']}, {_day(r['created_at'], tz)}" for r in top)
    if intent == "breakdown":
        lines = [f"• {name}: {money(v)} ({round(v / total * 100)}%)" for name, v, _ in _grouped(mine, "category")[:6]]
        head = "Откуда пришло" if kind == "income" else "Куда ушло"
        return f"📊 {head} {title}, всего {money(total)}:\n" + "\n".join(lines)
    if intent == "save":
        out = [f"🔎 Расходы {title}: {money(total)}.", "", "Больше всего уходит на:"]
        out += [f"• {name}: {money(v)} ({round(v / total * 100)}%)" for name, v, _ in _grouped(mine, "category")[:3]]
        often = [g for g in _grouped(mine, "description") if g[2] >= 3][:3]
        if often:
            out += ["", "Часто повторяется:"] + [f"• {name}: {n} раз, вместе {money(v)}" for name, v, n in often]
        old = {name: v for name, v, _ in _grouped([r for r in before if r["kind"] == "expense"], "category")}
        grew = sorted(((v - old[name], name) for name, v, _ in _grouped(mine, "category") if name in old and v > old[name]),
                      reverse=True)[:2]
        if grew:
            out += ["", "Выросло по сравнению с месяцем до этого:"] + [f"• {name}: на {money(d)}" for d, name in grew]
        return "\n".join(out)
    head = (what[:1].upper() + what[1:]) if what else ("Доходы" if kind == "income" else "Расходы")
    text = f"🧮 {head} {title}: {money(total)} (записей: {len(mine)})."
    earlier = sum(r["amount"] for r in _pick([r for r in before if r["kind"] == kind], spec))
    if earlier:
        text += f"\nЗа месяц до этого: {money(earlier)}."
    return text
