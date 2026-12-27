"""Backfill: pull a chosen date range of mapped tags from a historian, in pages, resumable, rate-limited.

History goes through the SAME edge buffer as live values (brief 283), so it is sent oldest-first in frozen batches with an
idempotent batch id, flagged `late` by the uplink, and stored by the API per (connection, address, ts) in the same partitions
as live data (brief 293). The ingest guards (brief 292) apply twice: here the collector's `Normaliser` drops a reading at or
before the newest one kept for its tag (out of order, or the same reading twice); on the API the rules' ingest guards run as
for any other value. Bad-quality and non-finite values are skipped, never turned into numbers: a gap stays unknown.

Time order. The range is read in windows (a day by default) and every tag for a window before the next window, so each batch the
API receives carries all the mapped roles for the same stretch of time, oldest first (the API rebuilds stops from the first value of
a batch, so this keeps each rebuild short and correct). Resumable. A small JSON file in the collector's state folder keeps, per tag, the newest time already handed to the buffer. A run
that stops (a restart, the request budget, a full buffer) continues from there. The only window for a repeat is the page that was
in flight at a crash; the API stores each (address, ts) once, so that page is harmless. Rate: at most `requests_per_second`
calls to the historian, so a production historian is never hammered. Read-only: this module only reads through a `HistoryReader`.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional, Sequence

from collector.normalize import Normaliser, TagNorm
from collector.sources.base import utc
from collector.sources.historian.reader import HistoryReader

if TYPE_CHECKING:                          # collector.mapping imports collector.sources, so this stays a type-only import
    from collector.mapping.buffer import SignalBuffer

log = logging.getLogger("collector.historian")

DEFAULT_PAGE = 1000
DEFAULT_RATE = 5.0                       # requests per second
MAX_RANGE = timedelta(days=366 * 2)
ONE_US = timedelta(microseconds=1)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
DEFAULT_WINDOW = timedelta(days=1)


class BackfillError(ValueError):
    pass


@dataclass(frozen=True)
class BackfillResult:
    status: str                          # done | paused (request budget, stop, or the buffer is full) | failed
    pages: int = 0
    read: int = 0
    added: int = 0
    skipped_bad: int = 0
    dropped_by_guards: dict[str, int] = field(default_factory=dict)
    tags_done: int = 0
    tags_total: int = 0
    error: Optional[str] = None


class BackfillState:
    """Per-job progress on the collector's own disk. Saved atomically, so a crash never leaves half a file.

    Per tag: `cursor` is the newest time already handed to the buffer; `through` is the end of the last window the tag was read
    to the end of."""

    def __init__(self, path: Path | str, job: str) -> None:
        self.path = Path(path)
        self.job = job
        self._tags: dict[str, dict[str, Any]] = {}
        if self.path.is_file():
            try:
                doc = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = {}
            if isinstance(doc, dict) and doc.get("job") == job and isinstance(doc.get("tags"), dict):
                self._tags = doc["tags"]

    def cursor(self, address: str) -> Optional[datetime]:
        c = self._tags.get(address, {}).get("cursor")
        return utc(c) if c else None

    def through(self, address: str) -> Optional[datetime]:
        c = self._tags.get(address, {}).get("through")
        return utc(c) if c else None

    def advance(self, address: str, cursor: datetime) -> None:
        self._tags.setdefault(address, {})["cursor"] = cursor.isoformat()
        self._save()

    def window_done(self, address: str, end: datetime) -> None:
        self._tags.setdefault(address, {})["through"] = end.isoformat()
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps({"job": self.job, "tags": self._tags}, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)

    def clear(self) -> None:
        self._tags = {}
        self.path.unlink(missing_ok=True)


def job_id(connection_id: str, start: datetime, end: datetime, addresses: Sequence[str]) -> str:
    text = "|".join([connection_id, start.isoformat(), end.isoformat(), *sorted(addresses)])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class Backfill:
    def __init__(self, reader: HistoryReader, buffer: "SignalBuffer", state_file: Path | str, *, connection_id: str = "",
                 page_size: int = DEFAULT_PAGE, requests_per_second: float = DEFAULT_RATE, window: timedelta = DEFAULT_WINDOW, high_water: Optional[int] = None,
                 drain: Optional[Callable[[], Any]] = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        if not 1 <= page_size <= 100_000:
            raise BackfillError("page_size must be 1 to 100000")
        if not 0 < requests_per_second <= 1000:
            raise BackfillError("requests_per_second must be above 0 and at most 1000")
        self.reader = reader
        self.buffer = buffer
        self.state_file = Path(state_file)
        self.connection_id = connection_id
        self.page_size = page_size
        if not timedelta(minutes=1) <= window <= timedelta(days=31):
            raise BackfillError("window must be 1 minute to 31 days")
        self.window = window
        self.min_gap_s = 1.0 / requests_per_second
        # Live values must never be evicted by history: pause at half the disk cap (the uplink drains it, then we go on).
        self.high_water = high_water if high_water is not None else max(1, (buffer.max_rows or 2_000_000) // 2)
        self.drain = drain
        self._clock, self._sleep = clock, sleep
        self._last_request: Optional[float] = None
        self.requests = 0

    def _throttle(self) -> None:
        if self._last_request is not None:
            wait = self.min_gap_s - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _room(self) -> bool:
        if self.buffer.count() + self.page_size <= self.high_water:
            return True
        if self.drain is not None:
            self.drain()
        return self.buffer.count() + self.page_size <= self.high_water

    def run(self, addresses: Sequence[str], start: datetime, end: datetime, *, max_pages: Optional[int] = None,
            should_stop: Callable[[], bool] = lambda: False) -> BackfillResult:
        start, end = utc(start), utc(end)
        if start is None or end is None or end <= start:
            raise BackfillError("the range needs a start before its end")
        if end - start > MAX_RANGE:
            raise BackfillError("a backfill range is at most two years; run it in parts")
        addrs = list(dict.fromkeys(addresses))
        state = BackfillState(self.state_file, job_id(self.connection_id, start, end, addrs))
        guard = Normaliser({a: TagNorm(address=a) for a in addrs})
        pages = read = added = bad = 0
        w0 = start
        while w0 < end:
            w1 = min(w0 + self.window, end)
            for address in addrs:
                if (state.through(address) or start) >= w1:
                    continue
                while True:
                    if should_stop() or (max_pages is not None and pages >= max_pages) or not self._room():
                        return self._result("paused", pages, read, added, bad, guard, state, addrs, end)
                    cursor = state.cursor(address)
                    nxt = max(state.through(address) or start, w0 if cursor is None else cursor + ONE_US)
                    if nxt >= w1:
                        state.window_done(address, w1)
                        break
                    self._throttle()
                    try:
                        got = self.reader.read_page(address, nxt, w1, self.page_size)
                    except Exception as e:                         # the historian is unreachable or refused: stop, keep progress
                        log.warning("historian page failed", extra={"kind": self.reader.kind}, exc_info=True)
                        return self._result("failed", pages, read, added, bad, guard, state, addrs, end,
                                            f"{type(e).__name__}: {e}")
                    self.requests += 1
                    pages += 1
                    got = [v for v in got if nxt <= v.ts < w1]
                    read += len(got)
                    keep = []
                    for v in got:
                        if not v.good or (isinstance(v.value, float) and not math.isfinite(v.value)) or v.value is None:
                            bad += 1
                        elif guard.feed(v.address, v.ts, v.value) is not None:
                            keep.append(v)
                    added += self.buffer.add(keep, ts_source="source")
                    if got:
                        state.advance(address, max(v.ts for v in got))
                    if len(got) < self.page_size:                   # a short page is the end of this window
                        state.window_done(address, w1)
                        break
            w0 = w1
        return self._result("done", pages, read, added, bad, guard, state, addrs, end)

    @staticmethod
    def _result(status: str, pages: int, read: int, added: int, bad: int, guard: Normaliser, state: BackfillState,
                addrs: Sequence[str], end: datetime, error: Optional[str] = None) -> BackfillResult:
        done = sum(1 for a in addrs if (state.through(a) or _EPOCH) >= end)
        return BackfillResult(status=status, pages=pages, read=read, added=added, skipped_bad=bad,
                              dropped_by_guards=guard.snapshot(), tags_done=done, tags_total=len(addrs), error=error)


__all__ = ["Backfill", "BackfillError", "BackfillResult", "BackfillState", "job_id"]
