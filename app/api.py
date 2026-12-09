"""HTTP API + static page for the Telegram Mini App.

Every /api request must carry Telegram's signed `initData` (header X-Init-Data);
it is verified with the bot token, so only real Telegram users can call it, and
only those in ALLOWED_USERS if that list is set.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web

from .categories import ALL_CATEGORIES
from .config import Settings
from .db import Database
from .llm import LLMClient
from .parser import parse_simple
from .periods import PERIODS, period_range
from .tz import user_tz

log = logging.getLogger(__name__)
WEB_DIR = Path(__file__).parent / "web"


def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400,
                       now: float | None = None) -> dict | None:
    """Return the Telegram user dict if initData is authentic and fresh, else None."""
    if not init_data:
        return None
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    try:
        if (now or time.time()) - int(pairs.get("auth_date", "0")) > max_age:
            return None
        user = json.loads(pairs["user"])
        return user if isinstance(user.get("id"), int) else None
    except (KeyError, ValueError):
        return None


def make_app(settings: Settings, db: Database, llm: LLMClient | None) -> web.Application:
    @web.middleware
    async def auth(request: web.Request, handler):
        if request.path.startswith("/api/"):
            user = validate_init_data(request.headers.get("X-Init-Data", ""), settings.bot_token)
            if not user or (settings.allowed_users and user["id"] not in settings.allowed_users):
                return web.json_response({"error": "unauthorized"}, status=401)
            request["uid"] = user["id"]
        return await handler(request)

    routes = web.RouteTableDef()

    @routes.get("/")
    async def index(request: web.Request):
        return web.FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @routes.get("/healthz")
    async def health(request: web.Request):
        return web.json_response({"ok": True})

    def rec_json(r, tz) -> dict:
        return {"id": r.id, "amount": r.amount, "description": r.description, "category": r.category,
                "kind": r.kind, "when": datetime.fromisoformat(r.created_at).astimezone(tz).strftime("%d.%m %H:%M")}

    @routes.get("/api/summary")
    async def summary(request: web.Request):
        uid = request["uid"]
        period = request.query.get("period", "month")
        if period not in PERIODS:
            period = "month"
        tz = await user_tz(db, settings.timezone, uid)
        now = datetime.now(timezone.utc)
        since, until, label = period_range(period, now, tz)
        rows = await db.stats(uid, since, until, "expense")
        totals = await db.totals(uid, since, until)
        expense = totals.get("expense", 0.0)
        msince, _, _ = period_range("month", now, tz)
        budgets = [{"category": c, "limit": lim, "spent": await db.spent_in_category(uid, c, msince)}
                   for c, lim in (await db.get_budgets(uid)).items()]
        return web.json_response({
            "currency": settings.currency, "period": period, "label": label,
            "periods": PERIODS, "income": totals.get("income", 0.0), "expense": expense,
            "categories": [{"name": c, "amount": s, "count": n, "share": (s / expense if expense else 0)}
                           for c, s, n in rows],
            "budgets": budgets, "all_categories": ALL_CATEGORIES,
        })

    @routes.get("/api/records")
    async def records(request: web.Request):
        uid = request["uid"]
        tz = await user_tz(db, settings.timezone, uid)
        try:
            limit = max(1, min(200, int(request.query.get("limit", "50"))))
        except ValueError:
            limit = 50
        return web.json_response({"records": [rec_json(r, tz) for r in await db.last(uid, limit)]})

    @routes.post("/api/records")
    async def add(request: web.Request):
        uid = request["uid"]
        try:
            text = str((await request.json()).get("text", "")).strip()
        except ValueError:
            text = ""
        if not text or len(text) > 500:
            return web.json_response({"error": "empty"}, status=400)
        items = parse_simple(text)
        if items is None and llm:
            try:
                items = await llm.parse_expenses(text)
            except Exception as e:
                log.warning("LLM parse failed (api): %s", e)
                return web.json_response({"error": "parse_failed"}, status=422)
        if not items:
            return web.json_response({"error": "no_amounts"}, status=422)
        now = datetime.now(timezone.utc)
        for e in items:
            await db.add(uid, e.amount, e.description, e.category, now - timedelta(days=e.days_ago), e.kind)
        return web.json_response({"added": len(items)})

    @routes.delete("/api/records/{rid}")
    async def delete(request: web.Request):
        try:
            rid = int(request.match_info["rid"])
        except ValueError:
            return web.json_response({"error": "bad_id"}, status=400)
        row = await db.delete(request["uid"], rid)
        return web.json_response({"deleted": bool(row)}, status=200 if row else 404)

    @routes.patch("/api/records/{rid}")
    async def patch(request: web.Request):
        try:
            rid = int(request.match_info["rid"])
            category = (await request.json()).get("category")
        except (ValueError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if category not in ALL_CATEGORIES:
            return web.json_response({"error": "bad_category"}, status=400)
        ok = await db.set_category(request["uid"], rid, category)
        return web.json_response({"ok": ok}, status=200 if ok else 404)

    app = web.Application(middlewares=[auth])
    app.add_routes(routes)
    return app
