"""Входящий вызов: inbound_start из Stasis и события дозвона под ним."""
import unittest

from asterisk_bridge.core.mapping import DialMapper

CALL_ID = "1796719100.1"


def leg_begin(**overrides):
    event = {
        "Event": "DialBegin",
        "Uniqueid": "1796719100.2",
        "Linkedid": CALL_ID,
        "DestUniqueid": "1796719100.3",
        "Channel": "Local/101@from-trunk-00000001;2",
        "DestChannel": "PJSIP/trunk-provider-00000001",
        "CallerIDNum": "79000000000",
        "DestExten": "91001",
        "DialString": "91001@trunk-provider",
    }
    event.update(overrides)
    return event


class InboundMappingTest(unittest.TestCase):
    def setUp(self):
        self.mapper = DialMapper()
        self.events = []
        self.events.append(
            self.mapper.register_inbound(
                CALL_ID, at=1000.0, cid="79000000000", callee="74959898533", did="74959898533"
            )
        )

    def feed(self, at, event):
        self.events.extend(self.mapper.feed(at, event))

    def names(self):
        return [e["event"] for e in self.events]

    def test_inbound_start_has_did(self):
        start = self.events[0]
        self.assertEqual("inbound_start", start["event"])
        self.assertEqual("inbound", start["call_direction"])
        self.assertEqual("74959898533", start["did"])

    def test_full_inbound_call(self):
        self.feed(1000.1, leg_begin())
        self.feed(1004.0, leg_begin(Event="DialEnd", DialStatus="ANSWER"))
        self.feed(1010.0, {"Event": "Hangup", "Uniqueid": "1796719100.3", "Linkedid": CALL_ID})
        self.feed(1010.5, {"Event": "Hangup", "Uniqueid": CALL_ID, "Linkedid": CALL_ID})

        self.assertEqual(
            ["inbound_start", "inbound_dial_start", "inbound_dial_answer",
             "inbound_dial_end", "inbound_end"],
            self.names(),
        )
        dial_start = self.events[1]
        self.assertEqual("outbound", dial_start["direction"])  # этап уходит на транк
        self.assertEqual("inbound", dial_start["call_direction"])
        self.assertEqual("74959898533", dial_start["did"])
        answer = self.events[2]
        self.assertEqual("ANSWER", answer["dial_status"])
        end = self.events[3]
        self.assertAlmostEqual(6.0, end["talk_duration"], places=3)
        call_end = self.events[4]
        self.assertEqual(0, call_end["noanswer"])

    def test_unanswered_inbound(self):
        self.feed(1000.1, leg_begin())
        self.feed(1003.0, leg_begin(Event="DialEnd", DialStatus="NOANSWER"))
        self.feed(1004.0, {"Event": "Hangup", "Uniqueid": "1796719100.3", "Linkedid": CALL_ID})
        self.feed(1004.5, {"Event": "Hangup", "Uniqueid": CALL_ID, "Linkedid": CALL_ID})
        self.assertEqual(
            ["inbound_start", "inbound_dial_start", "inbound_dial_end", "inbound_end"],
            self.names(),
        )
        self.assertEqual(1, self.events[-1]["noanswer"])


if __name__ == "__main__":
    unittest.main()
