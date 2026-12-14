from __future__ import annotations

import json
import logging

from dataclasses import replace

import httpx

from .categories import ALL_CATEGORIES, INCOME, OTHER, SAVINGS, UNSAVINGS, categorize, phrase_key
from .currencies import SYMBOLS, crypto_named
from .parser import Expense

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "Ты разбираешь сообщения о личных тратах и доходах. Текст может быть расшифровкой голоса: "
    "в нём бывают ошибки распознавания («заплата» значит «зарплата»). "
    'Верни ТОЛЬКО JSON вида {"expenses":[{"amount":число,"description":"кратко","category":"...",'
    '"kind":"expense","days_ago":0}]}. '
    "Правила: "
    "1) Любая сумма денег в тексте даёт запись, не возвращай пустой список, если в тексте есть сумма. "
    "2) kind=income для доходов: зарплата, аванс, премия, бонус, получил, пришло, перевод мне, возврат, кэшбэк, подработка. "
    'Для дохода category="' + INCOME + '". Все остальные суммы это kind=expense. '
    "3) Категории расходов: " + ", ".join(ALL_CATEGORIES) + ". "
    "Семья: деньги жене, родным, детям. Машина: бензин, парковка, мойка, ремонт авто, штрафы. Транспорт: такси и общественный. "
    "Жильё: аренда и коммуналка. Дом и быт: хозтовары, посуда, мебель, ремонт. Красота и уход: стрижка, косметика, гигиена. "
    "Связь: телефон и интернет. «Прочее» только когда ничего не подходит. "
    "4) days_ago: сегодня 0, вчера 1, позавчера 2. "
    "5) Числа переводи в цифры: «три пять» после товара = 3.5, «сто сорок два двадцать один» = 142.21, «50 тысяч» = 50000, «полторы тысячи» = 1500, «5к» = 5000, «пятьсот» = 500. "
    "6) Сумма положительное число, description короткое и без глаголов. "
    "7) Слова сразу после суммы («лари», «лар», «лап», «руб») это валюта или шум распознавания, не часть описания. "
    "8) Копилка: «отложил 100», «в копилку 50» -> kind=saving, category=\"Копилка\"; «снял из копилки 30» -> kind=unsave, category=\"Из копилки\". "
    "9) Если сумма названа не в лари (доллары, евро, рубли и т.д.), добавь поле currency с кодом ISO (USD, EUR, RUB, BTC, ETH, USDT, TON, ...; крипта тоже валюта, количество может быть дробным, например 0.005), amount оставь в этой валюте. "
    "В голосе названия монет часто искажены: «салана», «солона» это SOL, «эфир» это ETH, «тезер» это USDT; пиши код в currency, а не название в description. "
    "Если назван курс («по курсу 2.7»), добавь поле rate числом (лари за 1 единицу валюты), иначе rate не пиши. "
    "Примеры. "
    "«Заплата 50 тысяч» -> "
    '{"expenses":[{"amount":50000,"description":"зарплата","category":"' + INCOME + '","kind":"income","days_ago":0}]}. '
    "«вчера потратил две тысячи на продукты и 300 на такси» -> "
    '{"expenses":[{"amount":2000,"description":"продукты","category":"Продукты","kind":"expense","days_ago":1},'
    '{"amount":300,"description":"такси","category":"Транспорт","kind":"expense","days_ago":1}]}. '
    "«купил за 100 долларов куртку по курсу 2.7» -> "
    '{"expenses":[{"amount":100,"description":"куртка","category":"Одежда","kind":"expense","days_ago":0,"currency":"USD","rate":2.7}]}. '
    "«привет, как дела» -> "
    '{"expenses":[]}.'
)

