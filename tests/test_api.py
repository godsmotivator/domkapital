import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest
from aiohttp.test_utils import TestClient, TestServer

from app.access import app_path
from app.api import make_app, validate_init_data
from app.config import Settings
from app.db import Database


class FakeRates:
    """Pretends the market rate is 2.5 lari per unit, except for a missing currency."""
    async def get(self, code):
        return None if code == "KZT" else (2.5, "курс НБГ")

    async def board(self):
        return [{"code": "USD", "value": 2.5, "change": None, "source": "курс НБГ"},
                {"code": "SOL", "value": 250.0, "change": -1.5, "source": "курс CoinGecko"}]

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
    c = TestClient(TestServer(make_app(settings, db, None, None, FakeRates())))
    await c.start_server()
    yield c, db
    await c.close()
    await db.close()


def H(**kw):
    return {"X-Init-Data": init_data(**kw)}


async def test_requires_valid_telegram_user(client):
    c, _ = client
    assert (await c.get("/api/summary")).status == 404          # no signature: nothing here
    assert (await c.get("/api/summary", headers=H(tamper=True))).status == 401
    assert (await c.get("/api/summary", headers=H(user_id=777))).status == 401  # not in ALLOWED_USERS
    assert (await c.get("/api/summary", headers=H())).status == 200


async def test_bare_domain_is_empty_and_code_needs_a_member(client):
    c, _ = client
    for path in ("/", "/index.html", "/static/app.js", "/static/style.css", "/a/", "/a/wrong/"):
        r = await c.get(path)
        assert r.status == 404 and await r.text() == "", path
    base = app_path(TOKEN)
    shell = await (await c.get(base)).text()
    assert "telegram-web-app.js" in shell and "Domkapital" not in shell and "page-overview" not in shell
    assert (await c.post(base + "boot")).status == 404
    assert (await c.post(base + "boot", headers=H(user_id=777))).status == 404
    code = await (await c.post(base + "boot", headers=H())).json()
    assert "page-overview" in code["html"] and "<script" not in code["html"]
    assert "function openUsers" in code["js"] and code["css"]
    assert (await c.get("/healthz")).status == 200
    assert (await c.get("/healthz", headers={"X-Forwarded-For": "1.2.3.4"})).status == 404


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


async def test_savings_and_foreign_currency_through_api(client):
    c, db = client
    r = await c.post("/api/records", headers=H(), json={"amount": 100, "kind": "saving"})
    assert r.status == 200
    r = await c.post("/api/records", headers=H(), json={"amount": 20, "kind": "saving", "currency": "USD", "rate": 3})
    assert r.status == 200
    r = await c.post("/api/records", headers=H(), json={"amount": 30, "kind": "unsave"})
    assert r.status == 200
    s = await (await c.get("/api/summary?period=all", headers=H())).json()
    assert s["balance"] == -130
    assert (await (await c.get("/api/piggy", headers=H())).json())["total"] == 130
    assert (await (await c.get("/api/piggy", headers=H())).json())["worth"] == 120  # 20 $ now cost 50, not the 60 paid
    recs = (await (await c.get("/api/records?kind=saving&period=all", headers=H())).json())["records"]
    assert len(recs) == 3
    usd = next(x for x in recs if x["currency"] == "USD")
    assert (usd["amount"], usd["orig_amount"], usd["rate"], usd["symbol"]) == (60.0, 20.0, 3.0, "$")
    # correcting the rate re-prices the original sum
    assert (await c.patch(f"/api/records/{usd['id']}", headers=H(), json={"rate": 2.5})).status == 200
    assert (await db.get(5, usd["id"])).amount == 50.0
    # a plain GEL record cannot take a rate
    plain = next(x for x in recs if not x["currency"])
    assert (await c.patch(f"/api/records/{plain['id']}", headers=H(), json={"rate": 2})).status == 400


async def test_rate_endpoint_and_missing_rate(client):
    c, _ = client
    j = await (await c.get("/api/rate?code=usd", headers=H())).json()
    assert j["rate"] == 2.5
    assert (await c.get("/api/rate?code=XXX", headers=H())).status == 400
    r = await c.post("/api/records", headers=H(), json={"text": "такси 1000 тенге"})
    assert r.status == 422
    r = await c.post("/api/records", headers=H(), json={"text": "обед 10 usd по курсу 2.6"})
    assert r.status == 200


async def test_rate_service_prefers_nbg_then_falls_back():
    import httpx
    from app.rates import RateService

    def handler(request: httpx.Request) -> httpx.Response:
        if "nbg.gov.ge" in str(request.url):
            if "KZT" in str(request.url):
                return httpx.Response(200, json=[{"currencies": []}])
            return httpx.Response(200, json=[{"currencies": [{"code": "USD", "quantity": 1, "rate": 2.6}]}])
        return httpx.Response(200, json={"rates": {"KZT": 190.0}})

    svc = RateService("GEL", client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await svc.get("USD") == (2.6, "курс НБГ")
    rate, src = await svc.get("KZT")
    assert round(rate, 5) == round(1 / 190, 5) and src == "рыночный курс"
    assert await svc.get("GEL") == (1.0, "базовая валюта")

    def down(request):
        raise httpx.ConnectError("offline")
    dead = RateService("GEL", client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(down)))
    assert await dead.get("USD") is None


