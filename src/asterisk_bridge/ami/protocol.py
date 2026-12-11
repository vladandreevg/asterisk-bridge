"""AMI: разбор рамок и формирование действий (stdlib, без зависимостей)."""
from __future__ import annotations

SEPARATOR = b"\r\n\r\n"


def split_frames(buffer: str) -> tuple[list[str], str]:
    """Разделить буфер на завершённые рамки.

    Рамка AMI заканчивается пустой строкой (\r\n\r\n), допускаем и \n\n.
    Возвращает (рамки, остаток) — остаток нужно дописать к следующему чтению.
    """
    frames: list[str] = []
    start = 0
    while True:
        crlf = buffer.find("\r\n\r\n", start)
        lf = buffer.find("\n\n", start)
        candidates = [pos for pos in (crlf, lf) if pos != -1]
        if not candidates:
            break
        idx = min(candidates)
        frames.append(buffer[start:idx])
        start = idx + (4 if idx == crlf else 2)
    return frames, buffer[start:]


def parse_block(block: str) -> dict[str, str]:
    """Разобрать одну рамку AMI в словарь «ключ: значение»."""
    result: dict[str, str] = {}
    for line in block.replace("\r\n", "\n").split("\n"):
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        result[key.strip()] = value.strip()
    return result


def format_action(action: str, **fields: str) -> bytes:
    """Собрать действие AMI: Action, затем пары ключ-значение и пустая строка."""
    lines = [f"Action: {action}"]
    lines.extend(f"{key}: {value}" for key, value in fields.items())
    return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")
