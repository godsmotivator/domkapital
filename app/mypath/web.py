"""«Мой путь» for the Mini App. The routes sit behind the same signature check as the rest of /api.

`request["me"]` is the person (habits are personal); `request["uid"]` is the ledger account,
used for the time zone, the main currency and the two habits that tick themselves.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone

from aiohttp import web

from .. import maincur
from ..currencies import SYMBOLS
from ..tz import user_tz
from . import journal, meditation, memo, onthisday, remind, stats, store
from .catalog import CATALOG, COLORS, GROUPS, LOOK, PARTS

BACK_DAYS, CALENDAR_DAYS = 31, 35
_CLOCK = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_COLOR = re.compile(r"^#[0-9a-f]{6}$", re.IGNORECASE)
MAX_TIMES = 6


def _clock(value) -> str:
    text = str(value)
    if not _CLOCK.match(text):
        raise ValueError("bad time")
    return text


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _settings_of_habit(body: dict) -> dict:
    """The parts of a habit a person may change, each checked."""
    out: dict = {}
    if "color" in body:
        if not _COLOR.match(str(body["color"])):
            raise ValueError("bad colour")
        out["color"] = str(body["color"])
    if "days" in body:
        days = str(body["days"])
        if len(days) != 7 or set(days) - {"0", "1"} or "1" not in days:
            raise ValueError("bad days")
        out["days"] = days
    if "part" in body:
        if body["part"] not in PARTS:
            raise ValueError("bad part")
        out["part"] = body["part"]
    if "times" in body:
        times = body["times"]
        if not isinstance(times, list) or len(times) > MAX_TIMES:
            raise ValueError("bad times")
        out["times"] = ",".join(sorted({_clock(t) for t in times}))
    if "every" in body:
        every = int(body["every"])
        if every and not 30 <= every <= 720:
            raise ValueError("bad interval")
        out["every"] = every
    for key in ("start", "finish"):
        if key in body:
            out[key] = _clock(body[key])
    return out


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


def register(routes: web.RouteTableDef, db, settings, rates, bot=None) -> None:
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
        summary = stats.summary(rows, today)
        summary["saved"] = round(shown.show(summary["saved"]), 2)
        first = today - timedelta(days=CALENDAR_DAYS - 1)
        older = today - timedelta(days=stats.DAYS - 1)
        habits = []
        for h in rows:
            values = {d.isoformat(): v for d, v in h["values"].items() if d >= first}
            habits.append({
                **{k: v for k, v in h.items() if k not in ("values", "done_days", "off", "first", "user_id")},
                "log": values, "since": h["first"].isoformat(),
                "days_done": sorted(d.isoformat() for d in h["done_days"] if d >= older),
                "days_off": sorted(d.isoformat() for d in h["off"] if d >= older),
                "times": [t for t in h["times"].split(",") if t],
                "price": round(shown.show(h["price"]), 2), "saved": round(shown.show(h["saved"]), 2)})
        chosen = {h["slug"] for h in rows}
        prefs = await store.settings_of(db, me)
        return web.json_response({
            "today": today.isoformat(), "now": datetime.now(timezone.utc).astimezone(tz).strftime("%H:%M"),
            "tz": tz.key, "symbol": SYMBOLS.get(shown.code, shown.code), "habits": habits, "summary": summary,
            "groups": GROUPS, "parts": PARTS, "colors": COLORS, "goals": await store.goals(db, me),
            "remind": bool(prefs["remind"]), "evening": prefs["evening"], "morning": prefs["morning"],
            "onthisday": await onthisday.is_on(db, me),
            "catalog": [{"slug": h.slug, "group": h.group, "icon": h.icon, "name": h.name,
                         "color": LOOK[h.slug][1], "chosen": h.slug in chosen} for h in CATALOG]})

    @routes.post("/api/path/habit")
    async def add_habit(request: web.Request):
        body = await body_of(request)
        extra = _settings_of_habit(body)
        kind = "count" if body.get("kind") == "count" else "check"
        target = _number(body.get("target") or 1, 1) if kind == "count" else 1
        hid = await store.add_habit(db, request["me"], slug=str(body.get("slug") or "")[:20],
                                    name=str(body.get("name") or ""), icon=_text(body.get("icon"), 8) or "⭐",
                                    kind=kind, target=target, unit=_text(body.get("unit"), 12))
        if not hid:
            return _bad("not_added")
        await store.set_habit(db, request["me"], hid, **extra)
        return web.json_response({"id": hid})

    @routes.patch("/api/path/habit")
    async def edit_habit(request: web.Request):
        body = await body_of(request)
        me, hid = request["me"], _id(body.get("id"))
        fields = _settings_of_habit(body)
        old = await store.habit(db, me, hid)
        if old is None:
            return _bad("not_found", 404)
        if "target" in body:
            fields["target"] = _number(body["target"], 1)
        if "price" in body:
            shown = await money_view(request["uid"])
            if shown.broken:
                return _bad("no_rate", 503)
            fields["price"] = shown.lari(_number(body["price"], 0, 1e9))
        if not old["slug"]:   # only the person's own habits can be renamed
            if _text(body.get("name"), store.MAX_NAME):
                fields["name"] = _text(body["name"], store.MAX_NAME)
            if _text(body.get("icon"), 8):
                fields["icon"] = _text(body["icon"], 8)
        await store.set_habit(db, me, hid, **fields)
        return web.json_response({"ok": True})

    @routes.post("/api/path/skip")
    async def skip(request: web.Request):
        body = await body_of(request)
        h = await store.habit(db, request["me"], _id(body.get("id")))
        if h is None:
            return _bad("not_found", 404)
        today, _ = await today_of(request["uid"])
        day = date.fromisoformat(str(body.get("day") or today.isoformat()))
        if not today - timedelta(days=BACK_DAYS + 4) <= day <= today:
            return _bad("bad_day")
        await store.set_skip(db, request["me"], h["id"], day, bool(body.get("on")))
        return web.json_response({"ok": True})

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

    @routes.patch("/api/path/settings")
    async def prefs(request: web.Request):
        body = await body_of(request)
        me = request["me"]
        morning = (_clock(body["morning"]) if body["morning"] else "") if "morning" in body else None
        evening = _clock(body["evening"]) if "evening" in body else None
        if "onthisday" in body:
            await onthisday.switch(db, me, bool(body["onthisday"]))
        if "remind" in body:
            await store.set_setting(db, me, "remind", int(bool(body["remind"])))
        if morning is not None:
            await store.set_setting(db, me, "morning", morning)
        if evening is not None:
            await store.set_setting(db, me, "evening", evening)
        return web.json_response({"ok": True})

    # --- meditation -----------------------------------------------------------
    async def meditation_state(request: web.Request) -> dict:
        me = request["me"]
        today, tz = await today_of(request["uid"])
        bell = await meditation.bell_of(db, me)
        bell.pop("message_id")
        now = datetime.now(timezone.utc).astimezone(tz)
        times = meditation.bell_times(bell, me, today) if bell["on"] else []
        calm = next((h for h in await store.habits(db, me) if h["slug"] == "calm"), None)
        data = await meditation.view(db, me, today)
        for s in data["recent"]:
            s["time"] = datetime.fromisoformat(s.pop("at")).astimezone(tz).strftime("%H:%M")
        return {**data, "today": today.isoformat(), "bell": {**bell, "on": bool(bell["on"])},
                "left": sum(t > now.hour * 60 + now.minute for t in times), "calm_habit": bool(calm)}

    @routes.get("/api/path/meditation")
    async def meditation_get(request: web.Request):
        return web.json_response(await meditation_state(request))

    @routes.post("/api/path/session")
    async def session(request: web.Request):
        body = await body_of(request)
        seconds = int(_number(body.get("seconds"), meditation.MIN_SECONDS, meditation.MAX_SECONDS))
        me = request["me"]
        today, _ = await today_of(request["uid"])
        sid = await meditation.add_session(db, me, today, seconds, meditation.now_utc())
        calm = next((h for h in await store.habits(db, me) if h["slug"] == "calm"), None)
        if calm:   # the sitting counts for the habit too
            await store.apply_mark(db, me, calm, today, max(1, round(seconds / 60)))
        return web.json_response({"id": sid})

    @routes.patch("/api/path/session")
    async def session_mood(request: web.Request):
        body = await body_of(request)
        ok = await meditation.rate_session(db, request["me"], _id(body.get("id")),
                                           int(_number(body.get("mood", 0), 0, 5)), _text(body.get("note"), 200))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.delete("/api/path/session")
    async def session_delete(request: web.Request):
        ok = await meditation.delete_session(db, request["me"], _id(request.query.get("id")))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.patch("/api/path/bell")
    async def bell(request: web.Request):
        body = await body_of(request)
        fields: dict = {}
        if "on" in body:
            fields["on"] = int(bool(body["on"]))
        if "mode" in body:
            if body["mode"] not in ("random", "every"):
                raise ValueError("bad mode")
            fields["mode"] = body["mode"]
        if "every" in body:
            fields["every"] = int(_number(body["every"], 15, 480))
        if "count" in body:
            fields["count"] = int(_number(body["count"], 1, 12))
        for key in ("start", "finish"):
            if key in body:
                fields[key] = _clock(body[key])
        if "days" in body:
            fields["days"] = _settings_of_habit({"days": body["days"]})["days"]
        await meditation.set_bell(db, request["me"], **fields)
        return web.json_response({"ok": True})

    # --- the diary ------------------------------------------------------------
    def _entry_text(value) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > journal.MAX_ENTRY:
            raise ValueError("bad text")
        return value.strip()

    @routes.get("/api/path/journal")
    async def journal_get(request: web.Request):
        today, tz = await today_of(request["uid"])
        rows = await journal.entries(db, request["me"])
        for row in rows:
            row["time"] = datetime.fromisoformat(row.pop("at")).astimezone(tz).strftime("%H:%M")
        past = [{"label": label, "id": e["id"]} for label, e in onthisday.pick(rows, today)]
        return web.json_response({"today": today.isoformat(), "entries": rows, "memory": past[:6]})

    @routes.post("/api/path/journal")
    async def journal_add(request: web.Request):
        body = await body_of(request)
        text = _entry_text(body.get("text"))
        mood = int(_number(body.get("mood", 0), 0, 5))
        today, _ = await today_of(request["uid"])
        eid = await journal.add(db, request["me"], today, text, datetime.now(timezone.utc), mood)
        return web.json_response({"id": eid})

    @routes.patch("/api/path/journal")
    async def journal_edit(request: web.Request):
        body = await body_of(request)
        fields: dict = {}
        if "text" in body:
            fields["text"] = _entry_text(body["text"])
        if "mood" in body:
            fields["mood"] = int(_number(body["mood"], 0, 5))
        ok = await journal.update(db, request["me"], _id(body.get("id")), **fields)
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.delete("/api/path/journal")
    async def journal_delete(request: web.Request):
        ok = await journal.delete(db, request["me"], _id(request.query.get("id")))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    # --- ideas and notes ------------------------------------------------------
    def _kind(value) -> str:
        if value not in memo.KINDS:
            raise ValueError("bad kind")
        return value

    @routes.get("/api/path/memos")
    async def memos_get(request: web.Request):
        today, tz = await today_of(request["uid"])
        rows = await memo.memos(db, request["me"])
        for row in rows:
            row["time"] = datetime.fromisoformat(row.pop("at")).astimezone(tz).strftime("%H:%M")
        return web.json_response({"today": today.isoformat(), "memos": rows})

    @routes.post("/api/path/memos")
    async def memos_add(request: web.Request):
        body = await body_of(request)
        today, _ = await today_of(request["uid"])
        mid = await memo.add(db, request["me"], _kind(body.get("kind")), today, _entry_text(body.get("text")),
                             datetime.now(timezone.utc))
        return web.json_response({"id": mid})

    @routes.patch("/api/path/memos")
    async def memos_edit(request: web.Request):
        body = await body_of(request)
        fields: dict = {}
        if "text" in body:
            fields["text"] = _entry_text(body["text"])
        if "done" in body:
            fields["done"] = int(bool(body["done"]))
        if "kind" in body:
            fields["kind"] = _kind(body["kind"])
        ok = await memo.update(db, request["me"], _id(body.get("id")), **fields)
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.delete("/api/path/memos")
    async def memos_delete(request: web.Request):
        ok = await memo.delete(db, request["me"], _id(request.query.get("id")))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    # --- reminders about things to do -----------------------------------------
    def _task(body: dict, tz) -> tuple[str, datetime | None, str]:
        text = _text(body.get("text"), remind.MAX_TEXT)
        period = str(body.get("period") or "")
        if not text or period not in remind.PERIODS:
            raise ValueError("bad reminder")
        if body.get("day") == "" and not period:      # something to do, with no time
            return text, None, ""
        at = datetime.combine(date.fromisoformat(str(body.get("day"))),
                              time.fromisoformat(_clock(body.get("time"))), tz)
        now = datetime.now(timezone.utc)
        if period:
            for _ in range(5000):
                if at > now:
                    break
                at = remind.following(at, period, at.day)
        if not now < at < now + timedelta(days=3700):
            raise ValueError("bad time")
        return text, at, period

    @routes.get("/api/path/tasks")
    async def tasks_get(request: web.Request):
        today, tz = await today_of(request["uid"])
        out = []
        for t in await remind.tasks(db, request["me"]):
            at = datetime.fromisoformat(t["at"]).astimezone(tz) if t["at"] else None
            out.append({"id": t["id"], "text": t["text"], "period": t["period"], "past": bool(t["sent"]),
                        "day": at.date().isoformat() if at else "", "time": f"{at:%H:%M}" if at else ""})
        ticked = [{"id": d["id"], "text": d["text"], "day": d["day"], "period": d["period"],
                   "time": f"{datetime.fromisoformat(d['done_at']).astimezone(tz):%H:%M}"}
                  for d in await remind.finished(db, request["me"])]
        return web.json_response({"today": today.isoformat(), "now": f"{datetime.now(tz):%H:%M}",
                                  "tasks": out, "done": ticked})

    @routes.post("/api/path/tasks")
    async def tasks_add(request: web.Request):
        body = await body_of(request)
        _, tz = await today_of(request["uid"])
        quick = body.get("when")
        if quick is None:
            fields = _task(body, tz)
        else:                   # a quick button: the server knows the person's clock
            text = _text(body.get("text"), remind.MAX_TEXT)
            if not text or quick not in ("hour", "evening", "morning", "none"):
                raise ValueError("bad reminder")
            now = datetime.now(tz).replace(second=0, microsecond=0)
            evening = now.replace(hour=19, minute=0)
            at = {"hour": now + timedelta(hours=1), "none": None,
                  "evening": evening if evening > now else evening + timedelta(days=1),
                  "morning": now.replace(hour=9, minute=0) + timedelta(days=1)}[quick]
            fields = (text, at, "")
        tid = await remind.add(db, request["me"], *fields)
        return web.json_response({"id": tid}) if tid else _bad("not_added")

    @routes.patch("/api/path/tasks")
    async def tasks_edit(request: web.Request):
        body = await body_of(request)
        _, tz = await today_of(request["uid"])
        ok = await remind.change(db, request["me"], _id(body.get("id")), *_task(body, tz))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.delete("/api/path/tasks")
    async def tasks_delete(request: web.Request):
        ok = await remind.delete(db, request["me"], _id(request.query.get("id")))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.post("/api/path/tasks/done")
    async def tasks_done(request: web.Request):
        body = await body_of(request)
        _, tz = await today_of(request["uid"])
        ok = await remind.done(db, request["me"], _id(body.get("id")), datetime.now(tz))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    @routes.post("/api/path/tasks/undo")
    async def tasks_undo(request: web.Request):
        body = await body_of(request)
        _, tz = await today_of(request["uid"])
        ok = await remind.undone(db, request["me"], _id(body.get("id")), datetime.now(tz))
        return web.json_response({"ok": True}) if ok else _bad("not_found", 404)

    # --- the person's own copy ------------------------------------------------
    @routes.post("/api/path/export")
    async def export_path(request: web.Request):
        if bot is None:
            return _bad("unavailable", 503)
        from aiogram.types import BufferedInputFile

        from . import export   # here, not at the top: it reaches into db
        _, tz = await today_of(request["uid"])
        data = await export.csv_of(db, request["me"], tz)
        sent = await bot.send_document(request["me"], BufferedInputFile(data, filename="moy-put.csv"),
                                       caption="«Мой путь»: дневник, идеи, напоминания, привычки (откройте в Excel)")
        if sent is not None:
            await db.chat_remember(request["me"], sent.message_id)
        return web.json_response({"sent": True})
