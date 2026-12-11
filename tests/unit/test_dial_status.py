"""Итоговый dial_status: ответ не затирается поздним CANCEL (очередь)."""
import unittest

from asterisk_bridge.core.mapping import DialMapper


def event(**fields):
    return fields


class DialStatusTest(unittest.TestCase):
    def setUp(self):
        self.mapper = DialMapper()

    def feed_all(self, events):
        for index, item in enumerate(events):
            self.mapper.feed(1.0 + index, item)

    def test_answer_survives_late_cancel(self):
        self.feed_all([
            event(Event="Newchannel", Uniqueid="c1", Channel="PJSIP/trunk-1",
                  Context="from-trunk", Exten="s", CallerIDNum="73422486583",
                  Linkedid="c1"),
            event(Event="DialBegin", Uniqueid="c1", DestUniqueid="d2",
                  Channel="PJSIP/trunk-1", DestChannel="PJSIP/102-1",
                  DestCallerIDNum="102", DestExten="s", Linkedid="c1",
                  CallerIDNum="73422486583"),
            event(Event="DialEnd", Uniqueid="c1", DialStatus="ANSWER", Linkedid="c1"),
            event(Event="DialEnd", Uniqueid="c1", DialStatus="CANCEL", Linkedid="c1"),
        ])
        leg = self.mapper.calls["c1"].legs[0]
        self.assertEqual("ANSWER", leg.status)
        self.assertIsNotNone(leg.answered_at)

    def test_busy_kept_when_no_answer(self):
        self.feed_all([
            event(Event="Newchannel", Uniqueid="c9", Channel="PJSIP/trunk-2",
                  Context="from-trunk", Exten="s", CallerIDNum="7342",
                  Linkedid="c9"),
            event(Event="DialBegin", Uniqueid="c9", DestUniqueid="d9",
                  Channel="PJSIP/trunk-2", DestChannel="PJSIP/103-1",
                  DestCallerIDNum="103", DestExten="s", Linkedid="c9",
                  CallerIDNum="7342"),
            event(Event="DialEnd", Uniqueid="c9", DialStatus="BUSY", Linkedid="c9"),
        ])
        self.assertEqual("BUSY", self.mapper.calls["c9"].legs[0].status)


if __name__ == "__main__":
    unittest.main()
