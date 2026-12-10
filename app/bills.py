"""The list of upcoming payments: what to pay and when. Unlike repeating payments, nothing is
recorded until the user presses «Оплачено»."""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone

from .db import Database
from .parser import Expense
from .rates import convert
from .tz import user_tz

PERIODS = {"": "разово", "week": "каждую неделю", "month": "каждый месяц", "year": "каждый год"}
_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
           "ноября", "декабря"]
_WEEKDAYS = {"понедельник": 0, "вторник": 1, "среду": 2, "четверг": 3, "пятницу": 4, "субботу": 5, "воскресенье": 6,
             "понедельника": 0, "вторника": 1, "среды": 2, "четверга": 3, "пятницы": 4, "субботы": 5, "воскресенья": 6}

# «оплатить интернет 50 до 15 числа»; the infinitive means a plan, «оплатил» stays an ordinary expense
_PLAN = re.compile(r"^(?:напомни(?:ть)?\s+(?:мне\s+)?)?(?:(?:о|за)платить|оплати)(?!\w)\s*", re.IGNORECASE)
# «счёт за свет 80 до 20.12»: only a bill when a date or a repeat is named
_NOUN = re.compile(r"^(?:напомни(?:ть)?\s+(?:мне\s+)?)?(?:сч[её]т|оплата|плат[её]ж)(?!\w)\s*(?:за\s+)?", re.IGNORECASE)
_REMIND = re.compile(r"^напомни(?:ть)?\s+(?:мне\s+)?(?:об?\s+оплате\s+)?", re.IGNORECASE)

_REPEATS = [("month", r"ежемесячно|каждый месяц|каждого месяца"), ("week", r"еженедельно|каждую неделю"),
            ("year", r"ежегодно|каждый год")]
_PRE = r"(?<!\w)(?:(?:до|к|на)\s+)?"


