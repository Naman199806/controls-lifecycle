"""Store-and-forward buffer for a live connection's raw values (SQLite on the collector's disk).

Values go here first, so an internet or API outage loses nothing: the uplink sends the oldest first and deletes a
batch only once the API accepted it.

Exactly once, in order:
  * a batch is FROZEN the first time it is asked for (a UUID and the row range are saved on disk). Until the API
    acknowledges it, every retry, and every retry after a restart, sends the same batch id with the same rows.
    The API dedupes on (connection, address, ts), so a batch whose answer was lost in the network is safe to resend.
  * only one batch is open at a time and rows go out oldest first, so per machine the order is the order they were read.

Retention: nothing is evicted by age. Rows are only dropped, oldest first, when the disk cap (`max_rows`) is hit.
Nothing is dropped silently (brief 358): the dropped stretch is written to the `gap` table in the same transaction, so
it survives a restart and reaches the server before the values. The newest dropped value of each address is kept
(`kept = 1`, outside the cap), because it is what the source still showed when the stretch ended.
`min_retention_s` (default 7 days) is the promise: if an eviction removes a row younger than that, `eviction_warning`
says so, and the health report carries it to the data-health page. This file is the collector's own local state,
never a plant system.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional
from zoneinfo import ZoneInfo

from collector.sources.base import Value

MIN_RETENTION_S = 7 * 24 * 3600
DROPPED_REASON = "the collector's buffer was full: the oldest values were dropped before they could be sent"
MAX_GAP_ADDRESSES = 2_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS signal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL, ts TEXT NOT NULL, value TEXT NOT NULL,
    ts_source TEXT NOT NULL DEFAULT 'source',
    read_at REAL,
    kept INTEGER NOT NULL DEFAULT 0,           -- 1: the carried last value of a dropped stretch
    gap_at TEXT                                -- where a stretch starts if this row is lost: NULL = ts, '' = a repeat
);
CREATE TABLE IF NOT EXISTS stats (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS seen (address TEXT PRIMARY KEY, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mark (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gap (start TEXT PRIMARY KEY, stop TEXT NOT NULL, reason TEXT NOT NULL, addresses TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS batch (
    batch_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, first_id INTEGER NOT NULL, last_id INTEGER NOT NULL
);
"""


