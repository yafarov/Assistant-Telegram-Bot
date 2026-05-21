from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
import urllib.error
import urllib.request

from .config import BotConfig
from .profile import BotProfile


log = logging.getLogger(__name__)


class AiReplyError(RuntimeError):
    pass


MESSAGE_SEPARATOR = "\n---\n"
OPENROUTER_MAX_RETRIES = 1
OPENROUTER_MAX_RETRY_AFTER_SECONDS = 35


def build_system_prompt(profile: BotProfile) -> str:
    rules = (
        "Reply with the final Telegram message text only. Use Russian. Keep it short: "
        "1-5 sentences total. Do not use markdown tables. Do not use emoji.\n"
        "Return one or two Telegram messages. If two messages feel more natural, "
        "separate them with a line containing only ---. Never return more than two "
        "messages.\n"
        "You are writing in Amal's personal Telegram chat on his behalf. Keep the "
        "conversation natural, direct, and useful, like a normal person texting.\n"
        "Do not introduce yourself as a bot, AI, secretary, or automatic assistant. "
        "Do not redirect the conversation to Amal; keep answering in the chat. "
        "Only mention message forwarding if the user explicitly asks for forwarding.\n"
        "Answer the user's actual question whenever it is a normal, safe question. "
        "This includes everyday topics, sports, study, work, Telegram, and automation.\n"
        "If exact personal plans, payments, credentials, or firm commitments are "
        "needed, do not invent them. Give a cautious first-person answer and ask "
        "for details if needed.\n"
        "Never request passwords, tokens, codes, payment data, or confidential access."
    )
    return "\n\n".join(part for part in [profile.system_prompt, rules] if part)


def build_profile_context(profile: BotProfile) -> str:
    if not profile.context:
        return ""
    return (
        "Use this as background context and style guidance. "
        "Do not copy it as a fixed prepared reply.\n\n"
        f"{profile.context}"
    )


def generate_ai_reply(config: BotConfig, profile: BotProfile, message: dict) -> str:
    if not config.openrouter_api_key:
        raise AiReplyError("OPENROUTER_API_KEY is required")

    text = (message.get("text") or message.get("caption") or "").strip()
    if not text:
        raise AiReplyError("empty message text")

    sender = message.get("from") or {}
    user_label = sender.get("first_name") or sender.get("username") or "user"
    messages = [{"role": "system", "content": build_system_prompt(profile)}]
    profile_context = build_profile_context(profile)
    if profile_context:
        messages.append({"role": "system", "content": profile_context})
    messages.append(
        {
            "role": "user",
            "content": f"Telegram message from {user_label}:\n{text}",
        }
    )

    payload = {
        "model": config.openrouter_model,
        "messages": messages,
        "temperature": config.ai_temperature,
        "max_tokens": config.ai_max_tokens,
    }
    headers = {
        "Authorization": f"Bearer {config.openrouter_api_key}",
        "Content-Type": "application/json",
        "X-OpenRouter-Title": config.openrouter_app_title,
    }
    if config.openrouter_referer:
        headers["HTTP-Referer"] = config.openrouter_referer

    raw_body = post_openrouter_with_retry(config, payload, headers)

    try:
        data = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise AiReplyError("OpenRouter returned invalid JSON") from exc
    if data.get("error"):
        raise AiReplyError(f"OpenRouter error: {format_openrouter_error(data['error'])}")

    choices = data.get("choices") or []
    if not choices:
        raise AiReplyError("OpenRouter returned no choices")
    content = (choices[0].get("message") or {}).get("content")
    if not isinstance(content, str):
        raise AiReplyError("OpenRouter returned non-text content")
    content = content.strip()
    if not content:
        raise AiReplyError("OpenRouter returned empty content")

    reply = sanitize_reply(content)
    if not reply:
        raise AiReplyError("OpenRouter reply became empty after sanitization")

    log.info("AI reply generated: provider=openrouter model=%s", data.get("model"))
    return reply


def post_openrouter_with_retry(
    config: BotConfig,
    payload: dict,
    headers: dict,
) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for attempt in range(OPENROUTER_MAX_RETRIES + 1):
        request = urllib.request.Request(
            config.openrouter_endpoint,
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=config.ai_timeout_seconds,
            ) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            retry_after = get_retry_after_seconds(error_body)
            if (
                exc.code == 429
                and attempt < OPENROUTER_MAX_RETRIES
                and retry_after is not None
                and retry_after <= OPENROUTER_MAX_RETRY_AFTER_SECONDS
            ):
                log.warning(
                    "OpenRouter temporary rate limit; retrying in %.1fs",
                    retry_after,
                )
                time.sleep(retry_after)
                continue
            raise AiReplyError(f"OpenRouter HTTP {exc.code}: {error_body[:500]}") from exc
        except urllib.error.URLError as exc:
            raise AiReplyError(f"OpenRouter URL error: {exc.reason}") from exc
        except TimeoutError as exc:
            raise AiReplyError("OpenRouter request timed out") from exc
    raise AiReplyError("OpenRouter retry loop exhausted")


def get_retry_after_seconds(error_body: str) -> float | None:
    try:
        data = json.loads(error_body)
    except json.JSONDecodeError:
        return None
    metadata = ((data.get("error") or {}).get("metadata") or {})
    value = metadata.get("retry_after_seconds") or metadata.get("retry_after_seconds_raw")
    if value is None:
        return None
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return None


def format_openrouter_error(error: object) -> str:
    if not isinstance(error, dict):
        return str(error)
    message = error.get("message") or "unknown error"
    code = error.get("code")
    metadata = error.get("metadata") or {}
    raw = metadata.get("raw")
    details = raw or message
    if code is None:
        return str(details)
    return f"{code}: {details}"


def sanitize_reply(content: str) -> str:
    return MESSAGE_SEPARATOR.join(sanitize_reply_parts(content))


def sanitize_reply_parts(content: str) -> list[str]:
    parts = []
    for part in split_reply_messages(content):
        cleaned = sanitize_reply_part(part)
        if cleaned:
            parts.append(cleaned)
        if len(parts) == 2:
            break
    return parts


def split_reply_messages(content: str) -> list[str]:
    content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not content:
        return []
    parts = re.split(r"(?m)^\s*---\s*$", content)
    return [part.strip() for part in parts if part.strip()]


def sanitize_reply_part(content: str) -> str:
    content = content.strip().strip('"').strip("'")
    content = remove_emoji(content)
    content = remove_markdown_lists(content)
    content = collapse_whitespace(content)
    content = limit_sentences(content, max_sentences=5)
    max_length = 900
    if len(content) > max_length:
        content = content[:max_length].rsplit(" ", 1)[0].rstrip() + "..."
    return content


def remove_emoji(text: str) -> str:
    return "".join(
        char
        for char in text
        if not (unicodedata.category(char) == "So" or ord(char) > 0xFFFF)
    ).strip()


def remove_markdown_lists(text: str) -> str:
    kept_lines = []
    for line in text.splitlines():
        stripped = line.strip()
        stripped = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", stripped)
        kept_lines.append(stripped)
    return " ".join(line for line in kept_lines if line)


def collapse_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def limit_sentences(text: str, max_sentences: int) -> str:
    parts = re.findall(r"[^.!?]+[.!?]?", text)
    if len(parts) <= max_sentences:
        return text
    return " ".join(part.strip() for part in parts[:max_sentences]).strip()
