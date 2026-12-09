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


def test_income_plus_and_words():
    a = parse_simple("+50000 зарплата")[0]
    assert (a.kind, a.amount, a.category) == ("income", 50000.0, "Доход")
    b = parse_simple("зарплата 50000")[0]
    assert b.kind == "income"
    c = parse_simple("+300")[0]
    assert (c.kind, c.amount) == ("income", 300.0)


def test_day_prefix():
    r = parse_simple("вчера обед 350")
    assert (r[0].days_ago, r[0].amount, r[0].kind) == (1, 350.0, "expense")
    assert parse_simple("позавчера кофе 5")[0].days_ago == 2
    assert parse_simple("кофе 5")[0].days_ago == 0


def test_mixed_income_and_expense():
    r = parse_simple("кофе 8 и +100 кэшбэк")
    assert [e.kind for e in r] == ["expense", "income"]


def test_day_word_per_item_and_for_whole_phrase():
    r = parse_simple("продукты 1500 и вчера кофе 200")
    assert [(e.description, e.days_ago) for e in r] == [("продукты", 0), ("кофе", 1)]
    r = parse_simple("вчера кофе 8 и такси 5")
    assert [e.days_ago for e in r] == [1, 1]
    r = parse_simple("вчера кофе 8 и позавчера такси 5")
    assert [e.days_ago for e in r] == [1, 2]
