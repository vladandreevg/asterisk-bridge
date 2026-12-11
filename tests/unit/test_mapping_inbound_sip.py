"""Входящий звонок на реальных событиях SIP-входа (Asterisk 24, стенд)."""
import json
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ami"


def replay():
    calls = json.loads((FIXTURES / "inbound_calls.json").read_text(encoding="utf-8"))
    records = json.loads((FIXTURES / "inbound_sip.json").read_text(encoding="utf-8"))
    mapper = DialMapper()
    events = []
    for item in calls:
        events.append(
            mapper.register_inbound(
                item["call_id"], at=item["at"], cid=item["cid"],
                callee=item["callee"], did=item["did"],
            )
        )
    for record in records:
        events.extend(mapper.feed(record["received_at"], record["event"]))
    return events


class InboundSipTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = replay()

    def test_sequence(self):
        self.assertEqual(
            ["inbound_start", "inbound_dial_start", "inbound_dial_answer",
             "inbound_dial_end", "inbound_end"],
            [e["event"] for e in self.events],
        )

    def test_single_call_id(self):
        self.assertEqual(1, len({e["call_id"] for e in self.events}))

    def test_did_and_directions(self):
        for event in self.events:
            self.assertEqual("inbound", event["call_direction"])
            self.assertEqual("101", event["did"])
        leg_events = [e for e in self.events if e["event"] in
                      ("inbound_dial_start", "inbound_dial_answer", "inbound_dial_end")]
        for event in leg_events:
            self.assertEqual("outbound", event["direction"])

    def test_durations_and_status(self):
        by_name = {e["event"]: e for e in self.events}
        answer = by_name["inbound_dial_answer"]
        end = by_name["inbound_dial_end"]
        self.assertEqual("ANSWER", answer["dial_status"])
        self.assertGreater(end["talk_duration"], 3.5)
        self.assertAlmostEqual(
            answer["dial_answer_time"] - answer["dial_start_time"],
            answer["wait_duration"], places=3,
        )
        self.assertEqual(0, by_name["inbound_end"]["noanswer"])


if __name__ == "__main__":
    unittest.main()
