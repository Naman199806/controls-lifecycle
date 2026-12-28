"""Site heartbeat (brief 291): every 60 s the collector tells our API it is alive, so we know before the plant calls.

    POST /collector/heartbeat   {site, version, buffer_depth, buffer_capacity, last_tag_time, clock_offset_s, sent_at}

The API raises an ops alert when a site is silent for 5 minutes, the buffer is over 50% full or the clock is off by over 2 s.
Outbound HTTPS to our own API only, with the same API key as the uploads. Read-only toward the plant: the numbers come from
this PC's own disk buffers (opened read-only) and a clock the runner updates, never from a PLC. A heartbeat that fails is
logged and retried on the next beat: it can never stop an upload.

    collector-heartbeat: python -m collector.heartbeat --config collector.toml --site "Plant 1 / Line 3"

Wiring into the installed service is one call: ``Heartbeat.from_config(cfg, http, site=...)`` then ``run(stop_event)`` in a
thread, and ``clock.note(value.ts)`` where the runner stores a value (see the PR's integration notes).
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Optional

import httpx

from collector import __version__, space
from collector.pc_health import PcHealth

log = logging.getLogger("collector.heartbeat")

INTERVAL_S = 60.0
DEFAULT_CAPACITY = 2_000_000          # reported while there is too little waiting to size the buffer from
EMPTY_DEPTH = 10_000                  # below this the database's own pages outweigh the values
PATH = "/collector/heartbeat"


@dataclass(frozen=True)
class Snapshot:
    buffer_depth: int
    buffer_capacity: int
    last_tag_time: Optional[datetime]
    holds_hours: Optional[float] = None       # how long an outage the buffers last at the measured rate (brief 362)


class TagClock:
    """The newest value time seen by the runner. Values leave the buffer once uploaded, so the buffer alone cannot say it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._newest: Optional[datetime] = None

    def note(self, ts: datetime | str) -> None:
        t = _parse(ts)
        if t is None:
            return
        with self._lock:
            if self._newest is None or t > self._newest:
                self._newest = t

    def get(self) -> Optional[datetime]:
        with self._lock:
            return self._newest


def _parse(ts: datetime | str | None) -> Optional[datetime]:
    if ts is None:
        return None
    try:
        t = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _waiting(db: sqlite3.Connection) -> tuple[int, Optional[str], int]:
    """(values waiting, newest value time, bytes in use) of one buffer, also one an older version wrote."""
    n, top = db.execute("SELECT COUNT(*), MAX(ts) FROM signal").fetchone()
    try:
        packed = db.execute("SELECT COALESCE(SUM(n), 0) FROM chunk").fetchone()[0]
        newest = db.execute("SELECT ts FROM seen ORDER BY ts DESC LIMIT 1").fetchone() if packed else None
    except sqlite3.Error:
        packed, newest = 0, None
    if newest and (top is None or newest[0] > top):
        top = newest[0]
    return int(n) + int(packed), top, space.live_bytes(db)


def read_buffers(state_dir: Path, *, capacity_per_buffer: Optional[int] = None, max_bytes: int = space.MAX_BYTES,
                 floor_bytes: int = space.FLOOR_BYTES) -> Snapshot:
    """Depth, capacity and newest value time over every ``connection-*.sqlite`` buffer, opened read-only. The limit is
    disk space, so the capacity is the depth plus what still fits at the size the waiting values have (or, with
    `capacity_per_buffer`, the row limit someone set)."""
    depth = used = buffers = 0
    newest: Optional[datetime] = None
    for path in sorted(Path(state_dir).glob("connection-*.sqlite")):
        try:
            db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2.0)
        except sqlite3.Error:
            continue
        try:
            n, top, size = _waiting(db)
        except sqlite3.Error:
            continue
        finally:
            db.close()
        depth, used, buffers = depth + n, used + size, buffers + 1
        t = _parse(top)
        if t and (newest is None or t > newest):
            newest = t
    hours = space.holds_hours(state_dir, max_bytes=max_bytes, floor_bytes=floor_bytes)
    if capacity_per_buffer:
        cap = capacity_per_buffer * max(1, buffers)
    else:
        room = space.allowance(used, space.free_disk(Path(state_dir)), max_bytes=max_bytes, floor_bytes=floor_bytes)
        fill = min(1.0, used / room) if depth > EMPTY_DEPTH else 0.0      # an empty database still has pages
        cap = max(depth + 1, int(depth / fill)) if fill else DEFAULT_CAPACITY
    return Snapshot(depth, cap, newest, hours)


