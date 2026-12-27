"""Brief 362: days with no server for a whole plant, on the real buffer and uplink, on a SIMULATED plant.

    python tests/rehearsal/outage.py --days 7 --machines 60 --out out/outage

Each machine gives a part count a second, a reject count every ten, a state and a fault code now and then, and one fast
analog value a second (`speed`, a full random decimal: the worst case to pack). Times carry jitter, as real ones do.
The buffers run with the installed defaults (2 GB, 1 GB left free). The collector is restarted part-way. Then the server
comes back and everything is sent, and checked: every value arrives exactly, or it was thinned (speed only) and the
server was told. Prints what it measured; exits 1 if anything is missing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from collector import space
from collector.mapping.buffer import SignalBuffer
from collector.mapping.uplink import Uplink
from collector.sources.base import Value

T0 = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)          # a Friday evening
CONNECTIONS = 4
SINGLE_WRITES = 3_000


def plant(machines: int, seconds: int, analog: bool, seed: int = 362):
    """(second, [Value]) as one connection's share of the plant publishes them."""
    rnd = random.Random(seed)
    good, reject = [0] * machines, [0] * machines
    for s in range(seconds):
        out = []
        for m in range(machines):
            name = f"ns=2;s=Line{m // 14 + 1}.Machine{m:02d}"
            ts = T0 + timedelta(seconds=s, microseconds=rnd.randrange(200_000))
            good[m] += 1
            out.append(Value(f"{name}.GoodCount", good[m], ts))
            if s % 10 == m % 10:
                reject[m] += 1
                out.append(Value(f"{name}.RejectCount", reject[m], ts))
            if s % 600 == m:
                state = rnd.choice((1, 1, 1, 2, 3))
                out.append(Value(f"{name}.State", state, ts))
                out.append(Value(f"{name}.FaultCode", f"F{rnd.randrange(30):02d}" if state == 3 else "", ts))
            if analog:
                out.append(Value(f"{name}.Speed", 400 + rnd.random() * 20, ts))
        yield s, out


class Tally:
    """What must come back, without holding millions of values: a count and an order-free checksum."""

    def __init__(self) -> None:
        self.n = self.sum = 0

    def add(self, address: str, ts: str, value: Any) -> None:
        digest = hashlib.blake2b(f"{address}|{ts}|{json.dumps(value)}".encode(), digest_size=8).digest()
        self.n += 1
        self.sum = (self.sum + int.from_bytes(digest, "big")) % 2**64

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Tally) and (self.n, self.sum) == (other.n, other.sum)


class Server:
    def __init__(self) -> None:
        self.exact, self.speeds, self.thinned, self.gaps, self.batches = Tally(), 0, 0, 0, 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        what = req.url.path.rsplit("/", 1)[1]
        if what == "signals":
            self.batches += 1
            for i in json.loads(req.content)["items"]:
                if i["address"].endswith(".Speed"):
                    self.speeds += 1
                else:
                    self.exact.add(i["address"], i["ts"], i["value"])
        elif what == "gaps":
            for g in json.loads(req.content)["items"]:
                self.thinned += g.get("thinned", 0)
                self.gaps += "thinned" not in g
        return httpx.Response(200, json={})


def write_speed(state: Path) -> float:
    """Values a second the way the service writes them: one at a time, each on disk before the next."""
    buffer = SignalBuffer(state / "speed" / "connection-speed.sqlite")
    start = time.perf_counter()
    for i in range(SINGLE_WRITES):
        buffer.add([Value("ns=2;s=One.GoodCount", i, T0 + timedelta(seconds=i))])
    took = time.perf_counter() - start
    buffer.close()
    return SINGLE_WRITES / took


def run(work: Path, *, days: float, machines: int, analog: bool = True, max_mb: int = 2048,
        chunk_s: int = 60) -> dict[str, Any]:
    seconds = int(days * 86_400)
    sizes = {"max_bytes": max_mb * 1024**2, "floor_bytes": space.FLOOR_BYTES}

    def open_all() -> list[SignalBuffer]:
        out = [SignalBuffer(work / f"connection-{c}.sqlite", **sizes) for c in range(CONNECTIONS)]
        for b in out:
            b.set_thinnable(f"ns=2;s=Line{m // 14 + 1}.Machine{m:02d}.Speed" for m in range(machines))
        return out

    buffers = open_all()
    want, speeds = Tally(), 0
    pending: list[list[Value]] = [[] for _ in range(CONNECTIONS)]
    started = time.perf_counter()
    for s, values in plant(machines, seconds, analog):
        for v in values:
            if v.address.endswith(".Speed"):
                speeds += 1
            else:
                want.add(v.address, v.ts.isoformat(), v.value)
            pending[int(v.address.split("Machine")[1][:2]) % CONNECTIONS].append(v)
        if s % chunk_s == chunk_s - 1 or s == seconds - 1:
            for b, p in zip(buffers, pending):
                if p:
                    b.add(p, now=p[-1].ts.timestamp())
                    p.clear()
        if s == seconds // 2:                                       # the PC restarts in the middle of the outage
            for b in buffers:
                b.close()
            buffers = open_all()
    buffered_s = time.perf_counter() - started
    rows = sum(b.count() for b in buffers)
    holds = buffers[0].holds_hours()
    for b in buffers:                                                # closed: the write-ahead log is folded in
        b.close()
    disk = sum(p.stat().st_size for p in work.glob("connection-*.sqlite*"))
    packed = [0, 0]
    for path in space.buffer_files(work):
        db = sqlite3.connect(path)
        size, n = db.execute("SELECT COALESCE(SUM(length(data)), 0), COALESCE(SUM(n), 0) FROM chunk").fetchone()
        db.close()
        packed[0], packed[1] = packed[0] + size, packed[1] + n
    buffers = open_all()

    server = Server()
    client = httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(server))
    back = T0 + timedelta(seconds=seconds)
    started = time.perf_counter()
    for c, b in enumerate(buffers):
        up = Uplink(client, f"c{c}", clock=time.monotonic, wall=lambda: back.timestamp())
        while (r := up.flush(b)).more:
            pass
        assert r.error is None and b.count() == 0, r
        b.close()
    send_s = time.perf_counter() - started
    total = want.n + speeds
    return {"machines": machines, "days": days, "values": total, "rows_kept": rows, "disk_bytes": disk,
            "bytes_per_value": round(disk / max(1, rows), 2),
            "packed_bytes_per_value": round(packed[0] / max(1, packed[1]), 2), "holds_hours": None if holds is None else round(holds),
            "buffered_per_s": round(total / buffered_s), "batches": server.batches, "send_seconds": round(send_s),
            "exact_values_back": server.exact == want, "speeds": speeds, "speeds_back": server.speeds,
            "speeds_thinned": server.thinned, "gaps": server.gaps,
            "ok": server.exact == want and server.gaps == 0 and server.speeds + server.thinned == speeds}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--machines", type=int, default=60)
    ap.add_argument("--no-analog", action="store_true", help="counters, states and faults only (brief 358's mix)")
    ap.add_argument("--max-mb", type=int, default=2048)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        result = run(Path(tmp), days=a.days, machines=a.machines, analog=not a.no_analog, max_mb=a.max_mb)
        result["single_writes_per_s"] = round(write_speed(Path(tmp)))
    text = "\n".join(f"| {k} | {v} |" for k, v in result.items())
    print(f"### {a.days:g} days with no server, {a.machines} machines\n\n| what | measured |\n|---|---|\n{text}")
    if a.out:
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / "outage.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
