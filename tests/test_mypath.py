"""«Мой путь»: it must understand its own phrases and never take the money ones."""
from datetime import date, datetime, timedelta, timezone

import pytest
from aiogram.methods import SendMessage

from app.api import make_app
from app.mypath import doubt, phrases, store
from app.mypath.catalog import CATALOG
from app.mypath.chat import send_reminders
from app.offsite import owner_copy
from tests.test_api import H, client  # noqa: F401  (fixture)
from tests.test_bot import USER, h  # noqa: F401  (fixture)

ALL = [{"id": i, "slug": x.slug, "name": x.name} for i, x in enumerate(CATALOG, 1)]
SLUG = {h["id"]: h["slug"] for h in ALL}

MONEY = [
    "кофе 8", "такси 12 и продукты 64", "вчера обед 350", "+50000 зарплата", "в копилку 100", "из копилки 30",
    "отложил 20", "отложила в копилку 50", "вода 25", "вода 2.5", "купил воду 2", "зарядка 20", "тренировка 40",
    "абонемент в зал 80", "прогулка 15", "чтение 30", "медитация 10", "овощи 14", "фрукты 9", "сигареты 7",
    "алкоголь 30", "стакан сока 5", "2 стакана кофе 10", "учебник 45", "потратил 500 на еду из дома",
    "был в зале 30", "гулял с друзьями 60", "кроссовки для зарядки 120", "шаги 8000 лари за ремонт",
    "купить молоко, хлеб", "купить вода, зарядка", "молоко, зарядка, хлеб", "вода\nхлеб\nмолоко",
    "оплатить спортзал 50 15 числа каждый месяц", "дал в долг Гиоргию 100 до пятницы", "Гиоргий вернул 40",
    "на руках 40, на карте 25", "сколько ушло на такси в этом месяце?", "напиши, когда SOL будет выше 200",
    "не сделал зарядку", "курил", "каждый месяц 5 числа аренда 1200", "такси 12 #отпуск (из аэропорта)",
    "поездка в Стамбул лира", "день рождения Нино 5 мая", "новый конверт отпуск 500", "привет как дела",
]


@pytest.mark.parametrize("text", MONEY)
def test_money_messages_are_left_alone(text):
    assert phrases.find(text, ALL) is None


@pytest.mark.parametrize("text, slug, value", [
    ("Сделал зарядку.", "exercise", None), ("я сделала зарядку", "exercise", None), ("зарядка 10 минут", "exercise", 10),
    ("прошёл 8000 шагов", "steps", 8000), ("восемь тысяч шагов", "steps", 8000), ("выпил стакан воды", "water", 1),
    ("выпила два стакана воды", "water", 2), ("не курил", "nosmoke", None), ("не пил алкоголь", "noalcohol", None),
    ("без сладкого", "nosugar", None), ("пробежал 5 км", "workout", None), ("был в спортзале", "workout", None),
    ("лёг вовремя", "sleepearly", None), ("спал 7 часов", "sleep", 7), ("гулял 30 минут", "outdoor", 30),
    ("прочитал 12 страниц", "read", 12), ("помедитировал", "calm", None), ("еда из дома", "homefood", None),
    ("я прошел около 8000 шагов", "steps", 8000), ("сделал 6000 шагов", "steps", 6000), ("5000 шагов прошла", "steps", 5000),
    ("учился 20 минут", "learn", 20), ("записал все траты", "expenses", None), ("зарядка", "exercise", None),
])
def test_habit_phrases(text, slug, value):
    found = phrases.find(text, ALL)
    assert found and [SLUG[m.habit_id] for m in found.marks] == [slug]
    assert found.marks[0].value == value and found.rest == "" and found.marks[0].days_ago == 0


def test_mixed_message_keeps_the_money_part_and_its_day():
    found = phrases.find("такси 12 и сделал зарядку", ALL)
    assert found.rest == "такси 12" and SLUG[found.marks[0].habit_id] == "exercise"
    found = phrases.find("вчера сделал зарядку, такси 12", ALL)
    assert found.rest == "вчера такси 12" and found.marks[0].days_ago == 1
    found = phrases.find("кофе 8, не курил и прошел 5000 шагов", ALL)
    assert found.rest == "кофе 8" and len(found.marks) == 2


def test_only_chosen_habits_and_water_question():
    only = [a for a in ALL if a["slug"] == "exercise"]
    assert phrases.find("прошел 8000 шагов", only) is None and phrases.find("вода 2", only) is None
    assert phrases.find("вода 2", ALL).ask_water == 2
    assert phrases.find("сделал зарядку", []) is None
    own = [{"id": 1, "slug": "", "name": "Растяжка"}]
    assert phrases.find("растяжка", own) and phrases.find("сделала растяжку", own) is None
    assert phrases.find("растяжка 30", own) is None and phrases.find("сделал растяжка", own)


