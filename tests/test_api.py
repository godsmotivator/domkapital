import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest
from aiohttp.test_utils import TestClient, TestServer

from app.api import make_app, validate_init_data
from app.config import Settings
from app.db import Database

TOKEN = "123456:TEST"


def init_data(user_id=5, token=TOKEN, auth_date=None, tamper=False):
    fields = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAA",
              "user": json.dumps({"id": user_id, "first_name": "T"}, ensure_ascii=False)}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        fields["user"] = json.dumps({"id": 999})
    return urlencode(fields)


def test_validate_init_data():
    assert validate_init_data(init_data(), TOKEN)["id"] == 5
    assert validate_init_data(init_data(token="1:OTHER"), TOKEN) is None      # wrong bot
    assert validate_init_data(init_data(tamper=True), TOKEN) is None          # altered payload
    assert validate_init_data(init_data(auth_date=1), TOKEN) is None          # too old
    assert validate_init_data("", TOKEN) is None and validate_init_data("hash=zz", TOKEN) is None


@pytest.fixture
async def client():
    db = Database(":memory:")
    await db.connect()
    settings = Settings(bot_token=TOKEN, timezone="Etc/GMT-4", allowed_users=frozenset({5}))
    c = TestClient(TestServer(make_app(settings, db, None)))
    await c.start_server()
    yield c, db
    await c.close()
    await db.close()


def H(**kw):
    return {"X-Init-Data": init_data(**kw)}


async def test_requires_valid_telegram_user(client):
    c, _ = client
    assert (await c.get("/api/summary")).status == 401
    assert (await c.get("/api/summary", headers=H(tamper=True))).status == 401
    assert (await c.get("/api/summary", headers=H(user_id=777))).status == 401  # not in ALLOWED_USERS
    assert (await c.get("/api/summary", headers=H())).status == 200


async def test_page_and_health_are_public(client):
    c, _ = client
    r = await c.get("/")
    assert r.status == 200 and "telegram-web-app.js" in await r.text()
    assert (await c.get("/healthz")).status == 200


async def test_add_summary_records_patch_delete(client):
    c, db = client
    r = await c.post("/api/records", headers=H(), json={"text": "кофе 8 и +100 кэшбэк"})
    assert (await r.json())["added"] == 2
    s = await (await c.get("/api/summary?period=month", headers=H())).json()
    assert s["expense"] == 8 and s["income"] == 100 and s["categories"][0]["name"] == "Кафе и рестораны"
    recs = (await (await c.get("/api/records", headers=H())).json())["records"]
    assert len(recs) == 2
    rid = recs[1]["id"]
    assert (await c.patch(f"/api/records/{rid}", headers=H(), json={"category": "Транспорт"})).status == 200
    assert (await c.patch(f"/api/records/{rid}", headers=H(), json={"category": "Нет такой"})).status == 400
    assert (await c.delete(f"/api/records/{rid}", headers=H())).status == 200
    assert (await c.delete(f"/api/records/{rid}", headers=H())).status == 404
    assert (await c.post("/api/records", headers=H(), json={"text": "привет"})).status == 422


async def test_cannot_touch_other_users_records(client):
    c, db = client
    other = await db.add(42, 10, "чужое", "Прочее")
    assert (await c.delete(f"/api/records/{other}", headers=H())).status == 404
    assert (await c.patch(f"/api/records/{other}", headers=H(), json={"category": "Прочее"})).status == 404
    assert await db.get(42, other) is not None


async def seed(db):
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    await db.add(5, 500, "обед", "Кафе и рестораны", now)
    await db.add(5, 64, "продукты", "Продукты", now - timedelta(days=1))
    await db.add(5, 12, "такси", "Транспорт", now - timedelta(days=2))
    await db.add(5, 50000, "зарплата", "Доход", now, "income")
    # a record from ~40 days ago, i.e. in an earlier period
    await db.add(5, 1000, "аренда", "Жильё", now - timedelta(days=40))


async def test_summary_extras(client):
    c, db = client
    await seed(db)
    s = await (await c.get("/api/summary?period=month", headers=H())).json()
    assert s["income"] == 50000 and s["expense"] >= 500 and s["prev"] is not None
    assert len(s["series"]) >= 28 and s["top"][0]["description"] in ("обед", "аренда")
    assert s["avg_per_day"] > 0 and "income_category" in s
    y = await (await c.get("/api/summary?period=year", headers=H())).json()
    assert len(y["series"]) == 12
    a = await (await c.get("/api/summary?period=all", headers=H())).json()
    assert a["prev"] is None and a["expense"] == 500 + 64 + 12 + 1000
    d = await (await c.get("/api/summary?period=day", headers=H())).json()
    assert d["series"] == [] and d["expense"] == 500
    back = await (await c.get("/api/summary?period=month&back=1", headers=H())).json()
    assert back["back"] == 1 and back["label"] != s["label"]


