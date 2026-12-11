"""API для CRM: /calls/list, /calls/list_extra, авторизация, форматы."""
import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from asterisk_bridge.api.app import create_app
from asterisk_bridge.config import load_config
from asterisk_bridge.core.mapping import DialMapper
from asterisk_bridge.core.store import CallStore
from asterisk_bridge.storage.db import init_db

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ami" / "internal_answer.json"

CONFIG = """
[service]
timezone = "Asia/Yekaterinburg"
[service.api_auth]
user = "u"
password = "p"
[tenants.main]
crm_base_url = "http://crm.local"
crm_key = "k"
"""

ZERO_DATE = "0000-00-00 00:00:00.00000"
# По умолчанию API отдаёт только сегодняшний день — для тестов задаём широкий диапазон.
RANGE = "from_date=2023-01-01&to_date=2030-01-01"


def request(api, method, path, query="", body=None, auth=True):
    env = {}
    setup_testing_defaults(env)
    env["REQUEST_METHOD"] = method
    env["PATH_INFO"] = path
    env["QUERY_STRING"] = query
    raw = b"" if body is None else json.dumps(body).encode()
    env["wsgi.input"] = io.BytesIO(raw)
    env["CONTENT_LENGTH"] = str(len(raw))
    env["CONTENT_TYPE"] = "application/json"
    if auth:
        token = base64.b64encode(b"u:p").decode()
        env["HTTP_AUTHORIZATION"] = f"Basic {token}"
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    payload = b"".join(api(env, start_response))
    return captured["status"], json.loads(payload or b"{}"), captured.get("headers", {})


class ApiListTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cfg_path = Path(self.tmp.name) / "config.toml"
        cfg_path.write_text(CONFIG, encoding="utf-8")
        self.config = load_config(cfg_path)
        self.conn = init_db(Path(self.tmp.name) / "bridge.db")
        self.addCleanup(self.conn.close)
        self.store = CallStore(self.conn, tenant="main")
        self.api = create_app(self.config, self.conn)
        self.seed_answered()
        self.seed_unanswered()

    def seed_answered(self):
        mapper = DialMapper()
        for record in json.loads(FIXTURE.read_text(encoding="utf-8")):
            for event in mapper.feed(record["received_at"], record["event"]):
                self.store.record(event)

    def seed_unanswered(self):
        base = {
            "call_id": "2.2", "call_direction": "inbound", "direction": "inbound",
            "call_start_time": 1700000000.0, "call_cid_num": "79110000000",
            "call_callee_num": "74950000000", "did": "74950000000",
            "cid_num": "79110000000", "callee_num": "100", "dial_id": "2.2_1",
        }
        self.store.record({**base, "event": "inbound_start", "event_type": "call_start"})
        self.store.record({**base, "event": "inbound_dial_start", "event_type": "dial_start",
                           "dial_start_time": 1700000001.0})
        self.store.record({**base, "event": "inbound_dial_end", "event_type": "dial_end",
                           "dial_start_time": 1700000001.0, "dial_answer_time": None,
                           "dial_end_time": 1700000020.0, "wait_duration": 19.0,
                           "talk_duration": 0, "dial_status": "NOANSWER"})
        self.store.record({**base, "event": "inbound_end", "event_type": "call_end",
                           "call_end_time": 1700000020.5, "wait_duration": 19.0,
                           "talk_duration": 0, "noanswer": 1, "has_record": 0})

    def test_unauthorized(self):
        status, body, headers = request(self.api, "GET", "/calls/list", auth=False)
        self.assertTrue(status.startswith("401"), status)
        self.assertIn("Basic", headers.get("WWW-Authenticate", ""))
        self.assertEqual("error", body["resp_status"])

    def test_format_and_columns(self):
        status, body, _ = request(self.api, "GET", "/calls/list", RANGE)
        self.assertTrue(status.startswith("200"), status)
        self.assertEqual("ok", body["resp_status"])
        # /calls/list — 9 колонок по контракту; расширенные — в /calls/list_extra
        self.assertEqual(9, len(body["format"]))
        self.assertEqual(2, body["calls_count"])
        self.assertEqual(10000, body["max_calls"])
        self.assertEqual(0, body["offset"])
        for row in body["calls"]:
            self.assertEqual(9, len(row))

    def test_answered_row(self):
        _, body, _ = request(self.api, "GET", "/calls/list", RANGE)
        row = next(r for r in body["calls"] if r[1] == "1796729393.7")
        self.assertEqual("101", row[2])
        self.assertEqual("102", row[3])
        self.assertEqual("ANSWER", row[5])
        self.assertGreater(row[7], 5)          # talking_duration

    def test_answered_row_extra_columns(self):
        _, body, _ = request(self.api, "GET", "/calls/list_extra", RANGE)
        row = next(r for r in body["calls"] if r[1] == "1796729393.7")
        self.assertNotEqual(ZERO_DATE, row[9])   # time_answer
        self.assertEqual("internal", row[10])    # direction этапа
        self.assertEqual("internal", row[11])    # call_direction
        self.assertEqual("ANSWER", row[12])      # dial_status

    def test_unanswered_row_has_zero_date(self):
        _, body, _ = request(self.api, "GET", "/calls/list_extra", RANGE)
        row = next(r for r in body["calls"] if r[1] == "2.2")
        self.assertEqual("NOANSWER", row[5])
        self.assertEqual(0, row[7])
        self.assertEqual(ZERO_DATE, row[9])
        self.assertEqual("74950000000", row[4])

    def test_filter_by_number(self):
        _, body, _ = request(self.api, "GET", "/calls/list", RANGE + "&num=102")
        self.assertEqual(1, body["calls_count"])
        self.assertEqual("1796729393.7", body["calls"][0][1])

    def test_max_calls_and_offset(self):
        _, body, _ = request(self.api, "GET", "/calls/list", RANGE + "&max_calls=1")
        self.assertEqual(1, body["calls_count"])
        self.assertEqual(1, body["max_calls"])
        _, body2, _ = request(self.api, "GET", "/calls/list", RANGE + "&max_calls=1&offset=1")
        self.assertEqual(1, body2["calls_count"])
        self.assertNotEqual(body["calls"][0][1], body2["calls"][0][1])

    def test_list_extra_same_shape(self):
        status, body, _ = request(self.api, "GET", "/calls/list_extra", RANGE)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(13, len(body["format"]))
        self.assertEqual(2, body["calls_count"])
        for row in body["calls"]:
            self.assertEqual(13, len(row))

    def test_health(self):
        status, body, _ = request(self.api, "GET", "/health", auth=False)
        self.assertTrue(status.startswith("200"))
        self.assertEqual("ok", body["status"])


if __name__ == "__main__":
    unittest.main()
