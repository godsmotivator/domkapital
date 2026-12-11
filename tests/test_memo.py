import re
from datetime import date
from pathlib import Path

from app import alerts, ask, bills, debts, extras, shopping
from app.parser import normalize_numbers, parse_simple
from app.reconcile import parse_actual
from app.recurring import parse_command

JS = (Path(__file__).parent.parent / "app" / "web" / "app.js").read_text(encoding="utf-8")


def examples(title):
    block = JS[JS.index("const HELP = ["):JS.index("async function copyText")]
    row = block[block.index(title):]
    return re.findall(r'"([^"]+)"', row[row.index("["):row.index("]")])


def test_memo_examples_are_understood():
    today = date(2026, 12, 11)
    assert all(ask.is_question(t) for t in examples("Спросить"))
    assert all(shopping.parse(t) is not None for t in examples("Покупки"))
    assert all(parse_actual(normalize_numbers(t)) is not None for t in examples("Сверить баланс"))
    assert all(alerts.parse(normalize_numbers(t)) for t in examples("Сигналы по курсу"))
    loans = examples("Долги")
    assert all(debts.parse_debt(normalize_numbers(t), today) for t in loans[:2])
    plan, repeat = examples("Оплаты и повторы")
    assert bills.parse_bill(plan, today) and parse_command(repeat)
    assert all(extras.parse(t) for t in examples("Основная валюта") + examples("Конверты") + examples("Поездка") + examples("Даты"))
    for text in examples("Траты и доходы") + examples("Копилка"):
        assert extras.parse(text) is None, text
        assert not alerts.parse(text) and shopping.parse(text) is None and not ask.is_question(text), text
        assert parse_simple(text), text
