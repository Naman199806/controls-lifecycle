"""Brief 363: a whole week for a whole plant, really sent: the collector's own buffer and uplink, the real API and
Postgres, on a SIMULATED plant.

    python tests/rehearsal/catch_up_week.py --database-url ... --machines 60 --days 7 --out out/week

The values of the outage are buffered as the installed collector would, then the server is "back": each connection
sends as the service does while new values keep being read. Another company's collector sends beside it and somebody
keeps opening the line's pages. Measured: how long until the numbers are in, how late live values arrive, what the
"catching up" line said against what happened, and whether every stop and every part is there. Exits 1 if a number is
wrong or it took longer than `--fail-hours`; a target missed is reported, not hidden.

Brief 372: also where each upload's time went, the most memory held, and every row as seconds from the start of the data
(`rows.json`), so two versions of the code can be compared (`catch_up_numbers.py`).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import statistics
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from catch_up import (ROLES, Server, company, lines_for, name, per_second, plant, token, values)
from stack import _psycopg_dsn, migrate
from catch_up_numbers import phase_table

from collector.mapping.buffer import SignalBuffer
from collector.mapping.uplink import Uplink
from collector.sources.base import Value
from catch_up_server import _peak_mb

STATES = {2: "idle", 3: "faulted"}
TARGET_HOURS = 2.5
FAIL_HOURS = 3.0
FAIL_PAGE_SECONDS = 5.0           # 95th percentile of a page of the line while it catches up; the slowest is near 1.7 s
LIVE_TARGET_S = 10.0


def fill(buffer: SignalBuffer, line: int, machines: int, origin: datetime, seconds: int) -> int:
    """Buffer `seconds` of one connection's values, a minute at a time, as read then."""
    n, chunk, edge = 0, [], origin + timedelta(seconds=60)
    for address, ts, value in values(line, machines, origin):
        if ts >= edge:
            buffer.add(chunk, now=chunk[-1].ts.timestamp())
            n, chunk, edge = n + len(chunk), [], edge + timedelta(seconds=60)
            if ts >= origin + timedelta(seconds=seconds):
                return n
        chunk.append(Value(address, value, ts))
    return n


