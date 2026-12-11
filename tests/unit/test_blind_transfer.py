"""Blind-перевод: реальное AMI-событие BlindTransfer(Success) → контрактный transfer."""
import json
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "blind_transfer.json"


def replay():
    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mapper = DialMapper()
    events = []
    for record in records:
        events.extend(mapper.feed(record["received_at"], record["event"]))
    return events


class BlindTransferTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = replay()

    def transfer(self):
        return next(e for e in self.events if e["event"] == "transfer")

    def test_transfer_emitted(self):
        self.assertEqual("transfer", self.transfer()["event"])
        self.assertEqual("transfer", self.transfer()["event_type"])

    def test_transfer_fields(self):
        event = self.transfer()
        self.assertEqual("blind", event["transfer_type"])
        self.assertEqual(0, event["transfer_answered"])
        self.assertEqual("101", event["xfered_by_num"])   # кто переводит
        self.assertEqual("102", event["cid_num"])          # кого переводят
        self.assertEqual("91001", event["callee_num"])     # кому переводят

    def test_transfer_belongs_to_call(self):
        event = self.transfer()
        self.assertEqual("1796736119.6", event["call_id"])
        self.assertEqual("internal", event["call_direction"])

    def test_transfer_does_not_close_call_before_transferee_leaves(self):
        # Вызов завершается не уходом инициатора, а когда заканчивается плечо адресата.
        names = [e["event"] for e in self.events]
        self.assertIn("transfer", names)
        if "internal_end" in names:
            self.assertGreater(names.index("internal_end"), names.index("transfer"))


if __name__ == "__main__":
    unittest.main()