async def test_date_amount_filters_totals_and_clear_restore(client):
    c, db = client
    for text in ["кофе 5", "обед 50", "такси 20", "+1000 зарплата"]:
        await c.post("/api/records", headers=H(), json={"text": text})
    today = (await (await c.get("/api/summary?period=day", headers=H())).json())["today"]
    j = await (await c.get(f"/api/records?from={today}&to={today}&min=10&max=60", headers=H())).json()
    assert sorted(r["description"] for r in j["records"]) == ["обед", "такси"]
    assert j["totals"]["count"] == 2 and j["totals"]["expense"] == 70
    assert (await c.get("/api/records?from=2026-12-31&to=2026-01-01", headers=H())).status == 400
    assert (await (await c.get("/api/records?from=2000-01-01&to=2000-01-02", headers=H())).json())["records"] == []
    # a range in the past clears nothing, a dry run changes nothing
    r = await (await c.post("/api/clear", headers=H(), json={"from": "2000-01-01", "to": "2000-01-02"})).json()
    assert r["count"] == 0 and r["batch"] is None
    r = await (await c.post("/api/clear", headers=H(), json={"dry_run": True})).json()
    assert r["count"] == 4 and r["batch"] is None and len(await db.last(5, 10)) == 4
    # real clear of everything, then undo
    r = await (await c.post("/api/clear", headers=H(), json={})).json()
    assert r["count"] == 4 and r["batch"] and await db.last(5, 10) == []
    assert (await (await c.post("/api/restore", headers=H(), json={"batch": r["batch"]})).json())["restored"] == 4
    assert len(await db.last(5, 10)) == 4
    assert (await c.post("/api/restore", headers=H(), json={"batch": r["batch"]})).status == 404  # only once


async def test_tags_repeat_and_digest_setting_through_api(client):
    c, db = client
    r = await c.post("/api/records", headers=H(), json={"amount": 30, "category": "Здоровье", "description": "спортзал",
                                                        "tags": "#спорт", "note": "абонемент", "repeat": "month"})
    assert r.status == 200
    rules = (await (await c.get("/api/recurring", headers=H())).json())["rules"]
    assert len(rules) == 1 and rules[0]["when"].startswith("каждый месяц")
    rec = (await (await c.get("/api/records", headers=H())).json())["records"][0]
    assert (rec["tags"], rec["note"]) == ("спорт", "абонемент")
    assert (await c.patch(f"/api/records/{rec['id']}", headers=H(), json={"tags": "", "note": "x"})).status == 200
    assert (await db.get(5, rec["id"])).tags == ""
    assert (await c.post("/api/recurring", headers=H(), json={"record_id": rec["id"], "period": "week"})).status == 200
    assert (await c.delete(f"/api/recurring/{rules[0]['id']}", headers=H())).status == 200
    assert (await c.post("/api/settings", headers=H(), json={"digest": False})).status == 200
    assert (await (await c.get("/api/settings", headers=H())).json())["digest"] is False


async def test_own_categories_through_api(client):
    c, db = client
    r = await c.post("/api/categories", headers=H(), json={"name": "питомцы", "icon": "🐶", "keywords": "Корм"})
    assert r.status == 200
    cid = (await r.json())["id"]
    assert (await c.post("/api/categories", headers=H(), json={"name": "Питомцы", "icon": "🐱"})).status == 409
    assert (await c.post("/api/categories", headers=H(), json={"name": "Продукты", "icon": "🐱"})).status == 409
    assert (await c.post("/api/categories", headers=H(), json={"name": "", "icon": "🐱"})).status == 400
    await c.post("/api/records", headers=H(), json={"text": "корм 30"})
    assert (await db.last(5, 1))[0].category == "Питомцы"
    assert (await c.put("/api/budgets", headers=H(), json={"category": "Питомцы", "limit": 100})).status == 200
    s = await (await c.get("/api/summary?period=day", headers=H())).json()
    assert "Питомцы" in s["all_categories"] and s["custom_categories"][0]["icon"] == "🐶" and s["balance"] == -30
    assert (await c.patch(f"/api/categories/{cid}", headers=H(), json={"name": "Кот", "icon": "🐱"})).status == 200
    assert (await db.last(5, 1))[0].category == "Кот"
    assert (await c.delete(f"/api/categories/{cid}", headers=H())).status == 200
    assert (await db.last(5, 1))[0].category == "Прочее"


