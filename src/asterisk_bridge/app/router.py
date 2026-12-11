"""Stasis-хук crm_lookup: inbound_start → CRM → to_ext → возврат в диалплан."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Protocol

from ..core.mapping import DialMapper
from ..crm.client import CrmClient, CrmError

LOG = logging.getLogger(__name__)


class AriActions(Protocol):
    async def set_variable(self, channel_id: str, name: str, value: str) -> None: ...
    async def continue_in_dialplan(self, channel_id: str) -> None: ...


class StasisRouter:
    def __init__(
        self,
        crm: CrmClient,
        ari: AriActions,
        mapper: DialMapper | None = None,
        timeout: float = 2.5,
        on_inbound: Callable[[dict], None] | None = None,
    ) -> None:
        self.crm = crm
        self.ari = ari
        self.mapper = mapper or DialMapper()
        self.timeout = timeout
        self.on_inbound = on_inbound

    async def on_stasis_start(self, channel: dict, args: list[str]) -> dict | None:
        call_id = str(channel.get("id", ""))
        dialplan = channel.get("dialplan") or {}
        exten = args[0] if args else str(dialplan.get("exten", ""))
        caller = (channel.get("caller") or {}).get("number", "")
        # DID берём из аргумента Stasis (диалплан передаёт его явно), иначе — extension
        did = exten if args else str(dialplan.get("exten", exten))

        registered_at = time.time()
        payload = self.mapper.register_inbound(
            call_id, at=registered_at, cid=caller, callee=exten, did=did
        )
        if self.on_inbound is not None:
            self.on_inbound(
                {
                    "call_id": call_id,
                    "at": registered_at,
                    "cid": caller,
                    "callee": exten,
                    "did": did,
                }
            )

        to_ext = ""
        try:
            response = self.crm.send_event(payload)
            to_ext = str(response.get("to_ext") or "").strip()
        except CrmError as exc:
            LOG.warning("CRM не ответила на inbound_start: %s", exc, extra={"call_id": call_id})

        try:
            if to_ext:
                await self.ari.set_variable(call_id, "CRM_TO_EXT", to_ext)
            await self.ari.continue_in_dialplan(call_id)
        except OSError as exc:
            LOG.error("ARI не смог вернуть канал в диалплан: %s", exc, extra={"call_id": call_id})
        return payload
