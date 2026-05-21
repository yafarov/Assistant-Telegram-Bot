from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ALLOWED_UPDATES = [
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
    "message",
]


def load_env_file(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class BotConfig:
    bot_token: str
    db_path: Path
    bot_profile_path: Path
    host: str
    port: int
    webhook_path: str
    webhook_secret: str | None
    public_webhook_url: str | None
    cooldown_seconds: int
    max_replies_per_chat_per_day: int
    openrouter_api_key: str | None
    openrouter_endpoint: str
    openrouter_model: str
    openrouter_referer: str | None
    openrouter_app_title: str
    ai_temperature: float
    ai_max_tokens: int
    ai_timeout_seconds: int
    drop_pending_updates_on_start: bool

    @classmethod
    def from_env(cls) -> "BotConfig":
        return cls(
            bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            db_path=Path(os.getenv("BOT_DB_PATH", "bot.sqlite3")),
            bot_profile_path=Path(os.getenv("BOT_PROFILE_PATH", "bot_profile.json")),
            host=os.getenv("HOST", "0.0.0.0"),
            port=int(os.getenv("PORT", "8080")),
            webhook_path=os.getenv("WEBHOOK_PATH", "/telegram/webhook"),
            webhook_secret=os.getenv("WEBHOOK_SECRET") or None,
            public_webhook_url=os.getenv("PUBLIC_WEBHOOK_URL") or None,
            cooldown_seconds=int(os.getenv("COOLDOWN_SECONDS", "300")),
            max_replies_per_chat_per_day=int(
                os.getenv("MAX_REPLIES_PER_CHAT_PER_DAY", "5")
            ),
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY") or None,
            openrouter_endpoint=os.getenv(
                "OPENROUTER_ENDPOINT",
                "https://openrouter.ai/api/v1/chat/completions",
            ),
            openrouter_model=os.getenv("OPENROUTER_MODEL", "openrouter/free"),
            openrouter_referer=os.getenv("OPENROUTER_REFERER") or None,
            openrouter_app_title=os.getenv(
                "OPENROUTER_APP_TITLE",
                "Telegram Amal Assistant",
            ),
            ai_temperature=float(os.getenv("AI_TEMPERATURE", "0.1")),
            ai_max_tokens=int(os.getenv("AI_MAX_TOKENS", "350")),
            ai_timeout_seconds=int(os.getenv("AI_TIMEOUT_SECONDS", "45")),
            drop_pending_updates_on_start=_env_bool(
                "DROP_PENDING_UPDATES_ON_START",
                True,
            ),
        )

    def require_token(self) -> None:
        self.require_telegram_token()

    def require_telegram_token(self) -> None:
        if not self.bot_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is required")

    def require_openrouter_key(self) -> None:
        if not self.openrouter_api_key:
            raise RuntimeError("OPENROUTER_API_KEY is required")

    def require_runtime(self) -> None:
        self.require_telegram_token()
        self.require_openrouter_key()


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}
