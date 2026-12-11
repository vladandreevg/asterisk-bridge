"""Маппинг AMI → контрактные события, на реальных захваченных событиях."""
import json
import unittest
from pathlib import Path

from asterisk_bridge.core.mapping import DialMapper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "dial_outcomes.json"

ANSWER_CALL = "1796719044.24"
BUSY_CALL = "1796719047.27"
CONGESTION_CALL = "1796719049.30"


def map_fixture():
    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mapper = DialMapper()
    out = []
    for record in records:
        out.extend(mapper.feed(record["received_at"], record["event"]))
    return out


class DialMappingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = map_fixture()

    def by_call(self, call_id):
        return [e for e in self.events if e["call_id"] == call_id]

    def test_answer_call_sequence(self):
        events = self.by_call(ANSWER_CALL)
        names = [e["event"] for e in events]
        self.assertEqual(
            ["outbound_start", "outbound_dial_start", "outbound_dial_answer",
             "outbound_dial_end", "outbound_end"],
            names,
        )

    def test_answer_call_fields(self):
        events = {e["event"]: e for e in self.by_call(ANSWER_CALL)}
        start = events["outbound_start"]
        self.assertEqual("call_start", start["event_type"])
        self.assertEqual("outbound", start["call_direction"])
        self.assertEqual("91001", start["call_callee_num"])

        dial = events["outbound_dial_start"]
        self.assertEqual(ANSWER_CALL + "_1", dial["dial_id"])
        self.assertEqual("dial_start", dial["event_type"])
        self.assertEqual("91001", dial["callee_num"])

        answer = events["outbound_dial_answer"]
        self.assertEqual("ANSWER", answer["dial_status"])
        self.assertAlmostEqual(
            answer["dial_answer_time"] - dial["dial_start_time"],
            answer["wait_duration"],
            places=3,
        )

        end = events["outbound_dial_end"]
        self.assertGreaterEqual(end["talk_duration"], 1.5)
        self.assertAlmostEqual(
            end["dial_end_time"] - answer["dial_answer_time"],
            end["talk_duration"],
            places=3,
        )

        call_end = events["outbound_end"]
        self.assertEqual("call_end", call_end["event_type"])
        self.assertEqual(0, call_end["noanswer"])
        self.assertEqual(0, call_end["has_record"])

    def test_busy_call(self):
        events = self.by_call(BUSY_CALL)
        names = [e["event"] for e in events]
        self.assertEqual(
            ["outbound_start", "outbound_dial_start", "outbound_dial_end", "outbound_end"],
            names,
        )
        end = next(e for e in events if e["event"] == "outbound_dial_end")
        self.assertEqual("BUSY", end["dial_status"])
        self.assertEqual(0, end["talk_duration"])
        call_end = next(e for e in events if e["event"] == "outbound_end")
        self.assertEqual(1, call_end["noanswer"])

    def test_congestion_call(self):
        end = next(
            e for e in self.by_call(CONGESTION_CALL) if e["event"] == "outbound_dial_end"
        )
        self.assertEqual("CONGESTION", end["dial_status"])

    def test_originate_dial_begin_without_channel_is_ignored(self):
        # У «внешнего» DialBegin нет Channel/Uniqueid — это originate, а не Dial().
        starts = [e for e in self.events if e["event"].endswith("_dial_start")]
        self.assertEqual(3, len(starts))

    def test_all_events_have_common_fields(self):
        required = {"call_id", "event", "event_type", "call_direction", "direction",
                    "call_start_time", "call_cid_num", "call_callee_num",
                    "cid_num", "callee_num"}
        for event in self.events:
            missing = required - set(event)
            self.assertEqual(set(), missing, f"{event['event']}: нет {missing}")


if __name__ == "__main__":
    unittest.main()
