"""«Мой путь» for the Mini App. The routes sit behind the same signature check as the rest of /api.

`request["me"]` is the person (habits are personal); `request["uid"]` is the ledger account,
used for the time zone, the main currency and the two habits that tick themselves.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from aiohttp import web

from .. import maincur
from ..currencies import SYMBOLS
from ..tz import user_tz
from . import store
from .catalog import CATALOG, GROUPS

BACK_DAYS, CALENDAR_DAYS = 31, 35


def _bad(code: str = "bad_request", status: int = 400) -> web.Response:
    return web.json_response({"error": code}, status=status)


def _number(value, lo: float = 0, hi: float = store.MAX_VALUE) -> float:
    number = float(value)
    if not lo <= number <= hi:   # NaN fails too
        raise ValueError("out of range")
    return number


def _id(value) -> int:
    text = str(value)
    if not (text.isascii() and text.isdigit() and len(text) <= 15):
        raise ValueError("bad id")
    return int(text)


def register(routes: web.RouteTableDef, db, settings, rates) -> None:
    async def body_of(request: web.Request) -> dict:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("not an object")
        return body

    async def today_of(account: int):
        tz = await user_tz(db, settings.timezone, account)
        return datetime.now(timezone.utc).astimezone(tz).date(), tz

    async def money_view(account: int):
        return await maincur.view(db, rates, account, settings.currency)

    @routes.get("/api/path")
    async def state(request: web.Request):
        me, account = request["me"], request["uid"]
        today, tz = await today_of(account)
        shown = await money_view(account)
        rows = await store.overview(db, me, account, tz, today)
        first = today - timedelta(days=CALENDAR_DAYS - 1)
        habits = [{**h, "days": sorted(d.isoformat() for d in h["days"] if d >= first),
                   "price": round(shown.show(h["price"]), 2), "saved": round(shown.show(h["saved"]), 2)} for h in rows]
        chosen = {h["slug"] for h in rows}
        return web.json_response({
            "today": today.isoformat(), "symbol": SYMBOLS.get(shown.code, shown.code), "habits": habits,
            "groups": GROUPS, "remind": await store.remind_on(db, me), "goals": await store.goals(db, me),
            "catalog": [{"slug": h.slug, "group": h.group, "icon": h.icon, "name": h.name,
                         "chosen": h.slug in chosen} for h in CATALOG]})

    @routes.post("/api/path/habit")
    async def add_habit(request: web.Request):
        body = await body_of(request)
        hid = await store.add_habit(db, request["me"], slug=str(body.get("slug") or "")[:20],
                                    name=str(body.get("name") or ""), icon=str(body.get("icon") or "⭐"))
        return web.json_response({"id": hid}) if hid else _bad("not_added")

    @routes.patch("/api/path/habit")
    async def edit_habit(request: web.Request):
        body = await body_of(request)
        target = _number(body["target"], 1) if "target" in body else None
        price = None
        if "price" in body:
            shown = await money_view(request["uid"])
            if shown.broken:
                return _bad("no_rate", 503)
            price = shown.lari(_number(body["price"], 0, 1e9))
        ok = await store.set_habit(db, request["me"], _id(body.get("id")), target, price)
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.delete("/api/path/habit")
    async def delete_habit(request: web.Request):
        ok = await store.remove_habit(db, request["me"], _id(request.query.get("id")))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.post("/api/path/mark")
    async def mark(request: web.Request):
        body = await body_of(request)
        h = await store.habit(db, request["me"], _id(body.get("id")))
        if h is None:
            return _bad("not_found", 404)
        today, _ = await today_of(request["uid"])
        day = date.fromisoformat(str(body.get("day") or today.isoformat()))
        if not today - timedelta(days=BACK_DAYS + 4) <= day <= today:
            return _bad("bad_day")
        await store.set_value(db, request["me"], h["id"], day, _number(body.get("value")))
        return web.json_response({"ok": True})

    @routes.post("/api/path/goal")
    async def add_goal(request: web.Request):
        body = await body_of(request)
        name = " ".join(str(body.get("name") or "").split())[:store.MAX_NAME]
        unit = str(body.get("unit") or "").strip()[:12]
        target = _number(body.get("target"), 0.01, 1e9)
        gid = await store.add_goal(db, request["me"], name, target, unit) if name else None
        return web.json_response({"id": gid}) if gid else _bad("not_added")

    @routes.patch("/api/path/goal")
    async def move_goal(request: web.Request):
        body = await body_of(request)
        ok = await store.move_goal(db, request["me"], _id(body.get("id")), _number(body.get("add"), -1e9, 1e9))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.delete("/api/path/goal")
    async def delete_goal(request: web.Request):
        ok = await store.delete_goal(db, request["me"], _id(request.query.get("id")))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.post("/api/path/remind")
    async def remind(request: web.Request):
        body = await body_of(request)
        await store.set_remind(db, request["me"], bool(body.get("on")))
        return web.json_response({"ok": True})
