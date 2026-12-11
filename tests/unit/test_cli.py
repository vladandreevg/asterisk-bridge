"""Тесты CLI: check-config, init-db, version."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(*args, env_extra=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "asterisk_bridge", *args],
        capture_output=True, text=True, env=env, cwd=str(ROOT), check=False)


GOOD_CONFIG = """
[service.api_auth]
user = "u"
password = "p"

[tenants.main]
crm_base_url = "http://sm2027.crm"
crm_key = "abc123"
"""


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_version(self):
        res = run("version")
        self.assertEqual(0, res.returncode, res.stderr)
        self.assertIn("asterisk-bridge", res.stdout)

    def test_check_config_ok(self):
        cfg = self.dir / "config.toml"
        cfg.write_text(GOOD_CONFIG, encoding="utf-8")
        res = run("check-config", "--config", str(cfg))
        self.assertEqual(0, res.returncode, res.stderr)
        self.assertIn("tenants: main", res.stdout)

    def test_check_config_broken(self):
        cfg = self.dir / "broken.toml"
        cfg.write_text("this is not toml {{{", encoding="utf-8")
        res = run("check-config", "--config", str(cfg))
        self.assertEqual(2, res.returncode)
        self.assertIn("error:", res.stderr.lower())

    def test_init_db(self):
        db = self.dir / "bridge.db"
        res = run("init-db", "--db", str(db))
        self.assertEqual(0, res.returncode, res.stderr)
        self.assertTrue(db.exists())
        self.assertIn("schema_version", res.stdout)


if __name__ == "__main__":
    unittest.main()