def test_streaks():
    today = date(2026, 12, 16)
    days = {today - timedelta(days=i) for i in range(1, 4)}
    assert store.streak("check", 1, days, today) == 3            # today is not over yet
    assert store.streak("check", 1, days | {today}, today) == 4
    assert store.streak("check", 1, {today - timedelta(days=2)}, today) == 0
    weeks = {date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9), date(2026, 11, 30), date(2026, 12, 1),
             date(2026, 12, 2)}
    assert store.streak("week", 3, weeks, today) == 2


async def test_without_habits_nothing_changes(h):  # noqa: F811
    bot, db = h
    assert "Не нашёл сумм" in await bot.say("сделал зарядку")
    assert "вода — 2" in await bot.say("вода 2")


async def test_chat_marks_and_money_together(h):  # noqa: F811
    bot, db = h
    for slug in ("exercise", "water", "expenses"):
        await store.add_habit(db, USER.id, slug=slug)
    assert "Зарядка: 10 из 10" in await bot.say("сделал зарядку")
    assert await db.last(USER.id) == []
    await bot.say("такси 12 и выпил стакан воды")
    assert [r.description for r in await db.last(USER.id)] == ["такси"]
    view = await bot.say("мой путь")
    assert "сегодня 2 из 3" in view and "✅ 🧾 Записать траты" in view   # ticked by the record itself
    water = next(x for x in await store.habits(db, USER.id) if x["slug"] == "water")
    await bot.press(f"pw:u:{water['id']}:{datetime.now(timezone.utc).date().isoformat()}:0")
    assert "0 из 8" in await bot.say("/path")


async def test_water_question_buttons(h):  # noqa: F811
    bot, db = h
    hid = await store.add_habit(db, USER.id, slug="water")
    assert "покупка или выпитая" in await bot.say("вода 2")
    assert await db.last(USER.id) == []
    await bot.press("pw:w:2")
    assert "2 из 8" in bot.session.texts()[-1]
    await bot.press("pw:money:2")
    assert [(r.description, r.amount) for r in await db.last(USER.id)] == [("вода", 2)]
    assert await store.value_of(db, hid, datetime.now(timezone(timedelta(hours=4))).date()) == 2


async def test_fault_in_path_does_not_stop_money(h, monkeypatch):  # noqa: F811
    bot, db = h

    async def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(store, "habits", broken)
    assert "кофе — 8 ₾" in await bot.say("кофе 8")


async def test_failed_mark_never_becomes_an_expense(h, monkeypatch):  # noqa: F811
    bot, db = h
    await store.add_habit(db, USER.id, slug="steps")

    async def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(store, "apply_mark", broken)
    assert "Не получилось отметить" in await bot.say("прошел 8000 шагов")
    assert await db.last(USER.id) == []
    await bot.say("прошел 8000 шагов, кофе 8")
    assert [r.description for r in await db.last(USER.id)] == ["кофе"]


def test_day_said_in_the_middle():
    found = phrases.find("я вчера прошел 8000 шагов", ALL)
    assert found.marks[0].days_ago == 1 and found.rest == ""


async def test_choosing_in_chat_and_reminder(h):  # noqa: F811
    bot, db = h
    assert "Выберите" in await bot.say("/path")
    await bot.press("pw:p:nosmoke")
    assert [x["slug"] for x in await store.habits(db, USER.id)] == ["nosmoke"]
    settings = bot_settings()
    evening = datetime(2026, 12, 16, 17, 30, tzinfo=timezone.utc)   # 21:30 at GMT+4
    before = len(bot.session.texts())
    await send_reminders(bot.bot, db, settings, evening.replace(hour=10))
    assert len(bot.session.texts()) == before
    await send_reminders(bot.bot, db, settings, evening)
    await send_reminders(bot.bot, db, settings, evening)
    sent = [m for m in bot.session.calls if isinstance(m, SendMessage) and "не отмечено" in (m.text or "")]
    assert len(sent) == 1 and sent[0].chat_id == USER.id


def bot_settings():
    from app.config import Settings
    return Settings(bot_token="123456:TEST", timezone="Etc/GMT-4")


