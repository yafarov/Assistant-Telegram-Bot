from __future__ import annotations

import logging

from .config import BotConfig
from .ai_client import AiReplyError
from .responder import render_replies, should_reply
from .storage import Storage
from .telegram_api import TelegramApi, TelegramApiError


log = logging.getLogger(__name__)


class Dispatcher:
    def __init__(self, config: BotConfig, storage: Storage, telegram: TelegramApi):
        self.config = config
        self.storage = storage
        self.telegram = telegram

    def handle_update(self, update: dict) -> None:
        update_id = update.get("update_id")
        if update_id is not None:
            if not self.storage.record_seen_message(update_id, None, None, None):
                log.info("duplicate update skipped: update_id=%s", update_id)
                return

        if "business_connection" in update:
            self.handle_business_connection(update["business_connection"])
            return

        if "business_message" in update:
            self.handle_business_message(update, update["business_message"])
            return

        if "edited_business_message" in update:
            self.handle_edited_business_message(update["edited_business_message"])
            return

        if "deleted_business_messages" in update:
            self.handle_deleted_business_messages(update["deleted_business_messages"])
            return

        if "message" in update:
            self.handle_private_command(update["message"])

    def handle_business_connection(self, payload: dict) -> None:
        record = self.storage.upsert_business_connection(payload)
        log.info(
            "business connection updated: id=%s owner=%s enabled=%s can_reply=%s",
            record.id,
            record.owner_user_id,
            record.is_enabled,
            record.can_reply,
        )

    def handle_business_message(self, update: dict, message: dict) -> None:
        connection_id = message.get("business_connection_id") or update.get(
            "business_connection_id"
        )
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        message_id = message.get("message_id")

        if not connection_id or chat_id is None or message_id is None:
            log.warning("business message missing required identifiers")
            return

        update_id = update.get("update_id")
        if update_id is not None:
            # The update-level dedupe already ran. This call adds a message key and
            # catches rare duplicates with a different update_id.
            if not self.storage.record_seen_message(
                update_id * -1, connection_id, chat_id, message_id
            ):
                log.info(
                    "duplicate business message skipped: connection=%s chat=%s message=%s",
                    connection_id,
                    chat_id,
                    message_id,
                )
                return

        connection = self.storage.get_business_connection(connection_id)
        chat_state = self.storage.get_or_create_chat_state(connection_id, chat_id)
        decision = should_reply(
            config=self.config,
            connection=connection,
            chat_state=chat_state,
            message=message,
        )
        if not decision.should_reply:
            log.info(
                "business message skipped: reason=%s connection=%s chat=%s message=%s",
                decision.reason,
                connection_id,
                chat_id,
                message_id,
            )
            return

        try:
            texts = render_replies(self.config, message)
        except AiReplyError as exc:
            log.warning(
                "AI reply skipped: reason=%s connection=%s chat=%s message=%s",
                exc,
                connection_id,
                chat_id,
                message_id,
            )
            return
        texts = [text.strip() for text in texts if text.strip()]
        if not texts:
            log.warning(
                "AI reply skipped: reason=empty_reply connection=%s chat=%s message=%s",
                connection_id,
                chat_id,
                message_id,
            )
            return

        try:
            for text in texts:
                self.telegram.send_message(
                    chat_id=chat_id,
                    text=text,
                    business_connection_id=connection_id,
                )
        except TelegramApiError:
            log.exception(
                "failed to send business reply: connection=%s chat=%s message=%s",
                connection_id,
                chat_id,
                message_id,
            )
            return

        self.storage.record_reply(connection_id, chat_id)
        log.info(
            "business reply sent: connection=%s chat=%s message=%s count=%s",
            connection_id,
            chat_id,
            message_id,
            len(texts),
        )

    def handle_edited_business_message(self, message: dict) -> None:
        connection_id = message.get("business_connection_id")
        chat_id = (message.get("chat") or {}).get("id")
        log.info("edited business message noted: connection=%s chat=%s", connection_id, chat_id)

    def handle_deleted_business_messages(self, payload: dict) -> None:
        connection_id = payload.get("business_connection_id")
        chat_id = (payload.get("chat") or {}).get("id")
        message_count = len(payload.get("message_ids") or [])
        log.info(
            "deleted business messages noted: connection=%s chat=%s count=%s",
            connection_id,
            chat_id,
            message_count,
        )

    def handle_private_command(self, message: dict) -> None:
        text = (message.get("text") or "").strip()
        if not text.startswith("/"):
            return
        chat_id = (message.get("chat") or {}).get("id")
        sender_id = (message.get("from") or {}).get("id")
        if chat_id is None:
            return

        command, *args = text.split()
        command = command.split("@", 1)[0]

        if command == "/start":
            self._send_start(chat_id, args)
        elif command == "/help":
            self._send_help(chat_id)
        elif command == "/connections":
            self._send_connections(chat_id, sender_id)
        elif command in {"/pause", "/resume", "/status"}:
            self._handle_chat_state_command(command, chat_id, sender_id, args)

    def _send_start(self, chat_id: int, args: list[str]) -> None:
        if args and args[0].startswith("bizChat"):
            managed_chat_id = args[0].removeprefix("bizChat")
            text = (
                f"Managed chat opened: {managed_chat_id}.\n"
                "To pause replies, use /pause <business_connection_id> "
                f"{managed_chat_id}\n"
                "To resume replies, use /resume <business_connection_id> "
                f"{managed_chat_id}"
            )
        else:
            text = (
                "Profile automation bot is ready.\n\n"
                "1. Enable Secretary/Business Mode in BotFather.\n"
                "2. Connect the bot: Settings > Chat Automation.\n"
                "3. Grant the can_reply right.\n\n"
                "Commands: /connections, /pause, /resume, /status."
            )
        self.telegram.send_message(chat_id=chat_id, text=text)

    def _send_help(self, chat_id: int) -> None:
        self.telegram.send_message(
            chat_id=chat_id,
            text=(
                "/connections - list business connections\n"
                "/pause <connection_id> <chat_id> - pause a chat\n"
                "/resume <connection_id> <chat_id> - resume a chat\n"
                "/status <connection_id> <chat_id> - show chat state"
            ),
        )

    def _send_connections(self, chat_id: int, sender_id: int | None) -> None:
        connections = self.storage.list_business_connections(sender_id)
        if not connections:
            self.telegram.send_message(
                chat_id=chat_id,
                text="No connections yet. Connect the bot in Settings > Chat Automation.",
            )
            return

        lines = ["Connections:"]
        for item in connections:
            lines.append(
                f"- {item.id}: enabled={item.is_enabled}, can_reply={item.can_reply}, "
                f"owner={item.owner_user_id}"
            )
        self.telegram.send_message(chat_id=chat_id, text="\n".join(lines))

    def _handle_chat_state_command(
        self,
        command: str,
        chat_id: int,
        sender_id: int | None,
        args: list[str],
    ) -> None:
        if len(args) != 2:
            self.telegram.send_message(
                chat_id=chat_id,
                text=f"Usage: {command} <business_connection_id> <chat_id>",
            )
            return

        connection_id, target_chat_id_raw = args
        connection = self.storage.get_business_connection(connection_id)
        if connection is None:
            self.telegram.send_message(chat_id=chat_id, text="Connection not found.")
            return
        if sender_id not in {connection.owner_user_id, connection.owner_chat_id}:
            self.telegram.send_message(chat_id=chat_id, text="Not allowed.")
            return

        try:
            target_chat_id = int(target_chat_id_raw)
        except ValueError:
            self.telegram.send_message(chat_id=chat_id, text="chat_id must be a number.")
            return

        if command == "/pause":
            self.storage.set_chat_paused(connection_id, target_chat_id, True)
            self.telegram.send_message(chat_id=chat_id, text="Auto-replies paused for this chat.")
        elif command == "/resume":
            self.storage.set_chat_paused(connection_id, target_chat_id, False)
            self.telegram.send_message(chat_id=chat_id, text="Auto-replies resumed for this chat.")
        elif command == "/status":
            state = self.storage.get_or_create_chat_state(connection_id, target_chat_id)
            self.telegram.send_message(
                chat_id=chat_id,
                text=(
                    f"connection={connection_id}\n"
                    f"chat={target_chat_id}\n"
                    f"paused={state.paused}\n"
                    f"last_reply_at={state.last_reply_at}\n"
                    f"daily_reply_count={state.daily_reply_count}"
                ),
            )
