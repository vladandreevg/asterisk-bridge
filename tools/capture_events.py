"""Обёртка для захвата AMI-событий без установки пакета (добавляет src в sys.path)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asterisk_bridge.ami.capture import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
