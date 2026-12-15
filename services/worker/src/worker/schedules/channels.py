"""Outbound channels: SMTP email (per tenant settings) and Microsoft Teams / Slack incoming webhooks.

Outbound only: nothing here reads a reply. Every send has a timeout; a failure raises ``SendError`` with a short
reason (never the URL or a password) and the dispatcher records it and moves on. Tests use ``MemorySink``; no
network in tests.
"""
from __future__ import annotations

import base64
import email.policy
import json
import os
import smtplib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any, Callable, Mapping, Optional, Protocol

TIMEOUT_S = 10.0
MAX_TEAMS_TEXT = 20000
MAX_SLACK_TEXT = 3500


class SendError(Exception):
    """A channel refused or could not be reached. ``str(e)`` is safe to log and show admins."""


@dataclass(frozen=True)
class OutMessage:
    channel: str
    subject: str
    text: str
    to: Optional[str] = None             # email address (email) or mobile number (sms)
    headers: tuple[tuple[str, str], ...] = ()      # extra email headers, e.g. List-Unsubscribe
    webhook_url: Optional[str] = None    # teams/slack: post here instead of the plant default (a team's own webhook)


class Sink(Protocol):
    def send(self, msg: OutMessage) -> None: ...


# ---- payloads (pure) ----------------------------------------------------------------------------------------

def teams_payload(msg: OutMessage) -> dict[str, Any]:
    """An Adaptive Card in the message envelope Teams incoming webhooks and Workflows both accept."""
    return {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None,
        "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                    "version": "1.4", "body": [
                        {"type": "TextBlock", "text": msg.subject, "weight": "Bolder", "size": "Medium", "wrap": True},
                        {"type": "TextBlock", "text": msg.text[:MAX_TEAMS_TEXT], "wrap": True,
                         "fontType": "Monospace"}]}}]}


def slack_payload(msg: OutMessage) -> dict[str, Any]:
    return {"text": f"*{msg.subject}*\n```{msg.text[:MAX_SLACK_TEXT]}```"}


_POLICY = email.policy.SMTP.clone(max_line_length=998)      # long List-Unsubscribe links stay one plain line (RFC 5322 limit)


def email_message(msg: OutMessage, sender: str) -> EmailMessage:
    m = EmailMessage(policy=_POLICY)
    m["Subject"] = msg.subject
    m["From"] = sender
    m["To"] = msg.to or ""
    for k, v in msg.headers:
        m[k] = v
    m.set_content(msg.text)
    return m


# ---- real sinks ---------------------------------------------------------------------------------------------

class SmtpSink:
    def __init__(self, config: Mapping[str, Any], *, smtp_factory: Callable[..., Any] = smtplib.SMTP,
                 env: Mapping[str, str] = os.environ):
        self.cfg = dict(config)
        self._smtp = smtp_factory
        self._env = env

    def send(self, msg: OutMessage) -> None:
        if not msg.to:
            raise SendError("no email address for this member")
        password = self._env.get(self.cfg.get("password_env") or "", "") if self.cfg.get("password_env") else ""
        try:
            with self._smtp(self.cfg["host"], int(self.cfg.get("port", 587)), timeout=TIMEOUT_S) as smtp:
                if self.cfg.get("starttls", True):
                    smtp.starttls()
                if self.cfg.get("username") and password:
                    smtp.login(self.cfg["username"], password)
                smtp.send_message(email_message(msg, self.cfg["sender"]))
        except (OSError, smtplib.SMTPException) as e:
            raise SendError(f"SMTP: {type(e).__name__}") from None


def _post_json(url: str, payload: Mapping[str, Any]) -> int:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - host allowlisted in store
        return resp.status


