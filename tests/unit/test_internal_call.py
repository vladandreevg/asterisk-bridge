"""Внутренний звонок 102 -> 101 на реальных событиях (MicroSIP + тестовый UA)."""
import json
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "internal_call.json"


def replay():
    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mapper = DialMapper()
    events = []
    for record in records:
        events.extend(mapper.feed(record["received_at"], record["event"]))
    return events


class InternalCallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = replay()

    def test_sequence(self):
        self.assertEqual(
            ["internal_start", "internal_dial_start", "internal_dial_end", "internal_end"],
            [e["event"] for e in self.events],
        )

    def test_directions(self):
        for event in self.events:
            self.assertEqual("internal", event["call_direction"])

    def test_numbers(self):
        start = self.events[0]
        self.assertEqual("102", start["call_cid_num"])
        self.assertEqual("101", start["call_callee_num"])
        dial = self.events[1]
        self.assertEqual("102", dial["cid_num"])
        self.assertEqual("101", dial["callee_num"])

    def test_status_and_noanswer(self):
        by_name = {e["event"]: e for e in self.events}
        self.assertEqual("CANCEL", by_name["internal_dial_end"]["dial_status"])
        self.assertEqual(1, by_name["internal_end"]["noanswer"])


if __name__ == "__main__":
    unittest.main()
