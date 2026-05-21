from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .config import ALLOWED_UPDATES


log = logging.getLogger(__name__)


class TelegramApiError(RuntimeError):
    pass


@dataclass(frozen=True)
class TelegramApi:
    token: str

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    def call(
        self,
        method: str,
        payload: dict | None = None,
        *,
        timeout_seconds: int = 30,
    ) -> dict:
        payload = payload or {}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            raise TelegramApiError(f"{method} failed: HTTP {exc.code}: {error_body}") from exc
        except urllib.error.URLError as exc:
            raise TelegramApiError(f"{method} failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise TelegramApiError(f"{method} timed out") from exc

        try:
            result = json.loads(body)
        except json.JSONDecodeError as exc:
            raise TelegramApiError(f"{method} returned invalid JSON") from exc
        if not result.get("ok"):
            raise TelegramApiError(f"{method} failed: {result}")
        return result

    def send_message(
        self,
        *,
        chat_id: int | str,
        text: str,
        business_connection_id: str | None = None,
    ) -> dict:
        payload: dict = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if business_connection_id:
            payload["business_connection_id"] = business_connection_id
        return self.call("sendMessage", payload)

    def set_webhook(self, url: str, secret_token: str | None = None) -> dict:
        payload = {
            "url": url,
            "allowed_updates": ALLOWED_UPDATES,
            "drop_pending_updates": False,
        }
        if secret_token:
            payload["secret_token"] = secret_token
        return self.call("setWebhook", payload)

    def delete_webhook(self, drop_pending_updates: bool = False) -> dict:
        return self.call("deleteWebhook", {"drop_pending_updates": drop_pending_updates})

    def get_updates(self, offset: int | None = None, timeout: int = 30) -> list[dict]:
        payload: dict = {"timeout": timeout, "allowed_updates": ALLOWED_UPDATES}
        if offset is not None:
            payload["offset"] = offset
        return self.call(
            "getUpdates",
            payload,
            timeout_seconds=timeout + 15,
        ).get("result", [])
