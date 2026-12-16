from app.categories import apply_custom, match_custom
from app.db import Database
from app.parser import parse_simple

PETS = [{"id": 1, "name": "Питомцы", "icon": "🐶", "keywords": "корм, ветеринар"}]


def test_own_category_matches_name_and_hints_and_beats_builtin():
    assert match_custom("корм коту", PETS) == "Питомцы"
    assert match_custom("питомцы", PETS) == "Питомцы"
    assert match_custom("кофе", PETS) is None
    kids = [{"id": 2, "name": "Дети", "icon": "🧸", "keywords": "садик, детский сад"}]
    assert match_custom("садику взнос", kids) == "Дети"
    assert match_custom("за детский сад", kids) == "Дети"
    assert apply_custom(parse_simple("ветеринар 50"), PETS)[0].category == "Питомцы"
    assert apply_custom(parse_simple("+500 корм"), PETS)[0].category == "Доход"  # income is not re-labelled


async def test_rename_and_delete_carry_records():
    db = Database(":memory:")
    await db.connect()
    cid = await db.add_category(5, "Питомцы", "🐶")
    rid = await db.add(5, 10, "корм", "Питомцы")
    await db.set_budget(5, "Питомцы", 100)
    await db.update_category(5, cid, "Кот", "🐱", "")
    assert (await db.get(5, rid)).category == "Кот" and await db.get_budgets(5) == {"Кот": 100.0}
    assert await db.delete_category(6, cid) is False          # someone else's
    await db.delete_category(5, cid)
    assert (await db.get(5, rid)).category == "Прочее" and await db.get_budgets(5) == {}
    await db.close()


async def test_balance_is_money_on_hand():
    db = Database(":memory:")
    await db.connect()
    await db.add(5, 160, "зарплата", "Доход", kind="income")
    await db.add(5, 52, "продукты", "Продукты")
    await db.add(5, 20, "в копилку", "Копилка", kind="saving")
    await db.add(5, 5, "из копилки", "Из копилки", kind="unsave")
    assert await db.balance(5) == 93.0           # money moved to the piggy bank leaves the balance
    await db.close()


def test_everyday_words_land_in_their_category():
    from app.categories import categorize
    for text, category in {"оплата квартиры": "Жильё", "дал жене": "Семья", "цветы жене": "Подарки", "мойка": "Машина",
                           "бензин": "Машина", "такси": "Транспорт", "интернет": "Связь", "газировка": "Продукты",
                           "газ": "Жильё", "замена масла": "Машина", "хачапури": "Кафе и рестораны",
                           "мужская стрижка": "Красота и уход", "стиральный порошок": "Дом и быт",
                           "штука": "Прочее"}.items():
        assert categorize(text) == category, text


async def test_a_correction_is_remembered_for_the_same_words():
    from app.categories import apply_learned
    db = Database(":memory:")
    await db.connect()
    rid = await db.add(5, 20, "видео с дрона", "Прочее")
    await db.set_category(5, rid, "Развлечения")
    learned = await db.learned(5)
    assert apply_learned(parse_simple("Видео с дрона 30"), learned)[0].category == "Развлечения"
    assert await db.learned(6) == {}
    await db.close()


def test_a_dictated_shopping_list_is_understood():
    from app import shopping
    assert shopping.parse("Список. Зелень и томатная паста.") == ["Зелень", "томатная паста"]
    assert shopping.parse("Зелень, томатная паста.") == ["Зелень", "томатная паста"]
    assert shopping.parse("список молоко") == ["молоко"]
    for other in ("список оплат", "кофе 8", "выпил воду, поел фрукты", "зелень", "привет, как дела",
                  "такси, кино"):
        assert not shopping.parse(other), other