async def test_history_filters_and_paging(client):
    c, db = client
    await seed(db)
    allr = await (await c.get("/api/records?limit=100", headers=H())).json()
    assert len(allr["records"]) == 5 and allr["has_more"] is False
    inc = await (await c.get("/api/records?kind=income", headers=H())).json()
    assert [r["description"] for r in inc["records"]] == ["зарплата"]
    q = await (await c.get("/api/records?q=ПРОД", headers=H())).json()  # case-insensitive
    assert [r["description"] for r in q["records"]] == ["продукты"]
    cat = await (await c.get("/api/records?category=Транспорт", headers=H())).json()
    assert len(cat["records"]) == 1
    page = await (await c.get("/api/records?limit=2", headers=H())).json()
    assert len(page["records"]) == 2 and page["has_more"] is True
    page2 = await (await c.get("/api/records?limit=2&skip=4", headers=H())).json()
    assert len(page2["records"]) == 1 and page2["has_more"] is False
    # LIKE wildcards in the search box must be literal
    assert (await (await c.get("/api/records?q=%25", headers=H())).json())["records"] == []


async def test_structured_add_and_edit(client):
    c, db = client
    r = await c.post("/api/records", headers=H(), json={
        "amount": 250.5, "description": "Кино", "category": "Развлечения", "kind": "expense", "date": "2026-11-15"})
    assert r.status == 200
    rec = (await db.last(5, 1))[0]
    assert (rec.amount, rec.description, rec.category) == (250.5, "кино", "Развлечения")
    assert rec.created_at.startswith("2026-11-15T08:00")  # 12:00 in UTC+4
    assert (await c.post("/api/records", headers=H(), json={"amount": -5, "category": "Прочее"})).status == 400
    assert (await c.post("/api/records", headers=H(), json={"amount": 5, "category": "Нет"})).status == 400
    assert (await c.post("/api/records", headers=H(),
                         json={"amount": 5, "category": "Прочее", "date": "2999-01-01"})).status == 400
    inc = await c.post("/api/records", headers=H(), json={"amount": 100, "kind": "income", "category": "Прочее"})
    assert inc.status == 200 and (await db.last(5, 1))[0].category == "Доход"

    p = await c.patch(f"/api/records/{rec.id}", headers=H(),
                      json={"amount": 300, "description": "Театр", "category": "Развлечения", "date": "2026-11-16"})
    assert p.status == 200
    new = await db.get(5, rec.id)
    assert (new.amount, new.description) == (300.0, "театр") and new.created_at.startswith("2026-11-16T08:00")
    assert (await c.patch(f"/api/records/{rec.id}", headers=H(), json={"amount": 0})).status == 400
    assert (await c.patch(f"/api/records/{rec.id}", headers=H(), json={})).status == 400
    # picking «Доход» turns an expense into income, and any other category turns it back
    assert (await c.patch(f"/api/records/{rec.id}", headers=H(), json={"category": "Доход"})).status == 200
    assert (await db.get(5, rec.id)).kind == "income"
    assert (await c.patch(f"/api/records/{rec.id}", headers=H(), json={"category": "Прочее"})).status == 200
    assert (await db.get(5, rec.id)).kind == "expense"


async def test_budgets_settings_export(client):
    c, db = client
    assert (await c.put("/api/budgets", headers=H(), json={"category": "Продукты", "limit": 500})).status == 200
    s = await (await c.get("/api/summary", headers=H())).json()
    assert s["budgets"] == [{"category": "Продукты", "limit": 500.0, "spent": 0.0}]
    assert (await c.put("/api/budgets", headers=H(), json={"category": "Продукты", "limit": 0})).status == 200
    assert (await db.get_budgets(5)) == {}
    assert (await c.put("/api/budgets", headers=H(), json={"category": "Нет", "limit": 5})).status == 400

    st = await (await c.get("/api/settings", headers=H())).json()
    assert st["timezone"] == "Etc/GMT-4" and "Europe/Moscow" in st["timezones"]
    assert (await c.post("/api/settings", headers=H(), json={"timezone": "Europe/Moscow"})).status == 200
    assert (await db.get_tz(5)) == "Europe/Moscow"
    assert (await c.post("/api/settings", headers=H(), json={"timezone": "Mars/Base"})).status == 400
    assert (await c.post("/api/export", headers=H())).status == 503  # no bot in this test app


async def test_static_files(client):
    c, _ = client
    for path in ("/static/app.js", "/static/style.css"):
        assert (await c.get(path)).status == 200, path
