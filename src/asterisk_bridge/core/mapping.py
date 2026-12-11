"""Маппинг AMI-событий в контракт «Asterisk API».

M1: только события дозвона (Dial) — исходящие/внутренние звонки.
Каждое входящее AMI-событие превращается в ноль или несколько контрактных событий.
"""
from __future__ import annotations

from dataclasses import dataclass, field

ZERO_DATE = "0000-00-00 00:00:00.00000"

CONTRACT_VERSION = "0.2.6"


def _clean(value: str | None) -> str:
    """AMI отдаёт <unknown> вместо пустого значения."""
    if value is None:
        return ""
    value = value.strip()
    return "" if value in ("<unknown>", "") else value


def classify(leg_event: dict[str, str], call_direction: str | None = None) -> str:
    """Направление этапа по данным DialBegin.

    Правила:
    * набор через транк (DialString …@trunk…) — outbound;
    * этап внутри уже известного вызова наследует его направление
      (входящий, ушедший в очередь/оператору, остаётся inbound);
    * PJSIP→PJSIP (или Local) без признаков транка — internal;
    * остальное — inbound.
    """
    dial_string = leg_event.get("DialString", "")
    if "@" in dial_string:
        peer = dial_string.split("@", 1)[1]
        if "trunk" in peer:
            return "outbound"
    if call_direction is not None:
        return call_direction
    channel = leg_event.get("Channel", "")
    dest = leg_event.get("DestChannel", "")
    if channel.startswith(("Local/", "PJSIP/")) and dest.startswith(("Local/", "PJSIP/")):
        return "internal"
    return "inbound"


@dataclass
class _Leg:
    dial_id: str
    channel_uid: str
    dest_uid: str
    started_at: float
    direction: str = ""
    from_queue: str | None = None
    answered_at: float | None = None
    status: str | None = None
    closed: bool = False
    callee: str = ""


@dataclass
class _Call:
    call_id: str
    direction: str
    started_at: float
    cid: str
    callee: str
    did: str = ""
    legs: list[_Leg] = field(default_factory=list)
    closed: bool = False
    transferred: bool = False

    def next_dial_id(self) -> str:
        return f"{self.call_id}_{len(self.legs) + 1}"


