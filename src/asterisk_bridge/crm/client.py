"""HTTP-клиент к CRM: события в /calls/events, разбор to_ext."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

Transport = Callable[[str, bytes, float], tuple[int, bytes]]


class CrmError(Exception):
    """CRM недоступна или ответила не по контракту."""


def default_transport(url: str, body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url,
        data=body,
        # CRM принимает JSON только при точном значении (сравнение строкой), без charset.
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        # тело ошибки важно для диагностики (CRM отдаёт JSON с причиной)
        return exc.code, exc.read() or b""


class CrmClient:
    def __init__(
        self,
        base_url: str,
        crm_key: str,
        timeout: float = 2.5,
        transport: Transport | None = None,
        events_path: str = "/calls/events",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.crm_key = crm_key
        self.timeout = timeout
        self.transport: Transport = transport or default_transport
        self.events_path = events_path if events_path.startswith("/") else "/" + events_path

    def send_event(self, payload: dict) -> dict:
        query = urllib.parse.urlencode({"crmkey": self.crm_key})
        url = f"{self.base_url}{self.events_path}?{query}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            status, raw = self.transport(url, body, self.timeout)
        except (TimeoutError, OSError) as exc:
            raise CrmError(f"CRM недоступна: {exc}") from exc
        if status != 200:
            detail = raw.decode("utf-8", "replace").strip()[:300]
            raise CrmError(f"CRM ответила HTTP {status}: {detail}")
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CrmError(f"CRM вернула не JSON: {exc}") from exc
