"""Записи: поиск файла, ссылка, событие record_ready, отметка has_record."""
import json
import tempfile
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper
from asterisk_bridge.core.recordings import RecordingLocator
from asterisk_bridge.core.store import CallStore
from asterisk_bridge.storage.db import init_db

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "internal_answer.json"
CALL = "1796729393.7"


class RecordingLocatorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "2026" / "12" / "08").mkdir(parents=True)
        self.big = self.root / "2026" / "12" / "08" / f"external-101-102-20261208-165545-{CALL}.wav"
        self.big.write_bytes(b"RIFF" + b"0" * 2000)
        small = self.root / "2026" / "12" / "08" / f"internal-101-102-x-{CALL}.wav"
        small.write_bytes(b"RIFF")
        self.locator = RecordingLocator(self.root, "https://pbx.local:5095")

    def test_finds_only_non_empty(self):
        found = self.locator.find(CALL)
        self.assertIsNotNone(found)
        self.assertEqual(self.big.name, found.name)

    def test_unknown_call(self):
        self.assertIsNone(self.locator.find("nope.1"))

    def test_url_is_encoded(self):
        url = self.locator.url(self.locator.find(CALL))
        self.assertTrue(url.startswith("https://pbx.local:5095/record?file="))
        self.assertIn("%2F2026%2F12%2F08%2F", url)

    def test_event_payload(self):
        call = {
            "call_id": CALL, "call_direction": "inbound", "direction": "outbound",
            "started_at": 1700000000.0, "call_cid_num": "79110000000",
            "call_callee_num": "74950000000", "did": "74950000000",
            "cid_num": "79110000000", "callee_num": "91001",
        }
        event = self.locator.event(call, self.locator.find(CALL), "http://x/record?file=y")
        self.assertEqual("record_ready", event["event"])
        self.assertEqual("record_ready", event["event_type"])
        self.assertEqual("74950000000", event["did"])
        self.assertEqual("91001", event["callee_num"])
        self.assertEqual("outbound", event["direction"])


class StoreRecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = init_db(Path(self.tmp.name) / "b.db")
        self.addCleanup(self.conn.close)
        self.store = CallStore(self.conn, tenant="main")
        mapper = DialMapper()
        for record in json.loads(FIXTURE.read_text(encoding="utf-8")):
            for event in mapper.feed(record["received_at"], record["event"]):
                self.store.record(event)

    def test_get_call_returns_leg_fields(self):
        call = self.store.get_call(CALL)
        self.assertIsNotNone(call)
        self.assertEqual("internal", call["call_direction"])
        self.assertEqual("102", call["callee_num"])

    def test_mark_recorded(self):
        self.store.mark_recorded(CALL)
        call = self.store.get_call(CALL)
        self.assertEqual(1, self.conn.execute(
            "SELECT has_record FROM calls WHERE call_id=?", (CALL,)).fetchone()[0])
        self.assertEqual("internal", call["call_direction"])


if __name__ == "__main__":
    unittest.main()
