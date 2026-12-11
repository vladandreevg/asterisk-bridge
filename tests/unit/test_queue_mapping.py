"""Очередь: from_queue проставляется этапам по QueueCallerJoin (реальные события)."""
import json
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "queue_call.json"


def replay():
    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mapper = DialMapper()
    events = []
    for record in records:
        events.extend(mapper.feed(record["received_at"], record["event"]))
    return events


class QueueMappingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = replay()

    def test_two_ringing_legs(self):
        starts = [e for e in self.events if e["event"].endswith("_dial_start")]
        self.assertEqual(2, len(starts))
        self.assertEqual({"101", "102"}, {e["callee_num"] for e in starts})

    def test_from_queue_filled(self):
        starts = [e for e in self.events if e["event"].endswith("_dial_start")]
        for event in starts:
            self.assertEqual("7911", event.get("from_queue"))

    def test_queue_only_for_queued_legs(self):
        # вне очереди (например, прямой вызов) поля быть не должно
        plain = DialMapper().feed(1000.0, {
            "Event": "DialBegin", "Channel": "PJSIP/102-000001", "Uniqueid": "9.1",
            "Linkedid": "9.1", "DestChannel": "PJSIP/101-000002", "DestUniqueid": "9.2",
            "CallerIDNum": "102", "DestExten": "101", "DialString": "101",
        })
        self.assertNotIn("from_queue", plain[1])


class QueueStoreTest(unittest.TestCase):
    """from_queue попадает в SQLite (legs.from_queue)."""

    def test_leg_from_queue_persisted(self):
        import tempfile
        from pathlib import Path

        from asterisk_bridge.core.store import CallStore
        from asterisk_bridge.storage.db import init_db

        with tempfile.TemporaryDirectory() as tmp:
            conn = init_db(Path(tmp) / "b.db")
            try:
                store = CallStore(conn, tenant="main")
                for event in replay():
                    store.record(event)
                rows = conn.execute(
                    "SELECT from_queue FROM legs ORDER BY seq").fetchall()
                self.assertTrue(rows)
                for row in rows:
                    self.assertEqual("7911", row["from_queue"])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
