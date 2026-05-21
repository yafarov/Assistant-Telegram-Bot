import json
import unittest
from unittest.mock import patch

from tg_profile_automation.telegram_api import TelegramApi, TelegramApiError


class FakeResponse:
    def __init__(self, payload: dict):
        self.body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.body


class TelegramApiTests(unittest.TestCase):
    def test_get_updates_http_timeout_exceeds_long_poll_timeout(self):
        response = FakeResponse({"ok": True, "result": []})
        with patch("urllib.request.urlopen", return_value=response) as urlopen:
            TelegramApi("token").get_updates(timeout=30)

        self.assertEqual(urlopen.call_args.kwargs["timeout"], 45)

    def test_timeout_is_wrapped_as_telegram_api_error(self):
        with patch("urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaisesRegex(TelegramApiError, "timed out"):
                TelegramApi("token").get_updates(timeout=1)


if __name__ == "__main__":
    unittest.main()
