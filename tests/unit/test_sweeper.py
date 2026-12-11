"""Sweeper: закрытие зависших вызовов, чистка outbox, снятие старых каналов."""
import tempfile
import time
import unittest
from pathlib import Path

from asterisk_bridge.core.sweeper import Sweeper
from asterisk_bridge.storage.db import init_db


class SweeperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = init_db(Path(self.tmp.name) / "b.db")
        self.addCleanup(self.conn.close)
        self.now = time.time()

    def add_call(self, call_id, started_at, state="active"):
        self.conn.execute(
            "INSERT INTO calls(call_id, tenant, call_direction, started_at, state)"
            " VALUES (?, 'main', 'internal', ?, ?)",
            (call_id, started_at, state))
        self.conn.commit()

    def add_sent(self, call_id, event, created_at):
        self.conn.execute(
            "INSERT INTO outbox(call_id, event, dedupe_key, payload, created_at,"
            " next_attempt_at, status) VALUES (?, ?, ?, '{}', ?, ?, 'sent')",
            (call_id, event, f"{call_id}|{event}", created_at, created_at))
        self.conn.commit()

    def test_closes_stale_calls(self):
        self.add_call("old", self.now - 3 * 3600)
        self.add_call("fresh", self.now - 60)
        result = Sweeper(self.conn).sweep(now=self.now)
        self.assertEqual(1, result.closed_calls)
        rows = {r["call_id"]: r["state"] for r in self.conn.execute("SELECT call_id, state FROM calls")}
        self.assertEqual("ended", rows["old"])
        self.assertEqual("active", rows["fresh"])

    def test_stale_reason_recorded(self):
        self.add_call("old", self.now - 3 * 3600)
        Sweeper(self.conn).sweep(now=self.now)
        reason = self.conn.execute("SELECT stale_reason FROM calls WHERE call_id='old'").fetchone()[0]
        self.assertEqual("sweeper", reason)

    def test_cleans_old_sent_outbox(self):
        self.add_sent("c1", "internal_start", self.now - 40 * 86400)
        self.add_sent("c1", "internal_end", self.now - 10 * 86400)
        result = Sweeper(self.conn).sweep(now=self.now)
        self.assertEqual(1, result.cleaned_outbox)
        left = self.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        self.assertEqual(1, left)

    def test_keeps_pending_forever(self):
        self.conn.execute(
            "INSERT INTO outbox(call_id, event, dedupe_key, payload, created_at,"
            " next_attempt_at, status) VALUES ('c','x','k','{}', ?, ?, 'pending')",
            (self.now - 90 * 86400, self.now - 90 * 86400))
        self.conn.commit()
        Sweeper(self.conn).sweep(now=self.now)
        self.assertEqual(1, self.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0])

    def test_hangs_long_channels(self):
        hung = []
        channels = [
            {"name": "PJSIP/101-00000001", "seconds": 3700},
            {"name": "PJSIP/102-00000002", "seconds": 120},
        ]
        sweeper = Sweeper(self.conn, list_channels=lambda: channels,
                          hangup_channel=lambda name: hung.append(name))
        result = sweeper.sweep(now=self.now)
        self.assertEqual(1, result.hung_channels)
        self.assertEqual(["PJSIP/101-00000001"], hung)


if __name__ == "__main__":
    unittest.main()
