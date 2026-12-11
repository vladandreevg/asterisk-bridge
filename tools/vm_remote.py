"""Удалённое управление VM по SSH: команды и загрузка проекта.

Пароль и адрес берутся из окружения (в git не хранятся):
  VM_HOST=192.168.0.105 VM_PASSWORD=... python tools/vm_remote.py exec --cmd "uptime"
"""
import argparse
import io
import os
import sys
import tarfile
from pathlib import Path

import paramiko

HOST = os.environ.get("VM_HOST", "192.168.0.105")
USER = os.environ.get("VM_USER", "vboxuser")
PASSWORD = os.environ.get("VM_PASSWORD", "")
REMOTE_DIR = os.environ.get("VM_DIR", f"/home/{USER}/asteriskbridge")
EXCLUDE = {".venv", ".git", "var", ".tmp", ".pip-cache", "__pycache__", "node_modules",
           "recordings", ".pytest_cache", "devlogs"}


def connect():
    if not PASSWORD:
        raise SystemExit("задайте VM_PASSWORD (пароль SSH-пользователя VM)")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, username=USER, password=PASSWORD, timeout=15)
    return client


def run(client, command: str, timeout: int = 900):
    _, stdout, stderr = client.exec_command(command, timeout=timeout)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    code = stdout.channel.recv_exit_status()
    return code, out, err


def make_archive() -> bytes:
    root = Path(__file__).resolve().parents[1]
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root)
            if any(part in EXCLUDE for part in rel.parts):
                continue
            tar.add(path, arcname=str(rel))
    return buffer.getvalue()


def upload(client) -> None:
    data = make_archive()
    print(f"архив: {len(data) / 1024 / 1024:.1f} МБ")
    sftp = client.open_sftp()
    remote_tar = f"{REMOTE_DIR}.tar.gz"
    run(client, f"mkdir -p {REMOTE_DIR}")
    with sftp.file(remote_tar, "wb") as fh:
        fh.write(data)
    code, out, err = run(client, f"tar -xzf {remote_tar} -C {REMOTE_DIR} && rm -f {remote_tar}")
    print(out, err)
    if code != 0:
        raise SystemExit(f"ошибка распаковки: {code}")


def main() -> int:
    parser = argparse.ArgumentParser(description="VM по SSH (пароль из VM_PASSWORD)")
    parser.add_argument("action", choices=["exec", "upload", "get"])
    parser.add_argument("--cmd", default="")
    parser.add_argument("--remote", default="")
    parser.add_argument("--local", default="")
    args = parser.parse_args()

    client = connect()
    try:
        if args.action == "upload":
            upload(client)
            return 0
        if args.action == "get":
            sftp = client.open_sftp()
            sftp.get(args.remote, args.local)
            print(f"скачано: {args.remote} -> {args.local}")
            return 0
        code, out, err = run(client, args.cmd)
        sys.stdout.write(out)
        sys.stderr.write(err)
        return code
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())