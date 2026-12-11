"""Асинхронный AMI-клиент: логин, поток событий, переподключение."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Self

from .protocol import format_action, parse_block

LOG = logging.getLogger(__name__)


class AmiError(Exception):
    """Ошибка протокола или соединения с AMI."""


class AmiClient:
    """Минимальный AMI-клиент: Login + поток событий."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        secret: str,
        connect_timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.secret = secret
        self.connect_timeout = connect_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def __aenter__(self) -> Self:
        await self.connect()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def connect(self) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.connect_timeout
            )
        except (TimeoutError, OSError) as exc:
            raise AmiError(f"не удалось подключиться к AMI {self.host}:{self.port}: {exc}") from exc

        try:
            banner = await asyncio.wait_for(self._reader.readline(), self.connect_timeout)
        except TimeoutError as exc:
            raise AmiError("AMI не прислал приветствие") from exc
        if not banner.startswith(b"Asterisk Call Manager"):
            raise AmiError(f"неожиданное приветствие AMI: {banner!r}")

        await self._login()

    async def _login(self) -> None:
        response = await self.action("Login", Username=self.username, Secret=self.secret)
        if response.get("Response") != "Success":
            raise AmiError(f"AMI отклонил логин: {response.get('Message', response)}")

    async def action(self, action: str, **fields: str) -> dict[str, str]:
        if self._writer is None:
            raise AmiError("соединение не открыто")
        self._writer.write(format_action(action, **fields))
        await self._writer.drain()
        # Между отправкой и ответом могут прийти события (например, Newchannel),
        # поэтому ждём именно сообщение с Response, а не первое в потоке.
        for _ in range(100):
            message = await self._read_message()
            if "Response" in message:
                return message
        raise AmiError(f"{action}: нет ответа от AMI")

    async def action_collect(self, action: str, complete_event: str, **fields: str) -> list[dict]:
        """Действие, ответ на которое приходит потоком событий до complete_event."""
        if self._writer is None:
            raise AmiError("соединение не открыто")
        self._writer.write(format_action(action, **fields))
        await self._writer.drain()
        events: list[dict] = []
        while True:
            message = await self._read_message()
            if message.get("Event") == complete_event:
                break
            if "Event" in message:
                events.append(message)
        return events

    async def _read_message(self) -> dict[str, str]:
        if self._reader is None:
            raise AmiError("соединение не открыто")
        try:
            raw = await self._reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, ConnectionError) as exc:
            raise AmiError("соединение с AMI закрыто") from exc
        return parse_block(raw.decode("utf-8", "replace"))

    async def events(self) -> AsyncIterator[dict[str, str]]:
        """Бесконечный поток событий (ответы на действия сюда не попадают)."""
        while True:
            message = await self._read_message()
            if "Event" in message:
                yield message

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (ConnectionError, OSError):
                pass
        self._reader = None
        self._writer = None
