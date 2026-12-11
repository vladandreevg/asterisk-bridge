"""Durable-очередь доставки событий в CRM: порядок, ретраи, dead-letter."""
from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable

from .client import CrmError

Sender = Callable[[dict], object]


class Outbox:
    def __init__(
        self,
        conn: sqlite3.Connection,
        sender: Sender,
        max_attempts: int = 8,
        base_delay: float = 1.0,
        max_delay: float = 300.0,
        limit: int = 100,
    ) -> None:
        self.conn = conn
        self.sender = sender
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.limit = limit

    def due(self, now: float, limit: int | None = None) -> list[sqlite3.Row]:
        return self.conn.execute(
            """
            SELECT * FROM outbox
            WHERE status = 'pending' AND next_attempt_at <= ?
            ORDER BY id
            LIMIT ?
            """,
            (now, limit or self.limit),
        ).fetchall()

    def deliver_once(self, now: float | None = None, limit: int | None = None) -> int:
        """Отправить все созревшие задачи. Возвращает число доставленных."""
        moment = time.time() if now is None else now
        delivered = 0
        for row in self.due(moment, limit):
            try:
                self.sender(json.loads(row["payload"]))
            except CrmError as exc:
                self._schedule_retry(row, moment, str(exc))
                continue
            self.conn.execute(
                "UPDATE outbox SET status='sent', attempts=attempts+1, last_error=NULL"
                " WHERE id=?",
                (row["id"],),
            )
            self.conn.commit()
            delivered += 1
        return delivered

    def _schedule_retry(self, row: sqlite3.Row, now: float, error: str) -> None:
        attempts = int(row["attempts"]) + 1
        if attempts >= self.max_attempts:
            self.conn.execute(
                "UPDATE outbox SET status='dead', attempts=?, last_error=? WHERE id=?",
                (attempts, error, row["id"]),
            )
        else:
            delay = min(self.max_delay, self.base_delay * (2 ** (attempts - 1)))
            self.conn.execute(
                "UPDATE outbox SET status='pending', attempts=?, next_attempt_at=?,"
                " last_error=? WHERE id=?",
                (attempts, now + delay, error, row["id"]),
            )
        self.conn.commit()