class WebhookSink:
    def __init__(self, channel: str, config: Mapping[str, Any], *,
                 post: Callable[[str, Mapping[str, Any]], int] = _post_json):
        self.channel = channel
        self.url = str(config.get("webhook_url") or "")
        self.team_urls = {str(t.get("team_id")): str(t.get("webhook_url") or "")
                          for t in (config.get("team_webhooks") or []) if isinstance(t, Mapping)}
        self._post = post

    def send(self, msg: OutMessage) -> None:
        from store.notifications import check_channel_config

        url = msg.webhook_url if msg.webhook_url in self.team_urls.values() else self.url   # only a saved URL is used
        try:
            check_channel_config(self.channel, {"webhook_url": url})      # re-check the host allowlist
        except Exception:  # noqa: BLE001
            raise SendError(f"{self.channel} webhook URL is not allowed") from None
        payload = teams_payload(msg) if self.channel == "teams" else slack_payload(msg)
        try:
            status = self._post(url, payload)
        except urllib.error.HTTPError as e:
            raise SendError(f"{self.channel}: HTTP {e.code}") from None
        except (OSError, ValueError) as e:
            raise SendError(f"{self.channel}: {type(e).__name__}") from None
        if not 200 <= int(status) < 300:
            raise SendError(f"{self.channel}: HTTP {status}")


def _post_form(url: str, data: Mapping[str, str], auth: tuple[str, str]) -> int:
    token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded",
                                          "Authorization": f"Basic {token}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - fixed provider host
        return resp.status


class SmsSink:
    """SMS through a provider adapter (Twilio today). Off unless an admin saved the settings and a test worked. The
    auth token is read from the environment variable the settings name; it is never stored or logged. Text carries a
    title and a link only (rendered by store.notification_rules)."""

    BASE = {"twilio": "https://api.twilio.com"}

    def __init__(self, config: Mapping[str, Any], *, post: Callable[[str, Mapping[str, str], tuple[str, str]], int] = _post_form,
                 env: Mapping[str, str] = os.environ, base_url: Optional[str] = None):
        self.cfg = dict(config)
        self._post = post
        self._env = env
        self.base_url = base_url

    def send(self, msg: OutMessage) -> None:
        if not msg.to:
            raise SendError("no mobile number for this member")
        provider = str(self.cfg.get("provider") or "twilio")
        if provider not in self.BASE:
            raise SendError(f"sms: unknown provider {provider}")
        token = self._env.get(self.cfg.get("auth_token_env") or "", "")
        if not token:
            raise SendError("sms: the auth token variable is not set on the worker")
        sid = str(self.cfg["account_sid"])
        url = f"{self.base_url or self.BASE[provider]}/2010-04-01/Accounts/{sid}/Messages.json"
        try:
            status = self._post(url, {"To": msg.to, "From": str(self.cfg["from_number"]), "Body": msg.text[:1600]},
                                (sid, token))
        except urllib.error.HTTPError as e:
            raise SendError(f"sms: HTTP {e.code}") from None
        except (OSError, ValueError) as e:
            raise SendError(f"sms: {type(e).__name__}") from None
        if not 200 <= int(status) < 300:
            raise SendError(f"sms: HTTP {status}")


def real_sink(channel: str, config: Mapping[str, Any]) -> Sink:
    if channel == "sms":
        return SmsSink(config)
    if channel == "email":
        return SmtpSink(config)
    if channel in ("teams", "slack"):
        return WebhookSink(channel, config)
    raise SendError(f"no sink for {channel}")


# ---- test sink ----------------------------------------------------------------------------------------------

@dataclass
class MemorySink:
    """Collects messages. ``fail`` makes every send raise (a webhook that is down)."""
    channel: str
    sent: list[OutMessage] = field(default_factory=list)
    fail: Optional[str] = None
    attempts: int = 0

    def send(self, msg: OutMessage) -> None:
        self.attempts += 1
        if self.fail:
            raise SendError(self.fail)
        self.sent.append(msg)


class MemorySinks:
    """A sink factory for tests: one MemorySink per channel, shared across ticks."""

    def __init__(self, fail: Optional[Mapping[str, str]] = None):
        self.by_channel = {c: MemorySink(c, fail=(fail or {}).get(c)) for c in ("email", "teams", "slack", "sms")}
        self.configs: list[tuple[str, dict]] = []

    def __call__(self, channel: str, config: Mapping[str, Any]) -> Sink:
        self.configs.append((channel, dict(config)))
        return self.by_channel[channel]


__all__ = ["MemorySink", "MemorySinks", "OutMessage", "SendError", "Sink", "SmtpSink", "WebhookSink", "email_message",
           "SmsSink", "real_sink", "slack_payload", "teams_payload"]
