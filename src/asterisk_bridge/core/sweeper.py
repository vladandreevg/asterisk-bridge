"""Периодическая уборка: зависшие вызовы, старые задачи outbox, долгие каналы."""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class SweepResult:
    closed_calls: int = 0
    cleaned_outbox: int = 0
    hung_channels: int = 0


class Sweeper:
    """Закрывает «сиротские» вызовы и чистит доставленные задачи.

    Каналы (зависшие разговоры) снимаются через переданные callbacks: сам sweeper
    не знает про AMI, поэтому легко тестируется.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        stale_call_hours: float = 2.0,
        outbox_retention_days: float = 30.0,
        channel_max_minutes: float = 60.0,
        list_channels: Callable[[], list[dict]] | None = None,
        hangup_channel: Callable[[str], None] | None = None,
    ) -> None:
        self.conn = conn
        self.stale_call_hours = stale_call_hours
        self.outbox_retention_days = outbox_retention_days
        self.channel_max_minutes = channel_max_minutes
        self.list_channels = list_channels
        self.hangup_channel = hangup_channel

    def sweep(self, now: float | None = None) -> SweepResult:
        moment = time.time() if now is None else now
        result = SweepResult()

        cursor = self.conn.execute(
            """
            UPDATE calls
               SET state = 'ended',
                   ended_at = COALESCE(ended_at, ?),
                   stale_reason = 'sweeper'
             WHERE state = 'active' AND started_at < ?
            """,
            (moment, moment - self.stale_call_hours * 3600),
        )
        result.closed_calls = cursor.rowcount

        cursor = self.conn.execute(
            "DELETE FROM outbox WHERE status = 'sent' AND created_at < ?",
            (moment - self.outbox_retention_days * 86400,),
        )
        result.cleaned_outbox = cursor.rowcount

        if self.list_channels and self.hangup_channel:
            limit = self.channel_max_minutes * 60
            for channel in self.list_channels():
                if float(channel.get("seconds") or 0) > limit:
                    self.hangup_channel(channel["name"])
                    result.hung_channels += 1

        self.conn.commit()
        return result
