from __future__ import annotations

import argparse
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import BotConfig, load_env_file
from .dispatcher import Dispatcher
from .storage import Storage
from .telegram_api import TelegramApi, TelegramApiError


log = logging.getLogger(__name__)
PENDING_UPDATE_DROP_RETRY_SECONDS = 30
UPDATE_WORKERS = 4


def build_dispatcher(config: BotConfig) -> Dispatcher:
    config.require_runtime()
    storage = Storage(config.db_path)
    storage.init_db()
    telegram = TelegramApi(config.bot_token)
    return Dispatcher(config, storage, telegram)


def serve(config: BotConfig) -> None:
    dispatcher = build_dispatcher(config)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            log.info("http: " + format, *args)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json(200, {"ok": True})
            else:
                self._send_json(404, {"ok": False, "error": "not_found"})

        def do_POST(self) -> None:
            if self.path != config.webhook_path:
                self._send_json(404, {"ok": False, "error": "not_found"})
                return

            if config.webhook_secret:
                actual = self.headers.get("X-Telegram-Bot-Api-Secret-Token")
                if actual != config.webhook_secret:
                    self._send_json(401, {"ok": False, "error": "bad_secret"})
                    return

            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            try:
                update = json.loads(raw_body.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json(400, {"ok": False, "error": "bad_json"})
                return

            try:
                dispatcher.handle_update(update)
            except Exception:
                log.exception("failed to process webhook update")
                self._send_json(200, {"ok": True})
                return

            self._send_json(200, {"ok": True})

        def _send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer((config.host, config.port), Handler)
    log.info("serving webhook on http://%s:%s%s", config.host, config.port, config.webhook_path)
    server.serve_forever()


def poll(config: BotConfig) -> None:
    dispatcher = build_dispatcher(config)
    if config.drop_pending_updates_on_start:
        drop_pending_updates_before_polling(dispatcher.telegram)
    offset: int | None = None
    log.info("starting long polling")
    with ThreadPoolExecutor(max_workers=UPDATE_WORKERS) as executor:
        while True:
            try:
                updates = dispatcher.telegram.get_updates(offset=offset, timeout=30)
                for update in updates:
                    executor.submit(handle_update_safely, dispatcher, update)
                    if "update_id" in update:
                        offset = update["update_id"] + 1
            except KeyboardInterrupt:
                raise
            except Exception:
                log.exception("polling loop failed; retrying")
                time.sleep(5)


def handle_update_safely(dispatcher: Dispatcher, update: dict) -> None:
    try:
        dispatcher.handle_update(update)
    except Exception:
        log.exception("failed to process polling update: update_id=%s", update.get("update_id"))


def drop_pending_updates_before_polling(telegram: TelegramApi) -> None:
    while True:
        try:
            telegram.delete_webhook(drop_pending_updates=True)
        except KeyboardInterrupt:
            raise
        except TelegramApiError as exc:
            log.warning("failed to drop pending updates before polling; retrying: %s", exc)
            time.sleep(PENDING_UPDATE_DROP_RETRY_SECONDS)
            continue
        log.info("dropped pending Telegram updates before polling")
        return


def set_webhook(config: BotConfig) -> None:
    config.require_telegram_token()
    if not config.public_webhook_url:
        raise RuntimeError("PUBLIC_WEBHOOK_URL is required for set-webhook")
    result = TelegramApi(config.bot_token).set_webhook(
        config.public_webhook_url,
        config.webhook_secret,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def delete_webhook(config: BotConfig) -> None:
    config.require_telegram_token()
    result = TelegramApi(config.bot_token).delete_webhook()
    print(json.dumps(result, ensure_ascii=False, indent=2))


def init_db(config: BotConfig) -> None:
    Storage(config.db_path).init_db()
    print(f"Initialized database at {config.db_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Telegram profile automation bot")
    parser.add_argument(
        "command",
        choices=["serve", "poll", "init-db", "set-webhook", "delete-webhook"],
    )
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--log-file")
    args = parser.parse_args()

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log_file:
        log_path = Path(args.log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_path, encoding="utf-8"))

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper()),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )

    load_env_file()
    config = BotConfig.from_env()
    if args.command == "serve":
        serve(config)
    elif args.command == "poll":
        poll(config)
    elif args.command == "init-db":
        init_db(config)
    elif args.command == "set-webhook":
        set_webhook(config)
    elif args.command == "delete-webhook":
        delete_webhook(config)
