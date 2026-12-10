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


@pytest.mark.parametrize("text,amount,kind,desc", [
    ("Заплата 50 тысяч.", 50000, "income", "заплата"),         # real voice transcript
    ("зарплата 50 тысяч", 50000, "income", "зарплата"),
    ("5к зп", 5000, "income", "зп"),
    ("зп 1.5 млн", 1500000, "income", "зп"),
    ("20 тыс. аренда", 20000, "expense", "аренда"),
    ("потратил 1,5к на такси", 1500, "expense", "такси"),
    ("полторы тысячи такси", 1500, "expense", "такси"),
    ("сто пятьдесят кофе", 150, "expense", "кофе"),
    ("две тысячи пятьсот на продукты", 2500, "expense", "продукты"),
    ("потратил 500 на обед", 500, "expense", "обед"),
    ("заплатил 300 за такси", 300, "expense", "такси"),
    ("заплатил за обед 500", 500, "expense", "обед"),
    ("купил хлеб за 40", 40, "expense", "хлеб"),
    ("аренда 1 200", 1200, "expense", "аренда"),   # thousands separator must not be touched
])
def test_voice_style_phrases(text, amount, kind, desc):
    e = parse_simple(text)[0]
    assert (e.amount, e.kind, e.description) == (amount, kind, desc)


def test_paid_is_not_salary_and_unclear_goes_to_llm():
    assert parse_simple("заплатил за такси 300")[0].kind == "expense"
    for t in ("пятьдесят тысяч", "потратил 500", "кофе 8 штук"):
        assert parse_simple(t) is None


def test_no_control_characters_in_sources():
    import pathlib
    for f in pathlib.Path("app").rglob("*"):
        if f.suffix in (".py", ".js", ".css", ".html"):
            bad = [c for c in f.read_text(encoding="utf-8") if ord(c) < 32 and c not in "\n\t\r"]
            assert not bad, f"{f}: {bad}"


def test_bonus_is_income():
    e = parse_simple("бонус 50")[0]
    assert (e.kind, e.category, e.amount) == ("income", "Доход", 50.0)


@pytest.mark.parametrize("text,amount,kind", [
    ("Бонус 50 лап.", 50, "income"),            # real voice transcript
    ("Зарплата 160 лар.", 160, "income"),       # real voice transcript
    ("кофе 8 лари", 8, "expense"),
    ("такси 12 ₾", 12, "expense"),
    ("обед 15 GEL", 15, "expense"),
    ("зарплата 3 тысячи лари", 3000, "income"),
    ("продукты 64.5 лари", 64.5, "expense"),
])
def test_lari_and_currency_words(text, amount, kind):
    e = parse_simple(text)[0]
    assert (e.amount, e.kind) == (amount, kind)


def test_currency_words_in_multi_item_phrase():
    r = parse_simple("такси 12 лари и продукты 64 лари")
    assert [(e.description, e.amount) for e in r] == [("такси", 12.0), ("продукты", 64.0)]
    r = parse_simple("такси 12 лари продукты 64 лари")
    assert [(e.description, e.amount) for e in r] == [("такси", 12.0), ("продукты", 64.0)]


@pytest.mark.parametrize("text,amount,desc,kind,cur,rate", [
    ("кофе 5 usd", 5, "кофе", "expense", "USD", None),
    ("кофе $5", 5, "кофе", "expense", "USD", None),
    ("обед 20 евро по курсу 3", 20, "обед", "expense", "EUR", 3.0),
    ("потратил 100 долларов на обед по курсу 2,7", 100, "обед", "expense", "USD", 2.7),
    ("+300 usd зарплата", 300, "зарплата", "income", "USD", None),
    ("в копилку 100", 100, "в копилку", "saving", None, None),
    ("копилка 50 долларов по курсу 2.65", 50, "в копилку", "saving", "USD", 2.65),
    ("отложил 200 лари", 200, "в копилку", "saving", None, None),
    ("из копилки 30", 30, "из копилки", "unsave", None, None),
])
def test_currency_rate_and_piggy(text, amount, desc, kind, cur, rate):
    e = parse_simple(text)[0]
    assert (e.amount, e.description, e.kind, e.currency, e.rate) == (amount, desc, kind, cur, rate)


