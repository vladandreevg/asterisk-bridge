"""Сохранение контрактных событий в SQLite: calls, legs, outbox."""
import json
import tempfile
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper
from asterisk_bridge.core.store import CallStore
from asterisk_bridge.storage.db import init_db

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "internal_answer.json"


class CallStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = init_db(Path(self.tmp.name) / "bridge.db")
        self.addCleanup(self.conn.close)
        self.store = CallStore(self.conn, tenant="main")
        self.events = self.replay()

    def replay(self):
        records = json.loads(FIXTURE.read_text(encoding="utf-8"))
        mapper = DialMapper()
        events = []
        for record in records:
            events.extend(mapper.feed(record["received_at"], record["event"]))
        return events

    def record_all(self):
        for event in self.events:
            self.store.record(event)

    def test_call_persisted(self):
        self.record_all()
        call = self.conn.execute("SELECT * FROM calls").fetchone()
        self.assertEqual("internal", call["call_direction"])
        self.assertEqual("ended", call["state"])
        self.assertEqual(0, call["noanswer"])
        self.assertIsNotNone(call["ended_at"])

    def test_leg_persisted(self):
        self.record_all()
        leg = self.conn.execute("SELECT * FROM legs").fetchone()
        self.assertEqual("ANSWER", leg["dial_status"])
        self.assertGreater(leg["talk_duration"], 5)
        self.assertEqual("101", leg["cid_num"])
        self.assertEqual("102", leg["callee_num"])
        self.assertEqual(1, leg["seq"])

    def test_outbox_one_row_per_event(self):
        self.record_all()
        count = self.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        self.assertEqual(len(self.events), count)
        self.assertGreaterEqual(count, 5)

    def test_replay_is_idempotent(self):
        self.record_all()
        self.record_all()
        self.assertEqual(1, self.conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0])
        self.assertEqual(1, self.conn.execute("SELECT COUNT(*) FROM legs").fetchone()[0])
        self.assertEqual(len(self.events), self.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0])

    def test_outbox_payload_is_contract_event(self):
        self.record_all()
        row = self.conn.execute(
            "SELECT payload FROM outbox WHERE event='internal_dial_answer'"
        ).fetchone()
        payload = json.loads(row["payload"])
        self.assertEqual("internal_dial_answer", payload["event"])
        self.assertEqual("ANSWER", payload["dial_status"])


if __name__ == "__main__":
    unittest.main()