def truth(line: int, machines: int, origin: datetime, seconds: int) -> dict[str, Any]:
    """What the plant did: every stop (machine, start, end, state) that ended, and the parts counted."""
    stops, mine = [], [m for m in range(machines) if m % lines_for(machines) == line]
    for m in mine:
        state, since = None, None
        for s in range(m, seconds, 600):
            new = (1, 1, 1, 2, 3)[(s // 600 + m) % 5]
            at = origin + timedelta(seconds=s, microseconds=(s * 7919 + m * 104729) % 200_000)
            if new != state:
                if state in STATES:
                    stops.append((m, since, at))
                state, since = new, at
    return {"stops": stops, "good": len(mine) * (seconds - 1), "machines": len(mine)}


def held(url: str, conn: dict, origin: datetime, seconds: int) -> dict[str, Any]:
    import psycopg

    end = origin + timedelta(seconds=seconds)
    back = {v: k for k, v in conn["machines"].items()}
    with psycopg.connect(_psycopg_dsn(url)) as db:
        stops = db.execute("select machine_id, started_at, ended_at from downtime_event where "
                           "connection_id = %s and ended_at < %s order by 1, 2", (conn["id"], end)).fetchall()
        # the parts of the outage: each period's count that ends inside it
        good = db.execute("select coalesce(sum(good_count), 0) from production_run where connection_id = %s and "
                          "ended_at <= %s", (conn["id"], end)).fetchone()[0]
    return {"stops": [(int(back[str(m)]), a.astimezone(timezone.utc), b.astimezone(timezone.utc))
                      for m, a, b in stops], "good": int(good)}


def rows_from_start(url: str, conns: list[dict], origin: datetime, seconds: int) -> dict[str, list]:
    """Every stop and production period of the first `seconds` of the data, without what differs between two runs (ids,
    the day it ran): the machine's name and seconds from the start."""
    import psycopg

    end = origin + timedelta(seconds=seconds)
    at = lambda t: round((t - origin).total_seconds(), 6)                                   # noqa: E731
    out: dict[str, list] = {"stops": [], "periods": []}
    with psycopg.connect(_psycopg_dsn(url)) as db:
        for c in conns:
            for m, a, b, state, code, text, planned in db.execute(
                    "select m.name, d.started_at, d.ended_at, d.live_state, d.reason_code, d.reason_text, d.planned "
                    "from downtime_event d join machine m on m.id = d.machine_id where d.connection_id = %s and "
                    "d.ended_at < %s order by 1, 2", (c["id"], end)).fetchall():
                out["stops"].append([m, at(a), at(b), state, code, text, planned])
            for m, a, b, good, scrap, shift, ideal in db.execute(
                    "select m.name, p.started_at, p.ended_at, p.good_count, p.scrap_count, p.shift, "
                    "p.ideal_cycle_seconds from production_run p join machine m on m.id = p.machine_id where "
                    "p.connection_id = %s and p.ended_at <= %s order by 1, 2", (c["id"], end)).fetchall():
                out["periods"].append([m, at(a), at(b), good, scrap, shift, float(ideal)])
    return out


def compare(want: dict, got: dict) -> list[str]:
    wrong = []
    for field in ("stops",):
        w, g = set(want[field]), set(got[field])
        if w != g:
            wrong.append(f"{len(w - g)} stops missing, {len(g - w)} not expected, e.g. "
                         f"{sorted(w - g)[:2]} against {sorted(g - w)[:2]}")
    # the last period of the outage can run past its end: allow only that one period's parts, per machine
    if not 0 <= want["good"] - got["good"] <= want["machines"] * 3600:
        wrong.append(f"parts: {got['good']:,} held, {want['good']:,} made")
    return wrong


class Timed(httpx.BaseTransport):
    """What the collector's uploads took, and how old its newest readings were when the server had them."""

    def __init__(self, since: datetime) -> None:
        self.inner, self.since = httpx.HTTPTransport(), since
        self.late: list[float] = []
        self.codes: dict[int, int] = {}

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        t0 = time.perf_counter()
        response = self.inner.handle_request(request)
        response.read()
        self.codes[response.status_code] = self.codes.get(response.status_code, 0) + 1
        if os.environ.get("WEEK_TRACE") and request.url.path.endswith("/collector/signals"):
            sent = json.loads(request.content)
            print(f"{time.monotonic():.0f} {len(sent['items'])} late={sent['late']} "
                  f"{sent['items'][0]['ts'][11:19]} {time.perf_counter() - t0:.1f}s", flush=True)
        if response.status_code == 200 and request.url.path.endswith("/collector/signals"):
            live = [t for t in (datetime.fromisoformat(i["ts"]) for i in json.loads(request.content)["items"])
                    if t >= self.since]
            if live:
                self.late.append((datetime.now(timezone.utc) - min(live)).total_seconds())
        return response


def read_now(buffers: list[tuple[SignalBuffer, int]], machines: int, stop: threading.Event) -> None:
    """The collector keeps reading: one value of each counter and analog tag a second."""
    n = 10_000_000
    while not stop.wait(1.0):
        n += 1
        ts = datetime.now(timezone.utc)
        for buffer, line in buffers:
            buffer.add([Value(f"{name(line, m)}.{tag}", n if tag == "GoodCount" else 410.0, ts)
                        for m in range(machines) if m % lines_for(machines) == line for tag in ("GoodCount", "Speed")])


def send(up: Uplink, buffer: SignalBuffer, stop: threading.Event, errors: list[str]) -> None:
    while not stop.is_set():
        r = up.flush(buffer)
        if r.error and r.error != "HTTP 429":
            errors.append(r.error)
        if not r.more:
            stop.wait(1.0)


def drain(pairs: list[tuple[Uplink, SignalBuffer]], tries: int = 30, wait_s: float = 1.0) -> int:
    """Send what was read in the last second, after reading has stopped, and count what still will not go. Counting
    without this failed a run for values that were only waiting for the next flush."""
    for up, buffer in pairs:
        for _ in range(tries):
            if not buffer.count():
                break
            if up.flush(buffer).error:
                time.sleep(wait_s)
    return sum(buffer.count() for _up, buffer in pairs)


def p95(xs: list[float]) -> float:
    return round(sorted(xs)[int(0.95 * (len(xs) - 1))], 2) if xs else float("nan")


def run(url: str, out: Path, *, machines: int, days: float, port: int, prefix: str, limit_hours: float) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    migrate(url)
    secret = secrets.token_hex(32)
    tenant, user = company(url, "Week offline")
    other, other_user = company(url, "Another company")
    server = Server(url, port, prefix, secret, out, rate_limit=120)
    stop = threading.Event()
    seconds = int(days * 86_400)
    try:
        def client(t: str, u: str, **kw) -> httpx.Client:
            return httpx.Client(base_url=server.url, timeout=900,
                                headers={"Authorization": f"Bearer {token(secret, t, u)}"}, **kw)
        api, theirs = client(tenant, user), client(other, other_user)
        conns = plant(url, api, tenant, user, machines)
        neighbour = plant(url, theirs, other, other_user, 14)[0]
        with tempfile.TemporaryDirectory(prefix="catch-up-week-") as tmp:
            # the data runs from a whole hour up to now, as a collector's does
            now = datetime.now(timezone.utc)
            origin = (now - timedelta(seconds=seconds)).replace(minute=0, second=0, microsecond=0)
            seconds = int((now - origin).total_seconds())
            started = time.perf_counter()
            buffers = [(SignalBuffer(Path(tmp) / f"connection-{c['line']}.sqlite"), c["line"]) for c in conns]
            total = sum(fill(b, line, machines, origin, seconds) for b, line in buffers)
            print(f"buffered {total:,} values in {time.perf_counter() - started:.0f} s", flush=True)

            back = datetime.now(timezone.utc)
            errors: list[str] = []
            timed = [Timed(back) for _ in conns]
            theirs_timed = Timed(back)
            their_buffer = SignalBuffer(Path(tmp) / "connection-neighbour.sqlite")
            threads = [threading.Thread(target=read_now, args=(buffers, machines, stop), daemon=True),
                       threading.Thread(target=read_now, args=([(their_buffer, 0)], 14, stop), daemon=True)]
            ups: list[tuple[Uplink, SignalBuffer]] = []
            for (b, _line), c, t in zip(buffers, conns, timed):
                up = Uplink(client(tenant, user, transport=t), c["id"])
                ups.append((up, b))
                threads.append(threading.Thread(target=send, args=(up, b, stop, errors), daemon=True))
            up = Uplink(client(other, other_user, transport=theirs_timed), neighbour["id"])
            threads.append(threading.Thread(target=send, args=(up, their_buffer, stop, errors), daemon=True))
            for th in threads:
                th.start()

            line = conns[0]["line_id"]
            pages: dict[str, list[float]] = {f"/lines/{line}/{p}": [] for p in ("kpis", "live", "catch-up")}
            said: list[tuple[float, int | None]] = []
            series: list[dict] = []
            began, done, seen = time.monotonic(), None, False
            while time.monotonic() - began < limit_hours * 3600:
                time.sleep(15)
                for path, took in pages.items():
                    t0 = time.perf_counter()
                    r = api.get(path)
                    if r.status_code == 200:
                        took.append(time.perf_counter() - t0)
                        if path.endswith("catch-up"):
                            got = r.json()
                            seen = seen or got["catching_up"]
                            said.append((time.monotonic() - began, got["seconds_left"]))
                            series.append({"s": round(time.monotonic() - began, 1), **got})
                            print(json.dumps({"s": round(time.monotonic() - began), **got}), flush=True)
                if seen and said and not api.get(f"/lines/{line}/catch-up").json()["catching_up"] and all(
                        not api.get(f"/lines/{c['line_id']}/catch-up").json()["catching_up"] for c in conns):
                    done = time.monotonic() - began
                    break
            stop.set()
            for th in threads:
                th.join(timeout=120)
            left = drain(ups)
            for b, _l in buffers:
                b.close()
            their_buffer.close()

        wrong = [f"connection {c['line'] + 1}: {w}" for c in conns
                 for w in compare(truth(c["line"], machines, origin, seconds), held(url, c, origin, seconds))]
        (out / "rows.json").write_text(json.dumps(rows_from_start(url, conns, origin, int(days * 86_400))),
                                       encoding="utf-8")
        entries = [json.loads(x) for x in server.phases.read_text(encoding="utf-8").splitlines()]
        halfway = [(at, s) for at, s in said if s is not None and done and at >= done / 4]
        late = [x for t in timed for x in t.late]
        codes: dict[int, int] = {}
        for t in timed:
            for k, v in t.codes.items():
                codes[k] = codes.get(k, 0) + v
        return {
            "machines": machines, "days": days, "values": total, "hours": None if done is None else round(done / 3600, 2),
            "values_left": left, "wrong": wrong,
            "live_p95_s": p95(late), "live_worst_s": round(max(late, default=float("nan")), 1),
            "live_after_first_5_min_worst_s": round(max(late[int(len(late) * 0.1):], default=float("nan")), 1),
            "neighbour_p95_s": p95(theirs_timed.late), "neighbour_worst_s": round(max(theirs_timed.late, default=0), 1),
            "pages_p95_s": {p.rsplit("/", 1)[1]: p95(v) for p, v in pages.items()},
            "time_left_off_by_pct": None if not halfway else round(100 * statistics.median(
                abs((done - at) - s) / max(done - at, 60) for at, s in halfway)),
            "upload_answers": codes, "upload_errors": len(errors), "first_errors": errors[:5],
            "api_peak_mb": max((e["peak_mb"] for e in entries if e.get("peak_mb")), default=None),
            "collector_peak_mb": _peak_mb(), "time_left_said": series,
            "code": entries[-1]["code"] if entries else None,
            "phases": phase_table(entries), "day": f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}",
            "commit": os.environ.get("GITHUB_SHA", ""),
        }
    finally:
        stop.set()
        server.stop()


def report(r: dict) -> str:
    took = "did not finish in the time allowed" if r["hours"] is None else f"**{r['hours']} h**"
    rows = [("values sent", f"{r['values']:,}"), ("caught up after", took),
            (f"within {TARGET_HOURS:g} h", "yes" if r["hours"] is not None and r["hours"] <= TARGET_HOURS else "**no**"),
            ("live values, 95th percentile / worst", f"{r['live_p95_s']} s / {r['live_worst_s']} s"),
            ("live values, worst after the first tenth", f"{r['live_after_first_5_min_worst_s']} s"),
            ("the other company's live values, p95 / worst", f"{r['neighbour_p95_s']} s / {r['neighbour_worst_s']} s"),
            ("most memory held, API / collector side", f"{r['api_peak_mb']} MB / {r['collector_peak_mb']} MB"),
            ("pages while catching up, p95", ", ".join(f"{k} {v} s" for k, v in r["pages_p95_s"].items())),
            ("time left, median error after the first quarter", f"{r['time_left_off_by_pct']} %"),
            ("upload answers", json.dumps(r["upload_answers"])),
            ("stops and parts against what the plant did", "all there" if not r["wrong"] else "; ".join(r["wrong"]))]
    return (f"### {r['days']:g} days offline, {r['machines']} machines, sent by the collector\n\n| what | measured |\n"
            "|---|---|\n" + "\n".join(f"| {k} | {v} |" for k, v in rows) + "\n\n"
            "#### Where the time of an upload went (mean seconds, on the server)\n\n" + r["phases"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--machines", type=int, default=60)
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--server-prefix", default="")
    ap.add_argument("--limit-hours", type=float, default=4.5)
    ap.add_argument("--fail-hours", type=float, default=FAIL_HOURS)
    ap.add_argument("--out", default="out/week")
    a = ap.parse_args(argv)
    result = run(a.database_url, Path(a.out), machines=a.machines, days=a.days, port=a.port, prefix=a.server_prefix,
                 limit_hours=a.limit_hours)
    (Path(a.out) / "week.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    text = report(result)
    (Path(a.out) / "week.md").write_text(text, encoding="utf-8")
    print(text)
    good = result["hours"] is not None and result["hours"] <= a.fail_hours
    slow = {k: v for k, v in result["pages_p95_s"].items() if v > FAIL_PAGE_SECONDS}
    if slow:
        print(f"pages slower than {FAIL_PAGE_SECONDS:g} s while catching up: {slow}")
        good = False
    return 0 if good and not result["wrong"] and not result["values_left"] else 1


if __name__ == "__main__":
    sys.exit(main())
