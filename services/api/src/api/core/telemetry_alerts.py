"""Ops alert delivery (brief 291): a pluggable sink and one notification per cause.

Sinks: ``LogSink`` (always on: a JSON log line the log shipper can page from) and ``WebhookSink`` (any chat or paging
tool that accepts a JSON POST). Credentials come from the environment only, never from code or the database:

    OPS_ALERT_WEBHOOK_URL     where to POST; unset = no webhook
    OPS_ALERT_WEBHOOK_TOKEN   sent as ``Authorization: Bearer <token>`` when set
    OPS_ALERT_REPEAT_MIN      re-notify a cause that keeps firing after this many minutes (default 60, 0 = never)

A cause notifies once when it starts, again every REPEAT minutes while it lasts, and once when it clears. A sink that
fails is logged and skipped: it can never break the API or stop the other sinks (external calls are wrapped).
Nothing in a payload is a secret, a customer file or a person's name: tenant id, site name, rule, one sentence.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import Any, Mapping, Optional, Protocol

from .telemetry_rules import Alert

log = logging.getLogger("api.ops.alert")


class Sink(Protocol):
    name: str

    def send(self, event: dict) -> None: ...


class LogSink:
    name = "log"

    def send(self, event: dict) -> None:
        level = logging.ERROR if event["state"] == "firing" and event["severity"] == "page" else logging.WARNING
        log.log(level, "ops alert", extra={"event": "ops_alert", **{k: v for k, v in event.items() if k != "message"},
                                           "alert_message": event["message"]})


class WebhookSink:
    name = "webhook"

    def __init__(self, url: str, token: Optional[str] = None, *, timeout: float = 5.0, client: Any = None) -> None:
        self.url, self.token, self.timeout, self._client = url, token, timeout, client

    def send(self, event: dict) -> None:
        import httpx

        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        client = self._client or httpx
        r = client.post(self.url, json=event, headers=headers, timeout=self.timeout)
        r.raise_for_status()


def sinks_from_env(env: Optional[Mapping[str, str]] = None) -> list[Sink]:
    env = os.environ if env is None else env
    sinks: list[Sink] = [LogSink()]
    url = (env.get("OPS_ALERT_WEBHOOK_URL") or "").strip()
    if url:
        sinks.append(WebhookSink(url, (env.get("OPS_ALERT_WEBHOOK_TOKEN") or "").strip() or None))
    return sinks


def repeat_after(env: Optional[Mapping[str, str]] = None) -> Optional[timedelta]:
    env = os.environ if env is None else env
    try:
        minutes = float(env.get("OPS_ALERT_REPEAT_MIN", "60"))
    except ValueError:
        minutes = 60.0
    return timedelta(minutes=minutes) if minutes > 0 else None


def _event(alert: Alert, state: str, at: datetime) -> dict:
    return {"state": state, "kind": alert.kind, "severity": alert.severity, "message": alert.message,
            "tenant_id": alert.tenant_id, "site": alert.site, "key": alert.key, "at": at.isoformat()}


class AlertManager:
    """Remembers which causes are firing so each one notifies once, not on every evaluation."""

    def __init__(self, sinks: list[Sink], repeat: Optional[timedelta] = timedelta(hours=1)) -> None:
        self.sinks = sinks
        self.repeat = repeat
        self._active: dict[str, tuple[Alert, datetime]] = {}     # key -> (alert, last notified)
        self.deliveries: list[dict] = []                          # the last 100 events, newest last (the ops page reads them)

    def update(self, current: list[Alert], now: datetime) -> list[dict]:
        """Compare with the last evaluation and notify. Returns the events sent."""
        events: list[dict] = []
        keys = {a.key for a in current}
        for a in current:
            seen = self._active.get(a.key)
            if seen is None or (self.repeat is not None and now - seen[1] >= self.repeat):
                events.append(_event(a, "firing", now))
                self._active[a.key] = (a, now)
            else:
                self._active[a.key] = (a, seen[1])
        for key in [k for k in self._active if k not in keys]:
            events.append(_event(self._active.pop(key)[0], "resolved", now))
        for e in events:
            self._deliver(e)
        return events

    def send_once(self, alert: Alert, state: str, at: datetime) -> None:
        """One notice the caller keeps track of itself (brief 367: the plant PC's problems live in the database, so a
        restart of the API cannot send them again)."""
        self._deliver(_event(alert, state, at))

    def _deliver(self, event: dict) -> None:
        self.deliveries = [*self.deliveries[-99:], event]
        for sink in self.sinks:
            try:
                sink.send(event)
            except Exception as e:                     # a broken sink must never break the others
                log.warning("ops alert sink failed", extra={"sink": sink.name, "error": type(e).__name__})

    def active(self) -> list[Alert]:
        return [a for a, _ in self._active.values()]
