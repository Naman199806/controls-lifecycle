"""The two file channels: a SQL stop table and a watched folder of CSV stop-log exports.

    SQL:  the plant's stop table (SQLite) -> the collector's allow-listed read-only SELECT (collector.sql) -> a CSV in the
          watched folder -> the collector's folder agent -> POST /jobs/ingest
    CSV:  the MES drops a stop-log export into the watched folder -> the same agent -> POST /jobs/ingest

The upload endpoint is a recorder (it keeps what the agent sent). What "the API stored" is then read with the API's own
safe table readers and mapping rules (`parser.tables`, `rules.table_mapping`), the code that turns an uploaded stop log into stop
history. The agent runs on a virtual clock (`tick(now)`), so the "wait until the file is stable" rule is exercised without waiting.
"""
from __future__ import annotations

import csv
import hashlib
import io
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import httpx
from collector.agent import Collector
from collector.client import ApiClient
from collector.config import parse_config
from collector.sql.allowlist import AllowList
from collector.sql.export import export_csv
from collector.sql.source import SqlSource

from plantsim.compare import StoredStop
from plantsim.line import GroundTruth, Segment

HEADERS = ["StopID", "EquipmentName", "StartTime", "EndTime", "DurationSec", "StopCode", "StopReason"]
MACHINE = "FILLER_03"
SQL_QUERY = ("SELECT id AS StopID, machine AS EquipmentName, started_at AS StartTime, ended_at AS EndTime, "
             "duration_s AS DurationSec, code AS StopCode, reason AS StopReason FROM stops "
             "WHERE ended_at > :since ORDER BY ended_at")
TICK_SECONDS = 30.0
EXPORT_EVERY_MIN = 120.0
SQL_EVERY_MIN = 30.0


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@dataclass
class FileEvidence:
    uploads: list = field(default_factory=list)          # (filename, bytes) the API received
    written: dict = field(default_factory=dict)          # path -> sha256 of what the plant side wrote
    exports: dict = field(default_factory=lambda: {"csv": 0, "sql": 0})
    sql_failures: int = 0
    sql_rows_expected: list = field(default_factory=list)
    db_path: Optional[Path] = None
    drop: Optional[Path] = None
    local_zone: Optional[str] = None
    audit: list = field(default_factory=list)
    half_seen_by_agent: int = 0