class DialMapper:
    """Собирает контрактные события из потока AMI."""

    def __init__(self) -> None:
        self.calls: dict[str, _Call] = {}
        self._by_uid: dict[str, tuple[_Call, _Leg]] = {}
        self._queues: dict[str, str] = {}

    def register_inbound(
        self, call_id: str, at: float, cid: str, callee: str, did: str
    ) -> dict:
        """Входящий вызов: StasisStart из диалплана. Возвращает inbound_start."""
        call = self.calls.get(call_id)
        if call is None:
            call = _Call(
                call_id=call_id,
                direction="inbound",
                started_at=at,
                cid=_clean(cid),
                callee=_clean(callee),
                did=_clean(did),
            )
            self.calls[call_id] = call
        return self._base(call, at=at) | {
            "event": "inbound_start",
            "event_type": "call_start",
        }

    def feed(self, received_at: float, event: dict[str, str]) -> list[dict]:
        kind = event.get("Event")
        if kind == "DialBegin":
            return self._on_dial_begin(received_at, event)
        if kind == "DialEnd":
            return self._on_dial_end(received_at, event)
        if kind == "Hangup":
            return self._on_hangup(received_at, event)
        if kind == "BlindTransfer":
            return self._on_blind_transfer(received_at, event)
        if kind == "AttendedTransfer":
            return self._on_attended_transfer(received_at, event)
        if kind == "QueueCallerJoin":
            call_id = event.get("Linkedid") or event.get("Uniqueid")
            queue = event.get("Queue")
            if call_id and queue:
                self._queues[call_id] = queue
        return []

    # --- обработчики -------------------------------------------------

    def _on_dial_begin(self, at: float, event: dict[str, str]) -> list[dict]:
        # У «внешнего» DialBegin (порождение канала) нет Channel/Uniqueid.
        channel_uid = event.get("Uniqueid")
        dest_uid = event.get("DestUniqueid")
        if not channel_uid or not dest_uid:
            return []

        call_id = event.get("Linkedid") or channel_uid
        call = self.calls.get(call_id)
        emitted: list[dict] = []
        if call is None:
            direction = classify(event)
            call = _Call(
                call_id=call_id,
                direction=direction,
                started_at=at,
                cid=_clean(event.get("CallerIDNum")),
                callee=_clean(event.get("DestExten")),
            )
            self.calls[call_id] = call
            emitted.append(
                self._base(call, at=at)
                | {
                    "event": f"{direction}_start",
                    "event_type": "call_start",
                }
            )

        leg = _Leg(
            dial_id=call.next_dial_id(),
            channel_uid=channel_uid,
            dest_uid=dest_uid,
            started_at=at,
            direction=classify(event, call.direction),
            from_queue=self._queues.get(call_id),
        )
        call.legs.append(leg)
        self._by_uid[channel_uid] = (call, leg)
        self._by_uid[dest_uid] = (call, leg)
        # Для этапов очереди DestExten = "s", а номер абонента приходит в DestCallerIDNum.
        callee_num = _clean(event.get("DestCallerIDNum")) or _clean(event.get("DestExten"))
        leg.callee = callee_num
        emitted.append(
            self._base(call, at=at)
            | {
                "event": f"{call.direction}_dial_start",
                "event_type": "dial_start",
                "dial_id": leg.dial_id,
                "dial_start_time": at,
                "cid_num": _clean(event.get("CallerIDNum")),
                "callee_num": callee_num,
                "direction": leg.direction or call.direction,
                **({"from_queue": leg.from_queue} if leg.from_queue else {}),
            }
        )
        return emitted

    def _on_dial_end(self, at: float, event: dict[str, str]) -> list[dict]:
        channel_uid = event.get("Uniqueid")
        if not channel_uid or channel_uid not in self._by_uid:
            return []
        call, leg = self._by_uid[channel_uid]
        status = event.get("DialStatus") or "UNKNOWN"
        # Ответ — финальный статус: последующие CANCEL/NOANSWER (например, от
        # других участников очереди) не должны его затирать.
        if leg.answered_at is not None:
            return []
        leg.status = status
        if status != "ANSWER":
            return []
        leg.answered_at = at
        return [
            self._base(call, at=at)
            | {
                "event": f"{call.direction}_dial_answer",
                "event_type": "dial_answer",
                "dial_id": leg.dial_id,
                "dial_start_time": leg.started_at,
                "dial_answer_time": at,
                "wait_duration": round(at - leg.started_at, 6),
                "dial_status": leg.status,
                "callee_num": leg.callee or call.callee,
                "direction": leg.direction or call.direction,
            }
        ]

    def _on_hangup(self, at: float, event: dict[str, str]) -> list[dict]:
        uid = event.get("Uniqueid")
        if not uid:
            return []
        emitted: list[dict] = []

        # Корневой канал (Uniqueid == call_id) закрывает вызов:
        # сначала закрываем оставшиеся этапы, потом сам вызов.
        call = self.calls.get(uid)
        if call is not None:
            if call.closed:
                return []
            # после перевода уход инициатора не завершает вызов: закрываем его,
            # только когда не осталось открытых этапов
            if call.transferred:
                if uid in self._by_uid:
                    owner, leg = self._by_uid[uid]
                    if not leg.closed:
                        emitted.extend(self._close_leg(owner, leg, at))
                if all(leg.closed for leg in call.legs) and not call.closed:
                    emitted.append(self._close_call(call, at))
                return emitted
            for leg in call.legs:
                if not leg.closed:
                    emitted.extend(self._close_leg(call, leg, at))
            emitted.append(self._close_call(call, at))
            return emitted

        if uid in self._by_uid:
            owner, leg = self._by_uid[uid]
            if not owner.closed:
                emitted.extend(self._close_leg(owner, leg, at))
                # после перевода вызов закрывается, когда закрылся последний этап
                if (owner.transferred and not owner.closed
                        and all(item.closed for item in owner.legs)):
                    emitted.append(self._close_call(owner, at))
        return emitted

    def _on_blind_transfer(self, at: float, event: dict[str, str]) -> list[dict]:
        if event.get("Result") != "Success":
            return []
        call_id = event.get("TransfererLinkedid") or event.get("TransfereeLinkedid")
        call = self.calls.get(call_id) if call_id else None
        if call is None:
            return []
        call.transferred = True
        return [
            self._base(call, at=at)
            | {
                "event": "transfer",
                "event_type": "transfer",
                "transfer_type": "blind",
                "transfer_answered": 0,
                "cid_num": _clean(event.get("TransfereeCallerIDNum")),
                "callee_num": _clean(event.get("Extension")),
                "xfered_by_num": _clean(event.get("TransfererCallerIDNum")),
                "xfer_time": at,
            }
        ]

    def _on_attended_transfer(self, at: float, event: dict[str, str]) -> list[dict]:
        if event.get("Result") != "Success":
            return []
        call_id = event.get("TransfereeLinkedid") or event.get("TransfereeUniqueid")
        call = self.calls.get(call_id) if call_id else None
        if call is None:
            return []
        call.transferred = True
        return [
            self._base(call, at=at)
            | {
                "event": "transfer",
                "event_type": "transfer",
                "transfer_type": "attended",
                "transfer_answered": 1,
                "cid_num": _clean(event.get("TransfereeCallerIDNum")),
                "callee_num": _clean(event.get("TransferTargetCallerIDNum")),
                "xfered_by_num": _clean(event.get("OrigTransfererCallerIDNum")),
                "xfer_time": at,
            }
        ]

    # --- построение --------------------------------------------------

    def _close_leg(self, call: _Call, leg: _Leg, at: float) -> list[dict]:
        if leg.closed:
            return []
        leg.closed = True
        talk = round(at - leg.answered_at, 6) if leg.answered_at is not None else 0
        return [
            self._base(call, at=at)
            | {
                "event": f"{call.direction}_dial_end",
                "event_type": "dial_end",
                "dial_id": leg.dial_id,
                "dial_start_time": leg.started_at,
                "dial_answer_time": leg.answered_at if leg.answered_at is not None else ZERO_DATE,
                "dial_end_time": at,
                "wait_duration": round(
                    (leg.answered_at or at) - leg.started_at, 6
                ),
                "talk_duration": talk,
                "dial_status": leg.status or "NOANSWER",
                "callee_num": leg.callee or call.callee,
                "direction": leg.direction or call.direction,
                **({"from_queue": leg.from_queue} if leg.from_queue else {}),
            }
        ]

    def _close_call(self, call: _Call, at: float) -> dict:
        call.closed = True
        answered = [leg for leg in call.legs if leg.answered_at is not None]
        talk = sum(
            at - leg.answered_at
            for leg in call.legs
            if leg.answered_at is not None
        )
        wait = sum(
            ((leg.answered_at or at) - leg.started_at) for leg in call.legs
        )
        return self._base(call, at=at) | {
            "event": f"{call.direction}_end",
            "event_type": "call_end",
            "call_end_time": at,
            "wait_duration": round(wait, 6),
            "talk_duration": round(talk, 6),
            "noanswer": 0 if answered else 1,
            "has_record": 0,
            "direction": call.direction,
        }

    def _base(self, call: _Call, at: float) -> dict:
        return {
            "call_id": call.call_id,
            "call_direction": call.direction,
            "call_start_time": call.started_at,
            "call_cid_num": call.cid,
            "call_callee_num": call.callee,
            "cid_num": call.cid,
            "callee_num": call.callee,
            "direction": call.direction,
            **({"did": call.did} if call.direction == "inbound" else {}),
        }
