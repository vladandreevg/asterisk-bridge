"""Тесты конфигурации (TOML, stdlib tomllib)."""
import tempfile
import unittest
from pathlib import Path

from asterisk_bridge.config import ConfigError, load_config

VALID = """
[service]
timezone = "Asia/Yekaterinburg"
listen_host = "0.0.0.0"
listen_port = 5095
destination_timeout_sec = 2.5

[service.api_auth]
user = "asteriskapi"
password = "s3cret"

[tenants.main]
crm_base_url = "http://sm2027.crm"
crm_key = "abc123"

[asterisk]
ami_host = "127.0.0.1"
ami_port = 5038
ami_user = "bridge"
ami_password = "pwd"
ari_base_url = "http://127.0.0.1:8088"
ari_user = "bridge"
ari_password = "pwd"
recording_root = "/var/spool/asterisk/monitor"
"""

MINIMAL = """
[tenants.main]
crm_base_url = "http://sm2027.crm"
crm_key = "abc123"

[service.api_auth]
user = "u"
password = "p"
"""


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, text):
        path = Path(self.tmp.name) / "config.toml"
        path.write_text(text, encoding="utf-8")
        return path

    def test_loads_valid(self):
        cfg = load_config(self.write(VALID))
        self.assertEqual(cfg.service.listen_port, 5095)
        self.assertEqual(cfg.service.destination_timeout_sec, 2.5)
        self.assertEqual(cfg.tenants["main"].crm_key, "abc123")
        self.assertEqual(cfg.asterisk.ami_port, 5038)
        self.assertEqual(cfg.asterisk.recording_root, Path("/var/spool/asterisk/monitor"))

    def test_defaults_applied(self):
        cfg = load_config(self.write(MINIMAL))
        self.assertEqual(cfg.service.listen_host, "0.0.0.0")
        self.assertEqual(cfg.service.listen_port, 5095)
        self.assertEqual(cfg.service.destination_timeout_sec, 2.5)
        self.assertEqual(cfg.asterisk.ami_port, 5038)

    def test_events_path_default(self):
        cfg = load_config(self.write(MINIMAL))
        self.assertEqual("/calls/events", cfg.tenants["main"].events_path)

    def test_events_path_custom(self):
        text = MINIMAL.replace('crm_key = "abc123"',
                               'crm_key = "abc123"\nevents_path = "/content/pbx/asteriskapi/events.php"')
        cfg = load_config(self.write(text))
        self.assertEqual("/content/pbx/asteriskapi/events.php",
                         cfg.tenants["main"].events_path)

    def test_missing_crm_key_raises(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config(self.write(MINIMAL.replace('crm_key = "abc123"', "crm_key = \"\"")))
        self.assertIn("crm_key", str(ctx.exception))

    def test_no_tenants_raises(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config(self.write(MINIMAL.replace("[tenants.main]", "[other]")))
        self.assertIn("tenant", str(ctx.exception).lower())

    def test_unknown_timezone_raises(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config(self.write(VALID.replace("Asia/Yekaterinburg", "Mars/Olympus")))
        self.assertIn("timezone", str(ctx.exception).lower())

    def test_bad_port_raises(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config(self.write(VALID.replace("listen_port = 5095", "listen_port = 70000")))
        self.assertIn("listen_port", str(ctx.exception))

    def test_timeout_out_of_bounds_raises(self):
        with self.assertRaises(ConfigError):
            load_config(self.write(VALID.replace("destination_timeout_sec = 2.5",
                                                 "destination_timeout_sec = 60")))

    def test_relative_recording_root_raises(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config(self.write(VALID.replace(
                'recording_root = "/var/spool/asterisk/monitor"',
                'recording_root = "monitor"')))
        self.assertIn("recording_root", str(ctx.exception))

    def test_missing_file_raises(self):
        with self.assertRaises(ConfigError):
            load_config(Path(self.tmp.name) / "nope.toml")


if __name__ == "__main__":
    unittest.main()
