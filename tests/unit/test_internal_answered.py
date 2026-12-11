"""Внутренний звонок с ответом: 101 -> 102, реальные события двух софтфонов."""
import json
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "internal_answer.json"


def replay():
    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mapper = DialMapper()
    events = []
    for record in records:
        events.extend(mapper.feed(record["received_at"], record["event"]))
    return events


class InternalAnsweredTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = replay()

    def test_sequence(self):
        self.assertEqual(
            ["internal_start", "internal_dial_start", "internal_dial_answer",
             "internal_dial_end", "internal_end"],
            [e["event"] for e in self.events],
        )

    def test_call_fields(self):
        start = self.events[0]
        self.assertEqual("internal", start["call_direction"])
        self.assertEqual("101", start["call_cid_num"])
        self.assertEqual("102", start["call_callee_num"])

    def test_answer_wait(self):
        answer = self.events[2]
        self.assertEqual("ANSWER", answer["dial_status"])
        self.assertGreater(answer["wait_duration"], 3)
        self.assertAlmostEqual(
            answer["dial_answer_time"] - answer["dial_start_time"],
            answer["wait_duration"], places=3,
        )

    def test_talk_duration(self):
        end = self.events[3]
        self.assertEqual("ANSWER", end["dial_status"])
        self.assertGreater(end["talk_duration"], 5)
        self.assertAlmostEqual(
            end["dial_end_time"] - end["dial_answer_time"],
            end["talk_duration"], places=3,
        )

    def test_call_end(self):
        call_end = self.events[4]
        self.assertEqual(0, call_end["noanswer"])
        self.assertEqual(0, call_end["has_record"])
        self.assertGreater(call_end["talk_duration"], 5)


if __name__ == "__main__":
    unittest.main()
