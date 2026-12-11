"""Отдача записей: /record?file=..., защита от обхода пути."""
import tempfile
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from asterisk_bridge.api.app import create_app
from asterisk_bridge.config import load_config
from asterisk_bridge.storage.db import init_db


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "monitor"
        (root / "2026" / "12" / "08").mkdir(parents=True)
        (root / "2026" / "12" / "08" / "call.wav").write_bytes(b"RIFFdata")
        cfg = Path(self.tmp.name) / "config.toml"
        cfg.write_text(
            '[service]\n[service.api_auth]\nuser = "u"\npassword = "p"\n'
            '[tenants.main]\ncrm_base_url = "http://crm.local"\ncrm_key = "k"\n'
            f'[asterisk]\nrecording_root = "{root.as_posix()}"\n',
            encoding="utf-8",
        )
        self.config = load_config(cfg)
        self.conn = init_db(Path(self.tmp.name) / "b.db")
        self.addCleanup(self.conn.close)
        self.api = create_app(self.config, self.conn)
        self.root = root

    def request(self, query):
        env = {}
        setup_testing_defaults(env)
        env["REQUEST_METHOD"] = "GET"
        env["PATH_INFO"] = "/record"
        env["QUERY_STRING"] = query
        captured = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = dict(headers)

        body = b"".join(self.api(env, start_response))
        return captured["status"], body, captured.get("headers", {})

    def test_serves_file(self):
        status, body, headers = self.request("file=%2F2026%2F12%2F08%2Fcall.wav")
        self.assertTrue(status.startswith("200"), status)
        self.assertEqual(b"RIFFdata", body)
        self.assertEqual("audio/wav", headers.get("Content-Type"))

    def test_missing_file(self):
        status, _, _ = self.request("file=%2F2026%2F12%2F08%2Fnope.wav")
        self.assertTrue(status.startswith("404"), status)

    def test_requires_param(self):
        status, _, _ = self.request("")
        self.assertTrue(status.startswith("400"), status)

    def test_blocks_traversal(self):
        status, body, _ = self.request("file=..%2F..%2Fsecret.txt")
        self.assertTrue(status.startswith(("400", "404")), status)
        self.assertNotIn(b"secret", body)


if __name__ == "__main__":
    unittest.main()
