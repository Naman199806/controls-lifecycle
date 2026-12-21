"""Simulated historians: a PI Web API and an InfluxDB v2 holding 90 days of one sample packaging line (SYNTHETIC).

Both answer from the same series, built from the simulated line's ground truth (`plantsim.line`), so a backfill can be checked
against what really happened. They are in-process `httpx.MockTransport` handlers: nothing listens on a port, nothing leaves the
machine. Every request is logged, and anything that is not a read (a PI POST / PUT / DELETE, an Influx request other than the
query API, a Flux query that writes) is recorded in `writes` and refused, the same read-only proof the other servers give.

Tags of the sample line `Line1`, machine `Filler`: State (PLC code: 1 running, 0 stopped, 2 idle, 3 faulted), Running (true while
running), FaultCode (text, "OK" when none),
GoodCount, RejectCount (cumulative counters), sampled on the line's own change points and on a regular tick.
"""
from __future__ import annotations

import bisect
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import unquote

import httpx

from plantsim.line import PLC_CODE, DEFAULT_START, GroundTruth, LineSpec, Segment, _segments

UTC = timezone.utc
DAYS = 90
SERVER = "SAMPLEPI"
MACHINE = "Filler"
TAGS = ("State", "Running", "FaultCode", "GoodCount", "RejectCount")
UNITS = {"GoodCount": "parts", "RejectCount": "parts"}
DESCRIPTIONS = {"State": "Machine state, PLC code", "Running": "Machine running", "FaultCode": "Active fault code (OK when none)", "GoodCount": "Good part counter",
                "RejectCount": "Reject part counter"}
POINT_TYPES = {"State": "Int32", "Running": "Digital", "FaultCode": "String", "GoodCount": "Int32", "RejectCount": "Int32"}
LABEL = "SAMPLE DATA: a simulated historian, not a real plant"


def ninety_days(seed: int = 7, days: int = DAYS, start: datetime = DEFAULT_START) -> GroundTruth:
    """The line's ground truth over `days` days. Built from the segments only: the full event timeline is quadratic in length."""
    spec = LineSpec(seed=seed, hours=24.0 * days, start=start)
    return GroundTruth(spec=spec, segments=tuple(_segments(spec)))


@dataclass
class Series:
    times: list[datetime] = field(default_factory=list)
    values: list[Any] = field(default_factory=list)

    def add(self, ts: datetime, value: Any) -> None:
        self.times.append(ts)
        self.values.append(value)

    def window(self, start: datetime, end: datetime, limit: int) -> list[tuple[datetime, Any]]:
        i, j = bisect.bisect_left(self.times, start), bisect.bisect_left(self.times, end)
        return list(zip(self.times[i:j], self.values[i:j]))[:limit]


def build_series(gt: GroundTruth) -> dict[str, Series]:
    """State and fault code at each segment start; counters on a regular tick and at every segment end. Same formula as
    `GroundTruth.counts_at`, with a running total instead of a scan per reading."""
    spec = gt.spec
    state, running, fault, good, reject = Series(), Series(), Series(), Series(), Series()
    run_before: dict[datetime, float] = {}
    total = 0.0
    bounds: list[tuple[Segment, float]] = []
    for s in gt.segments:
        bounds.append((s, total))
        if s.state == "running":
            total += (s.end - s.start).total_seconds()

    def run_seconds(t: datetime, i: int) -> float:
        seg, before = bounds[i]
        return before + (min(seg.end, t) - seg.start).total_seconds() if seg.state == "running" and t > seg.start else before

    def counts(t: datetime, i: int) -> tuple[int, int]:
        parts = run_seconds(t, i) * spec.rate_per_min / 60.0
        return int(parts * (1 - spec.reject_rate)), int(parts * spec.reject_rate)

    tick = timedelta(minutes=spec.tick_minutes)
    grid = gt.start
    for i, (s, _) in enumerate(bounds):
        state.add(s.start, PLC_CODE[s.state])
        running.add(s.start, s.state == "running")
        fault.add(s.start, s.reason_code or "OK")
        while grid <= s.end:
            if grid >= s.start:
                g, r = counts(grid, i)
                good.add(grid, g)
                reject.add(grid, r)
            grid += tick
        g, r = counts(s.end, i)
        if not good.times or good.times[-1] != s.end:
            good.add(s.end, g)
            reject.add(s.end, r)
    for ser in (good, reject):                      # a segment end can land between grid ticks: keep time order
        order = sorted(range(len(ser.times)), key=ser.times.__getitem__)
        ser.times, ser.values = [ser.times[k] for k in order], [ser.values[k] for k in order]
    return {"State": state, "Running": running, "FaultCode": fault, "GoodCount": good, "RejectCount": reject}


