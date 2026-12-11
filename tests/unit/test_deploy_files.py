"""Smoke-проверка deploy-файлов: compose, конфиги Asterisk, mock-CRM."""
import configparser
import unittest
from pathlib import Path

from asterisk_bridge.config import load_config

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"


def ast_parser() -> configparser.ConfigParser:
    # strict=False: в extensions.conf ключ exten повторяется, это норма для Asterisk.
    # interpolation=None: в диалплане есть STRFTIME-форматы с "%" (%%Y…), их нельзя интерполировать
    return configparser.ConfigParser(strict=False, allow_no_value=True, interpolation=None)


class DeployFilesTest(unittest.TestCase):
    def test_compose_has_all_services(self):
        compose = (DEPLOY / "docker-compose.yml").read_text(encoding="utf-8")
        for service in ("asterisk-lab", "asterisk-trunk", "bridge", "mock-crm"):
            self.assertRegex(compose, rf"(?m)^  {service}:$", f"нет сервиса {service}")
        self.assertIn("5038:5038", compose)
        self.assertIn("127.0.0.1:8088:8088", compose)

    def test_asterisk_dockerfile(self):
        dockerfile = (DEPLOY / "asterisk" / "Dockerfile").read_text(encoding="utf-8")
        # В bookworm/trixie пакета asterisk нет, в sid — 24.0.0
        self.assertRegex(dockerfile, r"(?m)^FROM debian:(sid|trixie|bookworm)-slim$")
        self.assertIn("asterisk", dockerfile)
        self.assertTrue((DEPLOY / "asterisk" / "entrypoint.sh").exists())

    def test_bridge_dockerfile(self):
        dockerfile = (DEPLOY / "bridge" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("python:3.13-slim", dockerfile)
        self.assertIn("pip install", dockerfile)

    def test_manager_conf(self):
        config = DEPLOY / "asterisk" / "lab" / "manager.conf"
        parser = ast_parser()
        parser.read(config, encoding="utf-8")
        self.assertTrue(parser.has_section("bridge"))
        # permit повторяется (localhost и docker-сеть), configparser оставляет последний
        raw = config.read_text(encoding="utf-8")
        self.assertIn("permit=127.0.0.1/255.255.255.0", raw)
        self.assertIn("permit=172.16.0.0/255.240.0.0", raw)

    def test_ari_conf(self):
        parser = ast_parser()
        parser.read(DEPLOY / "asterisk" / "lab" / "ari.conf", encoding="utf-8")
        self.assertEqual("yes", parser.get("general", "enabled"))
        self.assertTrue(parser.has_section("bridge"))

    def test_http_conf(self):
        parser = ast_parser()
        parser.read(DEPLOY / "asterisk" / "lab" / "http.conf", encoding="utf-8")
        self.assertEqual("8088", parser.get("general", "bindport"))

    def test_extensions_use_stasis_lookup(self):
        parser = ast_parser()
        parser.read(DEPLOY / "asterisk" / "lab" / "extensions.conf", encoding="utf-8")
        value = parser.get("from-trunk", "exten")
        self.assertIn("Stasis(crm_lookup", value)
        self.assertIn("CRM_DID", value)
        self.assertIn("Queue(7911", value)
        # после Stasis вызов уходит в toext,<номер>,1 (а не в exten с именем toext)
        self.assertIn("?toext,${CRM_TO_EXT},1", value)
        self.assertTrue(parser.has_section("toext"))
        raw = (DEPLOY / "asterisk" / "lab" / "extensions.conf").read_text(encoding="utf-8")
        self.assertIn("PJSIP/${CRM_TO_EXT}@trunk", raw)

    def test_queues_conf(self):
        parser = ast_parser()
        parser.read(DEPLOY / "asterisk" / "lab" / "queues.conf", encoding="utf-8")
        self.assertTrue(parser.has_section("7911"))

    def test_pjsip_has_endpoints(self):
        text = (DEPLOY / "asterisk" / "lab" / "pjsip.conf").read_text(encoding="utf-8")
        for marker in ("[transport-udp]", "[101]", "[102]", "[trunk-provider]"):
            self.assertIn(marker, text)

    def test_bridge_config_is_valid(self):
        config = load_config(DEPLOY / "bridge" / "config.toml")
        self.assertIn("main", config.tenants)
        self.assertEqual(5038, config.asterisk.ami_port)

    def test_mock_crm_has_post_handler(self):
        text = (ROOT / "tools" / "mock_crm.py").read_text(encoding="utf-8")
        self.assertIn("def do_POST", text)
        self.assertIn("to_ext", text)


if __name__ == "__main__":
    unittest.main()
