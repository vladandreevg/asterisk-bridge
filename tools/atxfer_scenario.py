"""Сценарий attended-перевода: звонок 103->104, консультация с 105, завершение."""
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.ami.channels import list_channels
from asterisk_bridge.ami.client import AmiClient


async def find_channel(ami, prefix):
    for channel in await list_channels(ami):
        if channel["name"].startswith(prefix):
            return channel["name"]
    return None


async def main(out_path: str) -> int:
    events = []
    # Два соединения: действия и события нельзя читать из одного потока одновременно.
    async with AmiClient("127.0.0.1", 5038, "bridge", "bridgepass") as events_ami, \
            AmiClient("127.0.0.1", 5038, "bridge", "bridgepass") as ami:
        async def reader():
            try:
                async for event in events_ami.events():
                    events.append({"received_at": time.time(), "event": event})
            except Exception:  # noqa: BLE001, S110 - соединение закрывается при выходе
                pass  # штатное завершение чтения событий

        task = asyncio.create_task(reader())
        await ami.action("Originate", Channel="PJSIP/103", Application="Dial",
                         Data="PJSIP/104,30,t", Timeout="30000", Async="true")
        await asyncio.sleep(4)
        transferer = await find_channel(ami, "PJSIP/103-")
        print("transferer:", transferer, flush=True)
        if not transferer:
            task.cancel()
            return 2
        response = await ami.action("Atxfer", Channel=transferer,
                                     Exten="105", Context="from-internal")
        print("Atxfer:", response.get("Response"), response.get("Message", ""), flush=True)
        await asyncio.sleep(5)
        await ami.action("Hangup", Channel=transferer)
        await asyncio.sleep(3)
        task.cancel()
    Path(out_path).write_text(json.dumps(events, ensure_ascii=False, indent=1), encoding="utf-8")
    print("events:", len(events), flush=True)
    return 0


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "var/atxfer.json"
    raise SystemExit(asyncio.run(main(target)))