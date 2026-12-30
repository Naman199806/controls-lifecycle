"""The collector's only outbound channel for live connections: HTTPS to our cloud API, never to the plant.

    GET  /connections/{id}/collector/map        the signal map a person confirmed in the wizard
    POST /connections/{id}/collector/browse     connection test result + what could be browsed
    POST /connections/{id}/collector/signals    raw values, oldest first, at most 5000 per call, with a batch id
    POST /connections/{id}/collector/gaps       stretches not read: a dropped link (336), a full buffer (358)
    POST /connections/{id}/collector/health     up / down, buffered count, the collector's clock and edge health

The API key goes in X-API-Key (ingest:write) and is never logged. Failures back off (base, 2x ... 15 min);
permanent rejects (400/404/413/422) drop the batch and count it so one bad value cannot block the rest.

Exactly once, in order: the buffer freezes a batch (id + rows) until the API accepts it, so a retry, or a retry after a
restart, resends the SAME batch id (also as the Idempotency-Key header) and the API stores each (address, ts) once.
Time: values stamped by the PLC / server keep their time; values stamped by this PC's clock (ts_source "collector")
are shifted by the clock skew measured from the API's Date header. A batch older than `late_after_s` is flagged
`late` (a backfill after an outage: valid data, just not live). A backlog batch can wait at the server for its turn
behind other connections' batches, so it is sent on its own thread and the live values keep going beside it (brief 372).
Each batch and each health call carries the edge
health (values per minute per machine, lag, buffer depth, last error, clock skew, NTP offset).
"""
from __future__ import annotations

import logging
import math
import socket
import struct
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Optional, Sequence

import httpx

from collector import space
from collector.mapping.buffer import SignalBuffer
from collector.outbox import backoff_seconds
from collector.sources.base import Node

log = logging.getLogger("collector.connection")

MAX_BATCH = 5_000
MAX_BATCHES_PER_FLUSH = 50
PERMANENT = {400, 404, 413, 422}
RETRY_AT_MOST_S = 30.0                    # one unlucky try after an outage used to cost 160 s, and up to 15 min
LATE_AFTER_S = 300.0                     # a batch whose oldest value is older than this is a backfill
LIVE_EVERY_S = 5.0                       # while a backlog drains, how often the values read since are sent beside it
REFUSED_REASON = "the server refused these values, so they were dropped"
SKEW_APPLY_S = 5.0                       # the Date header has 1 s resolution: smaller skews are noise
SKEW_WARN_S = 60.0
NTP_EVERY_S = 600.0
MAX_RATE_KEYS = 200
NTP_UNIX_DELTA = 2_208_988_800


def sntp_offset(host: str, *, timeout: float = 2.0, port: int = 123) -> float:
    """Seconds the NTP server is ahead of this PC's clock (one SNTP read; it never sets the clock)."""
    packet = b"\x1b" + 47 * b"\0"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        t0 = time.time()
        sock.sendto(packet, (host, port))
        data, _ = sock.recvfrom(512)
        t3 = time.time()
    if len(data) < 48:
        raise OSError("short NTP answer")
    sec, frac = struct.unpack("!II", data[40:48])
    server = sec - NTP_UNIX_DELTA + frac / 2**32
    return server - (t0 + t3) / 2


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
    batches: int = 0
    late: int = 0                        # values sent in a batch flagged late (backfill after an outage)
    more: bool = False                   # stopped at MAX_BATCHES_PER_FLUSH with values still waiting


@dataclass(frozen=True)
class _Sent:
    """What became of one batch."""
    sent: int = 0
    dropped: int = 0
    batches: int = 0
    late: int = 0
    error: Optional[str] = None          # "HTTP 429" = slower (retry_after), anything else = a failure
    retry_after: float = 0.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _retry_after(r: httpx.Response) -> float:
    try:
        return min(max(float(r.headers.get("retry-after", "")), 1.0), 60.0)
    except ValueError:
        return 5.0


