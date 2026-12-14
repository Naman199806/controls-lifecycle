"""Local fake SMTP and HTTP servers for the sender tests (brief 204). They listen on 127.0.0.1 only: the tests drive
the real SMTP and HTTP client code against them, so no message ever leaves the machine."""
from __future__ import annotations

import email
import json
import socketserver
import threading
from email.message import Message
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs


class _SmtpHandler(socketserver.StreamRequestHandler):
    def _send(self, line: str) -> None:
        self.wfile.write((line + "\r\n").encode())

    def handle(self) -> None:
        srv: FakeSmtp = self.server.owner  # type: ignore[attr-defined]
        self._send("220 fake.smtp ready")
        rcpts: list[str] = []
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode(errors="replace").strip()
            cmd = line.upper()
            if cmd.startswith(("EHLO", "HELO")):
                self._send("250 fake.smtp")
            elif cmd.startswith("MAIL FROM"):
                if srv.reject:
                    self._send("550 mailbox unavailable")
                    continue
                self._send("250 ok")
            elif cmd.startswith("RCPT TO"):
                rcpts.append(line.split(":", 1)[1].strip().strip("<>"))
                self._send("250 ok")
            elif cmd == "DATA":
                self._send("354 end with .")
                data = []
                while True:
                    part = self.rfile.readline()
                    if part in (b".\r\n", b".\n", b""):
                        break
                    data.append(part[1:] if part.startswith(b"..") else part)
                srv.messages.append(email.message_from_bytes(b"".join(data)))
                self._send("250 queued")
            elif cmd == "RSET":
                self._send("250 ok")
            elif cmd == "QUIT":
                self._send("221 bye")
                return
            else:
                self._send("502 not implemented")


class FakeSmtp:
    def __init__(self) -> None:
        self.messages: list[Message] = []
        self.reject = False
        self._srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _SmtpHandler)
        self._srv.daemon_threads = True
        self._srv.owner = self  # type: ignore[attr-defined]
        self.port = self._srv.server_address[1]
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()


class FakeHttp:
    """Records every POST (path, json or form body, headers). ``status`` is what it answers."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[dict] = []
        owner = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                ctype = self.headers.get("Content-Type", "")
                parsed = json.loads(body) if "json" in ctype else {k: v[0] for k, v in parse_qs(body).items()}
                owner.requests.append({"path": self.path, "body": parsed, "headers": dict(self.headers)})
                self.send_response(owner.status)
                self.end_headers()

            def log_message(self, *a):  # silence
                pass

        self._srv = HTTPServer(("127.0.0.1", 0), H)
        self.port = self._srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()
