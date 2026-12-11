"""Запись контрактных событий в SQLite и постановка в durable outbox."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time

CALL_END = "call_end"


def _without_none(event: dict) -> dict:
    """CRM (PHP 8) падает на null в normalizePhone — отправляем пустые строки."""
    return {key: ("" if value is None else value) for key, value in event.items()}


class CallStore:
    """Персистентность вызовов и очереди доставки.

    Каждое контрактное событие:
    * обновляет строку вызова (calls),
    * при наличии dial_id — строку этапа (legs),
    * ставит ровно одну задачу доставки в outbox (dedupe по call_id/event/dial_id).
    """

    def __init__(self, conn: sqlite3.Connection, tenant: str = "main") -> None:
        self.conn = conn
        self.tenant = tenant

    def record(self, event: dict) -> bool:
        """Сохранить событие. True, если добавлена новая задача в outbox."""
        self._upsert_call(event)
        if event.get("dial_id"):
            self._upsert_leg(event)
        inserted = self._enqueue(_without_none(event))
        self.conn.commit()
        return inserted

    # --- вызов -------------------------------------------------------

    def _upsert_call(self, event: dict) -> None:
        call_id = event["call_id"]
        is_end = event.get("event_type") == CALL_END
        started = float(event.get("call_start_time") or time.time())
        direction = event.get("call_direction") or event.get("direction") or "internal"
        cid = event.get("call_cid_num") or event.get("cid_num") or ""
        callee = event.get("call_callee_num") or event.get("callee_num") or ""
        did = event.get("did") or None
        ended = event.get("call_end_time") if is_end else None
        noanswer = event.get("noanswer") if is_end else None
        has_record = event.get("has_record") if is_end else None
        recording_url = event.get("recording_url") or None
        state = "ended" if is_end else "active"

        self.conn.execute(
            """
            INSERT INTO calls(call_id, tenant, call_direction, call_cid_num, call_callee_num,
                              did, started_at, ended_at, noanswer, has_record, state,
                              recording_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(call_id) DO UPDATE SET
                call_cid_num    = COALESCE(excluded.call_cid_num, calls.call_cid_num),
                call_callee_num = COALESCE(excluded.call_callee_num, calls.call_callee_num),
                did             = COALESCE(excluded.did, calls.did),
                started_at      = MIN(calls.started_at, excluded.started_at),
                ended_at        = COALESCE(excluded.ended_at, calls.ended_at),
                noanswer        = COALESCE(excluded.noanswer, calls.noanswer),
                has_record      = COALESCE(excluded.has_record, calls.has_record),
                recording_url   = COALESCE(excluded.recording_url, calls.recording_url),
                state           = CASE WHEN excluded.ended_at IS NOT NULL
                                       THEN 'ended' ELSE calls.state END
            """,
            (call_id, self.tenant, direction, cid, callee, did, started,
             ended, noanswer, has_record, state, recording_url),
        )

    # --- этап --------------------------------------------------------

    def _upsert_leg(self, event: dict) -> None:
        dial_id = event["dial_id"]
        try:
            seq = int(str(dial_id).rsplit("_", 1)[-1])
        except ValueError:
            seq = 0
        started = float(event.get("dial_start_time") or event.get("call_start_time") or time.time())
        self.conn.execute(
            """
            INSERT INTO legs(dial_id, call_id, seq, cid_num, callee_num, direction,
                             from_queue, started_at, answered_at, ended_at,
                             dial_status, wait_duration, talk_duration)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dial_id) DO UPDATE SET
                answered_at   = COALESCE(excluded.answered_at, legs.answered_at),
                ended_at      = COALESCE(excluded.ended_at, legs.ended_at),
                dial_status   = COALESCE(excluded.dial_status, legs.dial_status),
                wait_duration = COALESCE(excluded.wait_duration, legs.wait_duration),
                talk_duration = COALESCE(excluded.talk_duration, legs.talk_duration)
            """,
            (
                dial_id, event["call_id"], seq,
                event.get("cid_num"), event.get("callee_num"), event.get("direction"),
                event.get("from_queue"), started,
                event.get("dial_answer_time"), event.get("dial_end_time"),
                event.get("dial_status"), event.get("wait_duration"), event.get("talk_duration"),
            ),
        )

    # --- чтение для записей -----------------------------------------

    def get_call(self, call_id: str) -> dict | None:
        row = self.conn.execute(
            """
            SELECT c.call_id, c.call_direction, c.call_cid_num, c.call_callee_num,
                   c.did, c.started_at, l.direction, l.cid_num, l.callee_num
            FROM calls c
            LEFT JOIN legs l ON l.call_id = c.call_id
                AND l.seq = (SELECT MAX(seq) FROM legs WHERE call_id = c.call_id)
            WHERE c.call_id = ?
            """,
            (call_id,),
        ).fetchone()
        return dict(row) if row else None

    def mark_recorded(self, call_id: str) -> None:
        self.conn.execute("UPDATE calls SET has_record = 1 WHERE call_id = ?", (call_id,))
        self.conn.commit()

    # --- outbox ------------------------------------------------------

    def _enqueue(self, event: dict) -> bool:
        key = hashlib.sha1(
            f"{event['call_id']}|{event['event']}|{event.get('dial_id') or ''}".encode()
        ).hexdigest()
        now = time.time()
        cursor = self.conn.execute(
            """
            INSERT OR IGNORE INTO outbox(call_id, event, dial_id, dedupe_key, payload,
                                         created_at, next_attempt_at, attempts, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'pending')
            """,
            (
                event["call_id"], event["event"], event.get("dial_id"), key,
                json.dumps(event, ensure_ascii=False), now, now,
            ),
        )
        return cursor.rowcount == 1
