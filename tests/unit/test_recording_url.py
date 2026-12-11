"""recording_url в /calls/list_extra: ссылка из record_ready попадает в историю."""
import base64
import json
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from asterisk_bridge.api.app import create_app
from asterisk_bridge.config import load_config
from asterisk_bridge.core.store import CallStore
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

URL = "http://pbx.example.com/record?file=%2Fexternal-1.wav"
STARTED = 1796889000.0  # 2026-12-10


class RecordingUrlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cfg = Path(self.tmp.name) / "c.toml"
        cfg.write_text(CONFIG, encoding="utf-8")
        self.config = load_config(cfg)
        self.conn = init_db(Path(self.tmp.name) / "b.db")
        self.addCleanup(self.conn.close)
        self.store = CallStore(self.conn, tenant="main")

    def api_get(self, path, query=""):
        api = create_app(self.config, self.conn)
        env = {}
        setup_testing_defaults(env)
        env["PATH_INFO"] = path
        env["QUERY_STRING"] = query
        env["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"u:p").decode()
        captured = {}
        body = b"".join(api(env, lambda status, headers: captured.update(status=status)))
        return json.loads(body)

    def test_recording_url_in_list_extra(self):
        self.store.record({
            "call_id": "c1", "call_direction": "inbound", "cid_num": "7999",
            "callee_num": "102", "did": "73422486583", "call_start_time": STARTED,
            "event": "inbound_start", "event_type": "call_start",
        })
        self.store.record({
            "call_id": "c1", "call_direction": "inbound", "cid_num": "7999",
            "callee_num": "102", "call_start_time": STARTED,
            "event": "inbound_dial_start", "event_type": "dial_start",
            "dial_id": "c1_1", "dial_start_time": STARTED + 1, "dial_status": "RINGING",
        })
        self.store.record({
            "call_id": "c1", "call_direction": "inbound", "cid_num": "7999",
            "callee_num": "102", "call_start_time": STARTED,
            "event": "record_ready", "event_type": "record_ready",
            "has_record": 1, "recording_url": URL,
        })
        data = self.api_get("/calls/list_extra", "from_date=2026-12-01&to_date=2026-12-31")
        rows = data["calls"]
        self.assertTrue(rows)
        self.assertEqual(URL, rows[0][8])


if __name__ == "__main__":
    unittest.main()
