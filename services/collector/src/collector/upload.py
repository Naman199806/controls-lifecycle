"""Live data upload: a disk buffer (SQLite) and a batch uploader for /collector/samples and /collector/events.

Used by the OPC UA collector (brief 85) and the MQTT collector (brief 86). Values read from the plant go
to the buffer first, so an API or network outage loses nothing; `LiveUploader.flush` sends them in
batches of at most 5000 per machine, machine states first, and deletes a batch only once the API
accepted it. Failures back off (5 s, 10 s, 20 s ... 15 min). Permanent rejects (400/404/413/422: for
example a machine_id the API does not know) are dropped and counted, so one bad mapping cannot block
the rest. The same rule as the live connections' buffer (brief 362): the limit is disk space (`collector/space.py`), past
it the oldest samples are dropped, counted, and marked; machine states are never dropped. The mark reaches the server as
the tag `collector_dropped_values` of the machine: the number dropped at the first time of the stretch, 0 at its last.
(These commands do not know which tags are analog values, so nothing is thinned here.)

Outbound HTTPS only; the collector opens no port. The API key is sent as X-API-Key and never logged.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional
from uuid import UUID

import httpx

from collector import __version__, space, tls
from collector.outbox import backoff_seconds

log = logging.getLogger("collector.upload")

MAX_BATCH = 5_000                  # the API's cap per call
MAX_BATCHES_PER_FLUSH = 100
PERMANENT_STATUSES = {400, 404, 413, 422}
SOURCES = ("opcua", "mqtt")
DROPPED_TAG = "collector_dropped_values"
CHECK_SPACE_EVERY = 1_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL, machine_id TEXT NOT NULL, tag TEXT NOT NULL, ts TEXT NOT NULL,
    value REAL NOT NULL, unit TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL, machine_id TEXT NOT NULL, state TEXT NOT NULL, ts TEXT NOT NULL,
    reason_code TEXT, reason_text TEXT
);
CREATE TABLE IF NOT EXISTS stats (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS dropped_run (source TEXT NOT NULL, machine_id TEXT NOT NULL, start TEXT NOT NULL,
    stop TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (source, machine_id));
"""


class Batch(NamedTuple):
    key: tuple[str, str]           # (source, machine_id)
    items: list[dict[str, Any]]
    ids: list[int]