class Heartbeat:
    def __init__(self, http: httpx.Client, *, site: str, snapshot: Callable[[], Snapshot],
                 tag_clock: Optional[TagClock] = None, interval_s: float = INTERVAL_S,
                 wall: Callable[[], float] = time.time, version: str = __version__,
                 pc: Optional[Callable[[], dict]] = None) -> None:
        self._pc = pc                                 # this PC's facts (brief 367), their own block
        self.http, self.site, self.version = http, site, version
        self._snapshot, self.clock, self.interval_s, self._wall = snapshot, tag_clock or TagClock(), interval_s, wall
        self.offset_s: Optional[float] = None        # our API's clock minus this PC's, from the Date header of the last answer
        self.last_error: Optional[str] = None

    @classmethod
    def from_config(cls, cfg, http: httpx.Client, *, site: str, tag_clock: Optional[TagClock] = None,
                    capacity_per_buffer: Optional[int] = None, **kw) -> "Heartbeat":
        kw.setdefault("pc", PcHealth(cfg.state_dir).report)
        return cls(http, site=site, tag_clock=tag_clock, snapshot=lambda: read_buffers(
            cfg.state_dir, capacity_per_buffer=capacity_per_buffer, max_bytes=cfg.buffer_max_mb * 1024**2,
            floor_bytes=cfg.buffer_free_floor_mb * 1024**2), **kw)

    def payload(self) -> dict:
        snap = self._snapshot()
        seen = [t for t in (snap.last_tag_time, self.clock.get()) if t is not None]
        sent = datetime.fromtimestamp(self._wall(), tz=timezone.utc)
        body = {"site": self.site, "version": self.version, "buffer_depth": snap.buffer_depth,
                "buffer_capacity": max(1, snap.buffer_capacity), "sent_at": sent.isoformat()}
        if seen:
            body["last_tag_time"] = max(seen).isoformat()
        if self.offset_s is not None:
            body["clock_offset_s"] = self.offset_s
        if snap.holds_hours is not None:
            body["holds_hours"] = round(min(snap.holds_hours, 1e6), 1)
        # brief 367: the plant PC's own facts, in one block of their own
        if self._pc is not None:
            try:
                body["pc"] = self._pc()
            except Exception as e:                   # these facts never cost the heartbeat
                log.warning("the PC facts could not be read", extra={"error": type(e).__name__})
        return body

    def send(self) -> bool:
        """One heartbeat. Never raises: a missed beat is what the other side alerts on, and the next one retries."""
        t0 = self._wall()
        try:
            body = self.payload()
            r = self.http.post(PATH, json=body)
            for newer in ("pc", "holds_hours"):       # an API older than this collector refuses what it does not know
                if r.status_code == 422 and body.pop(newer, None) is not None:
                    r = self.http.post(PATH, json=body)
            self._note_server_time(r, t0, self._wall())
            r.raise_for_status()
        except httpx.HTTPError as e:
            self.last_error = f"{type(e).__name__}"
            log.warning("heartbeat failed; will retry", extra={"error": self.last_error})
            return False
        except Exception as e:                       # a bad snapshot must not kill the loop either
            self.last_error = f"{type(e).__name__}"
            log.warning("heartbeat could not be built", extra={"error": self.last_error})
            return False
        self.last_error = None
        return True

    def _note_server_time(self, r: httpx.Response, t0: float, t1: float) -> None:
        date = r.headers.get("date")
        if not date:
            return
        try:
            server = parsedate_to_datetime(date).timestamp() + 0.5      # whole seconds: centre of the second
        except (TypeError, ValueError):
            return
        self.offset_s = round(server - (t0 + t1) / 2, 1)

    def run(self, stop: threading.Event) -> None:
        """Beat until ``stop`` is set: now, then every interval."""
        while not stop.is_set():
            self.send()
            stop.wait(self.interval_s)


def main(argv: Optional[list[str]] = None) -> int:
    from collector.client import ApiClient
    from collector.config import load_config, resolve_api_key

    ap = argparse.ArgumentParser(prog="collector.heartbeat", description="Send a heartbeat to the API every 60 s.")
    ap.add_argument("--config", required=True)
    ap.add_argument("--site", required=True, help="a name the on-call person recognises, e.g. 'Plant 1 / Line 3'")
    ap.add_argument("--buffer-max-rows", type=int, default=None, help="only if the connections set buffer_max_rows")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(a.config, check_folders=False)
    client = ApiClient(cfg.api_url, resolve_api_key(cfg))
    hb = Heartbeat.from_config(cfg, client.http, site=a.site, capacity_per_buffer=a.buffer_max_rows)
    if a.once:
        return 0 if hb.send() else 1
    try:
        hb.run(threading.Event())
    except KeyboardInterrupt:
        pass
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
