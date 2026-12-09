import pytest
from app.llm import parse_llm_json


def test_parse_ok_and_unknown_category():
    r = parse_llm_json('{"expenses":[{"amount":5,"description":"Кофе","category":"Кафе и рестораны"},'
                       '{"amount":3,"description":"x","category":"Бред"},{"amount":-1,"description":"y"}]}')
    assert [(e.amount, e.category) for e in r] == [(5, "Кафе и рестораны"), (3, "Прочее")]


def test_empty_and_invalid():
    assert parse_llm_json('{"expenses":[]}') == []
    with pytest.raises(ValueError):
        parse_llm_json("не json")
