"""В исходящих событиях не должно быть None: PHP-модуль CRM падает на normalizePhone(null)."""
import unittest

from asterisk_bridge.core.mapping import ZERO_DATE, DialMapper


class NoNullEventsTest(unittest.TestCase):
    def test_unanswered_leg_has_zero_date(self):
        mapper = DialMapper()
        events = []
        for index, event in enumerate([
            {"Event": "Newchannel", "Uniqueid": "c7", "Channel": "PJSIP/trunk-1",
             "Context": "from-trunk", "Exten": "s", "CallerIDNum": "73422486583",
             "Linkedid": "c7"},
            {"Event": "DialBegin", "Uniqueid": "c7", "DestUniqueid": "d7",
             "Channel": "PJSIP/trunk-1", "DestChannel": "PJSIP/101-1",
             "DestCallerIDNum": "101", "DestExten": "s", "Linkedid": "c7",
             "CallerIDNum": "73422486583"},
            {"Event": "DialEnd", "Uniqueid": "c7", "DialStatus": "NOANSWER",
             "Linkedid": "c7"},
            {"Event": "Hangup", "Uniqueid": "c7", "Linkedid": "c7"},
        ]):
            events.extend(mapper.feed(1.0 + index, event))

        dial_end = next(e for e in events if e["event"].endswith("_dial_end"))
        self.assertEqual(ZERO_DATE, dial_end["dial_answer_time"])
        self.assertNotIn(None, dial_end.values())


if __name__ == "__main__":
    unittest.main()
