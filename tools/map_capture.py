"""Превратить захваченный JSONL с AMI-событиями в контрактные события.

Запуск: python tools/map_capture.py var/events.jsonl
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.core.mapping import DialMapper


def main(path: str, inbound: str | None = None) -> int:
    mapper = DialMapper()
    if inbound:
        with open(inbound, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                item = json.loads(line)
                start = mapper.register_inbound(
                    item["call_id"],
                    at=item["at"],
                    cid=item.get("cid", ""),
                    callee=item.get("callee", ""),
                    did=item.get("did", ""),
                )
                print(json.dumps(start, ensure_ascii=False))
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            record = json.loads(line)
            for event in mapper.feed(record["received_at"], record["event"]):
                print(json.dumps(event, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    capture = sys.argv[1]
    inbound_log = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == "--inbound" else None
    raise SystemExit(main(capture, inbound_log))
