"""Outbox: порядок, ретраи, dedupe, dead-letter."""
import tempfile
import time
import unittest
from pathlib import Path

from asterisk_bridge.core.store import CallStore
from asterisk_bridge.crm.client import CrmError
from asterisk_bridge.crm.outbox import Outbox
from asterisk_bridge.storage.db import init_db

CALL = "1.1"


def event(name, at=1000.0, **extra):
    payload = {"call_id": CALL, "event": name, "event_type": name, "call_direction": "inbound",
               "call_start_time": at, "call_cid_num": "79000000000", "call_callee_num": "101",
               "cid_num": "79000000000", "callee_num": "101", "direction": "inbound"}
    payload.update(extra)
    return payload


class FakeSender:
    def __init__(self, fail_times=0):
        self.sent = []
        self.fail_times = fail_times

    def __call__(self, payload):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise CrmError("CRМ недоступна")
        self.sent.append(payload["event"])


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = init_db(Path(self.tmp.name) / "bridge.db")
        self.addCleanup(self.conn.close)
        self.store = CallStore(self.conn, tenant="main")

    def test_sends_in_order(self):
        for name in ("inbound_start", "inbound_dial_start", "inbound_end"):
            self.store.record(event(name))
        sender = FakeSender()
        outbox = Outbox(self.conn, sender)
        self.assertEqual(3, outbox.deliver_once(now=time.time() + 1))
        self.assertEqual(["inbound_start", "inbound_dial_start", "inbound_end"], sender.sent)

    def test_success_marks_sent(self):
        self.store.record(event("inbound_start"))
        Outbox(self.conn, FakeSender()).deliver_once(now=time.time() + 1)
        status = self.conn.execute("SELECT status FROM outbox").fetchone()[0]
        self.assertEqual("sent", status)

    def test_failure_schedules_retry(self):
        self.store.record(event("inbound_start"))
        sender = FakeSender(fail_times=1)
        outbox = Outbox(self.conn, sender, max_attempts=3, base_delay=10.0)
        first = time.time() + 1
        self.assertEqual(0, outbox.deliver_once(now=first))
        row = self.conn.execute("SELECT status, attempts, next_attempt_at FROM outbox").fetchone()
        self.assertEqual("pending", row["status"])
        self.assertEqual(1, row["attempts"])
        self.assertGreater(row["next_attempt_at"], first)
        # раньше времени не отправляет
        self.assertEqual(0, outbox.deliver_once(now=first + 1))
        # после задержки — отправляет
        self.assertEqual(1, outbox.deliver_once(now=row["next_attempt_at"] + 0.1))
        self.assertEqual("sent", self.conn.execute("SELECT status FROM outbox").fetchone()[0])

    def test_dead_after_max_attempts(self):
        self.store.record(event("inbound_start"))
        outbox = Outbox(self.conn, FakeSender(fail_times=99), max_attempts=2, base_delay=1.0)
        now = time.time() + 1
        for _ in range(6):
            outbox.deliver_once(now=now)
            now += 10**6
        row = self.conn.execute("SELECT status, attempts FROM outbox").fetchone()
        self.assertEqual("dead", row["status"])
        self.assertEqual(2, row["attempts"])

    def test_dedupe_on_repeat(self):
        self.store.record(event("inbound_start"))
        self.store.record(event("inbound_start"))
        count = self.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        self.assertEqual(1, count)


if __name__ == "__main__":
    unittest.main()
