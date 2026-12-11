"""CLI: захват сырых AMI-событий в JSONL.

Запуск:
  python -m asterisk_bridge.ami.capture --host 127.0.0.1 --port 5038 \
      --user bridge --secret bridgepass --out var/events.jsonl --duration 20
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from .client import AmiClient, AmiError


async def capture_once(args: argparse.Namespace, out) -> int:
    count = 0

    async def consume() -> None:
        nonlocal count
        async with AmiClient(args.host, args.port, args.user, args.secret) as ami:
            print(f"ami: connected {args.host}:{args.port}", file=sys.stderr, flush=True)
            async for event in ami.events():
                record = {"received_at": round(time.time(), 6), "event": event}
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                out.flush()
                count += 1
                name = event.get("Event", "?")
                print(f"ami: {name} {event.get('Uniqueid', '')}".rstrip(), file=sys.stderr, flush=True)
                if args.max_events and count >= args.max_events:
                    print(f"ami: остановка по max-events={args.max_events}", file=sys.stderr)
                    return

    if args.duration:
        # Таймер должен срабатывать и когда событий нет: иначе захват висит на readuntil.
        try:
            await asyncio.wait_for(consume(), args.duration)
        except TimeoutError:
            print(f"ami: остановка по таймеру, событий {count}", file=sys.stderr, flush=True)
    else:
        await consume()
    return 0


async def run(args: argparse.Namespace, out) -> int:
    attempt = 0
    while True:
        try:
            return await capture_once(args, out)
        except AmiError as exc:
            attempt += 1
            if attempt > args.retries:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            delay = min(30, 2**attempt)
            print(f"ami: {exc}; повтор через {delay}с", file=sys.stderr, flush=True)
            await asyncio.sleep(delay)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Захват AMI-событий в JSONL")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5038)
    parser.add_argument("--user", required=True)
    parser.add_argument("--secret", required=True)
    parser.add_argument("--out", default="var/events.jsonl")
    parser.add_argument("--duration", type=float, default=0.0, help="секунды; 0 — бесконечно")
    parser.add_argument("--max-events", type=int, default=0)
    parser.add_argument("--retries", type=int, default=3)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Файл открывается синхронно, чтобы не делать блокирующий open внутри корутины.
    with out_path.open("w", encoding="utf-8") as out:
        try:
            return asyncio.run(run(args, out))
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
