"""Alert hook for the synthetic checker (brief 279): an e-mail stub, no paid service.

``StubEmailHook`` prints the message and appends it to a file, so the wiring is testable and nothing is sent.
``SmtpEmailHook`` uses the standard library and any SMTP relay the team already has (set SYNTHETIC_SMTP_HOST);
swap it in ``from_env`` when the team picks one. Messages hold check names and fixed detail text only: never a
response body, a token or a person's name.
"""
from __future__ import annotations

import json
import os
import smtplib
import sys
import time
from email.message import EmailMessage
from typing import Optional, Protocol


class EmailHook(Protocol):
    def send(self, subject: str, body: str) -> None: ...


class StubEmailHook:
    def __init__(self, path: Optional[str] = None, out=None):
        self.path, self.out, self.sent = path, out or sys.stdout, []

    def send(self, subject: str, body: str) -> None:
        self.sent.append((subject, body))
        print(f"[alert stub] {subject}\n{body}", file=self.out)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": time.time(), "subject": subject, "body": body}) + "\n")


class SmtpEmailHook:
    def __init__(self, host: str, to: str, sender: str, port: int = 587, user: str = "", password: str = ""):
        self.host, self.to, self.sender, self.port, self.user, self.password = host, to, sender, port, user, password

    def send(self, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, self.sender, self.to
        msg.set_content(body)
        with smtplib.SMTP(self.host, self.port, timeout=15) as s:
            s.starttls()
            if self.user:
                s.login(self.user, self.password)
            s.send_message(msg)


def from_env(env: Optional[dict] = None) -> EmailHook:
    env = os.environ if env is None else env
    if env.get("SYNTHETIC_SMTP_HOST") and env.get("SYNTHETIC_ALERT_TO"):
        return SmtpEmailHook(env["SYNTHETIC_SMTP_HOST"], env["SYNTHETIC_ALERT_TO"],
                             env.get("SYNTHETIC_ALERT_FROM", "synthetic@localhost"), int(env.get("SYNTHETIC_SMTP_PORT", "587")),
                             env.get("SYNTHETIC_SMTP_USER", ""), env.get("SYNTHETIC_SMTP_PASSWORD", ""))
    return StubEmailHook(env.get("SYNTHETIC_ALERT_LOG"))
