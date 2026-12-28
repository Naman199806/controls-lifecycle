"""Store-and-forward buffer for a live connection's raw values (SQLite on the collector's disk).

Values go here first, so an internet or API outage loses nothing: the uplink sends the oldest first and deletes a
batch only once the API accepted it.

Exactly once, in order:
  * a batch is FROZEN the first time it is asked for (a UUID and the row range are saved on disk). Until the API
    acknowledges it, every retry, and every retry after a restart, sends the same batch id with the same rows.
    The API dedupes on (connection, address, ts), so a batch whose answer was lost in the network is safe to resend.
  * only one batch is open at a time and rows go out oldest first, so per machine the order is the order they were read.

Disk (brief 362): a long backlog is packed (`pack.py`: every value comes back exactly) and the limit is disk space,
`max_bytes` over all buffers of the folder, leaving `floor_bytes` of the disk free (`collector/space.py`). At the limit the oldest
stretch of fast analog values (the addresses the map calls "speed") is thinned first: one minute keeps its first, last,
lowest and highest value, untouched. Counters, states and faults are never thinned. Only then is the oldest stretch of
everything dropped. Nothing is averaged, and nothing leaves silently: a thinned stretch is written to the `thinned`
table and a dropped one to the `gap` table in the same transaction, so both survive a restart and reach the server
before the values. The newest dropped value of each address is kept (`kept = 1`, outside the limit), because it is what
the source still showed when the stretch ended.

Catching up: once the oldest waiting value is two hours old, the queue splits. Values read from then on are the live lane, sent
beside the backlog, so a long outage never holds back what the line does now. Each lane goes oldest first.
This file is the collector's own local state, never a plant system.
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

from collector import space
from collector.mapping import pack
from collector.mapping.pack import Row
from collector.sources.base import Value

MIN_RETENTION_S = 7 * 24 * 3600
DROPPED_REASON = "the collector's buffer was full: the oldest values were dropped before they could be sent"
MAX_GAP_ADDRESSES = 2_000
THINNED_REASON = ("the collector's buffer was full: fast analog values were thinned to the first, last, lowest and "
                  "highest of each minute")
THIN_BUCKET_S = 60
PACK_AT = 10_000                     # unpacked values before a stretch is packed: a link that works never gets there
PACK_ROWS = 5_000                    # values in one packed stretch (one upload batch)
CHECK_SPACE_EVERY = 1_000            # values between two looks at the disk
RATE_EVERY_S = 60.0
READING_WRITE_S = 20.0              # how old the written "read until" may get: a power cut loses less than a minute
READING_PER_SEND = 200
HOT_ROW_BYTES = 90                   # one unpacked value on disk, measured
BACKLOG_AFTER_S = 2 * 3600.0         # waiting this long: new values get their own lane (less drains in minutes)
LIVE_KEEPS_S = 60.0                  # how much of the newest reading starts that lane
LIVE_MOVES_S = 90.0                  # once there is one, waiting longer than this moves it up: live stays live
VACUUM_OVER = 64 * 1024**2           # an emptied file with more than this unused is given back to the disk
EVERY = 2**62
COLUMNS = "id, address, ts, value, ts_source, read_at, gap_at"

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
    batch_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, first_id INTEGER NOT NULL, last_id INTEGER NOT NULL,
    lane INTEGER NOT NULL DEFAULT 0            -- 1: live values sent ahead of a backlog
);
CREATE TABLE IF NOT EXISTS chunk (
    first_id INTEGER PRIMARY KEY, last_id INTEGER NOT NULL, n INTEGER NOT NULL, read_at REAL, ts TEXT NOT NULL,
    thinned INTEGER NOT NULL DEFAULT 0, data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS reading (              -- brief 368: the stretches in which the source was really being read
    id TEXT PRIMARY KEY, start TEXT NOT NULL, until TEXT NOT NULL,
    ended TEXT,                                -- NULL: being read; 'stopped', 'source_down' or 'power_off'
    sent TEXT                                  -- [until, ended] the server last took
);
CREATE TABLE IF NOT EXISTS thinned (start TEXT PRIMARY KEY, stop TEXT NOT NULL, addresses TEXT NOT NULL,
                                    removed INTEGER NOT NULL);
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
    def __init__(self, path: Path | str, *, max_rows: Optional[int] = None, min_retention_s: float = MIN_RETENTION_S,
                 max_bytes: int = space.MAX_BYTES, floor_bytes: int = space.FLOOR_BYTES,
                 min_bytes: int = space.MIN_BYTES, pack_at: int = PACK_AT, pack_rows: int = PACK_ROWS) -> None:
        self.path = None if str(path) == ":memory:" else Path(path)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_rows = max_rows                  # a second limit, only when someone sets it
        self.max_bytes, self.floor_bytes, self.min_bytes = max_bytes, floor_bytes, min_bytes
        self.pack_at, self.pack_rows = max(pack_at, pack_rows), pack_rows
        self.min_retention_s = min_retention_s
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA journal_size_limit=16777216")
        self._db.executescript(SCHEMA)
        for table, name, declared in (                                   # buffers written by an older version
                ("signal", "ts_source", "TEXT NOT NULL DEFAULT 'source'"), ("signal", "read_at", "REAL"),
                ("signal", "kept", "INTEGER NOT NULL DEFAULT 0"), ("signal", "gap_at", "TEXT"),
                ("batch", "lane", "INTEGER NOT NULL DEFAULT 0")):
            if name not in {r[1] for r in self._db.execute(f"PRAGMA table_info({table})")}:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declared}")
        self._db.execute("CREATE INDEX IF NOT EXISTS signal_kept ON signal(address) WHERE kept = 1")
        self._db.commit()
        self._rows: Optional[int] = None          # rows that count toward the limit; None = count again
        self._hot = 0                             # of those, the ones not packed yet
        self._unchecked = CHECK_SPACE_EVERY       # look at the disk on the first write
        self._last_packed: Optional[tuple[int, list[Row]]] = None
        self._read_good: Optional[datetime] = None      # the latest good moment, maybe newer than what is written
        self._since: Optional[float] = None       # start of the current rate measurement
        self._counted = 0
        self._recent: list[Row] = []              # a sample of what is being read, to size a value before any packing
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
        if early:
            return (f"the disk buffer is full: {total} value(s) were dropped oldest-first. It "
                    f"{space.holds_words(self.holds_hours())}. Raise buffer_max_mb, free disk space or fix the uplink")
        return f"the disk buffer evicted {total} old value(s)"

    @property
    def thinned(self) -> int:
        """Fast analog values removed to make room; every stretch of them is told to the server."""
        with self._lock:
            return self._stat("thinned")

    def holds_hours(self) -> Optional[float]:
        if self.path is None:
            return None
        return space.holds_hours(self.path.parent, max_bytes=self.max_bytes, floor_bytes=self.floor_bytes,
                                 min_bytes=self.min_bytes)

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
            self._count_rows()
            marks = self._gap_marks(values, rows, read_at)
            self._db.executemany("INSERT INTO signal (address, ts, value, ts_source, read_at, gap_at) "
                                 "VALUES (?, ?, ?, ?, ?, ?)", [r + (m,) for r, m in zip(rows, marks)])
            self._db.executemany("INSERT INTO seen(address, ts) VALUES (?, ?) ON CONFLICT(address) "
                                 "DO UPDATE SET ts = max(ts, excluded.ts)", [(r[0], r[1]) for r in rows])
            self._rows += len(rows)
            self._hot += len(rows)
            if self.max_rows is not None:
                while self._rows > self.max_rows:
                    self._thin_one() or self._evict(self._rows - self.max_rows, read_at)
            while self._hot >= self.pack_at and self._pack():
                pass
            self._measure(rows, read_at)
            self._unchecked += len(rows)
            if self._unchecked >= CHECK_SPACE_EVERY:
                self._unchecked = 0
                self._keep_within_disk(read_at)
            self._db.commit()                      # the values, the packing and every mark of them: all or nothing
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

    # ---- packed stretches (brief 362) ------------------------------------------------------------

    def _count_rows(self) -> None:
        if self._rows is None:
            self._hot = self._db.execute("SELECT COUNT(*) FROM signal WHERE kept = 0").fetchone()[0]
            self._rows = self._hot + self._db.execute("SELECT COALESCE(SUM(n), 0) FROM chunk").fetchone()[0]

    def _unpack(self, first_id: int) -> list[Row]:
        if self._last_packed is None or self._last_packed[0] != first_id:
            data = self._db.execute("SELECT data FROM chunk WHERE first_id = ?", (first_id,)).fetchone()[0]
            self._last_packed = (first_id, pack.decode(data))
        return self._last_packed[1]

    def _write_chunk(self, rows: list[Row], thinned: int) -> None:
        self._db.execute("INSERT INTO chunk(first_id, last_id, n, read_at, ts, thinned, data) VALUES (?,?,?,?,?,?,?)",
                         (rows[0].id, rows[-1].id, len(rows), rows[0].read_at, rows[0].ts, thinned, pack.encode(rows)))

    def _rewrite(self, first_id: int, rows: list[Row], thinned: Optional[int] = None) -> None:
        if thinned is None:
            thinned = self._db.execute("SELECT thinned FROM chunk WHERE first_id = ?", (first_id,)).fetchone()[0]
        self._db.execute("DELETE FROM chunk WHERE first_id = ?", (first_id,))
        self._last_packed = None
        if rows:
            self._write_chunk(rows, thinned)

    def _pack(self) -> bool:
        """The oldest unpacked values become one stretch. Same transaction as the delete: never both, never neither."""
        got = [Row(*r) for r in self._db.execute(f"SELECT {COLUMNS} FROM signal WHERE kept = 0 ORDER BY id LIMIT ?",
                                                 (self.pack_rows,))]
        if not got:
            return False
        self._write_chunk(got, 0)
        self._db.execute("DELETE FROM signal WHERE kept = 0 AND id <= ?", (got[-1].id,))
        self._hot -= len(got)
        return True

    def _chunks(self, lo: int = 0, hi: int = EVERY) -> list[tuple[int, int]]:
        return self._db.execute("SELECT first_id, last_id FROM chunk WHERE last_id >= ? AND first_id <= ? "
                                "ORDER BY first_id", (lo, hi)).fetchall()

    def _oldest(self, n: int, lo: int = 0, hi: int = EVERY, *, kept: bool = True) -> list[Row]:
        """The `n` oldest rows with lo <= id <= hi, packed or not."""
        only = "" if kept else " AND kept = 0"
        got = [Row(*r) for r in self._db.execute(
            f"SELECT {COLUMNS} FROM signal WHERE id BETWEEN ? AND ?{only} ORDER BY id LIMIT ?", (lo, hi, n))]
        for first_id, _ in self._chunks(lo, hi):
            if len(got) >= n and first_id > got[n - 1].id:
                break
            got += [r for r in self._unpack(first_id) if lo <= r.id <= hi]
            got.sort(key=lambda r: r.id)
        return got[:n]

    def _delete_range(self, lo: int, hi: int) -> None:
        self._db.execute("DELETE FROM signal WHERE id BETWEEN ? AND ?", (lo, hi))
        for first_id, last_id in self._chunks(lo, hi):
            keep = [] if lo <= first_id and last_id <= hi else [r for r in self._unpack(first_id)
                                                                if not lo <= r.id <= hi]
            self._rewrite(first_id, keep)
        self._rows = None

    def _delete_ids(self, ids: Iterable[int]) -> None:
        drop = set(ids)
        if not drop:
            return
        self._db.executemany("DELETE FROM signal WHERE id = ?", [(i,) for i in drop])
        for first_id, _ in self._chunks(min(drop), max(drop)):
            rows = self._unpack(first_id)
            keep = [r for r in rows if r.id not in drop]
            if len(keep) != len(rows):
                self._rewrite(first_id, keep)
        self._rows = None

    # ---- making room ------------------------------------------------------------------------------

    def _keep_within_disk(self, now: float) -> None:
        if self.path is None:
            return
        others = [p for p in space.buffer_files(self.path.parent) if p.name != self.path.name]
        theirs = space.bytes_of(others)
        mine = space.live_bytes(self._db)
        room = space.allowance(mine + theirs, space.free_disk(self.path.parent), max_bytes=self.max_bytes,
                               floor_bytes=self.floor_bytes, min_bytes=self.min_bytes)
        total = mine + theirs
        share = room // (len(others) + 1)
        if total <= room or (mine <= share and total <= room * 1.02):
            return                                 # someone else is over their share: they make the room
        target = max(int(share * 0.95), mine - (total - int(room * 0.95))) if mine > share else int(mine * 0.9)
        self._count_rows()
        while self._pack():                      # first the step that loses nothing
            pass
        need = space.live_bytes(self._db) - target
        while need > 0 and self._rows:           # counted by what is removed: a page freed in part frees later
            before = self._held_bytes()
            if not self._thin_one():
                self._evict(min(self.pack_rows, self._rows), now)
            self._count_rows()
            need -= max(1, before - self._held_bytes())

    def _held_bytes(self) -> int:
        """About what the waiting values take: the packed stretches, and each unpacked row."""
        return (self._db.execute("SELECT COALESCE(SUM(length(data)), 0) FROM chunk").fetchone()[0]
                + HOT_ROW_BYTES * self._db.execute("SELECT COUNT(*) FROM signal").fetchone()[0])

    def set_thinnable(self, addresses: Iterable[str]) -> None:
        """The addresses that are fast analog values (the map's "speed"): the only ones ever thinned."""
        value = json.dumps(sorted(set(addresses)))
        with self._lock:
            self._db.execute("INSERT INTO mark(name, value) VALUES ('thinnable', ?) "
                             "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (value,))
            self._db.commit()

    def _mark(self, name: str) -> Optional[str]:
        r = self._db.execute("SELECT value FROM mark WHERE name = ?", (name,)).fetchone()
        return r[0] if r else None

    def _thin_one(self) -> bool:
        """Thin the oldest stretch not looked at yet that has something to thin. False when there is none left."""
        addresses = set(json.loads(self._mark("thinnable") or "[]"))
        if not addresses:
            return False
        for (first_id,) in self._db.execute("SELECT first_id FROM chunk WHERE thinned = 0 ORDER BY first_id").fetchall():
            rows = self._unpack(first_id)
            keep, gone = _thin(rows, addresses)
            if not gone:
                self._db.execute("UPDATE chunk SET thinned = 1 WHERE first_id = ?", (first_id,))
                continue
            self._rewrite(first_id, keep, thinned=1)
            self._mark_thinned(gone)
            self._bump("thinned", len(gone))
            self._count_rows_again()
            return True
        return False

    def _count_rows_again(self) -> None:
        self._rows = None
        self._count_rows()

    def _mark_thinned(self, gone: list[Row]) -> None:
        start = min(datetime.fromisoformat(r.ts) for r in gone)
        end = max(datetime.fromisoformat(r.ts) for r in gone) + timedelta(microseconds=1)
        addresses, removed = {r.address for r in gone}, len(gone)
        for row in self._db.execute("SELECT start, stop, addresses, removed FROM thinned").fetchall():
            start = min(start, datetime.fromisoformat(row[0]))
            end = max(end, datetime.fromisoformat(row[1]))
            addresses |= set(json.loads(row[2]))
            removed += row[3]
        self._db.execute("DELETE FROM thinned")
        self._db.execute("INSERT INTO thinned(start, stop, addresses, removed) VALUES (?, ?, ?, ?)",
                         (start.isoformat(), end.isoformat(), json.dumps(sorted(addresses)[:MAX_GAP_ADDRESSES]),
                          removed))

    def thinned_stretches(self) -> list[dict[str, Any]]:
        with self._lock:
            got = self._db.execute("SELECT start, stop, addresses, removed FROM thinned ORDER BY start").fetchall()
        return [{"start": a, "end": b, "reason": THINNED_REASON, "addresses": json.loads(x), "removed": n}
                for a, b, x, n in got]

    def thinned_sent(self, sent: Iterable[dict[str, Any]]) -> None:
        """Forget the marks the server took. One that grew meanwhile stays and is sent again."""
        with self._lock:
            self._db.executemany("DELETE FROM thinned WHERE start = ? AND stop = ? AND removed = ?",
                                 [(g["start"], g["end"], g["removed"]) for g in sent])
            self._db.commit()

    def _evict(self, over: int, now: float) -> bool:
        self._count_rows()
        victims = self._oldest(over, kept=False)
        by_address: dict[str, list[Row]] = defaultdict(list)
        for row in victims:
            by_address[row.address].append(row)
        gone: list[Row] = []                     # rows deleted for good
        lost: list[Row] = []                     # of those, the ones nothing else holds
        carry: list[Row] = []                    # rows that become the carried value
        for address, mine in by_address.items():
            held = [Row(*r) for r in self._db.execute(
                f"SELECT {COLUMNS} FROM signal WHERE kept = 1 AND address = ?", (address,))]
            newest = max(held + mine, key=lambda r: (datetime.fromisoformat(r.ts), -r.id))   # a tie: the older row
            if all(r.id != newest.id for r in held):
                carry.append(newest)
            for r in held + mine:
                if r.id != newest.id:
                    gone.append(r)
                    if r.ts != newest.ts:
                        lost.append(r)
        self._delete_ids([r.id for r in gone] + [r.id for r in carry])
        self._db.executemany(f"INSERT INTO signal ({COLUMNS}, kept) VALUES (?, ?, ?, ?, ?, ?, ?, 1)", carry)
        self._count_rows_again()
        if gone:        # every row taken in and never to be sent is counted, so sent + dropped accounts for all of them
            self._bump("dropped", len(gone))
        if not lost:
            return True
        young = sum(1 for r in lost if r.read_at is not None and now - r.read_at < self.min_retention_s)
        if young:
            self._bump("early_evicted", young)
        starts = [datetime.fromisoformat(r.ts if r.gap_at is None else r.gap_at) for r in lost if r.gap_at != ""]
        if starts:
            start = min(starts)
            end = max(max(datetime.fromisoformat(r.ts) for r in victims), start + timedelta(microseconds=1))
            self._grow_drop_gap(start, end, {r.address for r in lost})
        return True

    # ---- how fast it fills --------------------------------------------------------------------------

    def _measure(self, rows: list[tuple], read_at: float) -> None:
        self._counted += len(rows)
        if len(self._recent) < 1_000:
            self._recent += [Row(len(self._recent) + i + 1, *r, None) for i, r in enumerate(rows)]
        if self._since is None:
            self._since, self._counted = read_at, 0
            return
        elapsed = read_at - self._since
        if elapsed < RATE_EVERY_S:
            return
        size, n = self._db.execute("SELECT COALESCE(SUM(length(data)), 0), COALESCE(SUM(n), 0) FROM "
                                   "(SELECT data, n FROM chunk ORDER BY first_id DESC LIMIT 20)").fetchone()
        if not n:
            size, n = len(pack.encode(self._recent)), len(self._recent)
        per_s = self._counted / elapsed
        before = json.loads(self._mark("rate") or "null")
        if before and read_at - before["at"] < 10 * RATE_EVERY_S:
            per_s = (per_s + before["per_s"]) / 2
        value = json.dumps({"per_s": per_s, "bytes": round(size / n * 1.1, 2), "at": read_at})   # 1.1: page overhead
        self._db.execute("INSERT INTO mark(name, value) VALUES ('rate', ?) "
                         "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (value,))
        self._since, self._counted, self._recent = read_at, 0, []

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

    # ---- when the source was being read (brief 368) -------------------------------------------------

    def reading_good(self, at: datetime, *, since: Optional[datetime] = None) -> None:
        """The source is being read and was well at `at`. Opens a stretch when none is open (from `since` when what was
        missed came back), and writes how far it got often enough that a power cut costs under a minute."""
        with self._lock:
            row = self._db.execute("SELECT id, until FROM reading WHERE ended IS NULL").fetchone()
            self._read_good = at
            if row is None:
                start = at if since is None else min(since, at)
                self._db.execute("INSERT INTO reading(id, start, until) VALUES (?, ?, ?)",
                                 (str(uuid.uuid4()), start.isoformat(), at.isoformat()))
            elif (at - datetime.fromisoformat(row[1])).total_seconds() >= READING_WRITE_S:
                self._db.execute("UPDATE reading SET until = ? WHERE id = ?", (at.isoformat(), row[0]))
            else:
                return
            self._db.commit()

    def _write_read_good(self) -> None:
        if self._read_good is not None:
            row = self._db.execute("SELECT id, until FROM reading WHERE ended IS NULL").fetchone()
            if row and self._read_good > datetime.fromisoformat(row[1]):
                self._db.execute("UPDATE reading SET until = ? WHERE id = ?", (self._read_good.isoformat(), row[0]))

    def reading_end(self, why: str) -> None:
        """Reading ended at the last good moment. Nothing open: nothing changes."""
        with self._lock:
            self._write_read_good()
            self._db.execute("UPDATE reading SET ended = ? WHERE ended IS NULL", (why,))
            self._db.commit()
            self._read_good = None

    def reading_recover(self) -> None:
        """At start: a stretch still open was cut off with the PC (or the program). It ends where it was last written."""
        with self._lock:
            self._db.execute("UPDATE reading SET ended = 'power_off' WHERE ended IS NULL")
            self._db.commit()
            self._read_good = None

    def reading_last_end(self) -> Optional[datetime]:
        with self._lock:
            got = self._db.execute("SELECT until FROM reading").fetchall()
        return max((datetime.fromisoformat(r[0]) for r in got), default=None)

    def reading_unsent(self, limit: int = READING_PER_SEND) -> list[dict[str, Any]]:
        """The stretches the server does not have as they are now, oldest first."""
        with self._lock:
            self._write_read_good()
            self._db.commit()
            got = self._db.execute("SELECT id, start, until, ended, sent FROM reading").fetchall()
        out = [{"id": i, "start": a, "until": b, "ended": e} for i, a, b, e, sent in got
               if sent != json.dumps([b, e])]
        out.sort(key=lambda r: datetime.fromisoformat(r["start"]))
        return out[:limit]

    def reading_sent(self, sent: Iterable[dict[str, Any]]) -> None:
        """The server has these. Ended ones are forgotten, but the newest: the next may carry on from it."""
        with self._lock:
            self._db.executemany("UPDATE reading SET sent = ? WHERE id = ?",
                                 [(json.dumps([r["until"], r["ended"]]), r["id"]) for r in sent])
            got = self._db.execute("SELECT id, until, ended, sent FROM reading").fetchall()
            newest = max(got, key=lambda r: datetime.fromisoformat(r[1]), default=None)
            self._db.executemany("DELETE FROM reading WHERE id = ?",
                                 [(i,) for i, until, ended, was in got if ended is not None and i != newest[0]
                                  and was == json.dumps([until, ended])])
            self._db.commit()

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

    def split_lanes(self, now: Optional[float] = None, *, after_s: float = BACKLOG_AFTER_S) -> None:
        """Start (or move, or end) the live lane: see the module text."""
        now = time.time() if now is None else now
        with self._lock:
            live = self._mark("live_from")
            if live is not None and not self._oldest(1, 0, int(live) - 1):
                self._db.execute("DELETE FROM mark WHERE name = 'live_from'")
                live = None
            if live is not None:             # brief 363: two hours of values in the live lane are not "live"
                after_s = min(after_s, LIVE_MOVES_S)
            first = self._oldest(1, int(live or 0), kept=False)
            if first and first[0].read_at is not None and now - first[0].read_at > after_s:
                fresh = self._db.execute("SELECT MIN(id) FROM signal WHERE read_at >= ?", (now - LIVE_KEEPS_S,))
                start = fresh.fetchone()[0]
                if start is None:
                    got = self._db.execute("SELECT seq FROM sqlite_sequence WHERE name = 'signal'").fetchone()
                    start = (got[0] if got else 0) + 1
                if start > int(live or 0):
                    self._db.execute("INSERT INTO mark(name, value) VALUES ('live_from', ?) "
                                     "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (str(start),))
            self._db.commit()

    def next_batch(self, limit: int, *, live: bool = False) -> Optional[dict[str, Any]]:
        """The lane's open batch (same id and rows as before, even after a restart), else a new one of up to `limit`
        rows. Returns {batch_id, seq, ids, items} or None when the lane is empty. Items carry `ts_source`."""
        lane = int(live)
        with self._lock:
            b = self._db.execute("SELECT batch_id, seq, first_id, last_id FROM batch WHERE lane = ?",
                                 (lane,)).fetchone()
            if b is None:
                split = self._mark("live_from")
                other = self._db.execute("SELECT first_id, last_id FROM batch WHERE lane = ?", (1 - lane,)).fetchone()
                if live:
                    if split is None:
                        return None
                    lo, hi = max(int(split), other[1] + 1 if other else 0), EVERY
                else:
                    lo, hi = 0, EVERY if split is None else int(split) - 1
                    if other:
                        hi = min(hi, other[0] - 1)
                got = self._oldest(limit, lo, hi)
                if not got:
                    return None
                seq = self._stat("seq") + 1
                self._db.execute("INSERT INTO stats(name, value) VALUES ('seq', ?) "
                                 "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (seq,))
                b = (uuid.uuid4().hex, seq, got[0].id, got[-1].id)
                self._db.execute("INSERT INTO batch(batch_id, seq, first_id, last_id, lane) VALUES (?, ?, ?, ?, ?)",
                                 (*b, lane))
                self._db.commit()
            rows = self._oldest(EVERY, b[2], b[3])
        return {"batch_id": b[0], "seq": b[1], "ids": [r.id for r in rows],
                "items": [{"address": r.address, "ts": r.ts, "value": json.loads(r.value), "ts_source": r.ts_source}
                          for r in rows]}

    def ack(self, batch_id: str) -> None:
        """The API accepted (or permanently rejected) this batch: drop its rows and the frozen record."""
        with self._lock:
            b = self._db.execute("SELECT first_id, last_id, lane FROM batch WHERE batch_id = ?", (batch_id,)).fetchone()
            if not b:
                return
            self._delete_range(b[0], b[1])
            self._db.execute("DELETE FROM batch WHERE batch_id = ?", (batch_id,))
            if not b[2]:                                     # the oldest got through: this run of drops is over
                self._db.execute("DELETE FROM mark WHERE name = 'drop_gap'")
            self._db.commit()
            self._give_back()

    def _give_back(self) -> None:
        """After a long outage the file is large and empty: return the space."""
        free, size = (self._db.execute(f"PRAGMA {p}").fetchone()[0] for p in ("freelist_count", "page_size"))
        if free * size > VACUUM_OVER:
            self._count_rows()
            if not self._rows:
                self._db.execute("VACUUM")

    def shrink(self, batch_id: str, drop_ids: list[int]) -> None:
        """Remove rows that can never be sent (not JSON) from the open batch; the id stays, the rows are gone."""
        with self._lock:
            self._delete_ids(drop_ids)
            self._db.commit()

    # ---- older API, kept (no frozen batch) ---------------------------------------------------------

    def batch(self, limit: int) -> tuple[list[int], list[dict[str, Any]]]:
        with self._lock:
            got = self._oldest(limit)
        return [r.id for r in got], [{"address": r.address, "ts": r.ts, "value": json.loads(r.value)} for r in got]

    def delete(self, ids: list[int]) -> None:
        if not ids:
            return
        with self._lock:
            self._delete_ids(ids)
            self._db.commit()

    # ---- health ---------------------------------------------------------------------------------

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT (SELECT COUNT(*) FROM signal) + "
                                        "(SELECT COALESCE(SUM(n), 0) FROM chunk)").fetchone()[0])

    def _first(self, column: str) -> Any:
        """`column` (ts or read_at) of the oldest row waiting."""
        found = [r for r in (
            self._db.execute(f"SELECT id, {column} FROM signal WHERE {column} IS NOT NULL ORDER BY id LIMIT 1").fetchone(),
            self._db.execute(f"SELECT first_id, {column} FROM chunk WHERE {column} IS NOT NULL "
                             "ORDER BY first_id LIMIT 1").fetchone()) if r]
        return min(found)[1] if found else None

    def oldest_ts(self) -> Optional[str]:
        with self._lock:
            return self._first("ts")

    def lag_seconds(self, now: Optional[float] = None) -> float:
        """Age of the oldest value still waiting to go out (0 when the buffer is empty)."""
        now = time.time() if now is None else now
        with self._lock:
            read_at = self._first("read_at")
        return max(0.0, now - read_at) if read_at is not None else 0.0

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


def _thin(rows: list[Row], addresses: set[str]) -> tuple[list[Row], list[Row]]:
    """(kept, removed): of each thinnable address and minute, the first, last, lowest and highest value stay as they
    were. Anything that is not a plain number stays."""
    groups: dict[tuple[str, int], list[tuple[float, Row]]] = defaultdict(list)
    for r in rows:
        if r.address not in addresses:
            continue
        try:
            value = json.loads(r.value)
            minute = int(datetime.fromisoformat(r.ts).timestamp() // THIN_BUCKET_S)
        except (ValueError, OverflowError, OSError):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            groups[r.address, minute].append((value, r))
    gone: set[int] = set()
    for mine in groups.values():
        stay = {mine[0][1].id, mine[-1][1].id, min(mine, key=lambda x: x[0])[1].id, max(mine, key=lambda x: x[0])[1].id}
        gone |= {r.id for _, r in mine if r.id not in stay}
    return [r for r in rows if r.id not in gone], [r for r in rows if r.id in gone]


__all__ = ["DROPPED_REASON", "MIN_RETENTION_S", "SignalBuffer", "THINNED_REASON", "plant_local_to_utc"]