class Uplink:
    def __init__(self, http: httpx.Client, connection_id: str, *, backoff_base: float = 5.0,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 late_after_s: float = LATE_AFTER_S, ntp_server: Optional[str] = None,
                 ntp_query: Callable[[str], float] = sntp_offset, live_every_s: float = LIVE_EVERY_S) -> None:
        self._http = http
        self.connection_id = connection_id
        self.backoff_base = backoff_base
        self._clock = clock
        self._wall = wall
        self.late_after_s = late_after_s
        self.live_every_s = live_every_s
        self._live_at: Optional[float] = None
        self._attempts = 0
        self._next = 0.0
        self.skew_s: Optional[float] = None          # API clock minus this PC's clock, from the Date header
        self.last_error: Optional[str] = None
        self.ntp_server = ntp_server
        self._ntp_query = ntp_query
        self._ntp_next = 0.0
        self.ntp_offset_s: Optional[float] = None
        self.ntp_error: Optional[str] = None
        self._buffer: Optional[SignalBuffer] = None
        self._machine_of: dict[str, str] = {}

    def _path(self, what: str) -> str:
        return f"/connections/{self.connection_id}/collector/{what}"

    def _note_server_time(self, r: httpx.Response, t0: float, t1: float) -> None:
        date = r.headers.get("date")
        if not date:
            return
        try:
            server = parsedate_to_datetime(date).timestamp() + 0.5       # whole seconds: centre of the second
        except (TypeError, ValueError):
            return
        self.skew_s = round(server - (t0 + t1) / 2, 1)

    def server_time(self) -> Optional[float]:
        """Now on the server's clock (epoch seconds), or None until an answer has said how far this PC's clock is off."""
        return None if self.skew_s is None else self._wall() + self.skew_s

    def _correct(self, ts: str) -> str:
        """A collector-clock timestamp moved onto the server's clock."""
        if self.skew_s is None or abs(self.skew_s) < SKEW_APPLY_S:
            return ts
        return (datetime.fromisoformat(ts) + timedelta(seconds=self.skew_s)).isoformat()

    def _reading(self, buffer: Optional[SignalBuffer]) -> tuple[Optional[list[dict[str, Any]]], list[dict[str, Any]]]:
        """(as sent, as kept) of the reading stretches the server lacks (brief 368). The times are this PC's, so they
        are moved onto the server's clock like every time this PC stamps."""
        if buffer is None:
            return None, []
        kept = buffer.reading_unsent()
        return [{**r, "start": self._correct(r["start"]), "until": self._correct(r["until"])} for r in kept], kept

    def fetch_map(self) -> SignalMap:
        r = self._http.get(self._path("map"))
        r.raise_for_status()
        doc = r.json()
        m = SignalMap(status=str(doc.get("status") or ""), items=list(doc.get("items") or []))
        self._machine_of = {str(i["address"]): str(i["machine_id"]) for i in m.items if i.get("machine_id")}
        return m

    def send_browse(self, nodes: Sequence[Node], *, ok: bool, error: Optional[str] = None) -> None:
        body = {"ok": ok, "error": error, "items": [
            {"address": n.address, "name": n.name, **({"data_type": n.data_type} if n.data_type else {})}
            for n in nodes]}
        self._http.post(self._path("browse"), json=body).raise_for_status()

    def check_ntp(self) -> None:
        if not self.ntp_server or self._clock() < self._ntp_next:
            return
        self._ntp_next = self._clock() + NTP_EVERY_S
        try:
            self.ntp_offset_s = round(self._ntp_query(self.ntp_server), 2)
            self.ntp_error = None
        except (OSError, ValueError) as e:
            self.ntp_error = f"NTP check against {self.ntp_server} failed: {type(e).__name__}"

    def edge_health(self, buffer: Optional[SignalBuffer] = None) -> dict[str, Any]:
        """What the data-health page shows for this edge: rate per machine, lag, depth, errors, clock."""
        buf = buffer or self._buffer
        self.check_ntp()
        h: dict[str, Any] = {"clock_skew_s": self.skew_s, "ntp_offset_s": self.ntp_offset_s,
                             "last_error": self.last_error}
        warnings: list[str] = []
        if buf is not None:
            per: dict[str, int] = {}
            for addr, n in buf.read_per_minute(self._wall()).items():
                key = self._machine_of.get(addr, addr)
                per[key] = per.get(key, 0) + n
            top = dict(sorted(per.items(), key=lambda kv: -kv[1])[:MAX_RATE_KEYS])
            h.update(samples_per_minute=top, lag_seconds=round(buf.lag_seconds(self._wall()), 1),
                     buffer_depth=buf.count(), oldest_buffered_ts=buf.oldest_ts(), evicted=buf.dropped,
                     early_evicted=buf.early_evictions)
            if buf.eviction_warning:
                warnings.append(buf.eviction_warning)
            if buf.thinned:
                warnings.append(f"the disk buffer was full: {buf.thinned} fast analog value(s) were thinned to make "
                                f"room; every counter, state and fault is kept")
            lag, hours = h["lag_seconds"], buf.holds_hours()
            if hours is not None and lag > self.late_after_s and lag / 3600 > hours / 2:
                warnings.append(f"values have waited {lag / 3600:.0f} hours; the buffer {space.holds_words(hours)}")
        if self.skew_s is not None and abs(self.skew_s) > SKEW_WARN_S:
            warnings.append(f"this PC's clock is {abs(self.skew_s):.0f} s {'behind' if self.skew_s > 0 else 'ahead of'} "
                            f"the server: values it stamps are corrected, but fix the clock (NTP)")
        if self.ntp_offset_s is not None and abs(self.ntp_offset_s) > SKEW_WARN_S:
            warnings.append(f"this PC's clock is {abs(self.ntp_offset_s):.0f} s off NTP time")
        if self.ntp_error:
            warnings.append(self.ntp_error)
        h["warnings"] = warnings
        return h

    def send_health(self, status: str, *, buffered: int, error: Optional[str] = None,
                    buffer: Optional[SignalBuffer] = None, quiet_for_s: Optional[float] = None,
                    resubscribed: Optional[dict[str, Any]] = None, waiting_nodes: Sequence[str] = (),
                    source_clock: Optional[dict[str, Any]] = None,
                    identity: Optional[dict[str, Any]] = None) -> None:
        """``quiet_for_s`` goes with status "quiet". ``resubscribed`` = {ago_s, reason, count}: durations, not times,
        so a wrong clock on this PC cannot misdate them."""
        t0 = self._wall()
        body = {"status": status, "buffered": buffered, "error": error, "sent_at": _now_iso(),
                "edge": self.edge_health(buffer)}
        if quiet_for_s is not None:
            body["quiet_for_s"] = round(quiet_for_s, 1)
        if resubscribed is not None:
            body["resubscribed"] = resubscribed
        if waiting_nodes:                       # only when there is something to say: an older API still takes it
            body["waiting_nodes"] = list(waiting_nodes)[:200]
        if source_clock is not None:
            body["source_clock"] = source_clock
        if identity is not None:                # brief 377; {} = the source offers nothing
            body["identity"] = identity
        buf = buffer or self._buffer
        reading, kept = self._reading(buf)
        if reading is not None:
            body["reading"] = reading
        try:
            r = self._http.post(self._path("health"), json=body)
            for newer in ("identity", "reading", "source_clock"):                          # an API older than this collector
                if r.status_code == 422 and body.pop(newer, None) is not None:
                    r = self._http.post(self._path("health"), json=body)
            self._note_server_time(r, t0, self._wall())
            r.raise_for_status()
            if "reading" in body:
                buf.reading_sent(kept)
        except httpx.HTTPError:
            log.warning("connection health report failed", extra={"connection_id": self.connection_id})

    def flush(self, buffer: SignalBuffer) -> FlushResult:
        """Send buffered values in frozen batches until empty, a failure, or MAX_BATCHES_PER_FLUSH."""
        self._buffer = buffer
        if self._clock() < self._next:
            return FlushResult(skipped=True)
        buffer.split_lanes(self._wall())
        error = self._send_marks(buffer)                 # first, so the rebuild of these values already knows them
        if error:
            return self._fail(0, 0, error)
        self._live_at = None
        was_live = False                                 # brief 363: a slow live upload never takes every turn
        done: list[_Sent] = []
        more = False
        for n in range(MAX_BATCHES_PER_FLUSH):
            if n:                                        # a long catch-up: values dropped or thinned meanwhile
                error = self._send_marks(buffer)
                if error:
                    done.append(_Sent(error=error))
                    break
            b = None
            backlog = False
            if not was_live and (self._live_at is None or self._clock() - self._live_at >= self.live_every_s):
                b = buffer.next_batch(MAX_BATCH, live=True)
                self._live_at = self._clock()
            was_live = b is not None
            if b is None:
                b = buffer.next_batch(MAX_BATCH)
                backlog = b is not None
                b = b or buffer.next_batch(MAX_BATCH, live=True)
            if b is None:
                break
            done += self._beside(buffer, b) if backlog else [self._send(buffer, b)]
            if any(x.error for x in done):
                break
        else:
            more = True
        sent, dropped, batches, late = (sum(getattr(x, k) for x in done) for k in ("sent", "dropped", "batches", "late"))
        failed = next((x for x in done if x.error and x.error != "HTTP 429"), None)
        if failed is not None:
            return self._fail(sent, dropped, failed.error, batches, late)
        slower = next((x for x in done if x.error), None)
        if slower is not None:                   # "slower", not a failure: wait as asked, no growing back-off
            self._next = self._clock() + slower.retry_after
            return FlushResult(sent=sent, dropped=dropped, error="HTTP 429", batches=batches, late=late)
        self._attempts = 0
        self._next = 0.0
        self.last_error = None
        return FlushResult(sent=sent, dropped=dropped, batches=batches, late=late, more=more)

    def _beside(self, buffer: SignalBuffer, backlog: dict[str, Any]) -> list[_Sent]:
        """Send a backlog batch on its own thread; while its answer is out, the live lane keeps going from this one."""
        out: list[_Sent] = []
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="backlog") as pool:
            waiting = pool.submit(self._send, buffer, backlog)
            while not wait([waiting], timeout=min(self.live_every_s, 1.0) or 0.01).done:
                if self._clock() - (self._live_at or 0.0) < self.live_every_s:
                    continue
                b = buffer.next_batch(MAX_BATCH, live=True)
                self._live_at = self._clock()
                if b is None:
                    continue
                out.append(self._send(buffer, b))
                if out[-1].error:
                    break                        # the backlog batch is still waited for
            return [*out, waiting.result()]

    def _send(self, buffer: SignalBuffer, b: dict[str, Any]) -> _Sent:
        """One frozen batch to the API; acked once it is accepted (or refused for good)."""
        ids, items = b["ids"], b["items"]
        dropped = 0
        clean = [(n, i) for n, i in zip(ids, items)
                 if not (isinstance(i["value"], float) and not math.isfinite(i["value"]))]
        if len(clean) != len(items):                         # left in the buffer by an older version: NaN is not JSON
            buffer.shrink(b["batch_id"], [n for n, i in zip(ids, items) if (n, i) not in clean])
            dropped = len(items) - len(clean)
            ids, items = [n for n, _ in clean], [i for _, i in clean]
        if not items:                                        # nothing left to send (all rows dropped)
            buffer.ack(b["batch_id"])
            return _Sent(dropped=dropped)
        body_items = [{"address": i["address"],
                       "ts": self._correct(i["ts"]) if i.get("ts_source") == "collector" else i["ts"],
                       "value": i["value"]} for i in items]
        now = self._wall() + (self.skew_s or 0.0)
        oldest = min(datetime.fromisoformat(i["ts"]).timestamp() for i in body_items)
        is_late = now - oldest > self.late_after_s
        body = {"items": body_items, "sent_at": _now_iso(), "batch_id": b["batch_id"], "seq": b["seq"],
                "late": is_late, "edge": self.edge_health(buffer)}
        body["reading"], kept = self._reading(buffer)
        t0 = self._wall()
        try:
            r = self._http.post(self._path("signals"), json=body, headers={"Idempotency-Key": b["batch_id"]})
            if r.status_code == 422:                 # an API older than this collector has no "reading"
                body.pop("reading")
                r = self._http.post(self._path("signals"), json=body, headers={"Idempotency-Key": b["batch_id"]})
        except httpx.HTTPError as e:
            return _Sent(dropped=dropped, error=f"{type(e).__name__}")
        self._note_server_time(r, t0, self._wall())
        if r.status_code in PERMANENT:
            times = [datetime.fromisoformat(i["ts"]) for i in body_items]
            buffer.add_gap(min(times), max(times) + timedelta(microseconds=1), REFUSED_REASON,
                           sorted({i["address"] for i in body_items}))
            buffer.ack(b["batch_id"])
            self.last_error = f"HTTP {r.status_code}: a batch of {len(ids)} was rejected and dropped"
            log.warning("connection batch rejected", extra={"status": r.status_code, "count": len(ids)})
            return _Sent(dropped=dropped + len(ids))
        if r.status_code == 429:
            return _Sent(dropped=dropped, error="HTTP 429", retry_after=_retry_after(r))
        if r.status_code >= 300:
            return _Sent(dropped=dropped, error=f"HTTP {r.status_code}")
        buffer.ack(b["batch_id"])
        if "reading" in body:
            buffer.reading_sent(kept)
        return _Sent(sent=len(ids), dropped=dropped, batches=1, late=len(ids) if is_late else 0)

    def _send_marks(self, buffer: SignalBuffer) -> Optional[str]:
        return self._send_gaps(buffer) or self._send_thinned(buffer)

    def _send_thinned(self, buffer: SignalBuffer) -> Optional[str]:
        """Stretches whose fast analog values were thinned (brief 362). Not gaps: the counters and states in them are
        whole. Kept until the server says it has them, so an older API (404 / 422) gets them after its update."""
        items = buffer.thinned_stretches()
        if not items:
            return None
        body = [{"start": i["start"], "end": i["end"], "reason": i["reason"], "addresses": i["addresses"],
                 "thinned": i["removed"]} for i in items]
        try:
            r = self._http.post(self._path("gaps"), json={"items": body})
        except httpx.HTTPError as e:
            return type(e).__name__
        if r.status_code < 300:
            buffer.thinned_sent(items)
        elif r.status_code not in PERMANENT:
            return f"HTTP {r.status_code}"
        return None

    def _send_gaps(self, buffer: SignalBuffer) -> Optional[str]:
        items = buffer.gaps()
        if not items:
            return None
        try:
            r = self._http.post(self._path("gaps"), json={"items": items})
        except httpx.HTTPError as e:
            return type(e).__name__
        if r.status_code == 404:          # an API older than this collector: keep them, the values still go
            return None
        if r.status_code >= 300 and r.status_code not in PERMANENT:
            return f"HTTP {r.status_code}"
        if r.status_code >= 300:
            log.warning("connection gaps rejected", extra={"status": r.status_code, "count": len(items)})
        buffer.gaps_sent(items)
        return None

    def _fail(self, sent: int, dropped: int, error: str, batches: int = 0, late: int = 0) -> FlushResult:
        self._attempts += 1
        self.last_error = error
        wait = backoff_seconds(self._attempts, base=self.backoff_base, cap=RETRY_AT_MOST_S)
        self._next = self._clock() + wait
        log.warning("connection upload failed (%s); values kept, next try in %.0f s", error, wait, extra={"error": error, "retry_in_s": wait})
        return FlushResult(sent=sent, dropped=dropped, error=error, batches=batches, late=late)


__all__ = ["FlushResult", "SignalMap", "Uplink", "sntp_offset"]
