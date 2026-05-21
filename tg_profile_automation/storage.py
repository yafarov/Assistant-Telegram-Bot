from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterator


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso_now() -> str:
    return utc_now().isoformat()


def today_key() -> str:
    return utc_now().date().isoformat()


@dataclass(frozen=True)
class BusinessConnectionRecord:
    id: str
    owner_user_id: int | None
    owner_chat_id: int | None
    is_enabled: bool
    rights: dict
    updated_at: str

    @property
    def can_reply(self) -> bool:
        return bool(self.rights.get("can_reply"))


@dataclass(frozen=True)
class ChatStateRecord:
    business_connection_id: str
    chat_id: int
    paused: bool
    last_reply_at: str | None
    daily_reply_date: str | None
    daily_reply_count: int


class Storage:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_db(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS business_connections (
                    id TEXT PRIMARY KEY,
                    owner_user_id INTEGER,
                    owner_chat_id INTEGER,
                    is_enabled INTEGER NOT NULL,
                    rights_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chat_states (
                    business_connection_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    paused INTEGER NOT NULL DEFAULT 0,
                    last_reply_at TEXT,
                    daily_reply_date TEXT,
                    daily_reply_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (business_connection_id, chat_id)
                );

                CREATE TABLE IF NOT EXISTS message_log (
                    update_id INTEGER PRIMARY KEY,
                    business_connection_id TEXT,
                    chat_id INTEGER,
                    message_id INTEGER,
                    seen_at TEXT NOT NULL,
                    UNIQUE (business_connection_id, chat_id, message_id)
                );
                """
            )

    def upsert_business_connection(self, payload: dict) -> BusinessConnectionRecord:
        connection_id = payload["id"]
        user = payload.get("user") or {}
        owner_user_id = user.get("id")
        owner_chat_id = payload.get("user_chat_id")
        is_enabled = bool(payload.get("is_enabled"))
        rights = payload.get("rights") or {}
        updated_at = iso_now()

        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO business_connections (
                    id, owner_user_id, owner_chat_id, is_enabled, rights_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner_user_id = excluded.owner_user_id,
                    owner_chat_id = excluded.owner_chat_id,
                    is_enabled = excluded.is_enabled,
                    rights_json = excluded.rights_json,
                    updated_at = excluded.updated_at
                """,
                (
                    connection_id,
                    owner_user_id,
                    owner_chat_id,
                    int(is_enabled),
                    json.dumps(rights, ensure_ascii=False, sort_keys=True),
                    updated_at,
                ),
            )
        return BusinessConnectionRecord(
            id=connection_id,
            owner_user_id=owner_user_id,
            owner_chat_id=owner_chat_id,
            is_enabled=is_enabled,
            rights=rights,
            updated_at=updated_at,
        )

    def get_business_connection(
        self, connection_id: str
    ) -> BusinessConnectionRecord | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM business_connections WHERE id = ?",
                (connection_id,),
            ).fetchone()
        if row is None:
            return None
        return BusinessConnectionRecord(
            id=row["id"],
            owner_user_id=row["owner_user_id"],
            owner_chat_id=row["owner_chat_id"],
            is_enabled=bool(row["is_enabled"]),
            rights=json.loads(row["rights_json"]),
            updated_at=row["updated_at"],
        )

    def list_business_connections(
        self, owner_user_id: int | None = None
    ) -> list[BusinessConnectionRecord]:
        sql = "SELECT * FROM business_connections"
        params: tuple = ()
        if owner_user_id is not None:
            sql += " WHERE owner_user_id = ? OR owner_chat_id = ?"
            params = (owner_user_id, owner_user_id)
        sql += " ORDER BY updated_at DESC"
        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            BusinessConnectionRecord(
                id=row["id"],
                owner_user_id=row["owner_user_id"],
                owner_chat_id=row["owner_chat_id"],
                is_enabled=bool(row["is_enabled"]),
                rights=json.loads(row["rights_json"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def get_or_create_chat_state(
        self, business_connection_id: str, chat_id: int
    ) -> ChatStateRecord:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO chat_states (
                    business_connection_id, chat_id
                ) VALUES (?, ?)
                """,
                (business_connection_id, chat_id),
            )
            row = conn.execute(
                """
                SELECT * FROM chat_states
                WHERE business_connection_id = ? AND chat_id = ?
                """,
                (business_connection_id, chat_id),
            ).fetchone()
        return ChatStateRecord(
            business_connection_id=row["business_connection_id"],
            chat_id=row["chat_id"],
            paused=bool(row["paused"]),
            last_reply_at=row["last_reply_at"],
            daily_reply_date=row["daily_reply_date"],
            daily_reply_count=row["daily_reply_count"],
        )

    def set_chat_paused(
        self, business_connection_id: str, chat_id: int, paused: bool
    ) -> None:
        self.get_or_create_chat_state(business_connection_id, chat_id)
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE chat_states SET paused = ?
                WHERE business_connection_id = ? AND chat_id = ?
                """,
                (int(paused), business_connection_id, chat_id),
            )

    def record_seen_message(
        self,
        update_id: int,
        business_connection_id: str | None,
        chat_id: int | None,
        message_id: int | None,
    ) -> bool:
        try:
            with self.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO message_log (
                        update_id, business_connection_id, chat_id, message_id, seen_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (update_id, business_connection_id, chat_id, message_id, iso_now()),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def record_reply(self, business_connection_id: str, chat_id: int) -> None:
        state = self.get_or_create_chat_state(business_connection_id, chat_id)
        current_day = today_key()
        if state.daily_reply_date == current_day:
            daily_count = state.daily_reply_count + 1
        else:
            daily_count = 1
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE chat_states
                SET last_reply_at = ?, daily_reply_date = ?, daily_reply_count = ?
                WHERE business_connection_id = ? AND chat_id = ?
                """,
                (iso_now(), current_day, daily_count, business_connection_id, chat_id),
            )
