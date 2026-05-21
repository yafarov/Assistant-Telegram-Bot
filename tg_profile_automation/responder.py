from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from .config import BotConfig
from .ai_client import generate_ai_reply, split_reply_messages
from .profile import load_profile
from .storage import BusinessConnectionRecord, ChatStateRecord


@dataclass(frozen=True)
class ReplyDecision:
    should_reply: bool
    reason: str


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def should_reply(
    *,
    config: BotConfig,
    connection: BusinessConnectionRecord | None,
    chat_state: ChatStateRecord,
    message: dict,
) -> ReplyDecision:
    if connection is None:
        return ReplyDecision(False, "unknown_business_connection")
    if not connection.is_enabled:
        return ReplyDecision(False, "business_connection_disabled")
    if not connection.can_reply:
        return ReplyDecision(False, "missing_can_reply_right")
    if chat_state.paused:
        return ReplyDecision(False, "chat_paused")

    sender = message.get("from") or {}
    if sender.get("is_bot"):
        return ReplyDecision(False, "sender_is_bot")
    if sender.get("id") in {connection.owner_user_id, connection.owner_chat_id}:
        return ReplyDecision(False, "sender_is_business_owner")

    last_reply_at = _parse_iso(chat_state.last_reply_at)
    if last_reply_at is not None:
        elapsed = (datetime.now(UTC) - last_reply_at).total_seconds()
        if elapsed < config.cooldown_seconds:
            return ReplyDecision(False, "cooldown_active")

    today = datetime.now(UTC).date().isoformat()
    if (
        chat_state.daily_reply_date == today
        and chat_state.daily_reply_count >= config.max_replies_per_chat_per_day
    ):
        return ReplyDecision(False, "daily_reply_limit_reached")

    return ReplyDecision(True, "ok")


def render_reply(config: BotConfig, message: dict) -> str:
    return "\n---\n".join(render_replies(config, message))


def render_replies(config: BotConfig, message: dict) -> list[str]:
    profile = load_profile(str(config.bot_profile_path))
    return split_reply_messages(generate_ai_reply(config, profile, message))
