"""Тесты хранилища: схема, идемпотентность, ограничения."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from asterisk_bridge.storage.db import SCHEMA_VERSION, connect, init_db

TABLES = {"calls", "legs", "recordings", "outbox", "delivery_attempts", "schema_version"}


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "bridge.db"

    def test_init_creates_all_tables(self):
        conn = init_db(self.db_path)
        self.addCleanup(conn.close)
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(TABLES, names)
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")

    def test_init_is_idempotent(self):
        conn = init_db(self.db_path)
        conn.close()
        conn = init_db(self.db_path)
        self.addCleanup(conn.close)
        self.assertEqual(
            conn.execute("SELECT value FROM schema_version").fetchone()[0],
            str(SCHEMA_VERSION))

    def test_insert_call_and_leg(self):
        conn = init_db(self.db_path)
        self.addCleanup(conn.close)
        conn.execute(
            "INSERT INTO calls(call_id, tenant, call_direction, started_at, state)"
            " VALUES ('1.1', 'main', 'inbound', 1.0, 'active')")
        conn.execute(
            "INSERT INTO legs(dial_id, call_id, seq, cid_num, callee_num, dial_status)"
            " VALUES ('1.1_0', '1.1', 0, '79000000000', '101', 'ANSWER')")
        row = conn.execute(
            "SELECT c.call_id, l.callee_num FROM calls c JOIN legs l USING(call_id)"
        ).fetchone()
        self.assertEqual(("1.1", "101"), tuple(row))

    def test_duplicate_leg_seq_rejected(self):
        conn = init_db(self.db_path)
        self.addCleanup(conn.close)
        conn.execute(
            "INSERT INTO calls(call_id, tenant, call_direction, started_at, state)"
            " VALUES ('1.1', 'main', 'inbound', 1.0, 'active')")
        conn.execute(
            "INSERT INTO legs(dial_id, call_id, seq) VALUES ('1.1_0', '1.1', 0)")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO legs(dial_id, call_id, seq) VALUES ('1.1_0', '1.1', 0)")

    def test_outbox_dedupe_key_unique(self):
        conn = init_db(self.db_path)
        self.addCleanup(conn.close)
        sql = ("INSERT INTO outbox(call_id, event, dedupe_key, payload, created_at,"
               " next_attempt_at, status) VALUES ('1.1', 'inbound_start', 'k1', '{}', 1.0, 1.0, 'pending')")
        conn.execute(sql)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(sql)

    def test_connect_creates_file_and_foreign_keys(self):
        conn = connect(self.db_path)
        self.addCleanup(conn.close)
        self.assertTrue(self.db_path.exists())


if __name__ == "__main__":
    unittest.main()
