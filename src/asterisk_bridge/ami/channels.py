"""Список каналов и принудительное завершение через AMI."""
from __future__ import annotations

from .client import AmiClient


async def list_channels(ami: AmiClient) -> list[dict]:
    events = await ami.action_collect("CoreShowChannels", "CoreShowChannelsComplete")
    result: list[dict] = []
    for event in events:
        if event.get("Event") != "CoreShowChannel":
            continue
        try:
            seconds = float(event.get("Duration") or 0)
        except ValueError:
            seconds = 0.0
        result.append({"name": event.get("Channel", ""), "seconds": seconds})
    return result


async def hangup_channel(ami: AmiClient, channel: str) -> None:
    await ami.action("Hangup", Channel=channel)