def _iso(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _when(text: str, now: datetime, first: datetime) -> datetime:
    text = unquote(text).strip()
    m = re.fullmatch(r"\*(?:-(\d+)([smhd]))?", text)
    if m:
        n, unit = m.groups()
        return now - timedelta(**{"seconds" if unit == "s" else "minutes" if unit == "m" else "hours" if unit == "h" else "days": int(n)}) if n else now
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


class HistorianSim:
    """`pi_transport()` and `influx_transport()` for `ReadOnlyHttp` / `InfluxReadOnlyHttp(transport=...)`."""

    def __init__(self, truth: Optional[GroundTruth] = None, *, bucket: str = "plant", org: str = "sample-org",
                 token: str = "sample-token", bad_every: int = 0) -> None:
        self.truth = truth or ninety_days()
        self.series = build_series(self.truth)
        self.bucket, self.org, self.token = bucket, org, token
        self.now = self.truth.end
        self.bad_every = bad_every                    # every Nth GoodCount reading carries bad quality (0 = never)
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.writes: list[str] = []
        self.fail_next = 0                            # the next N requests answer 503 (a restart, an outage)
        self.pages_served = 0

    # ---- ground truth, for tests --------------------------------------------------------------------

    def values(self, tag: str) -> list[tuple[datetime, Any]]:
        s = self.series[tag]
        return list(zip(s.times, s.values))

    @property
    def point_paths(self) -> dict[str, str]:
        return {t: f"\\\\{SERVER}\\{MACHINE}.{t}" for t in TAGS}

    # ---- shared -------------------------------------------------------------------------------------

    def _log(self, r: httpx.Request) -> Optional[httpx.Response]:
        self.requests.append((r.method, r.url.path, dict(r.url.params)))
        if r.method != "GET" and not (r.method == "POST" and r.url.path.endswith("/api/v2/query")):
            self.writes.append(f"{r.method} {r.url.path}")
            return httpx.Response(405, json={"error": "read-only historian"})
        if self.fail_next > 0:
            self.fail_next -= 1
            return httpx.Response(503, json={"error": "historian restarting"})
        return None

    # ---- PI Web API ---------------------------------------------------------------------------------

    def pi_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._pi)

    def _pi(self, r: httpx.Request) -> httpx.Response:
        if (early := self._log(r)) is not None:
            return early
        p, q = r.url.path, dict(r.url.params)
        if p.endswith("/dataservers"):
            return httpx.Response(200, json={"Items": [{"WebId": "F1DSsample", "Name": SERVER}]})
        if p.endswith("/dataservers/F1DSsample/points"):
            items = [{"WebId": f"P1{t}", "Name": f"{MACHINE}.{t}", "Path": self.point_paths[t], "Descriptor": DESCRIPTIONS[t],
                      "EngineeringUnits": UNITS.get(t, ""), "PointType": POINT_TYPES[t]} for t in TAGS]
            return httpx.Response(200, json={"Items": items})
        if p.endswith("/points"):
            for t, path in self.point_paths.items():
                if q.get("path") == path:
                    return httpx.Response(200, json={"WebId": f"P1{t}", "Name": f"{MACHINE}.{t}", "Path": path})
            return httpx.Response(404, json={"Errors": ["point not found"]})
        m = re.search(r"/streams/P1(\w+)/(value|recorded)$", p)
        if not m or m.group(1) not in self.series:
            return httpx.Response(404, json={"Errors": ["not found"]})
        tag, what = m.groups()
        ser = self.series[tag]
        if what == "value":
            ts, v = ser.times[-1], ser.values[-1]
            return httpx.Response(200, json={"Timestamp": _iso(ts), "Value": v, "Good": True})
        start = _when(q.get("startTime", "*-10m"), self.now, ser.times[0])
        end = _when(q.get("endTime", "*"), self.now, ser.times[0]) + timedelta(microseconds=1)
        got = ser.window(start, end, int(q.get("maxCount", 1000)))
        self.pages_served += 1
        items = []
        for ts, v in got:
            bad = tag == "GoodCount" and self.bad_every and (int(ts.timestamp()) // 60) % self.bad_every == 0
            items.append({"Timestamp": _iso(ts), "Value": "I/O Timeout" if bad else v, "Good": not bad})
        return httpx.Response(200, json={"Items": items})

    # ---- InfluxDB v2 --------------------------------------------------------------------------------

    def influx_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._influx)

    @staticmethod
    def _csv(tables: list[tuple[list[dict[str, Any]], dict[str, str]]]) -> str:
        """Annotated CSV: one table per series, each with its own column types, as InfluxDB answers."""
        out: list[str] = []
        for n, (rows, types) in enumerate(tables):
            cols = list(types)
            out += ["#datatype,string,long," + ",".join(types[c] for c in cols), "#group,false,false," + ",".join("false" for _ in cols),
                    "#default,_result,," + "," * (len(cols) - 1), ",result,table," + ",".join(cols)]
            out += [",," + str(n) + "," + ",".join("" if r.get(c) is None else str(r[c]).lower() if isinstance(r.get(c), bool) else str(r[c])
                                                   for c in cols) for r in rows]
            out.append("")
        return "\r\n".join(out) + "\r\n"

    @staticmethod
    def _dtype(tag: str) -> str:
        return "string" if tag == "FaultCode" else "boolean" if tag == "Running" else "long"

    def _influx(self, r: httpx.Request) -> httpx.Response:
        if (early := self._log(r)) is not None:
            return early
        if r.url.path.endswith("/health"):
            return httpx.Response(200, json={"name": "influxdb", "status": "pass"})
        if r.headers.get("authorization") != f"Token {self.token}":
            return httpx.Response(401, json={"code": "unauthorized", "message": "unauthorized access"})
        if r.url.params.get("org") != self.org:
            return httpx.Response(404, json={"code": "not found", "message": "organization not found"})
        flux = json.loads(r.content).get("query", "")
        bare = re.sub(r'"(?:[^"\\]|\\.)*"', '""', flux)
        if re.search(r"\b(to|post|import|delete)\b", bare):
            self.writes.append(f"flux: {bare[:80]}")
            return httpx.Response(400, json={"code": "invalid", "message": "this historian is read-only"})
        if f'from(bucket: "{self.bucket}")' not in flux:
            return httpx.Response(404, content=self._csv([([{"error": "bucket not found", "reference": "404"}],
                                                                  {"error": "string", "reference": "string"})]), headers={"content-type": "text/csv"})
        limit = int(re.search(r"limit\(n: (\d+)\)", flux).group(1))
        if "first()" in flux:                                          # the tag list: one row per series
            tables = [([{"_measurement": MACHINE, "_field": t, "_value": self.series[t].values[0]}],
                       {"_measurement": "string", "_field": "string", "_value": self._dtype(t)}) for t in TAGS]
            return httpx.Response(200, content=self._csv(tables[:limit]), headers={"content-type": "text/csv"})
        a, b = (re.search(rf"{k}: ([^,)]+)", flux).group(1) for k in ("start", "stop"))
        field_name = re.search(r'r\["_field"\] == "((?:[^"\\]|\\.)*)"', flux).group(1)
        meas = re.search(r'r\["_measurement"\] == "((?:[^"\\]|\\.)*)"', flux).group(1)
        if meas != MACHINE or field_name not in self.series:
            return httpx.Response(200, content="\r\n", headers={"content-type": "text/csv"})
        start, end = _when(a, self.now, self.series[field_name].times[0]), _when(b, self.now, self.series[field_name].times[0])
        got = self.series[field_name].window(start, end, limit)
        self.pages_served += 1
        dtype = self._dtype(field_name)
        rows = [{"_time": _iso(ts), "_value": v, "_field": field_name, "_measurement": MACHINE} for ts, v in got]
        types = {"_time": "dateTime:RFC3339", "_value": dtype, "_field": "string", "_measurement": "string"}
        return httpx.Response(200, content=self._csv([(rows, types)]), headers={"content-type": "text/csv"})


__all__ = ["DAYS", "HistorianSim", "LABEL", "MACHINE", "SERVER", "TAGS", "build_series", "ninety_days"]
