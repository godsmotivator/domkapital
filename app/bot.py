from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message

from .config import Settings, load_settings
from .db import Database
from .llm import LLMClient, LLMError
from .parser import Expense, parse_simple

log = logging.getLogger(__name__)

HELP = (
    "Привет! Я Domkapital — бот учёта расходов.\n\n"
    "Пишите траты текстом или голосом:\n"
    "• кофе 8\n• такси 12 и продукты 64\n\n"
    "Команды:\n/stats — статистика за месяц\n/last — последние траты\n"
    "/undo — отменить последнюю трату\n/export — выгрузка в CSV"
)


def fmt(amount: float) -> str:
    return f"{amount:,.2f}".replace(",", " ").rstrip("0").rstrip(".")


def build_router(settings: Settings, db: Database, llm: LLMClient | None) -> Router:
    router = Router()
    cur = settings.currency

    def allowed(msg: Message) -> bool:
        return not settings.allowed_users or (msg.from_user and msg.from_user.id in settings.allowed_users)

    async def save(msg: Message, expenses: list[Expense]) -> None:
        uid = msg.from_user.id
        for e in expenses:
            await db.add(uid, e.amount, e.description, e.category)
        lines = [f"✅ {e.description} — {fmt(e.amount)} {cur} ({e.category})" for e in expenses]
        if len(expenses) > 1:
            lines.append(f"Итого: {fmt(sum(e.amount for e in expenses))} {cur}")
        await msg.answer("\n".join(lines))

    async def handle_text(msg: Message, text: str) -> None:
        expenses = parse_simple(text)
        if expenses is None and llm:
            try:
                expenses = await llm.parse_expenses(text)
            except (LLMError, Exception) as e:  # network errors too
                log.warning("LLM parse failed: %s", e)
                await msg.answer("Не получилось разобрать сообщение. Попробуйте формат «кофе 8».")
                return
        if not expenses:
            await msg.answer("Не нашёл трат. Пример: «кофе 8» или «такси 12 и продукты 64».")
            return
        await save(msg, expenses)

    @router.message(Command("start", "help"))
    async def start(msg: Message) -> None:
        if allowed(msg):
            await msg.answer(HELP)

    @router.message(Command("stats"))
    async def stats(msg: Message) -> None:
        if not allowed(msg):
            return
        now = datetime.now(timezone.utc)
        since = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        rows = await db.stats(msg.from_user.id, since.isoformat(timespec="seconds"))
        if not rows:
            await msg.answer("В этом месяце трат пока нет.")
            return
        total = sum(r[1] for r in rows)
        lines = [f"📊 Расходы за {now.strftime('%m.%Y')}:"]
        for c, s, n in rows:
            lines.append(f"• {c}: {fmt(s)} {cur} ({s / total * 100:.0f}%, {n} шт.)")
        lines.append(f"\nВсего: {fmt(total)} {cur}")
        await msg.answer("\n".join(lines))

    @router.message(Command("last"))
    async def last(msg: Message) -> None:
        if not allowed(msg):
            return
        rows = await db.last(msg.from_user.id, 10)
        if not rows:
            await msg.answer("Трат пока нет.")
            return
        await msg.answer("🕘 Последние траты:\n" + "\n".join(
            f"{r.created_at[5:16].replace('T', ' ')} · {r.description} — {fmt(r.amount)} {cur} ({r.category})"
            for r in rows))

    @router.message(Command("undo"))
    async def undo(msg: Message) -> None:
        if not allowed(msg):
            return
        r = await db.undo(msg.from_user.id)
        await msg.answer("Нечего отменять." if r is None else
                         f"↩️ Отменено: {r.description} — {fmt(r.amount)} {cur}")

    @router.message(Command("export"))
    async def export(msg: Message) -> None:
        if not allowed(msg):
            return
        data = await db.export_csv(msg.from_user.id)
        await msg.answer_document(BufferedInputFile(data, filename="domkapital.csv"))

    @router.message(F.voice)
    async def voice(msg: Message, bot: Bot) -> None:
        if not allowed(msg):
            return
        if not llm:
            await msg.answer("Голос не настроен: задайте LLM_API_KEY на сервере.")
            return
        try:
            f = await bot.get_file(msg.voice.file_id)
            buf = await bot.download_file(f.file_path)
            text = await llm.transcribe(buf.read())
        except Exception as e:
            log.warning("Transcription failed: %s", e)
            await msg.answer("Не удалось распознать голос.")
            return
        if not text:
            await msg.answer("Не расслышал, попробуйте ещё раз.")
            return
        await msg.answer(f"🎙 «{text}»")
        await handle_text(msg, text)

    @router.message(F.text & ~F.text.startswith("/"))
    async def text(msg: Message) -> None:
        if allowed(msg):
            await handle_text(msg, msg.text)

    return router


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    db = Database(settings.db_path)
    await db.connect()
    llm = LLMClient(settings.llm_api_key, settings.llm_base_url, settings.llm_model,
                    settings.whisper_model) if settings.llm_enabled else None
    log.info("Starting Domkapital (LLM %s)", "on" if llm else "off")
    bot = Bot(settings.bot_token)
    dp = Dispatcher()
    dp.include_router(build_router(settings, db, llm))
    try:
        await dp.start_polling(bot)
    finally:
        await db.close()
        await bot.session.close()


def main() -> None:
    asyncio.run(run())
