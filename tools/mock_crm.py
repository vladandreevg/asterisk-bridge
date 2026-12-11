"""Mock-CRM для стенда: принимает события, пишет JSONL, умеет to_ext и сбои.

Запуск: python tools/mock_crm.py --port 8080 --log events.jsonl --to-ext 101
"""
from __future__ import annotations

import argparse
import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class State:
    def __init__(self, log_path: Path, to_ext: str | None, fail_rate: float, delay_ms: int):
        self.log_path = log_path
        self.to_ext = to_ext
        self.fail_rate = fail_rate
        self.delay_ms = delay_ms
        self.count = 0
        self.lock = threading.Lock()

    def record(self, event: dict) -> None:
        line = json.dumps(event, ensure_ascii=False)
        with self.lock:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            self.count += 1


def make_handler(state: State):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MockCRM/0.1"

        def _json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path.startswith("/health"):
                self._json(200, {"status": "ok", "events": state.count})
            else:
                self._json(404, {"resp_status": "error", "error": "not found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                event = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                self._json(400, {"resp_status": "error", "error": "invalid json"})
                return

            if state.delay_ms:
                time.sleep(state.delay_ms / 1000.0)
            if state.fail_rate and random.random() < state.fail_rate:
                self._json(500, {"resp_status": "error", "error": "injected failure"})
                return

            state.record(event)
            response = {"resp_status": "ok", "error": ""}
            if event.get("event") == "inbound_start" and state.to_ext:
                response["to_ext"] = state.to_ext
            self._json(200, response)

        def log_message(self, fmt: str, *args) -> None:
            pass

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="Mock-CRM для стенда asterisk-bridge")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--log", default="events.jsonl")
    parser.add_argument("--to-ext", default=None, help="номер для ответа to_ext")
    parser.add_argument("--fail-rate", type=float, default=0.0)
    parser.add_argument("--delay-ms", type=int, default=0)
    args = parser.parse_args()

    state = State(Path(args.log), args.to_ext, args.fail_rate, args.delay_ms)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(state))
    print(f"mock-crm: http://0.0.0.0:{args.port} -> {state.log_path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
