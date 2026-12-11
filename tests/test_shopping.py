import pytest
from aiogram.methods import EditMessageText

from app import shopchat, shopping
from app.db import Database
from tests.test_access import OWNER, w  # noqa: F401  (fixture)
from tests.test_api import H, client  # noqa: F401  (fixture)


@pytest.mark.parametrize("text,items", [
    ("купить молоко, хлеб и яйца", ["молоко", "хлеб", "яйца"]),
    ("Нужно купить соль", ["соль"]),
    ("в список порошок", ["порошок"]),
    ("добавь в список покупок: сок 2 пачки", ["сок 2 пачки"]),
    ("список покупок", []),
    ("что купить?", []),
])
def test_parse(text, items):
    assert shopping.parse(text) == items


@pytest.mark.parametrize("text", ["кофе 8", "купил молоко 5", "купить телевизор 500 до 20 числа", "купить", "список трат"])
def test_other_messages_are_left_alone(text):
    assert shopping.parse(text) is None


async def test_list_in_database():
    db = Database(":memory:")
    await db.connect()
    assert await db.shop_add(1, ["Молоко", "хлеб", "молоко"]) == ["Молоко", "хлеб"]
    milk, bread = await db.shop_list(1)
    assert not await db.shop_mark(2, milk["id"], True) and not await db.shop_delete(2, milk["id"])
    assert await db.shop_mark(1, milk["id"], True)
    assert [i["name"] for i in await db.shop_list(1)] == ["хлеб", "Молоко"]
    assert await db.shop_add(1, ["молоко"]) == ["молоко"]          # wanted again
    assert not any(i["done"] for i in await db.shop_list(1))
    assert await db.shop_add(2, ["чай"]) == ["чай"] and len(await db.shop_list(1)) == 2
    assert await db.shop_clear_done(1) == 0
    assert await db.shop_add(1, ["a", "b", "c"], limit=3) == ["a"]


async def test_list_in_chat(w):  # noqa: F811
    reply = (await w.say(OWNER, "купить молоко, хлеб"))[0]
    assert "Добавил в список: молоко, хлеб" in reply.text
    buttons = reply.reply_markup.inline_keyboard
    assert [row[0].text for row in buttons] == ["✓ молоко", "✓ хлеб"]
    calls = await w.press(OWNER, buttons[0][0].callback_data)
    edit = next(c for c in calls if isinstance(c, EditMessageText))
    assert [row[0].text for row in edit.reply_markup.inline_keyboard] == ["✓ хлеб"]
    again = (await w.say(OWNER, "список"))[0]
    assert [row[0].text for row in again.reply_markup.inline_keyboard] == ["✓ хлеб"]


async def test_list_through_api(client):  # noqa: F811
    c, db = client
    assert (await c.post("/api/shopping", json={"text": "сок, сыр"}, headers=H())).status == 200
    items = (await (await c.get("/api/shopping", headers=H())).json())["items"]
    assert (await c.patch(f"/api/shopping/{items[0]['id']}", json={"done": True}, headers=H())).status == 200
    assert (await c.post("/api/shopping/bought", json={"amount": -1}, headers=H())).status == 400
    first = await (await c.post("/api/shopping/bought", json={"amount": 12.5}, headers=H())).json()
    second = await (await c.post("/api/shopping/bought", json={"amount": 12.5}, headers=H())).json()
    assert first == {"removed": 1, "recorded": True} and second == {"removed": 0, "recorded": False}
    summary = await (await c.get("/api/summary?period=day", headers=H())).json()
    assert summary["shop_left"] == 1 and summary["expense"] == 12.5


LONG = """Яйца 30 шт
Картошка кг 5
Лук 3 кг
Болгарский красный и зеленый
Помидоры
Зелень всех видов
Мята тоже
Имбирь
Капуста
Лабне
Баклажан
Молоко
Творог
Сахар еще возьми
Сливочное масло президент
Масло аведовь
Фрукты много не бери по две или три
Филе
Маргарин для выпечки и соленный"""


def test_a_column_without_prices_is_a_list():
    names = shopping.parse(LONG)
    assert len(names) == 19 and names[:4] == ["Яйца 30 шт", "Картошка кг 5", "Лук 3 кг", "Болгарский красный и зеленый"]


@pytest.mark.parametrize("text,items", [
    ("молоко, хлеб, яйца 10 шт, кефир 3,2%", ["молоко", "хлеб", "яйца 10 шт", "кефир 3,2%"]),
    ("Список:\n1. молоко\n2) хлеб\n- сыр", ["молоко", "хлеб", "сыр"]),
    ("купить\nмолоко\nхлеб 2 кг", ["молоко", "хлеб 2 кг"]),
])
def test_other_shapes_of_a_list(text, items):
    assert shopping.parse(text) == items


@pytest.mark.parametrize("text", [
    "кофе 8\nтакси 12", "кофе 8, такси 12, обед 30", "кофе 8,5", "молоко\nхлеб 3\nсыр", "наличные 40, карта 25",
    "купил молоко, хлеб, сыр", "молоко", "молоко, хлеб", "+50000 зарплата", "куртка 50 $, носки, шапка",
])
def test_money_messages_are_not_a_list(text):
    assert shopping.parse(text) is None


async def test_pasted_list_goes_to_shopping(w):  # noqa: F811
    reply = (await w.say(OWNER, LONG))[0]
    assert "Купить: 19" in reply.text
    assert not (await w.db.totals(5, "0001-01-01")).get("expense")


async def test_list_typed_into_the_app_form(client):  # noqa: F811
    c, db = client
    r = await (await c.post("/api/records", json={"text": "молоко, хлеб и яйца"}, headers=H())).json()
    assert r == {"added": 0, "shopping": 3}


class Chat:
    def __init__(self):
        self.edits = []

    async def edit_message_text(self, **kwargs):
        self.edits.append(kwargs)


async def test_changes_made_in_the_app_redraw_the_chat_message():
    db = Database(":memory:")
    await db.connect()
    await db.shop_add(1, ["молоко", "хлеб"])
    assert await db.shop_remember_message(1, 100, 7) is None
    assert await db.shop_remember_message(1, 100, 9) == 7
    milk = (await db.shop_list(1))[0]
    await db.shop_mark(1, milk["id"], True)
    chat = Chat()
    await shopchat.sync(db, chat, 1)
    assert [(e["chat_id"], e["message_id"]) for e in chat.edits] == [(100, 9)]
    assert [r[0].text for r in chat.edits[0]["reply_markup"].inline_keyboard] == ["✓ хлеб"]
    await shopchat.sync(db, chat, 2)
    assert len(chat.edits) == 1
