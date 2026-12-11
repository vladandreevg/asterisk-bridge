"""Поток событий ARI по WebSocket: StasisStart → обработчик."""
from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable

import websockets

LOG = logging.getLogger(__name__)

Handler = Callable[[dict, list[str]], Awaitable[None]]


async def stasis_events(ws_url: str, on_statis_start: Handler) -> None:
    """Подключиться к ARI и обрабатывать StasisStart до разрыва соединения."""
    async with websockets.connect(ws_url, max_size=2**22) as socket:
        LOG.info("ARI подключён: %s", ws_url.split("?")[0])
        async for raw in socket:
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                LOG.warning("ARI: некорректный JSON")
                continue
            if message.get("type") == "StasisStart":
                channel = message.get("channel") or {}
                args = message.get("args") or []
                await on_statis_start(channel, args)
