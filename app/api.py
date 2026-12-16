"""HTTP API + static files for the Telegram Mini App.

Every /api request must carry Telegram's signed `initData` (header X-Init-Data);
it is verified with the bot token, so only real Telegram users can call it, and
only those in ALLOWED_USERS if that list is set.
"""
from __future__ import annotations

import calendar
import hashlib
import hmac
import json
import logging
import re
import time
from collections import defaultdict
from datetime import date as date_cls, datetime, time as time_cls, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiohttp import web

from . import maincur
from . import alerts, bills, debts, extras, shopchat, shopping
from .access import INVITE_DAYS, MODES, Access, app_path
from .categories import OTHER, categorize, match_custom
from .categories import (ALL_CATEGORIES, EXTRA_CATEGORIES, INCOME, SAVINGS, UNSAVINGS, apply_custom, apply_learned,
                         kind_for_category)
from .currencies import CRYPTO, NAMES, SYMBOLS
from .config import Settings
from .db import Database, Row
from .llm import LLMClient, guess_unknown
from .mypath import web as path_web
from .parser import parse_simple
from .recurring import create_rules, describe, parse_command, rule_from_record, run_due
from .tags import extract_meta, normalize_tags
from .rates import RateService, convert, valuate
from .security import HEADERS, Alarm, RateLimiter, content_policy, extra_script
from .outlook import goal_progress, piggy_worth
from .periods import APP_PERIODS, MONTHS_GEN, period_range
from .tz import user_tz

log = logging.getLogger(__name__)
WEB_DIR = Path(__file__).parent / "web"
VALID_CATEGORIES = {*ALL_CATEGORIES, *EXTRA_CATEGORIES}
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
COMMON_TZ = ["Europe/Kaliningrad", "Europe/Moscow", "Europe/Samara", "Asia/Yekaterinburg", "Asia/Omsk",
             "Asia/Novosibirsk", "Asia/Krasnoyarsk", "Asia/Irkutsk", "Asia/Yakutsk", "Asia/Vladivostok",
             "Europe/Kyiv", "Europe/Minsk", "Asia/Almaty", "Asia/Tashkent", "Asia/Tbilisi", "Asia/Yerevan",
             "Asia/Baku", "Asia/Dubai", "Europe/Istanbul", "Europe/Berlin", "Europe/London", "UTC"]


def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400,
                       now: float | None = None) -> dict | None:
    """Return the Telegram user dict if initData is authentic and fresh, else None."""
    if not init_data or len(init_data) > 4096:
        return None
    items = parse_qsl(init_data, keep_blank_values=True)
    pairs = dict(items)
    if len(pairs) != len(items):  # a repeated field is never sent by Telegram
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), received.encode("utf-8", "replace")):
        return None
    try:
        age = (now or time.time()) - int(pairs.get("auth_date", "0"))
        if not -300 <= age <= max_age:
            return None
        user = json.loads(pairs["user"])
        return user if isinstance(user, dict) and type(user.get("id")) is int else None
    except (KeyError, ValueError, TypeError, RecursionError):
        return None


def build_series(period: str, rows: list[tuple[str, float]], since: str, until: str, tz) -> list[dict]:
    """Expense totals per day (week/month) or per month (year/all) for the bar chart."""
    local = [(datetime.fromisoformat(c).astimezone(tz), a) for c, a in rows]
    if period in ("week", "month"):
        sums: dict[date_cls, float] = defaultdict(float)
        for dt, a in local:
            sums[dt.date()] += a
        day = datetime.fromisoformat(since).astimezone(tz).date()
        end = datetime.fromisoformat(until).astimezone(tz).date()
        out = []
        while day < end:
            out.append({"key": day.isoformat(), "amount": sums.get(day, 0.0),
                        "label": WEEKDAYS[day.weekday()] if period == "week" else str(day.day)})
            day += timedelta(days=1)
        return out
    if period in ("year", "all"):
        sums_m: dict[tuple[int, int], float] = defaultdict(float)
        for dt, a in local:
            sums_m[(dt.year, dt.month)] += a
        if period == "year":
            year = datetime.fromisoformat(since).astimezone(tz).year
            keys = [(year, m) for m in range(1, 13)]
        else:
            keys = sorted(sums_m)
        return [{"key": f"{y}-{m:02d}", "amount": sums_m.get((y, m), 0.0), "label": MONTHS_GEN[m - 1]}
                for y, m in keys]
    return []


def as_id(value) -> int | None:
    text = str(value)
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 15 else None


