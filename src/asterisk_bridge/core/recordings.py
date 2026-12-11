"""Поиск файлов записей, ссылка и событие record_ready."""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from pathlib import Path

MIN_RECORDING_BYTES = 1024


@dataclass(frozen=True)
class Recording:
    path: Path
    name: str


class RecordingLocator:
    """Ищет запись вызова в каталоге Asterisk и строит ссылку для CRM."""

    def __init__(self, root: Path, base_url: str) -> None:
        self.root = Path(root)
        self.base_url = base_url.rstrip("/")

    def find(self, call_id: str) -> Recording | None:
        if not self.root.is_dir():
            return None
        candidates = [
            p for p in self.root.rglob(f"*{call_id}*.wav")
            if p.is_file() and p.stat().st_size > MIN_RECORDING_BYTES
        ]
        if not candidates:
            return None
        newest = max(candidates, key=lambda p: p.stat().st_mtime)
        return Recording(path=newest, name=newest.name)

    def url(self, recording: Recording) -> str:
        try:
            relative = recording.path.relative_to(self.root)
        except ValueError:
            relative = Path(recording.name)
        path = "/" + relative.as_posix()
        return f"{self.base_url}/record?file={urllib.parse.quote(path, safe='')}"

    @staticmethod
    def event(call: dict, recording: Recording, url: str) -> dict:
        direction = call.get("direction") or call.get("call_direction") or "inbound"
        payload = {
            "call_id": call["call_id"],
            "event": "record_ready",
            "event_type": "record_ready",
            "call_direction": call["call_direction"],
            "direction": direction,
            "call_start_time": call["started_at"],
            "call_cid_num": call.get("call_cid_num") or "",
            "call_callee_num": call.get("call_callee_num") or "",
            "cid_num": call.get("cid_num") or call.get("call_cid_num") or "",
            "callee_num": call.get("callee_num") or call.get("call_callee_num") or "",
            "recording_url": url,
        }
        if call["call_direction"] == "inbound" and call.get("did"):
            payload["did"] = call["did"]
        return payload
