import pytest
from app.parser import parse_simple


def test_single():
    r = parse_simple("кофе 8")
    assert [(e.description, e.amount, e.category) for e in r] == [("кофе", 8.0, "Кафе и рестораны")]


def test_two_with_and():
    r = parse_simple("такси 12 и продукты 64")
    assert [(e.amount, e.category) for e in r] == [(12.0, "Транспорт"), (64.0, "Продукты")]


def test_comma_and_decimal():
    r = parse_simple("хлеб 2,5, молоко 3.20")
    assert [e.amount for e in r] == [2.5, 3.2]


def test_amount_first_and_currency():
    assert parse_simple("100 такси")[0].amount == 100
    assert parse_simple("обед 350 руб")[0].amount == 350


def test_thousands_space():
    assert parse_simple("аренда 1 200")[0].amount == 1200


def test_unknown_category():
    assert parse_simple("штука 5")[0].category == "Прочее"


@pytest.mark.parametrize("text", ["привет", "вчера потратил много на разное", "", "/stats", "кофе 0"])
def test_not_simple(text):
    assert parse_simple(text) is None


def test_two_without_separator():
    r = parse_simple("такси 12 продукты 64")
    assert [(e.description, e.amount) for e in r] == [("такси", 12.0), ("продукты", 64.0)]


def test_text_without_amounts_still_goes_to_llm():
    assert parse_simple("такси потом продукты") is None