def test_two_currencies_in_one_item_goes_to_llm():
    assert parse_simple("кофе 5 usd 3 eur") is None


@pytest.mark.parametrize("text,amount,cur", [
    ("в копилку 0.005 btc", 0.005, "BTC"),
    ("копилка 0,25 эфира", 0.25, "ETH"),
    ("отложил 100 usdt", 100, "USDT"),
    ("в копилку 2 биткоина по курсу 130000", 2, "BTC"),
])
def test_crypto_amounts(text, amount, cur):
    e = parse_simple(text)[0]
    assert (e.amount, e.currency, e.kind) == (amount, cur, "saving")


@pytest.mark.parametrize("text,code", [
    ("в копилку 3.5 салана", "SOL"), ("в копилку 3,5 соланы", "SOL"), ("в копилку 2 тон коин", "TON"),
    ("в копилку 0.1 биткаин", "BTC"), ("в копилку 5 лайт коин", "LTC"), ("в копилку 1 этериум", "ETH"),
])
def test_coin_names_as_speech_recognition_writes_them(text, code):
    assert parse_simple(text)[0].currency == code


@pytest.mark.parametrize("text", ["салон 50", "сало 5", "купил 2 тонны песка 300", "солонка 7"])
def test_lookalike_words_are_not_coins(text):
    assert all(e.currency is None for e in parse_simple(text) or [])


def test_model_answer_with_a_coin_as_description():
    from app.llm import parse_llm_json
    e = parse_llm_json('{"expenses":[{"amount":3.5,"description":"салана","category":"Копилка","kind":"saving"}]}')[0]
    assert (e.currency, e.description, e.amount) == ("SOL", "в копилку", 3.5)


def test_misheard_coin_name_does_not_stay_as_description():
    from app.llm import parse_llm_json
    e = parse_llm_json('{"expenses":[{"amount":2,"description":"тезера","kind":"saving","currency":"USDT"}]}')[0]
    assert (e.currency, e.description) == ("USDT", "в копилку")


@pytest.mark.parametrize("said,amounts", [
    ("Продукты 142, 21.", [142.21]), ("Продукты 142 21", [142.21]), ("кофе 3, 5", [3.5]), ("кофе три пять", [3.5]),
    ("кофе три и пять", [3.5]), ("кофе три с половиной", [3.5]), ("кофе три пятьдесят", [3.5]),
    ("кофе 3 запятая 5", [3.5]), ("кофе 3 точка 50", [3.5]), ("хлеб 50 тетри", [0.5]),
    ("продукты сто сорок два двадцать один", [142.21]), ("Продукты 142 лари 21 копейка.", [142.21]),
    ("кофе 3 лари 5 тетри", [3.05]), ("кофе 3 50 лари", [3.5]),
    ("такси 12, продукты 64", [12, 64]), ("кофе 3, 5 и такси 10", [3.5, 10]), ("такси 12 и продукты 64", [12, 64]),
    ("зарплата 1 200", [1200]), ("аренда двести пятьдесят", [250]), ("налог две тысячи пятьсот", [2500]),
    ("кино двадцать пять", [25]), ("обед тринадцать", [13]),
])
def test_sums_as_they_are_said_aloud(said, amounts):
    from app.parser import normalize_speech
    got = parse_simple(normalize_speech(said))
    assert got is not None and [e.amount for e in got] == amounts


def test_spoken_rules_leave_dates_alone():
    from app.parser import normalize_speech
    for text in ["оплатить интернет 50 15 числа", "каждый месяц 5 числа аренда 1200"]:
        assert normalize_speech(text) == text