class LiveBuffer:
    """Thread-safe SQLite buffer. Written from the OPC UA loop, drained by the uploader thread."""

    def __init__(self, path: Path | str, *, max_rows: Optional[int] = None, max_bytes: int = space.MAX_BYTES,
                 floor_bytes: int = space.FLOOR_BYTES, min_bytes: int = space.MIN_BYTES) -> None:
        self.path = None if str(path) == ":memory:" else Path(path)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_rows = max_rows
        self.max_bytes, self.floor_bytes, self.min_bytes = max_bytes, floor_bytes, min_bytes
        self._unchecked = 0
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self._n_samples = self.db.execute("SELECT COUNT(*) FROM samples").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self.db.close()

    def _bump(self, name: str, n: int) -> None:
        if n:
            self.db.execute("INSERT INTO stats(name, value) VALUES (?, ?) "
                            "ON CONFLICT(name) DO UPDATE SET value = value + excluded.value", (name, n))

    def add_sample(self, source: str, machine_id: UUID | str, tag: str, ts: datetime, value: float,
                   unit: Optional[str] = None) -> None:
        with self._lock:
            self.db.execute("INSERT INTO samples(source, machine_id, tag, ts, value, unit) VALUES (?, ?, ?, ?, ?, ?)",
                            (source, str(machine_id), tag, ts.isoformat(), float(value), unit))
            self._n_samples += 1
            if self.max_rows is not None and self._n_samples > self.max_rows:
                self._drop(self._n_samples - self.max_rows)
            self._unchecked += 1
            if self._unchecked >= CHECK_SPACE_EVERY:
                self._unchecked = 0
                self._keep_within_disk()
            self.db.commit()

    def _keep_within_disk(self) -> None:
        if self.path is None:
            return
        used = space.live_bytes(self.db)
        room = space.allowance(used, space.free_disk(self.path.parent), max_bytes=self.max_bytes,
                               floor_bytes=self.floor_bytes, min_bytes=self.min_bytes)
        if used > room and self._n_samples:
            share = (used - int(room * 0.95)) / used
            self._drop(min(self._n_samples, int(self._n_samples * share) + 1))

    def _drop(self, over: int) -> None:
        """The oldest `over` samples, marked per machine in the same transaction."""
        oldest = "SELECT id FROM samples ORDER BY id LIMIT ?"
        for source, machine_id, start, stop, n in self.db.execute(
                f"SELECT source, machine_id, MIN(ts), MAX(ts), COUNT(*) FROM samples WHERE id IN ({oldest}) "
                "GROUP BY source, machine_id", (over,)).fetchall():
            self.db.execute(
                "INSERT INTO dropped_run VALUES (?, ?, ?, ?, ?) ON CONFLICT(source, machine_id) DO UPDATE SET "
                "start = min(start, excluded.start), stop = max(stop, excluded.stop), n = n + excluded.n",
                (source, machine_id, start, stop, n))
        self.db.execute(f"DELETE FROM samples WHERE id IN ({oldest})", (over,))
        self._n_samples -= over
        self._bump("dropped", over)

    def dropped_runs(self) -> list[tuple[str, str, str, str, int]]:
        with self._lock:
            return self.db.execute("SELECT source, machine_id, start, stop, n FROM dropped_run").fetchall()

    def dropped_sent(self, run: tuple[str, str, str, str, int]) -> None:
        with self._lock:                        # one that grew meanwhile stays and is sent again
            self.db.execute("DELETE FROM dropped_run WHERE source = ? AND machine_id = ? AND start = ? AND stop = ? "
                            "AND n = ?", run)
            self.db.commit()

    def add_event(self, source: str, machine_id: UUID | str, state: str, ts: datetime,
                  reason_code: Optional[str] = None, reason_text: Optional[str] = None) -> None:
        with self._lock:
            self.db.execute("INSERT INTO events(source, machine_id, state, ts, reason_code, reason_text) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (source, str(machine_id), state, ts.isoformat(), reason_code, reason_text))
            self.db.commit()

    def pending(self) -> dict[str, int]:
        with self._lock:
            return {"samples": self.db.execute("SELECT COUNT(*) FROM samples").fetchone()[0],
                    "events": self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]}

    def stats(self) -> dict[str, int]:
        with self._lock:
            got = dict(self.db.execute("SELECT name, value FROM stats").fetchall())
        return {"dropped": got.get("dropped", 0), "rejected": got.get("rejected", 0), **got}

    def _next(self, table: str, limit: int) -> list[Batch]:
        with self._lock:
            first = self.db.execute(f"SELECT source, machine_id FROM {table} ORDER BY id LIMIT 1").fetchone()
            if first is None:
                return []
            rows = self.db.execute(f"SELECT * FROM {table} WHERE source = ? AND machine_id = ? ORDER BY id LIMIT ?",
                                   (first[0], first[1], limit)).fetchall()
            cols = [d[0] for d in self.db.execute(f"SELECT * FROM {table} LIMIT 0").description]
        items, ids = [], []
        for r in rows:
            d = dict(zip(cols, r))
            ids.append(d["id"])
            if table == "samples":
                items.append({"tag": d["tag"], "ts": d["ts"], "value": d["value"], "unit": d["unit"]})
            else:
                items.append({"kind": "state", "state": d["state"], "ts": d["ts"],
                              "reason_code": d["reason_code"], "reason_text": d["reason_text"]})
        return [Batch(key=(first[0], first[1]), items=items, ids=ids)]

    def next_samples(self, limit: int = MAX_BATCH) -> list[Batch]:
        """The oldest batch of samples for one (source, machine), up to `limit`."""
        return self._next("samples", limit)

    def next_events(self, limit: int = MAX_BATCH) -> list[Batch]:
        return self._next("events", limit)

    def remove(self, table: str, ids: list[int], *, rejected: bool = False) -> None:
        if table not in ("samples", "events"):
            raise ValueError(table)
        with self._lock:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                self.db.execute(f"DELETE FROM {table} WHERE id IN ({','.join('?' * len(chunk))})", chunk)
            if table == "samples":
                self._n_samples -= len(ids)
            if rejected:
                self._bump("rejected", len(ids))
            self.db.commit()


@dataclass(frozen=True)
class FlushResult:
    sent_samples: int = 0
    sent_events: int = 0
    rejected_samples: int = 0
    rejected_events: int = 0
    error: Optional[str] = None
    retry_at: Optional[float] = None
    skipped: bool = False


