"""CLI: version, check-config, init-db."""
from __future__ import annotations

import argparse
import platform
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .config import ConfigError, load_config
from .storage.db import SCHEMA_VERSION, init_db


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asterisk-bridge",
        description="Сервисный мост между CRM и Asterisk PBX",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("version", help="показать версию")

    check = sub.add_parser("check-config", help="проверить конфигурацию и выйти")
    check.add_argument("--config", required=True, help="путь к config.toml")

    init = sub.add_parser("init-db", help="создать/обновить схему SQLite")
    init.add_argument("--db", required=True, help="путь к файлу БД")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "version":
        print(f"asterisk-bridge {__version__} (python {platform.python_version()})")
        return 0

    if args.command == "check-config":
        try:
            config = load_config(Path(args.config))
        except ConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print("ok")
        print("tenants: " + ", ".join(sorted(config.tenants)))
        print(f"listen: {config.service.listen_host}:{config.service.listen_port}")
        print(f"timezone: {config.service.timezone}")
        return 0

    if args.command == "init-db":
        try:
            conn = init_db(Path(args.db))
        except (sqlite3.Error, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        conn.close()
        print(f"db: {args.db}")
        print(f"schema_version: {SCHEMA_VERSION}")
        return 0

    print("error: неизвестная команда", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
