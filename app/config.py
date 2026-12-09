from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    bot_token: str
    db_path: str = "data/domkapital.db"
    currency: str = "₾"
    timezone: str = "UTC"
    # Mini App: public HTTPS URL (empty = Mini App disabled) and local port of the API server
    webapp_url: str = ""
    web_port: int = 18431
    # OpenAI-compatible API (OpenAI, Groq, ...). Optional: simple phrases work without it.
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    whisper_model: str = "whisper-1"
    # Comma-separated Telegram user ids allowed to use the bot. Empty = everyone.
    allowed_users: frozenset[int] = frozenset()

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key)


def load_settings() -> Settings:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:  # pragma: no cover
        pass

    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN is not set (see .env.example)")

    allowed = frozenset(
        int(x) for x in os.environ.get("ALLOWED_USERS", "").replace(" ", "").split(",") if x
    )
    return Settings(
        bot_token=token,
        db_path=os.environ.get("DB_PATH", "data/domkapital.db"),
        currency=os.environ.get("CURRENCY", "₾"),
        timezone=os.environ.get("TIMEZONE", "UTC"),
        webapp_url=os.environ.get("WEBAPP_URL", "").strip().rstrip("/"),
        web_port=int(os.environ.get("WEB_PORT", "18431")),
        llm_api_key=os.environ.get("LLM_API_KEY", "").strip(),
        llm_base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        llm_model=os.environ.get("LLM_MODEL", "gpt-4o-mini"),
        whisper_model=os.environ.get("WHISPER_MODEL", "whisper-1"),
        allowed_users=allowed,
    )
