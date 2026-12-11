"""Единый процесс моста: AMI → mapper → SQLite → outbox → CRM, плюс API для CRM.

Запуск: python tools/run_bridge.py --config config.toml --db var/bridge.db
"""
import argparse
import asyncio
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.ami.channels import hangup_channel, list_channels
from asterisk_bridge.ami.client import AmiClient, AmiError
from asterisk_bridge.api.app import create_app
from asterisk_bridge.app.originate import make_originate
from asterisk_bridge.app.router import StasisRouter
from asterisk_bridge.ari.client import AriClient, events_url
from asterisk_bridge.ari.events import stasis_events
from asterisk_bridge.config import load_config
from asterisk_bridge.core.mapping import DialMapper
from asterisk_bridge.core.recordings import RecordingLocator
from asterisk_bridge.core.store import CallStore
from asterisk_bridge.core.sweeper import Sweeper
from asterisk_bridge.crm.client import CrmClient
from asterisk_bridge.crm.outbox import Outbox
from asterisk_bridge.storage.db import connect, init_db

FAIL_LOG = 5.0


def delivery_thread(db_path: str, crm: CrmClient, stop: threading.Event) -> None:
    conn = connect(db_path)
    outbox = Outbox(conn, crm.send_event)
    try:
        while not stop.is_set():
            try:
                outbox.deliver_once()
            except Exception as exc:  # noqa: BLE001 - не роняем цикл доставки
                print(f"outbox: {exc}", file=sys.stderr, flush=True)
            stop.wait(1.0)
    finally:
        conn.close()


def api_thread(config, db_path: str, stop: threading.Event) -> None:
    from wsgiref.simple_server import make_server

    # SQLite-соединение должно жить в том же потоке, который обслуживает запросы.
    conn = connect(db_path)
    app = create_app(config, conn, originate=make_originate(config))
    server = make_server(config.service.listen_host, config.service.listen_port, app)
    print(f"api: http://{config.service.listen_host}:{config.service.listen_port}",
          flush=True)

    def shutdown_when_stopped() -> None:
        stop.wait()
        server.shutdown()

    threading.Thread(target=shutdown_when_stopped, daemon=True).start()
    try:
        server.serve_forever()
    finally:
        conn.close()


def attach_recording(store: CallStore, locator: RecordingLocator, call_id: str) -> None:
    """После завершения вызова найти файл записи и отправить record_ready."""
    call = store.get_call(call_id)
    if not call:
        return
    recording = locator.find(call_id)
    if recording is None:
        return
    store.mark_recorded(call_id)
    store.record(locator.event(call, recording, locator.url(recording)))
    print(f"record: {recording.name}", flush=True)


def sweeper_thread(config, db_path: str, stop: threading.Event) -> None:
    """Раз в 5 минут: закрыть зависшие вызовы, почистить outbox, снять долгие каналы."""
    conn = connect(db_path)
    ast = config.asterisk

    def fetch_channels() -> list[dict]:
        async def fetch() -> list[dict]:
            async with AmiClient(ast.ami_host, ast.ami_port, ast.ami_user,
                                 ast.ami_password) as ami:
                return await list_channels(ami)

        try:
            return asyncio.run(fetch())
        except (AmiError, OSError):
            return []

    def hangup(name: str) -> None:
        async def do() -> None:
            async with AmiClient(ast.ami_host, ast.ami_port, ast.ami_user,
                                 ast.ami_password) as ami:
                await hangup_channel(ami, name)

        try:
            asyncio.run(do())
        except (AmiError, OSError):
            pass

    sweeper = Sweeper(conn, list_channels=fetch_channels, hangup_channel=hangup)
    try:
        while not stop.is_set():
            try:
                result = sweeper.sweep()
                if result.closed_calls or result.cleaned_outbox or result.hung_channels:
                    print(
                        f"sweeper: calls={result.closed_calls}"
                        f" outbox={result.cleaned_outbox}"
                        f" channels={result.hung_channels}",
                        flush=True,
                    )
            except Exception as exc:  # noqa: BLE001 - цикл не должен падать
                print(f"sweeper: {exc}", file=sys.stderr, flush=True)
            stop.wait(300)
    finally:
        conn.close()


async def ami_loop(config, tenant, store: CallStore, stop: threading.Event,
                   mapper: DialMapper) -> None:
    locator = RecordingLocator(config.asterisk.recording_root, config.service.public_base_url)
    ast = config.asterisk
    while not stop.is_set():
        try:
            async with AmiClient(ast.ami_host, ast.ami_port, ast.ami_user,
                                 ast.ami_password) as ami:
                print("ami: connected", flush=True)
                async for event in ami.events():
                    if stop.is_set():
                        break
                    for contract in mapper.feed(time.time(), event):
                        store.record(contract)
                        if contract.get("event_type") == "call_end":
                            attach_recording(store, locator, contract["call_id"])
        except (AmiError, OSError) as exc:
            print(f"ami: {exc}; повтор через {FAIL_LOG:.0f}с", file=sys.stderr, flush=True)
            await asyncio.sleep(FAIL_LOG)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Мост CRM <-> Asterisk")
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--db", default="var/bridge.db")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    tenant = next(iter(config.tenants.values()))
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    init_db(args.db).close()

    stop = threading.Event()
    crm = CrmClient(tenant.crm_base_url, tenant.crm_key,
                    timeout=config.service.destination_timeout_sec,
                    events_path=tenant.events_path)
    threads = [
        threading.Thread(target=delivery_thread, args=(args.db, crm, stop), daemon=True),
        threading.Thread(target=api_thread, args=(config, args.db, stop), daemon=True),
        threading.Thread(target=sweeper_thread, args=(config, args.db, stop), daemon=True),
    ]
    for thread in threads:
        thread.start()

    conn = connect(args.db)
    store = CallStore(conn, tenant=tenant.name)

    async def run() -> None:
        mapper = DialMapper()
        ast = config.asterisk
        ari = AriClient(ast.ari_base_url, ast.ari_user, ast.ari_password)
        router = StasisRouter(crm=crm, ari=ari, mapper=mapper)

        async def on_inbound(channel: dict, argv: list[str]) -> None:
            payload = await router.on_stasis_start(channel, argv)
            if payload:
                store.record(payload)

        async def ari_task() -> None:
            url = events_url(ast.ari_base_url, "crm_lookup", ast.ari_user, ast.ari_password)
            while not stop.is_set():
                try:
                    await stasis_events(url, on_inbound)
                except Exception as exc:  # noqa: BLE001
                    print(f"ari: {exc}; повтор через 5с", file=sys.stderr, flush=True)
                    await asyncio.sleep(5)

        tasks = [ari_task(), ami_loop(config, tenant, store, stop, mapper)]
        await asyncio.gather(*tasks)

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=3)
        conn.close()
    print("bridge: stopped", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