def _plain(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return str(v)


def plant_local_to_utc(local: datetime, tz_name: str) -> datetime:
    """A wall-clock time with no zone (a log file, a controller that keeps local time) as aware UTC.

    The plant's IANA zone decides. In the hour a clock goes back (an ambiguous time) the FIRST occurrence is taken;
    a time that never existed (clock jumps forward) is read with the old offset, which lands it just after the gap."""
    naive = local.replace(tzinfo=None)
    return naive.replace(tzinfo=ZoneInfo(tz_name), fold=0).astimezone(timezone.utc)


class SignalBuffer:
    def __init__(self, path: Path | str, *, max_rows: int = 2_000_000, min_retention_s: float = MIN_RETENTION_S) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.max_rows = max_rows
        self.min_retention_s = min_retention_s
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(signal)")}      # buffers written by an older version
        if "ts_source" not in cols:
            self._db.execute("ALTER TABLE signal ADD COLUMN ts_source TEXT NOT NULL DEFAULT 'source'")
        if "read_at" not in cols:
            self._db.execute("ALTER TABLE signal ADD COLUMN read_at REAL")
        if "kept" not in cols:
            self._db.execute("ALTER TABLE signal ADD COLUMN kept INTEGER NOT NULL DEFAULT 0")
        if "gap_at" not in cols:
            self._db.execute("ALTER TABLE signal ADD COLUMN gap_at TEXT")
        self._db.execute("CREATE INDEX IF NOT EXISTS signal_kept ON signal(address) WHERE kept = 1")
        self._db.commit()
        self._rows: Optional[int] = None          # rows that count toward the cap; None = count again
        self._rate: dict[int, dict[str, int]] = defaultdict(dict)       # second -> address -> values read (last minute)

    # ---- counters -------------------------------------------------------------------------------

    def _stat(self, name: str) -> int:
        r = self._db.execute("SELECT value FROM stats WHERE name = ?", (name,)).fetchone()
        return int(r[0]) if r else 0

    def _bump(self, name: str, by: int) -> None:
        self._db.execute("INSERT INTO stats(name, value) VALUES (?, ?) "
                         "ON CONFLICT(name) DO UPDATE SET value = value + excluded.value", (name, by))

    @property
    def dropped(self) -> int:
        with self._lock:
            return self._stat("dropped")

    @property
    def early_evictions(self) -> int:
        """Rows pushed out by a full disk while younger than `min_retention_s` (a data-health warning)."""
        with self._lock:
            return self._stat("early_evicted")

    @property
    def eviction_warning(self) -> Optional[str]:
        with self._lock:
            early = self._stat("early_evicted")
            total = self._stat("dropped")
        if not total:
            return None
        days = self.min_retention_s / 86400
        if early:
            return (f"the disk buffer is full: {early} value(s) younger than {days:g} days were dropped oldest-first. "
                    f"Raise buffer_max_rows or fix the uplink")
        return f"the disk buffer evicted {total} old value(s) (all older than {days:g} days)"

    # ---- writing --------------------------------------------------------------------------------

    def add(self, values: Iterable[Value], *, ts_source: str = "source", now: Optional[float] = None) -> int:
        """Buffer values. `ts_source` is 'source' when the timestamp came from the PLC / server / broker (kept as is)
        or 'collector' when this PC's clock stamped it (the uplink corrects those by the measured clock skew)."""
        read_at = time.time() if now is None else now
        values = list(values)
        rows = [(v.address, v.ts.isoformat(), json.dumps(_plain(v.value)), ts_source, read_at) for v in values]
        if not rows:
            return 0
        with self._lock:
            if self._rows is None:
                self._rows = self._db.execute("SELECT COUNT(*) FROM signal WHERE kept = 0").fetchone()[0]
            marks = self._gap_marks(values, rows, read_at)
            self._db.executemany("INSERT INTO signal (address, ts, value, ts_source, read_at, gap_at) "
                                 "VALUES (?, ?, ?, ?, ?, ?)", [r + (m,) for r, m in zip(rows, marks)])
            self._db.executemany("INSERT INTO seen(address, ts) VALUES (?, ?) ON CONFLICT(address) "
                                 "DO UPDATE SET ts = max(ts, excluded.ts)", [(r[0], r[1]) for r in rows])
            self._rows += len(rows)
            over = self._rows - self.max_rows
            if over > 0:
                self._evict(over, read_at)
            self._db.commit()
            sec = self._rate[int(read_at)]
            for r in rows:
                sec[r[0]] = sec.get(r[0], 0) + 1
            for old in [k for k in self._rate if k < int(read_at) - 120]:
                del self._rate[old]
        return len(rows)

    def _gap_marks(self, values: list[Value], rows: list[tuple], read_at: float) -> list[Optional[str]]:
        """For each new row, where a dropped stretch starts if this row is lost. A value the source only repeats (same
        time as the newest one taken) loses nothing; the first value ever of an address can be old (a tag that has not
        changed for days), so it counts from when it was read."""
        seen: dict[str, Optional[str]] = {}
        out: list[Optional[str]] = []
        for v, r in zip(values, rows):
            address, ts = r[0], r[1]
            if address not in seen:
                got = self._db.execute("SELECT ts FROM seen WHERE address = ?", (address,)).fetchone()
                seen[address] = got[0] if got else None
            before = seen[address]
            if before == ts:
                out.append("")
            elif before is None and v.ts.timestamp() < read_at:
                out.append(datetime.fromtimestamp(read_at, tz=timezone.utc).isoformat())
            else:
                out.append(None)
            seen[address] = ts if before is None else max(before, ts)
        return out

    def _evict(self, over: int, now: float) -> None:
        victims = self._db.execute("SELECT id, address, ts, read_at, gap_at FROM signal WHERE kept = 0 "
                                   "ORDER BY id LIMIT ?", (over,)).fetchall()
        self._rows -= len(victims)
        by_address: dict[str, list[tuple]] = defaultdict(list)
        for row in victims:
            by_address[row[1]].append(row)
        gone: list[tuple] = []                   # rows deleted for good
        lost: list[tuple] = []                   # of those, the ones nothing else holds
        for address, mine in by_address.items():
            held = self._db.execute("SELECT id, address, ts, read_at, gap_at FROM signal WHERE kept = 1 AND address = ?",
                                    (address,)).fetchall()
            newest = max(held + mine, key=lambda r: (datetime.fromisoformat(r[2]), -r[0]))   # a tie: the older row
            for r in held + mine:
                if r is not newest:
                    gone.append(r)
                    if r[2] != newest[2]:
                        lost.append(r)
            self._db.execute("UPDATE signal SET kept = 1 WHERE id = ?", (newest[0],))
        self._db.executemany("DELETE FROM signal WHERE id = ?", [(r[0],) for r in gone])
        if gone:        # every row taken in and never to be sent is counted, so sent + dropped accounts for all of them
            self._bump("dropped", len(gone))
        if not lost:
            return
        young = sum(1 for r in lost if r[3] is not None and now - r[3] < self.min_retention_s)
        if young:
            self._bump("early_evicted", young)
        starts = [datetime.fromisoformat(r[2] if r[4] is None else r[4]) for r in lost if r[4] != ""]
        if starts:
            start = min(starts)
            end = max(max(datetime.fromisoformat(r[2]) for r in victims), start + timedelta(microseconds=1))
            self._grow_drop_gap(start, end, {r[1] for r in lost})

    def _grow_drop_gap(self, start: datetime, end: datetime, addresses: set[str]) -> None:
        """One stretch for one run of drops: it grows until an upload is accepted again (`ack` ends the run)."""
        mark = self._db.execute("SELECT value FROM mark WHERE name = 'drop_gap'").fetchone()
        first = start.isoformat()
        for key in ([mark[0]] if mark else []) + [first]:
            row = self._db.execute("SELECT stop, addresses FROM gap WHERE start = ?", (key,)).fetchone()
            if row:
                if datetime.fromisoformat(key) < start:
                    start, first = datetime.fromisoformat(key), key
                end = max(end, datetime.fromisoformat(row[0]))
                addresses = addresses | set(json.loads(row[1]))
                self._db.execute("DELETE FROM gap WHERE start = ?", (key,))
        self._db.execute("INSERT INTO gap(start, stop, reason, addresses) VALUES (?, ?, ?, ?)",
                         (first, end.isoformat(), DROPPED_REASON, json.dumps(sorted(addresses)[:MAX_GAP_ADDRESSES])))
        self._db.execute("INSERT INTO mark(name, value) VALUES ('drop_gap', ?) "
                         "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (first,))

    # ---- where we got to, and what could not be read (brief 336) ----------------------------------

    def anchors(self) -> dict[str, datetime]:
        """The newest time taken into the buffer for each address: where a catch-up starts."""
        with self._lock:
            got = self._db.execute("SELECT address, ts FROM seen").fetchall()
        return {a: datetime.fromisoformat(t) for a, t in got}

    def heard(self) -> Optional[datetime]:
        with self._lock:
            r = self._db.execute("SELECT value FROM mark WHERE name = 'heard'").fetchone()
        return datetime.fromisoformat(r[0]) if r else None

    def set_heard(self, at: datetime) -> None:
        with self._lock:
            self._db.execute("INSERT INTO mark(name, value) VALUES ('heard', ?) "
                             "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (at.isoformat(),))
            self._db.commit()

    def add_gap(self, start: datetime, end: datetime, reason: str, addresses: Iterable[str] = ()) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO gap(start, stop, reason, addresses) VALUES (?, ?, ?, ?)",
                             (start.isoformat(), end.isoformat(), reason, json.dumps(list(addresses)[:2000])))
            self._db.commit()

    def gaps(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            got = self._db.execute("SELECT start, stop, reason, addresses FROM gap ORDER BY start LIMIT ?",
                                   (limit,)).fetchall()
        return [{"start": a, "end": b, "reason": r, "addresses": json.loads(x)} for a, b, r, x in got]

    def gaps_sent(self, sent: Iterable[dict[str, Any]]) -> None:
        """Forget the stretches the server took. One that grew meanwhile stays and is sent again (the server widens it)."""
        with self._lock:
            self._db.executemany("DELETE FROM gap WHERE start = ? AND stop = ?", [(g["start"], g["end"]) for g in sent])
            self._db.commit()

    # ---- frozen batches ---------------------------------------------------------------------------

    def next_batch(self, limit: int) -> Optional[dict[str, Any]]:
        """The open batch (same id and rows as before, even after a restart), else a new one of up to `limit` rows.
        Returns {batch_id, seq, ids, items} or None when the buffer is empty. Items carry `ts_source`."""
        with self._lock:
            b = self._db.execute("SELECT batch_id, seq, first_id, last_id FROM batch LIMIT 1").fetchone()
            if b is None:
                got = self._db.execute("SELECT MIN(id), MAX(id) FROM (SELECT id FROM signal ORDER BY id LIMIT ?)",
                                       (limit,)).fetchone()
                if got[0] is None:
                    return None
                seq = self._stat("seq") + 1
                self._db.execute("INSERT INTO stats(name, value) VALUES ('seq', ?) "
                                 "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (seq,))
                b = (uuid.uuid4().hex, seq, got[0], got[1])
                self._db.execute("INSERT INTO batch(batch_id, seq, first_id, last_id) VALUES (?, ?, ?, ?)", b)
                self._db.commit()
            rows = self._db.execute("SELECT id, address, ts, value, ts_source FROM signal "
                                    "WHERE id BETWEEN ? AND ? ORDER BY id", (b[2], b[3])).fetchall()
        return {"batch_id": b[0], "seq": b[1], "ids": [r[0] for r in rows],
                "items": [{"address": r[1], "ts": r[2], "value": json.loads(r[3]), "ts_source": r[4]} for r in rows]}

    def ack(self, batch_id: str) -> None:
        """The API accepted (or permanently rejected) this batch: drop its rows and the frozen record."""
        with self._lock:
            b = self._db.execute("SELECT first_id, last_id FROM batch WHERE batch_id = ?", (batch_id,)).fetchone()
            if b:
                self._db.execute("DELETE FROM signal WHERE id BETWEEN ? AND ?", b)
                self._db.execute("DELETE FROM batch WHERE batch_id = ?", (batch_id,))
                self._db.execute("DELETE FROM mark WHERE name = 'drop_gap'")
                self._db.commit()
                self._rows = None

    def shrink(self, batch_id: str, drop_ids: list[int]) -> None:
        """Remove rows that can never be sent (not JSON) from the open batch; the id stays, the rows are gone."""
        with self._lock:
            self._db.executemany("DELETE FROM signal WHERE id = ?", [(i,) for i in drop_ids])
            self._db.commit()
            self._rows = None

    # ---- older API, kept (no frozen batch) ---------------------------------------------------------

    def batch(self, limit: int) -> tuple[list[int], list[dict[str, Any]]]:
        with self._lock:
            got = self._db.execute("SELECT id, address, ts, value FROM signal ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [r[0] for r in got], [{"address": r[1], "ts": r[2], "value": json.loads(r[3])} for r in got]

    def delete(self, ids: list[int]) -> None:
        if not ids:
            return
        with self._lock:
            self._db.executemany("DELETE FROM signal WHERE id = ?", [(i,) for i in ids])
            self._db.commit()
            self._rows = None

    # ---- health ---------------------------------------------------------------------------------

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM signal").fetchone()[0])

    def oldest_ts(self) -> Optional[str]:
        with self._lock:
            r = self._db.execute("SELECT ts FROM signal ORDER BY id LIMIT 1").fetchone()
        return r[0] if r else None

    def lag_seconds(self, now: Optional[float] = None) -> float:
        """Age of the oldest value still waiting to go out (0 when the buffer is empty)."""
        now = time.time() if now is None else now
        with self._lock:
            r = self._db.execute("SELECT read_at FROM signal WHERE read_at IS NOT NULL ORDER BY id LIMIT 1").fetchone()
        return max(0.0, now - r[0]) if r else 0.0

    def read_per_minute(self, now: Optional[float] = None) -> dict[str, int]:
        """Values read per address in the last 60 s (counted when read, so sending them on does not hide the rate)."""
        now = time.time() if now is None else now
        out: dict[str, int] = {}
        with self._lock:
            for sec, per in self._rate.items():
                if now - 60 < sec <= now + 1:
                    for a, n in per.items():
                        out[a] = out.get(a, 0) + n
        return out

    def close(self) -> None:
        with self._lock:
            self._db.close()


__all__ = ["DROPPED_REASON", "MIN_RETENTION_S", "SignalBuffer", "plant_local_to_utc"]
