from __future__ import annotations

import json
import logging

import httpx

from .categories import ALL_CATEGORIES, INCOME, OTHER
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
    "4) days_ago: сегодня 0, вчера 1, позавчера 2. "
    "5) Числа переводи в цифры: «50 тысяч» = 50000, «полторы тысячи» = 1500, «5к» = 5000, «пятьсот» = 500. "
    "6) Сумма положительное число, description короткое и без глаголов. "
    "7) Слова сразу после суммы («лари», «лар», «лап», «руб») это валюта или шум распознавания, не часть описания. "
    "Примеры. "
    "«Заплата 50 тысяч» -> "
    '{"expenses":[{"amount":50000,"description":"зарплата","category":"' + INCOME + '","kind":"income","days_ago":0}]}. '
    "«вчера потратил две тысячи на продукты и 300 на такси» -> "
    '{"expenses":[{"amount":2000,"description":"продукты","category":"Продукты","kind":"expense","days_ago":1},'
    '{"amount":300,"description":"такси","category":"Транспорт","kind":"expense","days_ago":1}]}. '
    "«привет, как дела» -> "
    '{"expenses":[]}.'
)

WHISPER_HINT = ("Учёт расходов и доходов: зарплата, аванс, продукты, такси, кофе, обед, аренда, кино, аптека, "
                "лари, рублей, тысяч, потратил, получил.")


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, api_key: str, base_url: str, model: str, whisper_model: str) -> None:
        self._base = base_url
        self._model = model
        self._whisper = whisper_model
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def parse_expenses(self, text: str) -> list[Expense]:
        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
        }
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(f"{self._base}/chat/completions", json=payload, headers=self._headers)
        if r.status_code != 200:
            raise LLMError(f"LLM HTTP {r.status_code}")
        try:
            content = r.json()["choices"][0]["message"]["content"]
            return parse_llm_json(content)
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


def parse_llm_json(content: str) -> list[Expense]:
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
        if item.get("kind") == "income":
            out.append(Expense(amount, desc, INCOME, "income", days_ago))
        else:
            cat = item.get("category")
            out.append(Expense(amount, desc, cat if cat in ALL_CATEGORIES else OTHER, "expense", days_ago))
    return out
