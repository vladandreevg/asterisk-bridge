"""Запуск Stasis-хука crm_lookup: ARI WebSocket + запрос в CRM."""
import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.app.router import StasisRouter
from asterisk_bridge.ari.client import AriClient, events_url
from asterisk_bridge.ari.events import stasis_events
from asterisk_bridge.crm.client import CrmClient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stasis-хук crm_lookup")
    parser.add_argument("--ari-url", default="http://127.0.0.1:8088")
    parser.add_argument("--ari-user", default="bridge")
    parser.add_argument("--ari-secret", default="bridgepass")
    parser.add_argument("--app", default="crm_lookup")
    parser.add_argument("--crm-url", default="http://127.0.0.1:18081")
    parser.add_argument("--crm-key", default="test")
    parser.add_argument("--crm-timeout", type=float, default=2.5)
    parser.add_argument("--duration", type=float, default=0.0)
    parser.add_argument("--inbound-log", default="var/inbound.jsonl")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    crm = CrmClient(args.crm_url, args.crm_key, timeout=args.crm_timeout)
    ari = AriClient(args.ari_url, args.ari_user, args.ari_secret)
    inbound_path = Path(args.inbound_log)
    inbound_path.parent.mkdir(parents=True, exist_ok=True)

    def log_inbound(item: dict) -> None:
        with inbound_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    router = StasisRouter(crm=crm, ari=ari, on_inbound=log_inbound)
    url = events_url(args.ari_url, args.app, args.ari_user, args.ari_secret)

    async def run() -> None:
        task = stasis_events(url, router.on_stasis_start)
        if args.duration:
            try:
                await asyncio.wait_for(task, args.duration)
            except TimeoutError:
                print("router: остановка по таймеру", file=sys.stderr)
        else:
            await task

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
