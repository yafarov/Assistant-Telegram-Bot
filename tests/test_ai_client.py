import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tg_profile_automation.ai_client import (
    AiReplyError,
    build_system_prompt,
    generate_ai_reply,
    sanitize_reply,
    split_reply_messages,
)
from tg_profile_automation.config import BotConfig
from tg_profile_automation.profile import BotProfile, load_profile


def make_config(db_path: Path) -> BotConfig:
    return BotConfig(
        bot_token="token",
        db_path=db_path,
        bot_profile_path=Path("bot_profile.json"),
        host="127.0.0.1",
        port=8080,
        webhook_path="/telegram/webhook",
        webhook_secret=None,
        public_webhook_url=None,
        cooldown_seconds=0,
        max_replies_per_chat_per_day=50,
        openrouter_api_key="test-key",
        openrouter_endpoint="https://openrouter.ai/api/v1/chat/completions",
        openrouter_model="openrouter/free",
        openrouter_referer=None,
        openrouter_app_title="Telegram Amal Assistant",
        ai_temperature=0.1,
        ai_max_tokens=350,
        ai_timeout_seconds=45,
        drop_pending_updates_on_start=True,
    )


class FakeResponse:
    def __init__(self, payload: dict):
        self.body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.body


class AiClientTests(unittest.TestCase):
    def test_openrouter_empty_content_raises(self):
        config = make_config(Path("unused.sqlite3"))
        profile = BotProfile(system_prompt="", context="")
        message = {
            "from": {"id": 200, "first_name": "Client"},
            "text": "hello",
        }
        response = FakeResponse({"choices": [{"message": {"content": "   "}}]})

        with patch("urllib.request.urlopen", return_value=response):
            with self.assertRaisesRegex(AiReplyError, "empty"):
                generate_ai_reply(config, profile, message)

    def test_openrouter_200_error_payload_raises_clear_error(self):
        config = make_config(Path("unused.sqlite3"))
        profile = BotProfile(system_prompt="", context="")
        message = {
            "from": {"id": 200, "first_name": "Client"},
            "text": "hello",
        }
        response = FakeResponse({"error": {"message": "Internal Server Error", "code": 500}})

        with patch("urllib.request.urlopen", return_value=response):
            with self.assertRaisesRegex(AiReplyError, "OpenRouter error"):
                generate_ai_reply(config, profile, message)

    def test_profile_loader_ignores_legacy_reply_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            path.write_text(
                json.dumps(
                    {
                        "system_prompt": "system",
                        "identity": {"owner_name": "Amal"},
                        "entries": [{"reply": "legacy prepared reply"}],
                        "fallback_reply": "legacy fallback",
                        "forbidden_reply": "legacy forbidden",
                        "forbidden_keywords": ["legacy keyword"],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            load_profile.cache_clear()
            profile = load_profile(str(path))

        self.assertEqual(profile.system_prompt, "system")
        self.assertIn("identity", profile.context)
        self.assertNotIn("legacy prepared reply", profile.context)
        self.assertNotIn("legacy fallback", profile.context)
        self.assertNotIn("legacy keyword", profile.context)

    def test_system_prompt_uses_chat_replacement_mode(self):
        prompt = build_system_prompt(BotProfile(system_prompt="", context=""))

        self.assertIn("on his behalf", prompt)
        self.assertIn("Answer the user's actual question", prompt)
        self.assertNotIn("automatic assistant, not Amal", prompt)
        self.assertNotIn("pass the message to Amal", prompt)
        self.assertNotIn("will pass the message", prompt)

    def test_sanitize_keeps_first_person_wording(self):
        self.assertEqual(
            sanitize_reply("Я могу посмотреть, скинь детали."),
            "Я могу посмотреть, скинь детали.",
        )


    def test_split_reply_messages_uses_separator_line(self):
        self.assertEqual(
            split_reply_messages("первое сообщение\n---\nвторое сообщение"),
            ["первое сообщение", "второе сообщение"],
        )

    def test_sanitize_reply_keeps_at_most_two_messages(self):
        self.assertEqual(
            sanitize_reply("первое\n---\nвторое\n---\nтретье"),
            "первое\n---\nвторое",
        )


if __name__ == "__main__":
    unittest.main()
