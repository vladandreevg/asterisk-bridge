"""WSGI-приложение для CRM: /calls/list, /calls/list_extra, /calls/place_call.

Выбор WSGI вместо FastAPI: сервис остаётся на stdlib, тестируется без установки
ASGI-стека; при необходимости оборачивается любым WSGI-сервером.
"""
from __future__ import annotations

import base64
import hmac
import json
import sqlite3
import time
import urllib.parse
from datetime import datetime
from datetime import time as dtime
from zoneinfo import ZoneInfo

ZERO_DATE = "0000-00-00 00:00:00.00000"
LIST_FORMAT = [
    "call_date", "call_id", "cid_num", "callee_num", "did", "call_status",
    "ringing_duration", "talking_duration", "recording_url",
]
EXTRA_FORMAT = LIST_FORMAT + ["time_answer", "direction", "call_direction", "dial_status"]
MAX_CALLS_LIMIT = 10000
REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found",
           500: "Internal Server Error"}


class ApiError(Exception):
    """Ошибка входных данных."""


def create_app(config, conn, originate=None):
    return CrmApi(config, conn, originate)


class CrmApi:
    def __init__(self, config, conn: sqlite3.Connection, originate=None) -> None:
        self.config = config
        self.conn = conn
        self.originate = originate
        self.tz = ZoneInfo(config.service.timezone)

    # --- WSGI --------------------------------------------------------

    def __call__(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/")
        try:
            if path == "/health" and method == "GET":
                return self._json(start_response, 200, {"status": "ok"})

            if (path.startswith("/calls/") or path == "/status") and not self._authorized(environ):
                return self._json(
                    start_response, 401,
                    {"resp_status": "error", "error": "Unauthorized"},
                    extra_headers=[("WWW-Authenticate", 'Basic realm="asterisk-bridge"')],
                )

            if path == "/status" and method == "GET":
                return self._status(start_response)
            if path in ("/calls/list", "/calls/list_extra") and method == "GET":
                return self._list(environ, start_response, path.endswith("extra"))
            if path == "/calls/place_call" and method == "POST":
                return self._place_call(environ, start_response)
            if path == "/record" and method == "GET":
                return self._record(environ, start_response)
            return self._json(start_response, 404,
                              {"resp_status": "error", "error": "not found"})
        except ApiError as exc:
            return self._json(start_response, 400,
                              {"resp_status": "error", "error": str(exc)})
        except sqlite3.Error as exc:  # pragma: no cover - защита от порчи БД
            return self._json(start_response, 500,
                              {"resp_status": "error", "error": f"db: {exc}"})

    def _authorized(self, environ) -> bool:
        header = environ.get("HTTP_AUTHORIZATION", "")
        if not header.lower().startswith("basic "):
            return False
        try:
            raw = base64.b64decode(header.split(" ", 1)[1]).decode()
        except (ValueError, UnicodeDecodeError):
            return False
        user, _, password = raw.partition(":")
        auth = self.config.service.api_auth
        return (hmac.compare_digest(user, auth.user)
                and hmac.compare_digest(password, auth.password))

    def _json(self, start_response, status: int, payload: dict, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = [("Content-Type", "application/json; charset=utf-8"),
                   ("Content-Length", str(len(body)))]
        headers.extend(extra_headers or [])
        start_response(f"{status} {REASONS.get(status, 'OK')}", headers)
        return [body]

    # --- /calls/list -------------------------------------------------

    def _list(self, environ, start_response, extra: bool):
        query = urllib.parse.parse_qs(environ.get("QUERY_STRING", ""))
        params = {key: values[-1] for key, values in query.items()}

        now = time.time()
        start_of_day = datetime.combine(datetime.now(self.tz).date(), dtime.min, tzinfo=self.tz)
        from_ts = self._parse_date(params.get("from_date"), start_of_day.timestamp())
        to_ts = self._parse_date(params.get("to_date"), now)
        if from_ts > to_ts:
            raise ApiError("from_date позже to_date")

        max_calls = self._int_param(params.get("max_calls"), MAX_CALLS_LIMIT)
        max_calls = max(1, min(max_calls, MAX_CALLS_LIMIT))
        offset = max(0, self._int_param(params.get("offset"), 0))
        number = (params.get("num") or "").strip() or None

        rows = self.conn.execute(
            """
            SELECT c.call_id, c.call_direction, c.call_cid_num, c.call_callee_num,
                   c.did, c.started_at,
                   l.dial_id, l.seq, l.cid_num, l.callee_num, l.direction,
                   l.started_at AS leg_started, l.answered_at,
                   l.dial_status, l.wait_duration, l.talk_duration,
                   c.recording_url
            FROM legs l JOIN calls c ON c.call_id = l.call_id
            WHERE c.started_at >= ? AND c.started_at <= ?
              AND (? IS NULL OR l.cid_num = ? OR l.callee_num = ?
                   OR c.call_cid_num = ? OR c.call_callee_num = ?)
            ORDER BY c.started_at, l.started_at, l.seq
            LIMIT ? OFFSET ?
            """,
            (from_ts, to_ts, number, number, number, number, number,
             max_calls, offset),
        ).fetchall()

        calls = [self._row(row, extra) for row in rows]
        return self._json(start_response, 200, {
            "resp_status": "ok",
            "error": "",
            "format": EXTRA_FORMAT if extra else LIST_FORMAT,
            "calls": calls,
            "calls_count": len(calls),
            "max_calls": max_calls,
            "offset": offset,
        })

    def _row(self, row: sqlite3.Row, extra: bool) -> list:
        answered = row["answered_at"]
        base = [
            self._format_ts(row["started_at"]),
            row["call_id"],
            row["cid_num"] or "",
            row["callee_num"] or "",
            row["did"] or "",
            row["dial_status"] or "",
            round(row["wait_duration"] or 0, 6),
            round(row["talk_duration"] or 0, 6),
            row["recording_url"] or "",
        ]
        if extra:
            base += [
                self._format_ts(answered) if answered else ZERO_DATE,
                row["direction"] or "",
                row["call_direction"],
                row["dial_status"] or "",
            ]
        return base

    # --- /calls/place_call -------------------------------------------

    def _place_call(self, environ, start_response):
        length = int(environ.get("CONTENT_LENGTH") or 0)
        raw = environ["wsgi.input"].read(length) if length else b"{}"
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            raise ApiError(f"невалидный JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise ApiError("ожидался JSON-объект")

        first = str(payload.get("call_first_num") or "").strip()
        second = str(payload.get("connect_with_num") or "").strip()
        if not first:
            raise ApiError("call_first_num: обязательное поле")
        if not second:
            raise ApiError("connect_with_num: обязательное поле")
        if self.originate is None:
            raise ApiError("originate не сконфигурирован")

        try:
            self.originate(first, second)
        except Exception as exc:  # noqa: BLE001 - источник ошибки — AMI/ARI
            return self._json(start_response, 200,
                              {"resp_status": "error",
                               "error": f"не удалось поставить вызов: {exc}"})
        return self._json(start_response, 200, {"resp_status": "ok", "error": ""})

    # --- /status -----------------------------------------------------

    def _status(self, start_response):
        def scalar(sql: str, params: tuple = ()) -> int:
            return int(self.conn.execute(sql, params).fetchone()[0])

        moment = time.time()
        payload = {
            "status": "ok",
            "calls_active": scalar("SELECT COUNT(*) FROM calls WHERE state='active'"),
            "calls_total": scalar("SELECT COUNT(*) FROM calls"),
            "outbox_pending": scalar(
                "SELECT COUNT(*) FROM outbox WHERE status='pending'"),
            "outbox_dead": scalar("SELECT COUNT(*) FROM outbox WHERE status='dead'"),
            "events_last_hour": scalar(
                "SELECT COUNT(*) FROM outbox WHERE created_at >= ?", (moment - 3600,)),
            "recordings": scalar("SELECT COUNT(*) FROM calls WHERE has_record=1"),
        }
        return self._json(start_response, 200, payload)

    # --- /record -----------------------------------------------------

    def _record(self, environ, start_response):
        query = urllib.parse.parse_qs(environ.get("QUERY_STRING", ""))
        raw = (query.get("file") or [""])[-1].strip()
        if not raw:
            raise ApiError("file: обязательный параметр")

        root = self.config.asterisk.recording_root.resolve()
        relative = urllib.parse.unquote(raw).lstrip("/")
        target = (root / relative).resolve()
        if target != root and root not in target.parents:
            raise ApiError("file: недопустимый путь")
        if not target.is_file():
            return self._json(start_response, 404,
                              {"resp_status": "error", "error": "запись не найдена"})

        data = target.read_bytes()
        content_type = {
            ".wav": "audio/wav",
            ".mp3": "audio/mpeg",
            ".gsm": "audio/x-gsm",
            ".ogg": "audio/ogg",
        }.get(target.suffix.lower(), "application/octet-stream")
        start_response("200 OK", [
            ("Content-Type", content_type),
            ("Content-Length", str(len(data))),
        ])
        return [data]

    # --- утилиты -----------------------------------------------------

    def _format_ts(self, epoch: float | None) -> str:
        if epoch is None:
            return ZERO_DATE
        moment = datetime.fromtimestamp(epoch, self.tz)
        return moment.strftime("%Y-%m-%d %H:%M:%S.") + f"{moment.microsecond:06d}"[:5]

    def _parse_date(self, value: str | None, default: float) -> float:
        if not value:
            return default
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(value, fmt).replace(tzinfo=self.tz).timestamp()
            except ValueError:
                continue
        raise ApiError(f"неверный формат даты: {value!r} (ожидается Y-m-d или Y-m-d H:M:S)")

    @staticmethod
    def _int_param(value: str | None, default: int) -> int:
        if value in (None, ""):
            return default
        try:
            parsed = int(value)
        except ValueError as exc:
            raise ApiError(f"ожидалось целое число, получено {value!r}") from exc
        return parsed
