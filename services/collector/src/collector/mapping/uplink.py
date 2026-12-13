"""The collector's only outbound channel for live connections: HTTPS to our cloud API, never to the plant.

    GET  /connections/{id}/collector/map        the signal map a person confirmed in the wizard
    POST /connections/{id}/collector/browse     connection test result + what could be browsed
    POST /connections/{id}/collector/signals    raw values, oldest first, at most 5000 per call
    POST /connections/{id}/collector/health     up / down, buffered count, the collector's clock (drift check)

The API key goes in X-API-Key (ingest:write) and is never logged. Failures back off (base, 2x ... 15 min);
permanent rejects (400/404/413/422) drop the batch and count it so one bad value cannot block the rest.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence

import httpx

from collector.mapping.buffer import SignalBuffer
from collector.outbox import backoff_seconds
from collector.sources.base import Node

log = logging.getLogger("collector.connection")

MAX_BATCH = 5_000
MAX_BATCHES_PER_FLUSH = 50
PERMANENT = {400, 404, 413, 422}


@dataclass(frozen=True)
class SignalMap:
    status: str
    items: list[dict[str, Any]] = field(default_factory=list)

    @property
    def addresses(self) -> list[str]:
        return sorted({str(i["address"]) for i in self.items})


@dataclass(frozen=True)
class FlushResult:
    sent: int = 0
    dropped: int = 0
    error: Optional[str] = None
    skipped: bool = False


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Uplink:
    def __init__(self, http: httpx.Client, connection_id: str, *, backoff_base: float = 5.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._http = http
        self.connection_id = connection_id
        self.backoff_base = backoff_base
        self._clock = clock
        self._attempts = 0
        self._next = 0.0

    def _path(self, what: str) -> str:
        return f"/connections/{self.connection_id}/collector/{what}"

    def fetch_map(self) -> SignalMap:
        r = self._http.get(self._path("map"))
        r.raise_for_status()
        doc = r.json()
        return SignalMap(status=str(doc.get("status") or ""), items=list(doc.get("items") or []))

    def send_browse(self, nodes: Sequence[Node], *, ok: bool, error: Optional[str] = None) -> None:
        body = {"ok": ok, "error": error, "items": [{"address": n.address, "name": n.name} for n in nodes]}
        self._http.post(self._path("browse"), json=body).raise_for_status()

    def send_health(self, status: str, *, buffered: int, error: Optional[str] = None) -> None:
        body = {"status": status, "buffered": buffered, "error": error, "sent_at": _now_iso()}
        try:
            self._http.post(self._path("health"), json=body).raise_for_status()
        except httpx.HTTPError:
            log.warning("connection health report failed", extra={"connection_id": self.connection_id})

    def flush(self, buffer: SignalBuffer) -> FlushResult:
        """Send buffered values in batches until empty, a failure, or MAX_BATCHES_PER_FLUSH."""
        if self._clock() < self._next:
            return FlushResult(skipped=True)
        sent = dropped = 0
        for _ in range(MAX_BATCHES_PER_FLUSH):
            ids, items = buffer.batch(MAX_BATCH)
            if not items:
                break
            clean = [i for i in items if not (isinstance(i["value"], float) and not math.isfinite(i["value"]))]
            if len(clean) != len(items):                         # left in the buffer by an older version: NaN is not JSON
                keep = {id(i) for i in clean}
                buffer.delete([n for n, i in zip(ids, items) if id(i) not in keep])
                dropped += len(items) - len(clean)
                ids, items = [n for n, i in zip(ids, items) if id(i) in keep], clean
                if not items:
                    continue
            try:
                r = self._http.post(self._path("signals"), json={"items": items, "sent_at": _now_iso()})
            except httpx.HTTPError as e:
                return self._fail(sent, dropped, f"{type(e).__name__}")
            if r.status_code in PERMANENT:
                buffer.delete(ids)
                dropped += len(ids)
                log.warning("connection batch rejected", extra={"status": r.status_code, "count": len(ids)})
                continue
            if r.status_code >= 300:
                return self._fail(sent, dropped, f"HTTP {r.status_code}")
            buffer.delete(ids)
            sent += len(ids)
        self._attempts = 0
        self._next = 0.0
        return FlushResult(sent=sent, dropped=dropped)

    def _fail(self, sent: int, dropped: int, error: str) -> FlushResult:
        self._attempts += 1
        wait = backoff_seconds(self._attempts, base=self.backoff_base)
        self._next = self._clock() + wait
        log.warning("connection upload failed; values kept", extra={"error": error, "retry_in_s": wait})
        return FlushResult(sent=sent, dropped=dropped, error=error)


__all__ = ["FlushResult", "SignalMap", "Uplink"]
