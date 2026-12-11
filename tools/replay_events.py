"""Повторная отправка событий звонка в CRM (для диагностики).

  CRM_URL=http://crm.local CRM_KEY=ключ python tools/replay_events.py <call_id>
"""
import os
import sqlite3
import sys
import urllib.error
import urllib.request

URL = os.environ.get("CRM_URL", "").rstrip("/")
KEY = os.environ.get("CRM_KEY", "")
EVENTS_PATH = os.environ.get("CRM_EVENTS_PATH", "/calls/events")
DB = os.environ.get("BRIDGE_DB", "var/bridge.db")


def main(call_id: str) -> int:
    if not URL or not KEY:
        print("задайте CRM_URL и CRM_KEY", file=sys.stderr)
        return 2
    target = URL + EVENTS_PATH + "?crmkey=" + KEY
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "select event, payload from outbox where call_id=? order by id", (call_id,)
    ).fetchall()
    if not rows:
        print("событий для " + call_id + " не найдено", file=sys.stderr)
        return 1
    for event, payload in rows:
        request = urllib.request.Request(
            target, data=payload.encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                print(event, response.status)
        except urllib.error.HTTPError as exc:
            print(event, exc.code, exc.read()[:200].decode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else ""))