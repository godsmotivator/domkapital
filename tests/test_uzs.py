import pytest

from app.currencies import SYMBOLS, extract_currency


@pytest.mark.parametrize("text", ["такси 50000 сум", "такси 50000 сумов", "такси 50000 uzs", "такси 50000 сўм"])
def test_uzbek_sum(text):
    assert extract_currency(text)[1] == "UZS" and SYMBOLS["UZS"] == "сўм"


@pytest.mark.parametrize("text", ["на сумму 100", "100 сумка", "сумка 40", "перевод 5 сумма"])
def test_words_that_only_look_like_sum(text):
    assert extract_currency(text)[1] is None
