"""Проверка, кто отвечает на SIP OPTIONS: Asterisk, MicroSIP или никто.

Запуск: python tools/sip_probe.py 127.0.0.1 5060
"""
import argparse
import socket
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def probe(target: str, port: int, timeout: float) -> int:
    lines = [
        f"OPTIONS sip:{target} SIP/2.0",
        f"Via: SIP/2.0/UDP 127.0.0.1:{port + 39};branch=z9hG4bKprobe",
        "Max-Forwards: 70",
        f"To: <sip:{target}>",
        "From: <sip:probe@local>;tag=1",
        "Call-ID: probe@local",
        "CSeq: 1 OPTIONS",
        "Contact: <sip:probe@127.0.0.1:5099>",
        "Content-Length: 0",
    ]
    payload = ("\r\n".join(lines) + "\r\n\r\n").encode()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    sock.bind(("0.0.0.0", port + 39))  # не 127.0.0.1: иначе EINVAL при отправке в другой хост
    sock.sendto(payload, (target, port))
    try:
        data, addr = sock.recvfrom(4096)
    except TimeoutError:
        print("ответа нет: порт никто не слушает или пакеты теряются")
        return 1

    text = data.decode(errors="replace")
    header_lines = text.split("\r\n")
    status = header_lines[0]
    ua = _header(header_lines, "user-agent")
    server = _header(header_lines, "server")
    print(f"ответил {addr[0]}:{addr[1]}: {status}")
    if ua:
        print(f"User-Agent: {ua}")
    if server:
        print(f"Server: {server}")
    if not ua and not server:
        print("(сервер не назвался — вероятно, Asterisk без User-Agent)")
    return 0


def _header(lines: list[str], name: str) -> str:
    prefix = name + ":"
    for line in lines:
        if line.lower().startswith(prefix):
            return line.split(":", 1)[1].strip()
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SIP OPTIONS-проба")
    parser.add_argument("host", nargs="?", default="127.0.0.1")
    parser.add_argument("port", nargs="?", type=int, default=5060)
    parser.add_argument("--timeout", type=float, default=2.5)
    args = parser.parse_args(argv)
    return probe(args.host, args.port, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))