async def test_api_and_people_are_separate(client):  # noqa: F811
    c, db = client
    assert (await c.get("/api/path")).status == 404
    assert (await c.get("/api/path", headers=H(user_id=777))).status == 401
    hid = (await (await c.post("/api/path/habit", json={"slug": "nosmoke"}, headers=H())).json())["id"]
    assert (await c.patch("/api/path/habit", json={"id": hid, "price": 7}, headers=H())).status == 200
    assert (await c.post("/api/path/mark", json={"id": hid, "value": 1}, headers=H())).status == 200
    state = await (await c.get("/api/path", headers=H())).json()
    assert state["habits"][0]["done"] and state["habits"][0]["saved"] == 7 and state["habits"][0]["streak"] == 1
    for bad in ({"id": hid, "value": "nan"}, {"id": hid, "value": 1, "day": "2001-01-01"}, {"id": "x", "value": 1}):
        assert (await c.post("/api/path/mark", json=bad, headers=H())).status == 400
    assert (await c.post("/api/path/mark", json={"id": 999, "value": 1}, headers=H())).status == 404
    gid = (await (await c.post("/api/path/goal", json={"name": "Бег", "target": 100, "unit": "км"}, headers=H())).json())["id"]
    await c.patch("/api/path/goal", json={"id": gid, "add": 5}, headers=H())
    state = await (await c.get("/api/path", headers=H())).json()
    assert state["goals"][0]["current"] == 5
    assert (await c.delete(f"/api/path/habit?id={hid}", headers=H())).status == 200
    again = (await (await c.post("/api/path/habit", json={"slug": "nosmoke"}, headers=H())).json())["id"]
    assert again == hid   # the history comes back

    await store.add_habit(db, 42, slug="water")   # another person's habit is out of reach and not in the copy
    other = (await store.habits(db, 42))[0]["id"]
    assert (await c.post("/api/path/mark", json={"id": other, "value": 1}, headers=H())).status == 404
    assert (await c.delete(f"/api/path/habit?id={other}", headers=H())).status == 404
    import os
    import sqlite3
    import tempfile
    fd, path = tempfile.mkstemp()
    os.write(fd, await owner_copy(db, 5))
    os.close(fd)
    conn = sqlite3.connect(path)
    assert {r[0] for r in conn.execute("SELECT user_id FROM path_habits")} == {5}
    conn.close()
    os.remove(path)


# --- wordings nobody taught the bot -----------------------------------------------------
@pytest.mark.parametrize("text", [
    "отжался 30 раз", "присел 50 раз", "подтянулся 10 раз", "планка 2 минуты", "пробежал 3",
    "прошел пешком 8000", "гулял в парке 40", "качал пресс 3 подхода", "вчера отжимался 20", "гулял с друзьями 60",
])
def test_unknown_activity_is_doubted(text):
    assert doubt.suspicious(text, [], {})


@pytest.mark.parametrize("text", [m for m in MONEY if m != "гулял с друзьями 60"] + [
    "парковка 2 часа 5", "такси 30 минут 15", "массаж 60 минут 80", "купил шагомер 40", "за час 20 лари",
    "пробежал 5 долларов", "кофе 2 раза 16",
])
def test_spending_is_not_doubted(text):
    assert not any(doubt.suspicious(part, [], {}) for part in phrases._SPLIT.split(text))


async def test_question_then_remembered(h):  # noqa: F811
    bot, db = h
    hid = await store.add_habit(db, USER.id, slug="exercise")
    today = datetime.now(timezone(timedelta(hours=4))).date()
    out = await bot.say("отжался 30 раз и кофе 8")
    assert [r.description for r in await db.last(USER.id)] == ["кофе"]
    assert any("привычка или трата" in (t or "") for t in bot.session.texts()) and out
    asked = [m for m in bot.session.calls if isinstance(m, SendMessage) and "привычка или трата" in m.text][-1]
    data = asked.reply_markup.inline_keyboard[0][0].callback_data
    await bot.press(data)
    await bot.press(data)   # a second press changes nothing
    assert await store.value_of(db, hid, today) == 10
    await store.set_value(db, USER.id, hid, today, 0)
    assert "Зарядка: 10 из 10" in await bot.say("отжался 50 раз")   # no question this time
    assert [r.description for r in await db.last(USER.id)] == ["кофе"]


async def test_answering_spending_records_it_and_stops_asking(h):  # noqa: F811
    bot, db = h
    await store.add_habit(db, USER.id, slug="exercise")
    assert "привычка или трата" in await bot.say("гулял в парке 40")
    assert await db.last(USER.id) == []
    data = [m for m in bot.session.calls if isinstance(m, SendMessage)][-1].reply_markup.inline_keyboard[-1][0]
    await bot.press(data.callback_data)
    assert [r.amount for r in await db.last(USER.id)] == [40]
    await bot.say("гулял в парке 25")
    assert sorted(r.amount for r in await db.last(USER.id)) == [25, 40]