class FileChannels:
    def __init__(self, sc, truth: GroundTruth, workdir: Path) -> None:
        self.sc, self.truth, self.workdir = sc, truth, workdir
        self.ev = FileEvidence()
        self.drop = workdir / "drop"
        self.sqldir = self.drop / "sql"
        self.sqldir.mkdir(parents=True, exist_ok=True)
        self.ev.drop = self.drop
        dst = sc.of("dst_change")
        self.zone = ZoneInfo(str(dst[0].get("zone", "America/Chicago"))) if dst else None
        self.ev.local_zone = str(self.zone) if self.zone else None
        self.want_sql, self.want_csv = "sql" in sc.channels, "csv" in sc.channels
        self._ended: list[Segment] = []                  # stops that ended and are not yet exported to CSV
        self._rows_pending: list = []                    # sql inserts held back while the table is locked
        self._csv_cursor = truth.start
        self._sql_watermark = ""
        self._next_csv = truth.start + timedelta(minutes=EXPORT_EVERY_MIN)
        self._next_sql = truth.start + timedelta(minutes=SQL_EVERY_MIN)
        self._locker: Optional[sqlite3.Connection] = None
        self._now = 0.0
        self._half_done = False
        self.db = workdir / "plant.db"
        self.ev.db_path = self.db
        self._insert_id = 0
        if self.want_sql:
            con = sqlite3.connect(self.db)
            con.execute("CREATE TABLE stops (id INTEGER PRIMARY KEY, machine TEXT, started_at TEXT, ended_at TEXT, "
                        "duration_s INTEGER, code TEXT, reason TEXT)")
            con.commit()
            con.close()
        self.sql = SqlSource(self._connect_ro, AllowList.from_mapping(
            {"stops_since": {"sql": SQL_QUERY, "params": ["since"], "entity": "stops"}}), dialect="sqlite")
        self.agent = self._agent()

    # ---- the collector's folder agent -------------------------------------------------------------

    def _agent(self) -> Collector:
        cfg = parse_config({"api_url": "https://api.plantsim.test", "api_key_env": "COLLECTOR_API_KEY",
                            "folders": [str(self.drop), str(self.sqldir)], "include": ["*.csv"], "stable_seconds": 10,
                            "state_dir": str(self.workdir / "agent-state"), "poll_jobs": False}, base_dir=self.workdir)

        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST" and req.url.path == "/jobs/ingest":
                body = req.read()
                start = body.find(b"\r\n\r\n") + 4
                end = body.rfind(b"\r\n--")
                name = body[:start].split(b'filename="')[1].split(b'"')[0].decode()
                self.ev.uploads.append((name, body[start:end]))
                return httpx.Response(202, json={"job_id": f"job-{len(self.ev.uploads)}"})
            return httpx.Response(404)

        return Collector(cfg, ApiClient(cfg.api_url, "plantsim-key", transport=httpx.MockTransport(handler)))

    def tick(self) -> None:
        self._now += TICK_SECONDS
        self.agent.tick(self._now)

    def audit(self) -> list[dict]:
        p = self.agent.cfg.audit_path
        return [] if not p.is_file() else [__import__("json").loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x]

    # ---- the plant side ------------------------------------------------------------------------------

    def _connect_ro(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.1)
        con.execute("PRAGMA query_only = ON")
        return con

    def _wall(self, t: datetime) -> str:
        if self.zone is not None:                       # a stop log written in the plant's local clock, no zone on it
            t = t.astimezone(self.zone).replace(tzinfo=None)
        return t.strftime("%Y-%m-%d %H:%M:%S")

    def _row(self, i: int, s: Segment) -> list:
        return [i, MACHINE, self._wall(s.start), self._wall(s.end), int(s.seconds), s.reason_code or "",
                s.reason_text or ""]

    def stop_ended(self, s: Segment) -> None:
        self._ended.append(s)
        if not self.want_sql:
            return
        self._insert_id += 1
        row = self._row(self._insert_id, s)
        if self._locker is not None:
            self._rows_pending.append(row)             # the plant's own writer is mid-transaction: nothing is committed yet
        else:
            self._insert([row])

    def _insert(self, rows: list) -> None:
        con = sqlite3.connect(self.db)
        con.executemany("INSERT INTO stops VALUES (?,?,?,?,?,?,?)", rows)
        con.commit()
        con.close()
        self.ev.sql_rows_expected += [list(r) for r in rows]

    def lock_table(self) -> None:
        self._locker = sqlite3.connect(self.db, isolation_level=None)
        self._locker.execute("BEGIN EXCLUSIVE")

    def unlock_table(self) -> None:
        if self._locker is not None:
            self._locker.execute("ROLLBACK")
            self._locker.close()
            self._locker = None
        if self._rows_pending:
            rows, self._rows_pending = self._rows_pending, []
            self._insert(rows)

    def _write(self, path: Path, data: bytes) -> None:
        path.write_bytes(data)
        self.ev.written[str(path)] = sha(data)

    def _csv_bytes(self, stops: list[Segment], first_id: int) -> bytes:
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\r\n")
        w.writerow(HEADERS)
        for i, s in enumerate(stops):
            w.writerow(self._row(first_id + i, s))
        return out.getvalue().encode("utf-8")

    def due(self, ts: datetime) -> None:
        """Run the plant's schedules that fall due: the MES export every two hours, the collector's SQL query every half hour."""
        while self.want_csv and ts >= self._next_csv:
            self.csv_export(self._next_csv)
            self._next_csv += timedelta(minutes=EXPORT_EVERY_MIN)
        while self.want_sql and ts >= self._next_sql:
            self.sql_export()
            self._next_sql += timedelta(minutes=SQL_EVERY_MIN)

    def csv_export(self, ts: datetime, *, final: bool = False) -> None:
        batch = [s for s in self._ended if s.end <= ts]
        self._ended = [s for s in self._ended if s.end > ts]
        if not batch:
            return
        n = self.ev.exports["csv"] = self.ev.exports["csv"] + 1
        data = self._csv_bytes(batch, 1000 * n)
        path = self.drop / f"mes_stops_{n:03d}.csv"
        faults = {f.type for f in self.sc.faults}
        if "csv_half_written" in faults and n == 2 and not self._half_done:
            self._half_done = True
            cut = len(data) // 2
            self._write(path, data[:cut])              # the MES is still writing: half a row at the end
            self.tick()                                # the agent looks now and must not take it
            self.ev.half_seen_by_agent = sum(1 for n_, b in self.ev.uploads if n_ == path.name)
        self._write(path, data)
        if "csv_twice" in faults and n == 2:
            self._write(self.drop / f"mes_stops_{n:03d} (copy).csv", data)       # dropped a second time under another name

    def sql_export(self) -> None:
        try:
            _, rows = self.sql.run("stops_since", {"since": self._sql_watermark})
        except sqlite3.OperationalError:
            self.ev.sql_failures += 1                   # locked: the collector tries again at the next run
            return
        if not rows:
            return
        n = self.ev.exports["sql"] = self.ev.exports["sql"] + 1
        export_csv(self.sql, "stops_since", self.sqldir, {"since": self._sql_watermark})
        self._sql_watermark = max(str(r[3]) for r in rows)

    def finish(self, ts: datetime) -> None:
        if self.want_csv:
            self.csv_export(ts + timedelta(seconds=1), final=True)
        if self.want_sql:
            self.sql_export()

    def settle(self, ticks: int = 6) -> None:
        for _ in range(ticks):
            self.tick()

    # ---- what the API ends up with ----------------------------------------------------------------------

    def stored(self, channel: str) -> list[StoredStop]:
        from parser.tables import read_tables
        from rules import table_mapping as tm
        prefix = "mes_stops_" if channel == "csv" else "stops_since-"
        out: list[StoredStop] = []
        for name, data in self.ev.uploads:
            if not name.startswith(prefix):
                continue
            f = read_tables(data, name)
            t = f.sheet(None)
            p = tm.propose_mapping(t, "stops", machines=["Filler 03"])
            conv = tm.convert(t, "stops", tm.check_mapping(t.headers, {c.header: c.field or tm.NOTES for c in p.columns},
                                                          "stops"), source_name=name)
            for r in conv.stops:
                out.append(StoredStop(r.start.replace(tzinfo=r.start.tzinfo or __import__("datetime").timezone.utc),
                                      r.end.replace(tzinfo=r.end.tzinfo or __import__("datetime").timezone.utc),
                                      r.fault_code or None, None))
        return sorted(out, key=lambda s: s.start)

    def close(self) -> None:
        self.unlock_table()
        self.agent.client.close()
        self.agent.outbox.close()