class _Retry(Exception):
    pass


class _Rejected(Exception):
    pass


def http_client(api_url: str, api_key: str, *, proxy: Optional[str] = None, timeout: float = 30.0,
                transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """The HTTP client the uploader posts with (outbound only)."""
    return httpx.Client(base_url=api_url, proxy=proxy, timeout=timeout, transport=transport, verify=tls.context(),
                        headers={"X-API-Key": api_key,
                                 "User-Agent": f"controls-lifecycle-collector/{__version__}"})


class LiveUploader:
    def __init__(self, http: httpx.Client, buffer: LiveBuffer, *, batch_size: int = MAX_BATCH,
                 backoff: Callable[[int], float] = backoff_seconds) -> None:
        self.http = http
        self.buffer = buffer
        self.batch_size = max(1, min(batch_size, MAX_BATCH))
        self.backoff = backoff
        self.attempts = 0
        self.next_attempt_at = 0.0

    def _post(self, path: str, body: dict) -> None:
        try:
            r = self.http.post(path, json=body)
        except httpx.HTTPError as e:
            raise _Retry(f"API unreachable: {type(e).__name__}") from e
        if 200 <= r.status_code < 300:
            return
        code = None
        try:
            code = (r.json().get("error") or {}).get("code")
        except Exception:
            pass
        msg = f"API returned HTTP {r.status_code}" + (f" ({code})" if code else "")
        if r.status_code in PERMANENT_STATUSES:
            raise _Rejected(msg)
        raise _Retry(msg)          # 401/403 included: an admin fixes the key, data must not be lost meanwhile

    def flush(self, now: Optional[float] = None) -> FlushResult:
        """Send what is buffered (states first). Returns what happened; never raises on API errors."""
        now = time.time() if now is None else now
        if now < self.next_attempt_at:
            return FlushResult(skipped=True, retry_at=self.next_attempt_at)
        sent = {"events": 0, "samples": 0}
        rejected = {"events": 0, "samples": 0}
        try:
            for run in self.buffer.dropped_runs():          # first: the server hears what it will not get
                source, machine_id, start, stop, n = run
                marks = [{"tag": DROPPED_TAG, "ts": start, "value": float(n), "unit": None},
                         {"tag": DROPPED_TAG, "ts": stop, "value": 0.0, "unit": None}]
                try:
                    self._post("/collector/samples", {"source": source, "machine_id": machine_id,
                                                      "samples": marks[:1] if stop == start else marks})
                except _Rejected as e:                      # an unknown machine: its values are refused too
                    log.warning("drop mark rejected", extra={"machine_id": machine_id, "reason": str(e)})
                self.buffer.dropped_sent(run)
            for table, path, field_name in (("events", "/collector/events", "events"),
                                            ("samples", "/collector/samples", "samples")):
                for _ in range(MAX_BATCHES_PER_FLUSH):
                    take = self.buffer.next_events if table == "events" else self.buffer.next_samples
                    batches = take(self.batch_size)
                    if not batches:
                        break
                    b = batches[0]
                    body = {"source": b.key[0], "machine_id": b.key[1], field_name: b.items}
                    try:
                        self._post(path, body)
                    except _Rejected as e:
                        log.warning("live upload rejected", extra={"table": table, "machine_id": b.key[1],
                                                                   "count": len(b.ids), "reason": str(e)})
                        self.buffer.remove(table, b.ids, rejected=True)
                        rejected[table] += len(b.ids)
                        continue
                    self.buffer.remove(table, b.ids)
                    sent[table] += len(b.ids)
        except _Retry as e:
            self.attempts += 1
            self.next_attempt_at = now + self.backoff(self.attempts)
            log.info("live upload deferred", extra={"reason": str(e), "attempts": self.attempts})
            return FlushResult(sent_samples=sent["samples"], sent_events=sent["events"],
                               rejected_samples=rejected["samples"], rejected_events=rejected["events"],
                               error=str(e), retry_at=self.next_attempt_at)
        self.attempts = 0
        self.next_attempt_at = 0.0
        return FlushResult(sent_samples=sent["samples"], sent_events=sent["events"],
                           rejected_samples=rejected["samples"], rejected_events=rejected["events"])


__all__ = ["Batch", "FlushResult", "LiveBuffer", "LiveUploader", "MAX_BATCH", "http_client"]
