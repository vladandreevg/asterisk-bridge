"""place_call: валидация, вызов originate, ошибки."""
import base64
import io
import json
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


class FakeOriginate:
    def __init__(self, exc=None):
        self.calls = []
        self.exc = exc

    def __call__(self, first, second):
        self.calls.append((first, second))
        if self.exc:
            raise self.exc


def request(api, body, auth=True):
    env = {}
    setup_testing_defaults(env)
    env["REQUEST_METHOD"] = "POST"
    env["PATH_INFO"] = "/calls/place_call"
    raw = json.dumps(body).encode()
    env["wsgi.input"] = io.BytesIO(raw)
    env["CONTENT_LENGTH"] = str(len(raw))
    env["CONTENT_TYPE"] = "application/json"
    if auth:
        env["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"u:p").decode()
    captured = {}

    def start_response(status, headers):
        captured["status"] = status

    payload = b"".join(api(env, start_response))
    return captured["status"], json.loads(payload)


class PlaceCallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cfg = Path(self.tmp.name) / "config.toml"
        cfg.write_text(CONFIG, encoding="utf-8")
        self.config = load_config(cfg)
        self.conn = init_db(Path(self.tmp.name) / "bridge.db")
        self.addCleanup(self.conn.close)
        self.originate = FakeOriginate()
        self.api = create_app(self.config, self.conn, originate=self.originate)

    def test_ok(self):
        status, body = request(self.api, {"call_first_num": "101", "connect_with_num": "102"})
        self.assertTrue(status.startswith("200"))
        self.assertEqual("ok", body["resp_status"])
        self.assertEqual([("101", "102")], self.originate.calls)

    def test_missing_field(self):
        _, body = request(self.api, {"call_first_num": "101"})
        self.assertEqual("error", body["resp_status"])
        self.assertIn("connect_with_num", body["error"])
        self.assertEqual([], self.originate.calls)

    def test_empty_field(self):
        _, body = request(self.api, {"call_first_num": " ", "connect_with_num": "102"})
        self.assertEqual("error", body["resp_status"])

    def test_originate_failure(self):
        self.originate.exc = OSError("AMI недоступен")
        _, body = request(self.api, {"call_first_num": "101", "connect_with_num": "102"})
        self.assertEqual("error", body["resp_status"])
        self.assertIn("AMI", body["error"])

    def test_unauthorized(self):
        status, body = request(self.api, {"call_first_num": "101", "connect_with_num": "102"}, auth=False)
        self.assertTrue(status.startswith("401"))
        self.assertEqual("error", body["resp_status"])


if __name__ == "__main__":
    unittest.main()