async def test_bills_through_api(client):
    c, db = client
    today = (await (await c.get("/api/summary?period=day", headers=H())).json())["today"]
    r = await c.post("/api/bills", headers=H(), json={"name": "Интернет", "amount": 50, "due_date": today, "period": "month"})
    assert r.status == 200
    bid = (await r.json())["id"]
    assert (await c.post("/api/bills", headers=H(), json={"name": "", "amount": 5, "due_date": today})).status == 400
    j = await (await c.get("/api/bills", headers=H())).json()
    assert j["bills"][0]["when"] == "сегодня" and j["month_total"] == 50
    s = await (await c.get("/api/summary?period=day", headers=H())).json()
    assert s["bills_due"][0]["name"] == "интернет"
    assert (await c.patch(f"/api/bills/{bid}", headers=H(), json={"name": "интернет", "amount": 60, "due_date": today, "period": "month"})).status == 200
    r = await c.post(f"/api/bills/{bid}/pay", headers=H(), json={"due": today})
    assert r.status == 200 and (await db.last(5, 1))[0].amount == 60
    assert (await c.post(f"/api/bills/{bid}/pay", headers=H(), json={"due": today})).status == 409
    assert (await c.delete(f"/api/bills/{bid}", headers=H())).status == 200


async def test_members_through_api_and_shared_guest_limits(client):
    c, db = client
    await db.add_member(7, 5, 5, "shared", "Guest")
    await db.add_member(8, 5, 8, "own", "Solo")
    await c.post("/api/records", headers=H(), json={"text": "кофе 8"})
    guest = await (await c.get("/api/records", headers=H(user_id=7))).json()
    solo = await (await c.get("/api/records", headers=H(user_id=8))).json()
    assert [r["description"] for r in guest["records"]] == ["кофе"] and solo["records"] == []
    assert (await c.post("/api/clear", headers=H(user_id=7), json={})).status == 403
    assert (await c.post("/api/clear", headers=H(user_id=8), json={"dry_run": True})).status == 200
    for uid in (7, 8):
        assert (await c.get("/api/members", headers=H(user_id=uid))).status == 403
    listed = (await (await c.get("/api/members", headers=H())).json())["members"]
    assert [m["name"] for m in listed] == ["Guest", "Solo"]
    assert (await c.delete("/api/members/7", headers=H())).status == 200
    assert (await c.get("/api/records", headers=H(user_id=7))).status == 401


async def test_piggy_moves_are_listed_but_not_counted(client):
    c, db = client
    await c.post("/api/records", headers=H(), json={"text": "+100 зарплата и кофе 8"})
    await c.post("/api/records", headers=H(), json={"amount": 500, "kind": "saving"})
    s = await (await c.get("/api/summary?period=all", headers=H())).json()
    assert s["balance"] == -408 and "saved" not in s and "savings_total" not in s
    history = await (await c.get("/api/records?period=all", headers=H())).json()
    assert history["totals"]["count"] == 3 and [r["kind"] for r in history["records"]].count("saving") == 1
    assert (await db.clear(5, dry_run=True))["count"] == 2   # clearing history leaves the piggy bank alone
    assert (await (await c.post("/api/clear", headers=H(), json={})).json())["count"] == 2
    assert (await (await c.get("/api/piggy", headers=H())).json())["total"] == 500   # untouched
    assert (await (await c.get("/api/summary?period=all", headers=H())).json())["balance"] == -500


async def test_rate_board(client):
    c, _ = client
    assert (await c.get("/api/rates")).status == 404                 # nothing without Telegram's signature
    j = await (await c.get("/api/rates", headers=H())).json()
    assert [r["code"] for r in j["rates"]] == ["GEL", "USD", "SOL"]
    assert j["rates"][2]["crypto"] and j["rates"][2]["name"] == "Solana" and j["rates"][1]["symbol"] == "$"


async def test_withdrawal_takes_the_money_really_received(client):
    c, db = client
    async def post(**body):
        assert (await c.post("/api/records", headers=H(), json=body)).status == 200
    async def records(kind):
        rows = (await (await c.get("/api/records?kind=saving&period=all", headers=H())).json())["records"]
        return [r for r in rows if r["kind"] == kind]

    await post(amount=2, kind="saving", currency="USD", rate=3)
    await post(amount=1.9, kind="unsave", currency="USD", received=4)  # sold, the fee already taken
    [out] = await records("unsave")
    assert (out["amount"], out["orig_amount"]) == (4.0, 1.9)
    # later: nothing is left at the exchange, so the crumbs go with this withdrawal
    r = await c.patch(f"/api/records/{out['id']}", headers=H(), json={"all": True, "received": 4.5})
    assert r.status == 200
    [out] = await records("unsave")
    assert (out["amount"], out["orig_amount"]) == (4.5, 2.0)
    assert await db.holdings(5) == [] or all(abs(q) < 1e-9 for _, q, _ in await db.holdings(5))
    assert (await c.patch(f"/api/records/{out['id']}", headers=H(), json={"received": 0})).status == 400

    await post(amount=5, kind="saving", currency="USD", rate=3)
    await post(amount=1, kind="unsave", currency="USD", all=True, received=12)
    last = max(await records("unsave"), key=lambda x: x["id"])
    assert (last["amount"], last["orig_amount"]) == (12.0, 5.0)
    r = await c.post("/api/records", headers=H(), json={"amount": 1, "kind": "unsave", "currency": "USD", "all": True})
    assert r.status == 400  # nothing of it is left
