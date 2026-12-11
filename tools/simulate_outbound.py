"""Проверка исходящего маршрута: звоним на заведомо неверный номер."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.ami.client import AmiClient


async def main() -> int:
    async with AmiClient("127.0.0.1", 5038, "bridge", "bridgepass") as ami:
        response = await ami.action(
            "Originate", Channel="Local/9128844139@from-internal",
            Application="Wait", Data="8", Timeout="30000", Async="true")
        print("originate:", response.get("Response"), response.get("Message", ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))