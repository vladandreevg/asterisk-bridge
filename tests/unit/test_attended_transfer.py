"""Attended-перевод: реальное событие AttendedTransfer(Success) → контрактный transfer."""
import json
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "attended_transfer.json"


def replay():
    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mapper = DialMapper()
    events = []
    for record in records:
        events.extend(mapper.feed(record["received_at"], record["event"]))
    return events


class AttendedTransferTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = replay()

    def transfer(self):
        return next(e for e in self.events if e["event"] == "transfer")

    def test_transfer_emitted(self):
        event = self.transfer()
        self.assertEqual("transfer", event["event_type"])
        self.assertEqual("attended", event["transfer_type"])

    def test_fields(self):
        event = self.transfer()
        self.assertEqual(1, event["transfer_answered"])
        self.assertEqual("102", event["cid_num"])       # кого переводят
        self.assertEqual("105", event["callee_num"])    # кому переводят
        self.assertEqual("101", event["xfered_by_num"]) # кто переводит

    def test_belongs_to_transferred_call(self):
        event = self.transfer()
        self.assertEqual("1796813256.0", event["call_id"])
        self.assertEqual("internal", event["call_direction"])

    def test_single_call_no_phantom_merge(self):
        # Asterisk сохраняет linkedid консультации, поэтому отдельного вызова для
        # call_id_merged_to у нас нет — в модели ровно один вызов.
        self.assertEqual(1, len({e["call_id"] for e in self.events}))

    def test_call_ends_once(self):
        ends = [e for e in self.events if e["event"] == "internal_end"]
        self.assertEqual(1, len(ends))


if __name__ == "__main__":
    unittest.main()
