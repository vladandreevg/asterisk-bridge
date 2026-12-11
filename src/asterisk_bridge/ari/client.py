"""ARI REST: установка переменной канала и возврат в диалплан."""
from __future__ import annotations

import asyncio
import base64
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

Transport = Callable[[str, str, dict[str, str], float], tuple[int, bytes]]


class AriError(Exception):
    """ARI недоступен или вернул ошибку."""


def default_transport(
    method: str, url: str, headers: dict[str, str], timeout: float
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class AriClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        timeout: float = 5.0,
        transport: Transport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        self.transport: Transport = transport or default_transport

    def _request(self, method: str, path: str, params: dict[str, str] | None = None) -> None:
        url = f"{self.base_url}/ari/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        token = base64.b64encode(f"{self.username}:{self.password}".encode()).decode()
        status, body = self.transport(
            method, url, {"Authorization": f"Basic {token}"}, self.timeout
        )
        if status >= 400:
            raise AriError(f"ARI {method} {path}: HTTP {status} {body[:200]!r}")

    async def set_variable(self, channel_id: str, name: str, value: str) -> None:
        await asyncio.to_thread(
            self._request,
            "POST",
            f"channels/{urllib.parse.quote(channel_id)}/variable",
            {"variable": name, "value": value},
        )

    async def continue_in_dialplan(self, channel_id: str) -> None:
        await asyncio.to_thread(
            self._request, "POST", f"channels/{urllib.parse.quote(channel_id)}/continue"
        )


def events_url(base_url: str, app: str, username: str, password: str) -> str:
    """WS-адрес событий ARI для приложения Stasis."""
    parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    host = parsed.netloc
    query = urllib.parse.urlencode({"app": app, "api_key": f"{username}:{password}"})
    return f"{scheme}://{host}/ari/events?{query}"