def make_app(settings: Settings, db: Database, llm: LLMClient | None, bot=None,
             rates: RateService | None = None) -> web.Application:
    access = Access(db, settings.allowed_users)

    async def who(request: web.Request) -> tuple[dict, int, str] | None:
        """(Telegram user, account id, role) when the signed initData belongs to somebody with access."""
        user = validate_init_data(request.headers.get("X-Init-Data", ""), settings.bot_token)
        if not user:
            return None
        account, role = await access.account(user["id"])
        return (user, account, role) if account is not None else None

    forged, alarm = RateLimiter(30, 600), Alarm()
    per_user = RateLimiter(240, 60)
    costly = {"/api/export": RateLimiter(5, 600), "/api/path/export": RateLimiter(5, 600), "/api/invite": RateLimiter(10, 3600)}
    llm_minute, llm_day = RateLimiter(20, 60), RateLimiter(300, 86400)

    def client_ip(request: web.Request) -> str:  # nginx on this machine overwrites the header
        return request.headers.get("X-Forwarded-For") or request.remote or "?"

    async def rejected(request: web.Request, status: int) -> web.Response:
        """A request with a bad signature: slow the sender down and tell the owner about a wave."""
        ip = client_ip(request)
        if not forged.allow(ip):
            return web.Response(status=429)
        log.warning("Rejected request from %s: %s %s", ip, request.method, request.path[:40] if
                    request.path.startswith("/api/") else "app")
        if alarm.hit() and bot is not None:
            for owner in settings.allowed_users:
                try:
                    await bot.send_message(owner, "🛡 Кто-то настойчиво стучится в приложение с поддельной подписью. "
                                                  "Все попытки отклонены, делать ничего не нужно.")
                except Exception as e:
                    log.warning("Could not send the alarm: %s", e)
        if status == 404:
            return web.Response(status=404)
        return web.json_response({"error": "unauthorized"}, status=status)

    @web.middleware
    async def auth(request: web.Request, handler):
        if request.path.startswith("/api/"):
            if not request.headers.get("X-Init-Data"):
                return web.Response(status=404)  # a browser or a scanner: pretend there is nothing here
            found = await who(request)
            if found is None:
                return await rejected(request, 401)
            user, request["uid"], request["role"] = found
            request["me"] = user["id"]
            if not per_user.allow(user["id"]) or (request.path in costly and not costly[request.path].allow(user["id"])):
                return web.json_response({"error": "too_many_requests"}, status=429)
        try:
            return await handler(request)
        except web.HTTPException as e:
            return web.Response(status=e.status)
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError, RecursionError):
            # whatever slipped past validation: refuse, and keep the details in the log only
            log.warning("Bad input for %s %s", request.method, request.path[:60], exc_info=True)
            return web.json_response({"error": "bad_request"}, status=400)

    policy = content_policy(WEB_DIR)

    async def harden(request: web.Request, resp: web.StreamResponse) -> None:
        resp.headers.update(HEADERS)
        resp.headers["Content-Security-Policy"] = policy
        resp.headers["Server"] = "web"

    routes = web.RouteTableDef()
    path_web.register(routes, db, settings, rates, bot)  # «Мой путь»

    # The bare domain has no page. The app sits at an unguessable path and even there is an empty
    # shell: its code is handed out only after Telegram's signature of an invited user is checked.
    base = app_path(settings.bot_token)

    @routes.get(base)
    async def shell(request: web.Request):
        return web.FileResponse(WEB_DIR / "boot.html")

    @routes.post(base + "boot")
    async def boot(request: web.Request):
        if await who(request) is None:
            return await rejected(request, 404)
        page = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        body = page.split("<body>", 1)[1].split("</body>", 1)[0]
        return web.json_response({
            "html": re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.DOTALL),
            "css": (WEB_DIR / "style.css").read_text(encoding="utf-8"),
            "js": (WEB_DIR / "app.js").read_text(encoding="utf-8"),
            "extra": extra_script(WEB_DIR)})

    @routes.get("/healthz")
    async def health(request: web.Request):
        if "X-Forwarded-For" in request.headers:  # only for checks on the server itself, not through nginx
            return web.Response(status=404)
        return web.json_response({"ok": True})

    async def main_json(uid: int) -> dict:
        v = await maincur.view(db, rates, uid, settings.currency)
        return {"code": v.code, "symbol": v.symbol, "rate": v.rate, "source": v.source, "broken": v.broken}

    def rec_json(r: Row, tz) -> dict:
        local = datetime.fromisoformat(r.created_at).astimezone(tz)
        return {"id": r.id, "amount": r.amount, "description": r.description, "category": r.category,
                "kind": r.kind, "date": local.strftime("%Y-%m-%d"), "time": local.strftime("%H:%M"),
                "currency": r.currency, "orig_amount": r.orig_amount, "rate": r.rate, "tags": r.tags, "note": r.note,
                "usd_rate": r.usd_rate, "envelope": r.envelope, "symbol": SYMBOLS.get(r.currency, r.currency) if r.currency else None}

    def int_param(request: web.Request, name: str, default: int, lo: int, hi: int) -> int:
        try:
            return max(lo, min(hi, int(request.query.get(name, default))))
        except ValueError:
            return default

    async def when_from(uid: int, date_s, time_s, keep: datetime | None = None) -> datetime | None:
        """Build a UTC datetime from a local date (+ optional time) in the user's timezone."""
        tz = await user_tz(db, settings.timezone, uid)
        now_local = datetime.now(timezone.utc).astimezone(tz)
        if not date_s:
            return keep or now_local.astimezone(timezone.utc)
        try:
            d = date_cls.fromisoformat(str(date_s))
            if time_s:
                t = time_cls.fromisoformat(str(time_s))
            elif keep:
                t = keep.astimezone(tz).time().replace(second=0, microsecond=0)
            elif d == now_local.date():
                t = now_local.time().replace(second=0, microsecond=0)
            else:
                t = time_cls(12, 0)
        except ValueError:
            return None
        if d.year < 1970 or d > now_local.date() + timedelta(days=1):
            return None
        return datetime.combine(d, t, tzinfo=tz).astimezone(timezone.utc)

    def day_range(tz, date_from, date_to) -> tuple[str, str] | None:
        """Local dates (inclusive) -> UTC [since, until). Empty = open end. None = malformed or reversed."""
        since, until = "0001-01-01", "9999-12-31"
        try:
            if date_from:
                since = datetime.combine(date_cls.fromisoformat(str(date_from)), time_cls(0, 0), tzinfo=tz)                     .astimezone(timezone.utc).isoformat(timespec="seconds")
            if date_to:
                until = datetime.combine(date_cls.fromisoformat(str(date_to)) + timedelta(days=1), time_cls(0, 0),
                                         tzinfo=tz).astimezone(timezone.utc).isoformat(timespec="seconds")
        except (ValueError, OverflowError):
            return None
        return (since, until) if since < until else None

    def float_param(request: web.Request, name: str) -> float | None:
        try:
            v = float(request.query[name])
            return v if 0 <= v < 1e12 else None
        except (KeyError, ValueError):
            return None

    async def custom_names(uid: int) -> list[str]:
        return [c["name"] for c in await db.categories(uid)]

    # ---- overview -------------------------------------------------------------
    @routes.get("/api/summary")
    async def summary(request: web.Request):
        uid = request["uid"]
        period = request.query.get("period", "month")
        if period not in APP_PERIODS:
            period = "month"
        offset = -int_param(request, "back", 0, 0, 1200)
        tz = await user_tz(db, settings.timezone, uid)
        now = datetime.now(timezone.utc)
        since, until, label = period_range(period, now, tz, offset)
        rows = await db.stats(uid, since, until, "expense")
        totals = await db.totals(uid, since, until)
        expense, income = totals.get("expense", 0.0), totals.get("income", 0.0)

        prev = None
        if period != "all":
            ps, pu, plabel = period_range(period, now, tz, offset - 1)
            pt = await db.totals(uid, ps, pu)
            prev = {"label": plabel, "expense": pt.get("expense", 0.0), "income": pt.get("income", 0.0)}

        days = avg = forecast = None
        if period in ("week", "month", "year"):
            start_l = datetime.fromisoformat(since).astimezone(tz)
            end_l = datetime.fromisoformat(until).astimezone(tz)
            days = max(1, ((min(now.astimezone(tz), end_l) - start_l).days) + 1)
            avg = expense / days
            if period == "month" and offset == 0 and days >= 3:
                forecast = expense / days * calendar.monthrange(start_l.year, start_l.month)[1]

        series = build_series(period, await db.rows_in_range(uid, since, until), since, until, tz)
        msince, muntil, _ = period_range("month", now, tz, 0)
        budgets = [{"category": c, "limit": lim, "spent": await db.spent_in_category(uid, c, msince)}
                   for c, lim in (await db.get_budgets(uid)).items()]
        return web.json_response({
            "main": await main_json(uid),
            "currency": settings.currency, "period": period, "back": -offset, "label": label,
            "today": now.astimezone(tz).strftime("%Y-%m-%d"),
            "periods": APP_PERIODS, "income": income, "expense": expense, "prev": prev,
            "bills_due": [b for b in await bills.view(db, rates, settings.timezone, uid) if b["days_left"] <= 7],
            "balance": await db.balance(uid, until), "custom_categories": await db.categories(uid),
            "shop_left": sum(not i["done"] for i in await db.shop_list(uid)),
            "trip": await trip_view(uid),
            "avg_per_day": avg, "forecast": forecast, "series": series,
            "categories": [{"name": c, "amount": s, "count": n, "share": (s / expense if expense else 0)}
                           for c, s, n in rows],
            "top": [rec_json(r, tz) for r in await db.top(uid, since, until, 5)],
            "budgets": budgets, "tags": [{"name": t, "amount": a, "count": n}
                                          for t, a, n in await db.tag_stats(uid, since, until)], "all_categories": ALL_CATEGORIES + await custom_names(uid), "income_category": INCOME,
        })

    # ---- history --------------------------------------------------------------
    @routes.get("/api/records")
    async def records(request: web.Request):
        uid = request["uid"]
        tz = await user_tz(db, settings.timezone, uid)
        kind = request.query.get("kind")
        category = request.query.get("category")
        period = request.query.get("period", "all")
        since, until = "0001-01-01", "9999-12-31"
        custom = request.query.get("from") or request.query.get("to")
        if custom:  # own dates win over the period selector
            rng = day_range(tz, request.query.get("from"), request.query.get("to"))
            if rng is None:
                return web.json_response({"error": "bad_date"}, status=400)
            since, until = rng
        elif period in APP_PERIODS and period != "all":
            since, until, _ = period_range(period, datetime.now(timezone.utc), tz,
                                           -int_param(request, "back", 0, 0, 1200))
        limit = int_param(request, "limit", 30, 1, 100)
        flt = dict(q=request.query.get("q", "").strip()[:100],
                   kind=kind if kind in ("expense", "income", "saving") else None,
                   category=category if category in VALID_CATEGORIES or category in await custom_names(uid) else None, since=since, until=until,
                   min_amount=float_param(request, "min"), max_amount=float_param(request, "max"))
        rows = await db.search(uid, limit=limit + 1, offset=int_param(request, "skip", 0, 0, 100000), **flt)
        return web.json_response({"records": [rec_json(r, tz) for r in rows[:limit]], "has_more": len(rows) > limit,
                                  "totals": await db.filtered_totals(uid, **flt),
                                  "today": datetime.now(timezone.utc).astimezone(tz).strftime("%Y-%m-%d")})

    async def held_qty(uid: int, code: str) -> float:
        return next((q for c, q, _ in await db.holdings(uid) if c == code), 0.0)

    def money_received(body: dict) -> float | None:
        """What a piggy bank withdrawal really brought in, in lari: fees and the exchanger's rate included."""
        try:
            got = round(float(body["received"]), 2)
        except (KeyError, TypeError, ValueError):
            return None
        return got if 0 < got < 1e12 else None

    @routes.post("/api/records")
    async def add(request: web.Request):
        uid = request["uid"]
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        text = str(body.get("text", "")).strip()
        if text:  # quick text entry, same as in the chat
            if len(text) > 500:
                return web.json_response({"error": "too_long"}, status=400)
            wanted = shopping.parse(text)
            if wanted:
                added = await db.shop_add(uid, wanted, shopping.MAX_ITEMS)
                await shopchat.sync(db, bot, uid)
                return web.json_response({"added": 0, "shopping": len(added)})
            text, tags, note = extract_meta(text)
            repeat = parse_command(text)
            if repeat:
                text = repeat[2]
            custom = await db.categories(uid)
            items = parse_simple(text)
            if items is None and llm and text:
                if not (llm_minute.allow(uid) and llm_day.allow(uid)):
                    return web.json_response({"error": "too_many_requests"}, status=429)
                try:
                    items = await llm.parse_expenses(text, [c["name"] for c in custom])
                except Exception as e:
                    log.warning("LLM parse failed (api): %s", e)
                    return web.json_response({"error": "parse_failed"}, status=422)
            if not items:
                return web.json_response({"error": "no_amounts"}, status=422)
            learned = await db.learned(uid)
            items = apply_learned(apply_custom(items, custom), learned)
            if llm and any(e.kind == "expense" and e.category == OTHER for e in items) \
                    and llm_minute.allow(uid) and llm_day.allow(uid):
                items = await guess_unknown(llm, items, [c["name"] for c in custom], learned)
            now = datetime.now(timezone.utc)
            main = await db.main_currency(uid)
            if repeat:
                items = maincur.apply(items, main, str(body.get("text", "")))
                if await create_rules(db, rates, settings.timezone, uid, repeat[0], repeat[1], items, tags, note) is None:
                    return web.json_response({"error": "no_rate"}, status=422)
                await run_due(db, rates, settings.timezone, user_id=uid)
                return web.json_response({"added": len(items), "repeat": True})
            trip = await db.trip(uid)
            if trip and any(e.kind == "expense" for e in items):
                items = extras.apply_trip(items, trip, str(body.get("text", "")))
                tags = extras.add_tag(tags, extras.trip_tag(trip["name"]))
            items = maincur.apply(items, main, str(body.get("text", "")))
            converted = [await convert(e, rates) for e in items]
            if any(c is None for c in converted):
                return web.json_response({"error": "no_rate"}, status=422)
            for e, c in zip(items, converted):
                await db.add(uid, c.amount, e.description, e.category, now - timedelta(days=e.days_ago), e.kind,
                             c.currency, c.orig_amount, c.rate, tags=tags, note=note)
            return web.json_response({"added": len(items)})
        # structured entry from the form
        try:
            amount = round(float(body.get("amount")), 8)
        except (TypeError, ValueError):
            amount = 0
        kind = body.get("kind") if body.get("kind") in ("income", "saving", "unsave") else "expense"
        description = str(body.get("description") or "").strip()[:100].lower()
        category = {"income": INCOME, "saving": SAVINGS, "unsave": UNSAVINGS}.get(kind, body.get("category"))
        known = isinstance(category, str) and (category in VALID_CATEGORIES or category in await custom_names(uid))
        if not (0 < amount < 1e12) or not known:
            return web.json_response({"error": "bad_request"}, status=400)
        code = str(body.get("currency") or "").upper()
        code = code if code in SYMBOLS and code != "GEL" else None
        try:
            rate = round(float(body["rate"]), 10) if code and body.get("rate") else None
        except (TypeError, ValueError):
            rate = None
        if rate is not None and not (0 < rate < 1e9):
            return web.json_response({"error": "bad_rate"}, status=400)
        from .parser import Expense
        if kind == "unsave" and code:
            if body.get("all"):  # everything went out: no crumbs of the coin stay behind
                amount = round(await held_qty(uid, code), 8)
                if amount <= 0:
                    return web.json_response({"error": "nothing_held"}, status=400)
            got = money_received(body)
            if got:
                rate = got / amount
        trip = await db.trip(uid) if kind == "expense" else None
        conv = await convert(Expense(amount, description, category, kind, 0, code, rate), rates)
        if conv is None:
            return web.json_response({"error": "no_rate"}, status=422)
        when = await when_from(uid, body.get("date"), body.get("time"))
        if when is None:
            return web.json_response({"error": "bad_date"}, status=400)
        default_desc = {"income": "доход", "saving": "в копилку", "unsave": "из копилки"}.get(kind, (category or "").lower())
        try:  # «undo delete» sends back the dollar rate the record was bought at
            usd_rate = float(body["usd_rate"]) if body.get("usd_rate") else None
        except (TypeError, ValueError):
            usd_rate = None
        if usd_rate is not None and not (0 < usd_rate < 1e6):
            usd_rate = None
        rec_id = await db.add(uid, conv.amount, description or default_desc, category, when, kind,
                              conv.currency, conv.orig_amount, conv.rate,
                              tags=extras.add_tag(normalize_tags(body.get("tags")), extras.trip_tag(trip["name"])) if trip
                              else normalize_tags(body.get("tags")),
                              note=str(body.get("note") or "").strip()[:200], usd_rate=usd_rate,
                              envelope=await own_envelope(uid, body.get("envelope")) if kind in ("saving", "unsave") else None)
        if body.get("repeat") in ("week", "month"):
            await rule_from_record(db, settings.timezone, uid, rec_id, body["repeat"])
        return web.json_response({"added": 1})

    @routes.post("/api/reconcile")
    async def reconcile(request: web.Request):
        """The user says how much money they really have; `as_expense` books a shortfall as spending."""
        try:
            body = await request.json()
            actual = float(body["actual"])
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if not 0 <= actual < 1e12:
            return web.json_response({"error": "bad_amount"}, status=400)
        diff, rec_id = await db.reconcile(request["uid"], round(actual, 2))
        if rec_id and diff < 0 and body.get("as_expense") is True:
            await db.adjust_to_expense(request["uid"], rec_id)
        return web.json_response({"diff": diff, "balance": await db.balance(request["uid"])})

    @routes.post("/api/clear")
    async def clear(request: web.Request):
        """Delete history for a date range (or everything). `dry_run` only counts. Undo with /api/restore."""
        if request["role"] == "shared":  # guests of a shared ledger cannot wipe it
            return web.json_response({"error": "forbidden"}, status=403)
        uid = request["uid"]
        try:
            body = await request.json()
            assert isinstance(body, dict)
        except (ValueError, AssertionError):
            return web.json_response({"error": "bad_request"}, status=400)
        tz = await user_tz(db, settings.timezone, uid)
        rng = day_range(tz, body.get("from"), body.get("to"))
        if rng is None:
            return web.json_response({"error": "bad_date"}, status=400)
        res = await db.clear(uid, *rng, dry_run=bool(body.get("dry_run")))
        return web.json_response(res)

    @routes.post("/api/restore")
    async def restore(request: web.Request):
        if request["role"] == "shared":
            return web.json_response({"error": "forbidden"}, status=403)
        try:
            batch = str((await request.json()).get("batch", ""))
        except (ValueError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        n = await db.restore(request["uid"], batch)
        return web.json_response({"restored": n}, status=200 if n else 404)

    @routes.delete("/api/records/{rid}")
    async def delete(request: web.Request):
        rid = as_id(request.match_info["rid"])
        if rid is None:
            return web.json_response({"error": "bad_id"}, status=400)
        row = await db.delete(request["uid"], rid)
        return web.json_response({"deleted": bool(row)}, status=200 if row else 404)

    @routes.patch("/api/records/{rid}")
    async def patch(request: web.Request):
        uid = request["uid"]
        try:
            rid = int(as_id(request.match_info["rid"]))
            body = await request.json()
            assert isinstance(body, dict)
        except (ValueError, AssertionError):
            return web.json_response({"error": "bad_request"}, status=400)
        row = await db.get(uid, rid)
        if row is None:
            return web.json_response({"error": "not_found"}, status=404)
        if row.kind == "adjust":  # a correction can only be deleted
            return web.json_response({"error": "bad_request"}, status=400)
        fields: dict = {}
        if "category" in body:
            cat = body["category"]
            if not isinstance(cat, str) or (cat not in VALID_CATEGORIES and cat not in await custom_names(uid)):
                return web.json_response({"error": "bad_category"}, status=400)
            fields["category"] = cat
        if "amount" in body:
            try:
                amount = round(float(body["amount"]), 2)
            except (TypeError, ValueError):
                amount = 0
            if not (0 < amount < 1e12):
                return web.json_response({"error": "bad_amount"}, status=400)
            fields["amount"] = amount
        if "rate" in body:
            try:
                rate = round(float(body["rate"]), 10)
            except (TypeError, ValueError):
                rate = 0
            if not (0 < rate < 1e9) or not row.currency:
                return web.json_response({"error": "bad_rate"}, status=400)
            fields["rate"] = rate
        if "tags" in body:
            fields["tags"] = normalize_tags(body["tags"])
        if "note" in body:
            fields["note"] = str(body["note"] or "").strip()[:200]
        if "description" in body:
            desc = str(body["description"]).strip()[:100].lower()
            if not desc:
                return web.json_response({"error": "bad_description"}, status=400)
            fields["description"] = desc
        if row.kind == "unsave" and row.currency and row.orig_amount and (body.get("all") or "received" in body):
            qty = row.orig_amount
            if body.get("all"):
                qty = round(qty + await held_qty(uid, row.currency), 8)
                if qty <= 0:
                    return web.json_response({"error": "bad_request"}, status=400)
                fields["orig"] = qty
            if "received" in body:
                got = money_received(body)
                if not got:
                    return web.json_response({"error": "bad_amount"}, status=400)
                fields["rate"] = got / qty
                fields.pop("amount", None)
        if body.get("date"):
            keep = datetime.fromisoformat(row.created_at)
            when = await when_from(uid, body["date"], body.get("time"), keep=keep)
            if when is None:
                return web.json_response({"error": "bad_date"}, status=400)
            fields["created_at"] = when.astimezone(timezone.utc).isoformat(timespec="seconds")
        if not fields:
            return web.json_response({"error": "nothing_to_change"}, status=400)
        await db.update_record(uid, rid, **fields)
        return web.json_response({"ok": True})

    # ---- budgets, settings, export ----------------------------------------------
    @routes.put("/api/budgets")
    async def put_budget(request: web.Request):
        try:
            body = await request.json()
            category, limit = body["category"], float(body["limit"])
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if category not in ALL_CATEGORIES + await custom_names(request["uid"]) or not (0 <= limit < 1e12):
            return web.json_response({"error": "bad_request"}, status=400)
        await db.set_budget(request["uid"], category, round(limit, 2))
        return web.json_response({"ok": True})

    @routes.get("/api/piggy")
    async def piggy(request: web.Request):
        uid = request["uid"]
        tz = await user_tz(db, settings.timezone, uid)
        holdings = await valuate(await db.holdings(uid), rates)
        costs, usd = await db.usd_costs(uid), await rates.get("USD") if rates else None
        for h in holdings:  # what was paid, in dollars of the day of each purchase
            dollars, rest = costs.get(None if h["code"] == "GEL" else h["code"], (0.0, 0.0))
            h["cost_usd"] = dollars + (rest / usd[0] if usd else 0) if usd or not rest else None
        return web.json_response({
            "currency": settings.currency, "today": datetime.now(timezone.utc).astimezone(tz).strftime("%Y-%m-%d"),
            "goal": await goal_progress(db, rates, settings.timezone, uid),
            "total": await db.savings_total(uid), "worth": piggy_worth(holdings), "holdings": holdings, "custom_categories": await db.categories(uid),
            "all_categories": ALL_CATEGORIES + await custom_names(uid)})

    async def category_fields(request: web.Request, own_id: int | None = None):
        """Validated (name, icon, keywords) from the body, or an error response."""
        uid = request["uid"]
        try:
            body = await request.json()
            name = " ".join(str(body["name"]).split())[:24]
            icon = str(body["icon"]).strip()[:8]
            keywords = ", ".join(w.strip().lower() for w in str(body.get("keywords") or "").split(",") if w.strip())[:200]
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if not name or not icon:
            return web.json_response({"error": "bad_request"}, status=400)
        taken = [c.lower() for c in VALID_CATEGORIES]
        taken += [c["name"].lower() for c in await db.categories(uid) if c["id"] != own_id]
        if name.lower() in taken:
            return web.json_response({"error": "duplicate"}, status=409)
        return name[0].upper() + name[1:], icon, keywords

    @routes.post("/api/categories")
    async def category_add(request: web.Request):
        fields = await category_fields(request)
        if isinstance(fields, web.Response):
            return fields
        if len(await db.categories(request["uid"])) >= 40:
            return web.json_response({"error": "too_many"}, status=400)
        cat_id = await db.add_category(request["uid"], *fields)
        return web.json_response({"id": cat_id, "name": fields[0], "icon": fields[1], "keywords": fields[2]})

    @routes.patch("/api/categories/{cid}")
    async def category_edit(request: web.Request):
        cid = request.match_info["cid"]
        if as_id(cid) is None:
            return web.json_response({"error": "bad_id"}, status=400)
        fields = await category_fields(request, int(cid))
        if isinstance(fields, web.Response):
            return fields
        ok = await db.update_category(request["uid"], int(cid), *fields)
        return web.json_response({"id": int(cid), "name": fields[0], "icon": fields[1], "keywords": fields[2]},
                                 status=200 if ok else 404)

    @routes.delete("/api/categories/{cid}")
    async def category_delete(request: web.Request):
        cid = request.match_info["cid"]
        ok = as_id(cid) is not None and await db.delete_category(request["uid"], int(cid))
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    async def bill_fields(request: web.Request):
        """Validated bill from the body, or an error response."""
        try:
            body = await request.json()
            name = " ".join(str(body["name"]).split())[:60].lower()
            amount = round(float(body["amount"]), 8)
            due = date_cls.fromisoformat(str(body["due_date"])).isoformat()
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        period = body.get("period") or ""
        if not name or not (0 < amount < 1e12) or not isinstance(period, str) or period not in bills.PERIODS:
            return web.json_response({"error": "bad_request"}, status=400)
        category = body.get("category")
        own = await db.categories(request["uid"])
        if not isinstance(category, str) or category not in ALL_CATEGORIES + [c["name"] for c in own]:
            category = match_custom(name, own) or categorize(name)
        code = str(body.get("currency") or "").upper()
        code = code if code in SYMBOLS and code != "GEL" else None
        return dict(name=name, amount=amount, category=category or OTHER, due_date=due, period=period,
                    currency=code, rate=None)

    @routes.get("/api/bills")
    async def bill_list(request: web.Request):
        rows = await bills.view(db, rates, settings.timezone, request["uid"])
        for b in rows:
            b["symbol"] = SYMBOLS.get(b["currency"], b["currency"]) if b["currency"] else None
        known = [b["base_amount"] for b in rows if b["base_amount"] is not None and b["days_left"] <= 30]
        return web.json_response({"bills": rows, "month_total": round(sum(known), 2),
                                  "currency": settings.currency})

    @routes.post("/api/bills")
    async def bill_add(request: web.Request):
        fields = await bill_fields(request)
        if isinstance(fields, web.Response):
            return fields
        return web.json_response({"id": await db.add_bill(request["uid"], **fields)})

    @routes.patch("/api/bills/{bid}")
    async def bill_edit(request: web.Request):
        bid = request.match_info["bid"]
        fields = await bill_fields(request)
        if isinstance(fields, web.Response):
            return fields
        ok = as_id(bid) is not None and await db.update_bill(request["uid"], int(bid), **fields)
        return web.json_response({"ok": bool(ok)}, status=200 if ok else 404)

    @routes.delete("/api/bills/{bid}")
    async def bill_delete(request: web.Request):
        bid = request.match_info["bid"]
        ok = as_id(bid) is not None and await db.delete_bill(request["uid"], int(bid))
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    @routes.post("/api/bills/{bid}/pay")
    async def bill_pay(request: web.Request):
        bid = request.match_info["bid"]
        try:
            body = await request.json()
            due = str(body["due"])
            amount = round(float(body["amount"]), 8) if body.get("amount") else None
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if as_id(bid) is None or (amount is not None and not (0 < amount < 1e12)):
            return web.json_response({"error": "bad_request"}, status=400)
        status, info = await bills.pay(db, rates, settings.timezone, request["uid"], int(bid), due, amount)
        if status != "ok":
            return web.json_response({"error": status}, status=422 if status == "no_rate" else 409)
        return web.json_response({"record_id": info["record_id"], "amount": info["amount"],
                                  "next": info["next"].isoformat() if info["next"] else None})

    # ---- debts and the piggy bank goal ------------------------------------------
    def money_code(value) -> str | None:
        code = str(value or "").upper()
        return code if code in SYMBOLS and code != "GEL" else None

    @routes.get("/api/debts")
    async def debt_list(request: web.Request):
        rows = await debts.view(db, rates, settings.timezone, request["uid"])
        for d in rows:
            d["symbol"] = SYMBOLS.get(d["currency"], d["currency"]) if d["currency"] else None
        return web.json_response({
            "debts": rows, "currency": settings.currency,
            "owed_to_me": round(sum(d["base_remaining"] for d in rows if d["direction"] == "them"), 2),
            "i_owe": round(sum(d["base_remaining"] for d in rows if d["direction"] == "me"), 2)})

    @routes.post("/api/debts")
    async def debt_add(request: web.Request):
        try:
            body = await request.json()
            person = " ".join(str(body["person"]).split())[:40]
            amount = round(float(body["amount"]), 8)
            due = date_cls.fromisoformat(str(body["due_date"])).isoformat() if body.get("due_date") else None
            direction = str(body["direction"])
            code = money_code(body.get("currency"))
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if not person or not (0 < amount < 1e12) or direction not in ("them", "me"):
            return web.json_response({"error": "bad_request"}, status=400)
        rate = None
        if code:
            found = await rates.get(code) if rates else None
            if not found:
                return web.json_response({"error": "no_rate"}, status=422)
            rate = found[0]
        debt_id = await db.add_debt(request["uid"], person, amount, direction, code, rate, due,
                                    bool(body.get("moved", True)))
        return web.json_response({"id": debt_id})

    @routes.post("/api/debts/{did}/repay")
    async def debt_repay(request: web.Request):
        did = as_id(request.match_info["did"])
        try:
            body = await request.json()
            expected = float(body["remaining"])
            amount = float(body["amount"]) if body.get("amount") else expected
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if did is None or not (0 < amount < 1e12):
            return web.json_response({"error": "bad_request"}, status=400)
        left = await db.repay_debt(request["uid"], did, amount, expected)
        if left is None:
            return web.json_response({"error": "gone"}, status=409)
        return web.json_response({"remaining": left})

    @routes.delete("/api/debts/{did}")
    async def debt_delete(request: web.Request):
        did = as_id(request.match_info["did"])
        ok = did is not None and await db.delete_debt(request["uid"], did)
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    @routes.put("/api/goal")
    async def goal_set(request: web.Request):
        try:
            body = await request.json()
            amount = round(float(body["amount"]), 2)
            due = date_cls.fromisoformat(str(body["due_date"])).isoformat() if body.get("due_date") else None
            code = money_code(body.get("currency"))
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if not (0 < amount < 1e12):
            return web.json_response({"error": "bad_request"}, status=400)
        await db.set_goal(request["uid"], amount, code, due)
        return web.json_response({"ok": True})

    @routes.delete("/api/goal")
    async def goal_delete(request: web.Request):
        return web.json_response({"deleted": await db.delete_goal(request["uid"])})

    # ---- shopping list ---------------------------------------------------------
    @routes.get("/api/shopping")
    async def shop_get(request: web.Request):
        return web.json_response({"items": await db.shop_list(request["uid"]), "currency": settings.currency})

    @routes.post("/api/shopping")
    async def shop_post(request: web.Request):
        try:
            names = shopping.split_items(str((await request.json())["text"])[:2000])
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if not names:
            return web.json_response({"error": "bad_request"}, status=400)
        added = await db.shop_add(request["uid"], names, shopping.MAX_ITEMS)
        await shopchat.sync(db, bot, request["uid"])
        return web.json_response({"added": added})

    @routes.patch("/api/shopping/{sid}")
    async def shop_patch(request: web.Request):
        sid = as_id(request.match_info["sid"])
        try:
            done = bool((await request.json())["done"])
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "bad_request"}, status=400)
        ok = sid is not None and await db.shop_mark(request["uid"], sid, done)
        await shopchat.sync(db, bot, request["uid"])
        return web.json_response({"ok": bool(ok)}, status=200 if ok else 404)

    @routes.delete("/api/shopping/{sid}")
    async def shop_remove(request: web.Request):
        sid = as_id(request.match_info["sid"])
        ok = sid is not None and await db.shop_delete(request["uid"], sid)
        await shopchat.sync(db, bot, request["uid"])
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    @routes.post("/api/shopping/bought")
    async def shop_bought(request: web.Request):
        """Take the bought items off the list; with a sum, write it down as one expense."""
        try:
            raw = (await request.json()).get("amount")
            amount = round(float(raw), 2) if raw not in (None, "") else None
        except (ValueError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if amount is not None and not (0 < amount < 1e12):
            return web.json_response({"error": "bad_request"}, status=400)
        uid = request["uid"]
        names = [i["name"] for i in await db.shop_list(uid) if i["done"]]
        removed = await db.shop_clear_done(uid)
        await shopchat.sync(db, bot, uid)
        if removed and amount:   # only the request that really took the items off writes the expense
            await db.add(uid, amount, ("покупки: " + ", ".join(names))[:100], "Продукты")
        return web.json_response({"removed": removed, "recorded": bool(removed and amount)})

    # ---- envelopes, trips and dates -------------------------------------------
    async def trip_view(uid: int) -> dict | None:
        trip = await db.trip(uid)
        if not trip:
            return None
        totals = await extras.trip_totals(db, uid, trip)
        return {"name": trip["name"], "code": trip["code"], "symbol": SYMBOLS.get(trip["code"], trip["code"]),
                **{k: totals[k] for k in ("spent", "local", "count", "days", "categories")}}

    async def own_envelope(uid: int, value) -> int | None:
        return next((r["id"] for r in await db.envelopes(uid) if r["id"] == value), None) if value else None

    async def body_of(request: web.Request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def sum_of(value) -> float | None:
        try:
            number = round(float(value), 2)
        except (TypeError, ValueError):
            return None
        return number if 0 <= number < 1e12 else None

    def clean_name(value, size: int) -> str:
        return " ".join(str(value or "").split())[:size]

    @routes.get("/api/envelopes")
    async def envelope_list(request: web.Request):
        return web.json_response({"envelopes": await db.envelopes(request["uid"]), "currency": settings.currency})

    @routes.post("/api/envelopes")
    async def envelope_add(request: web.Request):
        body = await body_of(request)
        name, target = clean_name(body.get("name"), 30), sum_of(body.get("target") or 0)
        if not name or target is None:
            return web.json_response({"error": "bad_request"}, status=400)
        env_id = await db.add_envelope(request["uid"], name, target)
        if env_id is None:
            return web.json_response({"error": "exists"}, status=409)
        return web.json_response({"id": env_id})

    @routes.post("/api/envelopes/{eid}/move")
    async def envelope_move(request: web.Request):
        uid, body = request["uid"], await body_of(request)
        eid, amount, put = as_id(request.match_info["eid"]), sum_of(body.get("amount")), bool(body.get("put"))
        env = next((r for r in await db.envelopes(uid) if r["id"] == eid), None)
        if not env or not amount:
            return web.json_response({"error": "bad_request"}, status=400)
        if not put and amount > env["saved"]:
            return web.json_response({"error": "not_enough"}, status=409)
        await db.add(uid, amount, f"{'в конверт' if put else 'из конверта'}: {env['name']}",
                     SAVINGS if put else UNSAVINGS, None, "saving" if put else "unsave", envelope=env["id"])
        return web.json_response({"ok": True})

    @routes.delete("/api/envelopes/{eid}")
    async def envelope_remove(request: web.Request):
        eid = as_id(request.match_info["eid"])
        ok = eid is not None and await db.delete_envelope(request["uid"], eid)
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    @routes.post("/api/trip")
    async def trip_start(request: web.Request):
        body = await body_of(request)
        name, code = clean_name(body.get("name"), 30), str(body.get("code") or "").upper()
        if not name or code not in SYMBOLS or code == "GEL":
            return web.json_response({"error": "bad_request"}, status=400)
        await db.set_trip(request["uid"], name, code, datetime.now(timezone.utc).isoformat(timespec="seconds"))
        return web.json_response({"ok": True})

    @routes.delete("/api/trip")
    async def trip_stop(request: web.Request):
        await db.set_trip(request["uid"], None)
        return web.json_response({"ok": True})

    @routes.get("/api/events")
    async def event_list(request: web.Request):
        today = datetime.now(await user_tz(db, settings.timezone, request["uid"])).date()
        return web.json_response({"events": extras.event_view(await db.list_events(request["uid"]), today)})

    def event_of(body: dict) -> tuple | None:
        name = clean_name(body.get("name"), 60)
        try:
            day, month = int(body["day"]), int(body["month"])
            year = int(body["year"]) if body.get("year") else None
        except (ValueError, KeyError, TypeError):
            return None
        kind = body.get("kind") if body.get("kind") in tuple(extras.KINDS) else None
        return (name, day, month, year, kind) if name and extras.valid_date(day, month, year) else None

    @routes.post("/api/events")
    async def event_add(request: web.Request):
        event = event_of(await body_of(request))
        if event is None:
            return web.json_response({"error": "bad_request"}, status=400)
        event_id = await db.add_event(request["uid"], *event)
        if event_id is None:
            return web.json_response({"error": "too_many"}, status=409)
        return web.json_response({"id": event_id})

    @routes.put("/api/events/{vid}")
    async def event_edit(request: web.Request):
        vid, event = as_id(request.match_info["vid"]), event_of(await body_of(request))
        if event is None:
            return web.json_response({"error": "bad_request"}, status=400)
        ok = vid is not None and await db.update_event(request["uid"], vid, *event)
        return web.json_response({"updated": bool(ok)}, status=200 if ok else 404)

    @routes.delete("/api/events/{vid}")
    async def event_remove(request: web.Request):
        vid = as_id(request.match_info["vid"])
        ok = vid is not None and await db.delete_event(request["uid"], vid)
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    # ---- rate alerts ----------------------------------------------------------
    @routes.get("/api/alerts")
    async def alert_list(request: web.Request):
        rows = await db.list_alerts(request["uid"])
        found = await alerts.prices(rates) if rows else {}
        return web.json_response({"alerts": [
            {"id": r["id"], "code": r["code"], "quote": r["quote"], "direction": r["direction"], "price": r["price"],
             "now": alerts.price_in(found, r["code"], r["quote"])} for r in rows]})

    @routes.post("/api/alerts")
    async def alert_add(request: web.Request):
        try:
            body = await request.json()
            code, quote = str(body["code"]).upper(), str(body["quote"]).upper()
            price = float(body["price"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        if code not in SYMBOLS or quote not in SYMBOLS or code == quote or not (0 < price < 1e15):
            return web.json_response({"error": "bad_request"}, status=400)
        now = alerts.price_in(await alerts.prices(rates), code, quote)
        if now is None:
            return web.json_response({"error": "no_rate"}, status=422)
        if price == now:
            return web.json_response({"error": "same_price"}, status=409)
        direction = "above" if price > now else "below"  # the side the price has to come from
        alert_id = await db.add_alert(request["uid"], code, quote, direction, price, alerts.MAX_ALERTS)
        if alert_id is None:
            return web.json_response({"error": "too_many"}, status=409)
        return web.json_response({"id": alert_id, "direction": direction})

    @routes.delete("/api/alerts/{aid}")
    async def alert_remove(request: web.Request):
        aid = as_id(request.match_info["aid"])
        ok = aid is not None and await db.delete_alert(request["uid"], aid)
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    @routes.get("/api/recurring")
    async def recurring_list(request: web.Request):
        rules = await db.list_recurring(request["uid"])
        return web.json_response({"rules": [
            {"id": r["id"], "description": r["description"], "amount": r["amount"], "category": r["category"],
             "kind": r["kind"], "next_date": r["next_date"], "when": describe(r["period"], r["day"])}
            for r in rules]})

    @routes.post("/api/recurring")
    async def recurring_add(request: web.Request):
        try:
            body = await request.json()
            record_id, period = int(as_id(body["record_id"])), str(body["period"])
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "bad_request"}, status=400)
        rule_id = await rule_from_record(db, settings.timezone, request["uid"], record_id, period)
        if rule_id is None:
            return web.json_response({"error": "bad_request"}, status=400)
        return web.json_response({"id": rule_id})

    @routes.delete("/api/recurring/{rid}")
    async def recurring_delete(request: web.Request):
        rid = as_id(request.match_info["rid"])
        if rid is None:
            return web.json_response({"error": "bad_id"}, status=400)
        ok = await db.delete_recurring(request["uid"], rid)
        return web.json_response({"deleted": ok}, status=200 if ok else 404)

    @routes.get("/api/members")
    async def members_list(request: web.Request):
        if request["role"] != "owner":
            return web.json_response({"error": "forbidden"}, status=403)
        return web.json_response({"members": [
            {"id": m["user_id"], "name": m["name"], "mode": m["mode"], "mode_name": MODES[m["mode"]]}
            for m in await db.list_members() if m["owner_id"] == request["me"]]})

    @routes.post("/api/invite")
    async def invite(request: web.Request):
        if request["role"] != "owner":
            return web.json_response({"error": "forbidden"}, status=403)
        try:
            mode = str((await request.json())["mode"])
        except (ValueError, KeyError, TypeError):
            mode = ""
        if mode not in MODES or bot is None:
            return web.json_response({"error": "bad_request"}, status=400)
        payload = await access.invite(request["me"], mode)
        me = await bot.me()
        return web.json_response({"link": f"https://t.me/{me.username}?start={payload}", "days": INVITE_DAYS,
                                  "mode_name": MODES[mode]})

    @routes.delete("/api/members/{mid}")
    async def member_delete(request: web.Request):
        if request["role"] != "owner":
            return web.json_response({"error": "forbidden"}, status=403)
        mid = request.match_info["mid"]
        ok = as_id(mid) is not None and await db.remove_member(request["me"], int(mid))
        if ok and bot is not None:
            from aiogram.types import MenuButtonCommands
            try:
                await bot.set_chat_menu_button(chat_id=int(mid), menu_button=MenuButtonCommands())
            except Exception as e:
                log.warning("Could not remove the menu button: %s", e)
        return web.json_response({"deleted": bool(ok)}, status=200 if ok else 404)

    @routes.get("/api/rates")
    async def rate_board(request: web.Request):
        if rates is None:
            return web.json_response({"error": "unavailable"}, status=503)
        rows = [{**row, "symbol": SYMBOLS[row["code"]], "name": NAMES.get(row["code"], row["code"]),
                 "crypto": row["code"] in CRYPTO} for row in await rates.board() if row["code"] != "GEL"]
        gel = {"code": "GEL", "symbol": SYMBOLS["GEL"], "name": NAMES["GEL"], "value": 1.0, "change": None,
               "source": "", "crypto": False}
        return web.json_response({"base": "GEL", "rates": [gel, *rows]})

    @routes.get("/api/rate")
    async def get_rate(request: web.Request):
        code = request.query.get("code", "").upper()
        if code not in SYMBOLS or rates is None:
            return web.json_response({"error": "bad_currency"}, status=400)
        found = await rates.get(code)
        if found is None:
            return web.json_response({"error": "unavailable"}, status=503)
        return web.json_response({"code": code, "rate": round(found[0], 10), "source": found[1]})

    @routes.get("/api/settings")
    async def get_settings(request: web.Request):
        tz = await user_tz(db, settings.timezone, request["uid"])
        zones = COMMON_TZ if tz.key in COMMON_TZ else [tz.key, *COMMON_TZ]
        digest, _ = await db.digest_state(request["uid"])
        return web.json_response({"timezone": tz.key, "timezones": zones, "currency": settings.currency,
                                  "digest": digest, "role": request["role"],
                                  "evening": await db.evening_enabled(request["uid"]),
                                  "currencies": [{"code": c, "symbol": s, "name": NAMES.get(c, c), "crypto": c in CRYPTO}
                                                 for c, s in SYMBOLS.items()]})

    @routes.post("/api/settings")
    async def post_settings(request: web.Request):
        try:
            body = await request.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and "main" in body:
            if body["main"] not in maincur.CHOICES:
                return web.json_response({"error": "bad_currency"}, status=400)
            await db.set_main_currency(request["uid"], body["main"])
            return web.json_response({"ok": True, "main": await main_json(request["uid"])})
        if isinstance(body, dict) and "digest" in body:
            await db.set_digest(request["uid"], bool(body["digest"]))
            return web.json_response({"ok": True})
        if isinstance(body, dict) and "evening" in body:
            await db.set_evening(request["uid"], bool(body["evening"]))
            return web.json_response({"ok": True})
        try:
            name = str((await request.json()).get("timezone", ""))[:64]
            ZoneInfo(name)
        except (ValueError, ZoneInfoNotFoundError, AttributeError, OSError):
            return web.json_response({"error": "bad_timezone"}, status=400)
        await db.set_tz(request["uid"], name)
        return web.json_response({"ok": True})

    @routes.post("/api/chat/clear")
    async def clear_chat(request: web.Request):
        """Take today's conversation out of the caller's own chat with the bot. Records are not touched."""
        if bot is None:
            return web.json_response({"error": "unavailable"}, status=503)
        chat = request["me"]
        tz = await user_tz(db, settings.timezone, request["uid"])
        midnight = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        ids = await db.chat_since(chat, midnight.astimezone(timezone.utc).isoformat(timespec="seconds"))
        deleted = 0
        for start in range(0, len(ids), 100):
            part = ids[start:start + 100]
            try:
                await bot.delete_messages(chat, part)
                deleted += len(part)
            except TelegramBadRequest as e:  # already gone or too old: nothing left to do with them
                log.info("chat messages not deleted: %s", e)
            except TelegramAPIError as e:    # network trouble: keep them for the next try
                log.warning("chat clearing failed: %s", e)
                return web.json_response({"error": "unavailable"}, status=502)
            await db.chat_forget(chat, part)
        return web.json_response({"deleted": deleted})

    @routes.post("/api/export")
    async def export(request: web.Request):
        if bot is None:
            return web.json_response({"error": "unavailable"}, status=503)
        uid = request["uid"]
        from aiogram.types import BufferedInputFile
        tz = await user_tz(db, settings.timezone, uid)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        rng = day_range(tz, (body or {}).get("from"), (body or {}).get("to")) if isinstance(body, dict) else None
        data = await db.export_csv(uid, tz, *(rng or ("0001-01-01", "9999-12-31")))
        sent = await bot.send_document(request["me"], BufferedInputFile(data, filename="domkapital.csv"),
                                       caption="Выгрузка записей (откройте в Excel)")
        if sent is not None:
            await db.chat_remember(request["me"], sent.message_id)
        return web.json_response({"sent": True})

    app = web.Application(middlewares=[auth], client_max_size=64 * 1024)
    app.on_response_prepare.append(harden)
    app.add_routes(routes)
    return app
