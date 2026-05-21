import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tg_profile_automation.ai_client import AiReplyError
from tg_profile_automation.app import (
    PENDING_UPDATE_DROP_RETRY_SECONDS,
    drop_pending_updates_before_polling,
    poll,
)
from tg_profile_automation.config import BotConfig
from tg_profile_automation.dispatcher import Dispatcher
from tg_profile_automation.storage import Storage


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return {"ok": True, "result": {"message_id": len(self.sent)}}


def make_config(db_path: Path, **overrides):
    values = {
        "bot_token": "token",
        "db_path": db_path,
        "bot_profile_path": Path("bot_profile.json"),
        "host": "127.0.0.1",
        "port": 8080,
        "webhook_path": "/telegram/webhook",
        "webhook_secret": None,
        "public_webhook_url": None,
        "cooldown_seconds": 0,
        "max_replies_per_chat_per_day": 50,
        "openrouter_api_key": "test-key",
        "openrouter_endpoint": "https://openrouter.ai/api/v1/chat/completions",
        "openrouter_model": "openrouter/free",
        "openrouter_referer": None,
        "openrouter_app_title": "Telegram Amal Assistant",
        "ai_temperature": 0.1,
        "ai_max_tokens": 350,
        "ai_timeout_seconds": 45,
        "drop_pending_updates_on_start": True,
    }
    values.update(overrides)
    return BotConfig(**values)


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "bot.sqlite3"
        self.config = make_config(self.db_path)
        self.storage = Storage(self.db_path)
        self.storage.init_db()
        self.telegram = FakeTelegram()
        self.ai_patch = patch(
            "tg_profile_automation.responder.generate_ai_reply",
            return_value="AI reply 1\n---\nAI reply 2",
        )
        self.ai_mock = self.ai_patch.start()
        self.dispatcher = Dispatcher(self.config, self.storage, self.telegram)

    def tearDown(self):
        self.ai_patch.stop()
        self.tmp.cleanup()

    def connect_business(self, can_reply=True, is_enabled=True):
        self.dispatcher.handle_update(
            {
                "update_id": 1,
                "business_connection": {
                    "id": "bc_1",
                    "user": {"id": 100, "first_name": "Owner"},
                    "user_chat_id": 100,
                    "date": 1779360000,
                    "rights": {"can_reply": can_reply},
                    "is_enabled": is_enabled,
                },
            }
        )

    def send_business_message(
        self,
        update_id=2,
        message_id=10,
        chat_id=200,
        text="Hi",
        sender_id=None,
    ):
        sender_id = sender_id if sender_id is not None else chat_id
        self.dispatcher.handle_update(
            {
                "update_id": update_id,
                "business_message": {
                    "message_id": message_id,
                    "business_connection_id": "bc_1",
                    "chat": {"id": chat_id, "type": "private"},
                    "from": {"id": sender_id, "first_name": "Client", "is_bot": False},
                    "date": 1779360001,
                    "text": text,
                },
            }
        )

    def test_business_connection_is_saved(self):
        self.connect_business()
        record = self.storage.get_business_connection("bc_1")
        self.assertIsNotNone(record)
        self.assertTrue(record.is_enabled)
        self.assertTrue(record.can_reply)

    def test_ai_reply_is_sent_with_business_connection_id_when_allowed(self):
        self.connect_business()
        self.send_business_message()
        self.assertEqual(len(self.telegram.sent), 2)
        self.assertEqual(self.telegram.sent[0]["text"], "AI reply 1")
        self.assertEqual(self.telegram.sent[1]["text"], "AI reply 2")
        self.assertEqual(self.telegram.sent[0]["business_connection_id"], "bc_1")
        self.assertEqual(self.telegram.sent[1]["business_connection_id"], "bc_1")
        self.assertEqual(self.telegram.sent[0]["chat_id"], 200)
        self.assertEqual(self.telegram.sent[1]["chat_id"], 200)
        self.ai_mock.assert_called_once()

    def test_ai_error_does_not_send_reply(self):
        self.ai_mock.side_effect = AiReplyError("provider down")
        self.connect_business()
        self.send_business_message()
        self.assertEqual(self.telegram.sent, [])

    def test_empty_ai_reply_is_not_sent(self):
        self.ai_mock.return_value = "   "
        self.connect_business()
        self.send_business_message()
        self.assertEqual(self.telegram.sent, [])

    def test_does_not_reply_without_can_reply(self):
        self.connect_business(can_reply=False)
        self.send_business_message()
        self.assertEqual(self.telegram.sent, [])
        self.ai_mock.assert_not_called()

    def test_does_not_reply_when_connection_disabled(self):
        self.connect_business(is_enabled=False)
        self.send_business_message()
        self.assertEqual(self.telegram.sent, [])
        self.ai_mock.assert_not_called()

    def test_does_not_reply_to_business_owner_messages(self):
        self.connect_business()
        self.send_business_message(sender_id=100, chat_id=200, text="Привет")
        self.assertEqual(self.telegram.sent, [])
        self.ai_mock.assert_not_called()

    def test_duplicate_update_does_not_reply_twice(self):
        self.connect_business()
        self.send_business_message(update_id=2, message_id=10)
        self.send_business_message(update_id=2, message_id=10)
        self.assertEqual(len(self.telegram.sent), 2)

    def test_duplicate_business_message_with_new_update_id_does_not_reply_twice(self):
        self.connect_business()
        self.send_business_message(update_id=2, message_id=10)
        self.send_business_message(update_id=3, message_id=10)
        self.assertEqual(len(self.telegram.sent), 2)

    def test_paused_chat_does_not_reply(self):
        self.connect_business()
        self.storage.set_chat_paused("bc_1", 200, True)
        self.send_business_message()
        self.assertEqual(self.telegram.sent, [])
        self.ai_mock.assert_not_called()


class PollingStartupTests(unittest.TestCase):
    def test_polling_drops_pending_updates_before_first_get_updates(self):
        config = make_config(Path("unused.sqlite3"))
        calls = []

        class FakePollingTelegram:
            def delete_webhook(self, drop_pending_updates=False):
                calls.append(("delete_webhook", drop_pending_updates))

            def get_updates(self, offset=None, timeout=30):
                calls.append(("get_updates", offset, timeout))
                raise KeyboardInterrupt

        class FakeDispatcher:
            telegram = FakePollingTelegram()

            def handle_update(self, update):
                calls.append(("handle_update", update))

        with patch("tg_profile_automation.app.build_dispatcher", return_value=FakeDispatcher()):
            with self.assertRaises(KeyboardInterrupt):
                poll(config)

        self.assertEqual(calls[0], ("delete_webhook", True))
        self.assertEqual(calls[1], ("get_updates", None, 30))

    def test_drop_pending_updates_retries_before_polling(self):
        from tg_profile_automation.telegram_api import TelegramApiError

        calls = []

        class FakeTelegramApi:
            def delete_webhook(self, drop_pending_updates=False):
                calls.append(drop_pending_updates)
                if len(calls) == 1:
                    raise TelegramApiError("network down")
                return {"ok": True}

        with patch("tg_profile_automation.app.time.sleep") as sleep_mock:
            drop_pending_updates_before_polling(FakeTelegramApi())

        self.assertEqual(calls, [True, True])
        sleep_mock.assert_called_once_with(PENDING_UPDATE_DROP_RETRY_SECONDS)


if __name__ == "__main__":
    unittest.main()
