"""SQLite-хранилище: подключение, инициализация схемы, WAL."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 2
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(path: str | Path) -> sqlite3.Connection:
    """Открыть БД с WAL и включёнными внешними ключами."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(path: str | Path) -> sqlite3.Connection:
    """Создать/обновить схему. Идемпотентно; возвращает открытое соединение."""
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        # миграция v1 -> v2: ссылка на запись в вызове
        columns = {row[1] for row in conn.execute("PRAGMA table_info(calls)")}
        if "recording_url" not in columns:
            conn.execute("ALTER TABLE calls ADD COLUMN recording_url TEXT")
        conn.execute(
            "INSERT INTO schema_version(id, value) VALUES (1, ?)"
            " ON CONFLICT(id) DO NOTHING",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    except Exception:
        conn.close()
        raise
    return conn