WHISPER_HINT = ("Продукты 142,21. Кофе 3,50. Такси 12,5. Учёт расходов и доходов: зарплата, аванс, продукты, такси, кофе, обед, аренда, кино, аптека, "
                "лари, рублей, тысяч, потратил, получил, копилка, биткоин, эфир, солана, тезер, тонкоин, догикоин.")


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, api_key: str, base_url: str, model: str, whisper_model: str) -> None:
        self._base = base_url
        self._model = model
        self._whisper = whisper_model
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def parse_expenses(self, text: str, extra: list[str] | None = None) -> list[Expense]:
        system = SYSTEM_PROMPT
        if extra:
            system += " Ещё есть категории расходов пользователя, предпочитай их, когда подходят по смыслу: " + ", ".join(extra) + "."
        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": text},
            ],
        }
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(f"{self._base}/chat/completions", json=payload, headers=self._headers)
        if r.status_code != 200:
            raise LLMError(f"LLM HTTP {r.status_code}")
        try:
            content = r.json()["choices"][0]["message"]["content"]
            return parse_llm_json(content, extra)
        except (KeyError, IndexError, ValueError) as e:
            raise LLMError("LLM returned unparsable answer") from e

    async def parse_question(self, text: str, extra: list[str] | None = None) -> dict:
        """Turn a question about one's own money into a query; only the question and category names are sent."""
        system = (
            'Ты превращаешь вопрос о личных финансах в запрос. Верни ТОЛЬКО JSON {"intent":..,"kind":..,"period":..,'
            '"month":..,"category":..,"words":[..]}. intent: total (сколько), last (когда последний раз), '
            "biggest (самые крупные), breakdown (на что, куда ушло), save (как сэкономить), savings (копилка), "
            "balance (сколько денег сейчас). kind: expense или income. period: today, yesterday, week, last_week, month, "
            "last_month, year, all (по умолчанию month, для last — all). month: номер месяца 1-12, только если назван, "
            "иначе null. category: одна из [" + ", ".join([*ALL_CATEGORIES, *(extra or [])]) + "] только если вопрос о всей "
            "категории, иначе null. words: если спрашивают о конкретной вещи (такси, кофе, интернет), основы этих слов без "
            "окончаний, иначе []."
        )
        payload = {"model": self._model, "temperature": 0, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]}
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(f"{self._base}/chat/completions", json=payload, headers=self._headers)
        if r.status_code != 200:
            raise LLMError(f"LLM HTTP {r.status_code}")
        try:
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except (KeyError, IndexError, ValueError) as e:
            raise LLMError("LLM returned unparsable answer") from e

    async def transcribe(self, audio: bytes, filename: str = "voice.ogg") -> str:
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(
                f"{self._base}/audio/transcriptions",
                headers=self._headers,
                data={"model": self._whisper, "language": "ru", "prompt": WHISPER_HINT},
                files={"file": (filename, audio, "audio/ogg")},
            )
        if r.status_code != 200:
            raise LLMError(f"Whisper HTTP {r.status_code}")
        return r.json().get("text", "").strip()


def parse_llm_json(content: str, extra_categories: list[str] | None = None) -> list[Expense]:
    valid = [*ALL_CATEGORIES, *(extra_categories or [])]
    data = json.loads(content)
    out: list[Expense] = []
    for item in data.get("expenses", []):
        amount = float(item["amount"])
        if amount <= 0:
            continue
        desc = str(item.get("description", "")).strip().lower() or "без описания"
        try:
            days_ago = max(0, min(365, int(item.get("days_ago", 0) or 0)))
        except (TypeError, ValueError):
            days_ago = 0
        code = str(item.get("currency") or "").upper() or None
        if code in ("GEL", "₾") or code not in SYMBOLS:
            code = None
        kind = item.get("kind")
        coin = crypto_named(desc)
        if coin and code in (None, coin):  # the description is only the coin's (misheard) name
            code = coin
            desc = {"saving": "в копилку", "unsave": "из копилки"}.get(kind, coin.lower())
        try:
            rate = float(item["rate"]) if code and item.get("rate") else None
        except (TypeError, ValueError):
            rate = None
        if rate is not None and rate <= 0:
            rate = None
        extra = dict(currency=code, rate=rate)
        if kind == "income":
            out.append(Expense(amount, desc, INCOME, "income", days_ago, **extra))
        elif kind == "saving":
            out.append(Expense(amount, desc, SAVINGS, "saving", days_ago, **extra))
        elif kind == "unsave":
            out.append(Expense(amount, desc, UNSAVINGS, "unsave", days_ago, **extra))
        else:
            cat = item.get("category")
            if cat not in valid or cat == OTHER:
                cat = categorize(desc)
            out.append(Expense(amount, desc, cat, "expense", days_ago, **extra))
    return out


async def guess_unknown(llm, items: list, custom: list[str], learned: dict[str, str]) -> list:
    """Ask the model about expenses no word list recognised; on any trouble they stay as they are."""
    unknown = [i for i, e in enumerate(items)
               if e.kind == "expense" and e.category == OTHER and phrase_key(e.description) not in learned]
    if not unknown:
        return items
    try:
        found = await llm.parse_expenses(", ".join(f"{items[i].description} {items[i].amount:g}" for i in unknown), custom)
    except Exception as e:  # network, limits, bad answer
        log.warning("category guess failed: %s", e)
        return items
    out = list(items)
    if len(found) == len(unknown):
        for i, guess in zip(unknown, found):
            if guess.kind == "expense" and guess.category != OTHER:
                out[i] = replace(out[i], category=guess.category)
    return out
