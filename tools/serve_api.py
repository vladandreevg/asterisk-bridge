"""Запуск API для CRM на stdlib WSGI (стенд и отладка).

Запуск: python tools/serve_api.py --config config.toml --db var/bridge.db
"""
import argparse
import sys
from pathlib import Path
from wsgiref.simple_server import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.api.app import create_app
from asterisk_bridge.app.originate import make_originate
from asterisk_bridge.config import load_config
from asterisk_bridge.storage.db import init_db


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="API для CRM (WSGI)")
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--db", default="var/bridge.db")
    parser.add_argument("--no-originate", action="store_true")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    conn = init_db(args.db)
    originate = None if args.no_originate else make_originate(config)
    app = create_app(config, conn, originate=originate)

    host, port = config.service.listen_host, config.service.listen_port
    with make_server(host, port, app) as server:
        print(f"api: http://{host}:{port}  db={args.db}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
