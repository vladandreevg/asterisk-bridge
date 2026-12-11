#!/bin/sh
# Бэкап БД и записей asterisk-bridge: ежедневно по таймеру, хранение 14 дней.
set -eu

ROOT="${ASTERISK_BRIDGE_ROOT:-/home/vboxuser/asteriskbridge}"
DEST="${ASTERISK_BRIDGE_BACKUP:-/home/vboxuser/backups}"
KEEP_DAYS="${ASTERISK_BRIDGE_KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"

mkdir -p "$DEST"

# Консистентный бэкап SQLite средствами самого SQLite (без копирования «на живую»)
"$ROOT/.venv/bin/python" - "$ROOT/var/bridge.db" "$DEST/bridge-$STAMP.db" <<'PY'
import sqlite3
import sys

source, target = sys.argv[1], sys.argv[2]
src = sqlite3.connect(source)
dst = sqlite3.connect(target)
with dst:
    src.backup(dst)
src.close()
dst.close()
PY

# Записи разговоров
if [ -d "$ROOT/deploy/recordings" ]; then
  tar -czf "$DEST/recordings-$STAMP.tar.gz" -C "$ROOT/deploy" recordings
fi

find "$DEST" -type f -mtime +"$KEEP_DAYS" -delete
echo "backup: $DEST/bridge-$STAMP.db ($(du -h "$DEST/bridge-$STAMP.db" | cut -f1))"