__all__ = ["FileChannels", "FileEvidence", "HEADERS", "MACHINE"]


# ---- checks ---------------------------------------------------------------------------------------------

def file_checks(sc, truth: GroundTruth, ev) -> list:
    from datetime import timezone

    from plantsim.compare import (Check, TrueStop, availability, check_availability, check_stops)

    fc: FileChannels = ev.files
    out: list[Check] = []
    audit = fc.audit()

    def local(t: datetime) -> datetime:
        return t.astimezone(fc.zone).replace(tzinfo=timezone.utc) if fc.zone else t

    tstops = [TrueStop(local(s.start), local(s.end), s.reason_code) for s in truth.stops]
    for ch in ("sql", "csv"):
        if ch not in sc.channels:
            continue
        stored = fc.stored(ch)
        label = {"sql": "SQL stop table", "csv": "CSV stop-log folder"}[ch]
        out.append(check_stops(f"{label}: no lost or duplicate stops", tstops, stored))
        a, b = local(truth.start), local(truth.end)
        out.append(check_availability(f"{label}: availability", availability([(s.start, s.end) for s in tstops], a, b),
                                      availability([(s.start, s.end) for s in stored], a, b)))
    if fc.zone:
        out.append(Check("known limitation: file times are read as written", True,
                         f"the export was written in {fc.zone} wall-clock time with no zone, and it is stored as written "
                         "(not converted to UTC); across the 2 a.m. change the stored times sit 5 to 6 hours off true UTC",
                         "exports must carry UTC or an offset; the importer does not guess the plant's zone"))
    # nothing may be uploaded twice, and a half-written file must never reach the API
    names = [n for n, _ in ev.files.ev.uploads]
    shas = [sha(b) for _, b in ev.files.ev.uploads]
    out.append(Check("each export is uploaded once", len(shas) == len(set(shas)) and bool(shas),
                     f"{len(shas)} upload(s), {len(set(shas))} different file(s), {len(audit) and sum(1 for a in audit if a.get('event') == 'file_duplicate')} "
                     "duplicate(s) recognised by content"))
    if sc.has("csv_twice"):
        dup = sum(1 for a in audit if a.get("event") == "file_duplicate")
        out.append(Check("the same CSV dropped twice is stored once", dup >= 1 and len(shas) == len(set(shas)),
                         f"{dup} copy recognised by its content hash and not uploaded again"))
    if sc.has("csv_half_written"):
        sizes_ok = all(b.endswith(b"\n") for _, b in ev.files.ev.uploads)
        out.append(Check("a half-written CSV is never uploaded", sizes_ok and fc.ev.half_seen_by_agent == 0,
                         "the agent waited until the file stopped changing; every upload ends on a whole row"))
    if sc.has("sql_locked"):
        out.append(Check("a locked SQL table is retried, not lost", fc.ev.sql_failures > 0,
                         f"{fc.ev.sql_failures} export attempt(s) found the table locked and waited for the next run"))
    # read-only toward the plant
    changed = [p for p, h in fc.ev.written.items() if Path(p).is_file() and sha(Path(p).read_bytes()) != h]
    extra = [p.name for p in fc.drop.rglob("*") if p.is_file() and str(p) not in fc.ev.written and p.parent != fc.sqldir]
    rows = []
    if fc.want_sql:
        con = sqlite3.connect(fc.db)
        rows = [list(r) for r in con.execute("SELECT * FROM stops ORDER BY id")]
        con.close()
    db_ok = (not fc.want_sql) or rows == sorted(fc.ev.sql_rows_expected, key=lambda r: r[0])
    out.append(Check("zero write attempts to the plant files", not changed and not extra and db_ok,
                     "the stop table and every dropped file are exactly as the plant left them" if not (changed or extra) and db_ok
                     else f"changed {changed}, extra {extra}, table intact {db_ok}"))
    errors = [a for a in audit if a.get("event") in ("tick_error", "file_unreadable")]
    out.append(Check("the folder agent never crashed", not errors and not any(a.get("event") == "upload_abandoned" for a in audit),
                     "no tick errors, no abandoned upload" if not errors else f"{errors[:2]}"))
    return out
