"""GET /status: счётчики для мониторинга."""
import base64
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from asterisk_bridge.api.app import create_app
from asterisk_bridge.config import load_config
from asterisk_bridge.storage.db import init_db

CONFIG = """
[service]
[service.api_auth]
user = "u"
password = "p"
[tenants.main]
crm_base_url = "http://crm.local"
crm_key = "k"
"""


def request(api, path):
    env = {}
    setup_testing_defaults(env)
    env["REQUEST_METHOD"] = "GET"
    env["PATH_INFO"] = path
    env["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"u:p").decode()
    captured = {}

    def start_response(status, headers):
        captured["status"] = status

    body = b"".join(api(env, start_response))
    import json
    return captured["status"], json.loads(body)


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cfg = Path(self.tmp.name) / "c.toml"
        cfg.write_text(CONFIG, encoding="utf-8")
        self.config = load_config(cfg)
        self.conn = init_db(Path(self.tmp.name) / "b.db")
        self.addCleanup(self.conn.close)
        self.api = create_app(self.config, self.conn)

    def seed(self):
        self.conn.execute(
            "INSERT INTO calls(call_id, tenant, call_direction, started_at, state)"
            " VALUES ('a','main','internal',1,'active')")
        self.conn.execute(
            "INSERT INTO calls(call_id, tenant, call_direction, started_at, state)"
            " VALUES ('b','main','internal',1,'ended')")
        for key, status in (("k1", "pending"), ("k2", "dead"), ("k3", "sent")):
            self.conn.execute(
                "INSERT INTO outbox(call_id, event, dedupe_key, payload, created_at,"
                " next_attempt_at, status) VALUES ('a','x',?, '{}', 1, 1, ?)",
                (key, status))
        self.conn.commit()

    def test_counts(self):
        self.seed()
        status, body = request(self.api, "/status")
        self.assertTrue(status.startswith("200"))
        self.assertEqual(1, body["calls_active"])
        self.assertEqual(2, body["calls_total"])
        self.assertEqual(1, body["outbox_pending"])
        self.assertEqual(1, body["outbox_dead"])


if __name__ == "__main__":
    unittest.main()
