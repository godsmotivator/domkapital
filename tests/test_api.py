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
