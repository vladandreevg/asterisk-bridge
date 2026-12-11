"""Симуляция входящего: Local/s@from-trunk, чтобы проверить буфер и попап."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.ami.client import AmiClient


async def main() -> int:
    async with AmiClient("127.0.0.1", 5038, "bridge", "bridgepass") as ami:
        response = await ami.action(
            "Originate", Channel="Local/s@from-trunk", CallerID="79990001122 <79990001122>",
            Application="Wait", Data="20", Timeout="25000", Async="true")
        print("originate:", response.get("Response"), response.get("Message", ""))
    await asyncio.sleep(0.5)
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))