def _clamped(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _day_of_month(day: int, today: date) -> date:
    d = _clamped(today.year, today.month, day)
    if d >= today:
        return d
    year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return _clamped(year, month, day)


def find_date(text: str, today: date) -> tuple[date | None, str]:
    """Take the due date out of the phrase. Returns (date or None, remaining text)."""
    def cut(m: re.Match) -> str:
        return (text[:m.start()] + " " + text[m.end():]).strip()

    m = re.search(_PRE + r"(\d{1,2})[./](\d{2})(?:[./](\d{4}|\d{2}))?(?![\d])", text)
    if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
        day, month = int(m.group(1)), int(m.group(2))
        if m.group(3):
            year = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
        else:
            year = today.year if _clamped(today.year, month, day) >= today else today.year + 1
        return _clamped(year, month, day), cut(m)
    m = re.search(_PRE + r"(\d{1,2})(?:-?го)?\s+(" + "|".join(_MONTHS) + r")(?!\w)", text, re.IGNORECASE)
    if m and 1 <= int(m.group(1)) <= 31:
        day, month = int(m.group(1)), _MONTHS.index(m.group(2).lower()) + 1
        year = today.year if _clamped(today.year, month, day) >= today else today.year + 1
        return _clamped(year, month, day), cut(m)
    m = (re.search(_PRE + r"(\d{1,2})(?:\s*-?го)?\s+числа(?!\w)", text, re.IGNORECASE)
         or re.search(r"(?<!\w)(?:до|к)\s+(\d{1,2})(?:-?го)?(?![\d.,])", text, re.IGNORECASE)
         or re.search(_PRE + r"(\d{1,2})-?го(?!\w)", text, re.IGNORECASE))
    if m and 1 <= int(m.group(1)) <= 31:
        return _day_of_month(int(m.group(1)), today), cut(m)
    m = re.search(_PRE + r"(сегодня|завтра|послезавтра)(?!\w)", text, re.IGNORECASE)
    if m:
        return today + timedelta(days={"сегодня": 0, "завтра": 1, "послезавтра": 2}[m.group(1).lower()]), cut(m)
    m = re.search(r"(?<!\w)(?:в|во|до)\s+(" + "|".join(_WEEKDAYS) + r")(?!\w)", text, re.IGNORECASE)
    if m:
        wd = _WEEKDAYS[m.group(1).lower()]
        return today + timedelta(days=(wd - today.weekday()) % 7), cut(m)
    return None, text


def parse_bill(text: str, today: date) -> dict | None:
    """«оплатить интернет 50 15 числа каждый месяц» -> {rest, due, period}. None = not about a future payment.
    `due` is None when the user clearly plans a payment but named no date."""
    text = text.strip().rstrip(".!")
    plan = _PLAN.match(text)
    noun = None if plan else (_NOUN.match(text) or _REMIND.match(text))
    m = plan or noun
    if not m:
        return None
    rest, period = text[m.end():], ""
    for name, words in _REPEATS:
        found = re.search(rf"(?<!\w)(?:{words})(?!\w)", rest, re.IGNORECASE)
        if found:
            period, rest = name, (rest[:found.start()] + " " + rest[found.end():]).strip()
            break
    due, rest = find_date(rest, today)
    if due is None and period:
        due = today
    if due is None and not plan and not m.group(0).lower().startswith("напомни"):
        return None  # «оплата интернета 50» without a date is an expense that already happened
    rest = re.sub(r"\s+", " ", rest).strip(" ,;—-")
    return {"rest": re.sub(r"^за\s+", "", rest), "due": due, "period": period}


def next_due(period: str, day: int, due: date) -> date:
    if period == "week":
        return due + timedelta(days=7)
    if period == "year":
        return _clamped(due.year + 1, due.month, day)
    year, month = (due.year + 1, 1) if due.month == 12 else (due.year, due.month + 1)
    return _clamped(year, month, day)


def when_text(days_left: int) -> str:
    if days_left < 0:
        return f"просрочено на {-days_left} дн."
    return {0: "сегодня", 1: "завтра"}.get(days_left, f"через {days_left} дн.")


async def today_of(db: Database, default_tz: str, user_id: int, now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(await user_tz(db, default_tz, user_id)).date()


async def view(db: Database, rates, default_tz: str, user_id: int, now: datetime | None = None) -> list[dict]:
    """All unpaid bills, soonest first, with the amount also expressed in the base currency."""
    today = await today_of(db, default_tz, user_id, now)
    out = []
    for b in await db.list_bills(user_id):
        conv = await convert(Expense(b["amount"], b["name"], b["category"], currency=b["currency"], rate=b["rate"]),
                             rates)
        days = (date.fromisoformat(b["due_date"]) - today).days
        out.append({**b, "base_amount": conv.amount if conv else None, "days_left": days,
                    "when": when_text(days), "repeat": PERIODS.get(b["period"], "")})
    return out


async def pay(db: Database, rates, default_tz: str, user_id: int, bill_id: int, due: str,
              amount: float | None = None, now: datetime | None = None) -> tuple[str, dict | None]:
    """Record the expense and move the bill to its next date (a one-off bill disappears).

    `due` is the date the user saw on the button: a second press on the same one does nothing.
    Returns (status, info) with status «ok» | «gone» | «no_rate».
    """
    now = now or datetime.now(timezone.utc)
    bill = await db.get_bill(user_id, bill_id)
    if bill is None or bill["due_date"] != due:
        return "gone", None
    conv = await convert(Expense(amount or bill["amount"], bill["name"], bill["category"],
                                 currency=bill["currency"], rate=bill["rate"]), rates)
    if conv is None:
        return "no_rate", None
    following = None
    if bill["period"]:
        following = next_due(bill["period"], bill["day"], date.fromisoformat(due))
        moved = await db.move_bill(user_id, bill_id, due, following.isoformat())
    else:
        moved = await db.delete_bill(user_id, bill_id)
    if not moved:
        return "gone", None
    record_id = await db.add(user_id, conv.amount, bill["name"], bill["category"], now, "expense",
                             conv.currency, conv.orig_amount, conv.rate)
    return "ok", {"record_id": record_id, "amount": conv.amount, "name": bill["name"], "next": following}


async def due_reminders(db: Database, rates, default_tz: str, now: datetime | None = None,
                        hour: int = 10) -> list[tuple[int, str, dict]]:
    """(user_id, local day, bill) to remind about: from the day before, once a day, for a week after the date."""
    now = now or datetime.now(timezone.utc)
    out = []
    for user_id in await db.bill_users():
        tz = await user_tz(db, default_tz, user_id)
        local = now.astimezone(tz)
        if local.hour < hour:
            continue
        day = local.date().isoformat()
        for b in await view(db, rates, default_tz, user_id, now):
            if -7 <= b["days_left"] <= 1 and b["last_reminded"] != day:
                out.append((user_id, day, b))
    return out
