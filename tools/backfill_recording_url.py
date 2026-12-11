import sqlite3

c = sqlite3.connect("var/bridge.db")
rows = c.execute("""
  UPDATE calls SET recording_url = (
      SELECT json_extract(o.payload, '$.recording_url') FROM outbox o
       WHERE o.event = 'record_ready' AND o.call_id = calls.call_id
       ORDER BY o.id DESC LIMIT 1)
   WHERE recording_url IS NULL AND has_record = 1
""").rowcount
c.commit()
print("backfilled:", rows)