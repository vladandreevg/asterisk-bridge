"""Фейковый SIP-абонент для стенда: регистрируется и автоматически отвечает.

Нужен, чтобы проверять внутренние звонки без второго телефона.
Запуск: python tools/fake_ua.py --user 101 --password 101pass --local-port 5071
"""
import argparse
import hashlib
import os
import re
import socket
import sys
import threading
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SDP = (
    "v=0\r\n"
    "o=- 1 1 IN IP4 127.0.0.1\r\n"
    "s=fake-ua\r\n"
    "c=IN IP4 127.0.0.1\r\n"
    "t=0 0\r\n"
    "m=audio 40000 RTP/AVP 0\r\n"
    "a=inactive\r\n"
)


def headers(raw) -> dict[str, str]:
    text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
    result = {}
    for line in text.split("\r\n")[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            result[key.strip().lower()] = value.strip()
    return result


class FakeUA:
    def __init__(self, server, server_port, user, password, local_ip, local_port):
        self.server = server
        self.server_port = server_port
        self.user = user
        self.password = password
        self.local_ip = local_ip
        self.local_port = local_port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((local_ip, local_port))
        self.sock.settimeout(1.0)
        self.cseq = 0
        self.registered = False
        self.running = True

    # --- регистрация ---

    def _register_message(self, cseq, auth=None):
        uri = f"sip:{self.server}"
        lines = [
            f"REGISTER {uri} SIP/2.0",
            f"Via: SIP/2.0/UDP {self.local_ip}:{self.local_port};branch=z9hG4bK{os.urandom(4).hex()}",
            "Max-Forwards: 70",
            f"To: <sip:{self.user}@{self.server}>",
            f"From: <sip:{self.user}@{self.server}>;tag=fakeua",
            f"Call-ID: fakeua-{self.user}@local",
            f"CSeq: {cseq} REGISTER",
            f"Contact: <sip:{self.user}@{self.local_ip}:{self.local_port}>",
            "Expires: 300",
        ]
        if auth:
            lines.append(auth)
        lines.append("Content-Length: 0")
        return ("\r\n".join(lines) + "\r\n\r\n").encode()

    def register(self) -> bool:
        self.cseq += 1
        self.sock.sendto(self._register_message(self.cseq), (self.server, self.server_port))
        response, _ = self._recv()
        if response is None:
            print("register: нет ответа", flush=True)
            return False
        status = response.split("\r\n", 1)[0]
        if "200" in status:
            self.registered = True
            print(f"register: {status}", flush=True)
            return True
        match = re.search(r'realm="([^"]+)".*nonce="([^"]+)"', response)
        if not match:
            print(f"register: {status}", flush=True)
            return False
        realm, nonce = match.group(1), match.group(2)
        cnonce, nc = os.urandom(4).hex(), "00000001"
        uri = f"sip:{self.server}"
        ha1 = hashlib.md5(f"{self.user}:{realm}:{self.password}".encode()).hexdigest()
        ha2 = hashlib.md5(f"REGISTER:{uri}".encode()).hexdigest()
        digest = hashlib.md5(
            f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}".encode()
        ).hexdigest()
        auth = (
            f'Authorization: Digest username="{self.user}", realm="{realm}", '
            f'nonce="{nonce}", uri="{uri}", response="{digest}", algorithm=MD5, '
            f'qop=auth, nc={nc}, cnonce="{cnonce}"'
        )
        self.cseq += 1
        self.sock.sendto(self._register_message(self.cseq, auth), (self.server, self.server_port))
        response, _ = self._recv()
        if response and "200" in response.split("\r\n", 1)[0]:
            self.registered = True
            print(f"register: {response.split(chr(13))[0]}", flush=True)
            return True
        print(f"register: не удалось ({response.split(chr(13))[0] if response else 'нет ответа'})", flush=True)
        return False

    def _recv(self):
        try:
            data, addr = self.sock.recvfrom(65535)
        except TimeoutError:
            return None, None
        return data.decode("utf-8", "replace"), addr

    # --- вызовы ---

    def _reply(self, request_headers, addr, code, reason, body=""):
        lines = [f"SIP/2.0 {code} {reason}"]
        for name in ("via", "from", "call-id", "cseq"):
            if name in request_headers:
                lines.append(f"{name.title() if name != 'call-id' else 'Call-ID'}: {request_headers[name]}")
        to = request_headers.get("to", "")
        if ";tag=" not in to:
            to = f"{to};tag=fakeua"  # тег должен быть один на диалог
        lines.append(f"To: {to}")
        lines.append(f"Contact: <sip:{self.user}@{self.local_ip}:{self.local_port}>")
        if body:
            lines.append("Content-Type: application/sdp")
        lines.append(f"Content-Length: {len(body.encode())}")
        message = ("\r\n".join(lines) + "\r\n\r\n" + body).encode()
        self.sock.sendto(message, addr)

    def run(self) -> None:
        threading.Thread(target=self._keepalive, daemon=True).start()
        print(f"fake-ua: слушаю {self.local_ip}:{self.local_port}, регистрирую {self.user}", flush=True)
        while self.running:
            data, addr = self._recv()
            if not data:
                continue
            first = data.split("\r\n", 1)[0]
            print(f"пакет от {addr}: {first}", flush=True)
            hdrs = headers(data)
            if first.startswith("INVITE"):
                print(f"invite от {addr}: {hdrs.get('from', '')}", flush=True)
                self._reply(hdrs, addr, 180, "Ringing")
                self._reply(hdrs, addr, 200, "OK", SDP)
            elif first.startswith("ACK"):
                pass
            elif first.startswith(("BYE", "OPTIONS", "CANCEL")):
                self._reply(hdrs, addr, 200, "OK")

    def _keepalive(self) -> None:
        while self.running:
            time.sleep(120)
            try:
                self.register()
            except OSError as exc:
                print(f"register: {exc}", flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Фейковый SIP-абонент")
    parser.add_argument("--server", default="127.0.0.1")
    parser.add_argument("--server-port", type=int, default=5060)
    parser.add_argument("--user", default="101")
    parser.add_argument("--password", default="101pass")
    parser.add_argument("--local-ip", default="127.0.0.1")
    parser.add_argument("--local-port", type=int, default=5071)
    args = parser.parse_args(argv)
    ua = FakeUA(args.server, args.server_port, args.user, args.password,
                args.local_ip, args.local_port)
    if not ua.register():
        return 2
    try:
        ua.run()
    except KeyboardInterrupt:
        ua.running = False
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
