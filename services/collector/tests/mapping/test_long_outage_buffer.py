"""Brief 362: a packed buffer gives everything back, keeps within the disk limit, thins only fast analog values and says
so, survives an upgrade and a killed process. Small sizes: the long run is on CI (tests/rehearsal)."""
from __future__ import annotations

import json
import random
import sqlite3
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from collector.mapping.buffer import SignalBuffer
from collector.sources.base import Value

T0 = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
SMALL = {"pack_at": 8, "pack_rows": 4}


def at(s: float) -> datetime:
    return T0 + timedelta(seconds=s)


def feed(b: SignalBuffer, values: list[tuple[str, object, float]]) -> None:
    for address, value, s in values:
        b.add([Value(address, value, at(s))], now=at(s).timestamp())


def drain(b: SignalBuffer, limit: int = 7, *, live: bool = False) -> list[dict]:
    out = []
    while (batch := b.next_batch(limit, live=live)):
        out += batch["items"]
        b.ack(batch["batch_id"])
    return out


def sent(items: list[dict]) -> list[tuple]:
    return [(i["address"], i["ts"], json.dumps(i["value"])) for i in items]


scalar = st.one_of(st.none(), st.booleans(), st.integers(-(10**30), 10**30), st.floats(),
                   st.text(st.characters(blacklist_categories=("Cs",)), max_size=8))


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.tuples(st.sampled_from("ABC"), scalar), max_size=60), st.integers(1, 9))
def test_what_goes_in_comes_out_in_order_whatever_is_packed(values, limit):
    b = SignalBuffer(":memory:", **SMALL)
    feed(b, [(a, v, i) for i, (a, v) in enumerate(values)])
    assert b.count() == len(values)
    assert sent(drain(b, limit)) == [(a, at(i).isoformat(), json.dumps(v)) for i, (a, v) in enumerate(values)]
    assert b.count() == 0


@settings(max_examples=60, deadline=None)
@given(st.integers(1, 40), st.integers(1, 120))
def test_a_row_limit_still_drops_the_oldest_across_packed_stretches(cap, n):
    b = SignalBuffer(":memory:", max_rows=cap, **SMALL)
    feed(b, [("AB"[i % 2], i, i) for i in range(n)])
    got = [i["value"] for i in drain(b)]
    assert got == sorted(got) and got[-min(cap, n):] == list(range(n))[-cap:]
    assert len(got) + b.dropped == n
    assert bool(b.gaps()) == (b.dropped > 0)


def test_a_frozen_batch_is_the_same_after_its_rows_were_packed(tmp_path):
    p = tmp_path / "connection-a.sqlite"
    b = SignalBuffer(p, pack_at=20, pack_rows=10)
    feed(b, [("A", i, i) for i in range(15)])
    first = b.next_batch(12)
    feed(b, [("A", i, i) for i in range(15, 60)])
    b.close()
    again = SignalBuffer(p, pack_at=20, pack_rows=10).next_batch(12)
    assert (again["batch_id"], again["ids"], again["items"]) == (first["batch_id"], first["ids"], first["items"])


# ---- the disk limit --------------------------------------------------------------------------------

def noisy(n: int, *, addresses=("speed", "count", "state")) -> list[tuple[str, object, float]]:
    out, rnd = [], random.Random(362)
    for i in range(n):
        for a in addresses:
            out.append((a, {"speed": 100 + rnd.random(), "count": i, "state": i // 50 % 3}.get(a, i), i))
    return out


def limited(tmp_path: Path, max_bytes: int) -> SignalBuffer:
    b = SignalBuffer(tmp_path / "connection-a.sqlite", max_bytes=max_bytes, floor_bytes=0, min_bytes=0,
                     pack_at=4_000, pack_rows=2_000)
    b.set_thinnable(["speed"])
    return b


def fill(b: SignalBuffer, values: list[tuple[str, object, float]]) -> None:
    for start in range(0, len(values), 500):
        chunk = values[start:start + 500]
        b.add([Value(a, v, at(s)) for a, v, s in chunk], now=at(chunk[-1][2]).timestamp())


def sizes(tmp_path: Path, values: list) -> tuple[int, int]:
    """(an empty buffer, what the values add when everything is packed and nothing is limited). The empty part is the
    database's own pages: large beside a test's data, nothing beside a real limit."""
    from collector import space

    free = limited(tmp_path / "free", 10**9)
    empty = space.live_bytes(free._db)
    fill(free, values)
    while free._pack():
        pass
    free._db.commit()
    return empty, space.live_bytes(free._db) - empty


def test_at_the_limit_analog_values_are_thinned_before_anything_is_dropped(tmp_path):
    values = noisy(20_000)
    empty, data = sizes(tmp_path, values)
    b = limited(tmp_path / "tight", empty + int(data * 0.8))
    fill(b, values)
    assert b.thinned > 0 and b.dropped == 0 and b.gaps() == []
    [mark] = b.thinned_stretches()
    assert mark["addresses"] == ["speed"] and mark["removed"] == b.thinned and "thinned" in mark["reason"]
    got = sent(drain(b, 500))
    want = [(a, at(s).isoformat(), json.dumps(v)) for a, v, s in values]
    assert [x for x in got if x[0] != "speed"] == [x for x in want if x[0] != "speed"]   # never counters or states
    speeds = [x for x in got if x[0] == "speed"]
    assert set(speeds) <= set(want) and len(speeds) + b.thinned == 20_000                # as read, nothing averaged
    for minute in range(int(mark["removed"] // 56)):                                     # each minute keeps its ends
        mine = [x for x in want if x[0] == "speed" and minute * 60 <= int(x[1][14:16]) * 60 + int(x[1][17:19]) <
                (minute + 1) * 60]
        if mine:
            values_of = [float(x[2]) for x in mine]
            kept = {float(x[2]) for x in speeds}
            assert min(values_of) in kept and max(values_of) in kept


def test_past_what_thinning_can_free_the_oldest_is_dropped_and_said(tmp_path):
    values = noisy(30_000)
    empty, data = sizes(tmp_path, values)
    limit = empty + data // 4
    b = limited(tmp_path / "tight", limit)
    fill(b, values)
    assert b.dropped > 0 and b.gaps() and b.thinned_stretches()
    assert b.count() + b.dropped + b.thinned == len(values)
    got = drain(b, 500)
    assert [i["value"] for i in got if i["address"] == "count"][-1] == 29_999
    from collector import space

    assert space.live_bytes(b._db) < limit + 100_000


def test_the_floor_of_free_space_is_never_used(tmp_path, monkeypatch):
    from collector import space

    b = SignalBuffer(tmp_path / "connection-a.sqlite", max_bytes=10**9, floor_bytes=10**6, min_bytes=0,
                     pack_at=4_000, pack_rows=2_000)
    monkeypatch.setattr(space, "free_disk", lambda where: 10**6 - 1_000_000 + 0)         # at the floor already
    fill(b, noisy(6_000))
    assert b.count() < 5_000 and b.gaps()


def test_all_connections_share_one_limit(tmp_path):
    a = limited(tmp_path, 250_000)
    fill(a, noisy(6_000))
    b = SignalBuffer(tmp_path / "connection-b.sqlite", max_bytes=250_000, floor_bytes=0, min_bytes=0,
                     pack_at=4_000, pack_rows=2_000)
    fill(b, noisy(6_000))
    fill(a, [(x, v, s + 6_000) for x, v, s in noisy(6_000)])
    from collector import space

    assert space.bytes_of(space.buffer_files(tmp_path)) < 250_000 * 1.25
    assert a.count() and b.count()


def test_it_says_how_many_hours_it_holds_from_the_measured_rate(tmp_path):
    b = limited(tmp_path, 1_000_000)
    assert b.holds_hours() is None
    for i in range(300):
        b.add([Value("count", i, at(i))], now=at(i).timestamp())
    hours = b.holds_hours()
    rate = json.loads(sqlite3.connect(tmp_path / "connection-a.sqlite").execute(
        "SELECT value FROM mark WHERE name='rate'").fetchone()[0])
    assert rate["per_s"] == pytest.approx(1.0, abs=0.05)
    assert hours == pytest.approx(1_000_000 / (rate["per_s"] * rate["bytes"]) / 3600, rel=0.01)


# ---- catching up ------------------------------------------------------------------------------------

def test_after_a_long_outage_new_values_have_their_own_lane(tmp_path):
    b = SignalBuffer(tmp_path / "connection-a.sqlite", **SMALL)
    feed(b, [("A", i, i) for i in range(1_000)])
    b.split_lanes(at(1_000).timestamp(), after_s=300)
    feed(b, [("A", i, i) for i in range(1_000, 1_005)])
    live = b.next_batch(100, live=True)
    old = b.next_batch(100)
    assert [i["value"] for i in old["items"]] == list(range(100))
    assert [i["value"] for i in live["items"]][-5:] == list(range(1_000, 1_005))
    assert live["items"][0]["value"] >= 939                              # only the newest minute, not the backlog
    b.ack(live["batch_id"])
    b.ack(old["batch_id"])
    rest = drain(b, 100) + drain(b, 100, live=True)
    everything = sorted(i["value"] for i in live["items"] + old["items"] + rest)
    assert everything == list(range(1_005))                              # each once
    b.split_lanes(at(1_006).timestamp())
    assert b.next_batch(10, live=True) is None


def test_no_lane_while_the_link_keeps_up(tmp_path):
    b = SignalBuffer(tmp_path / "connection-a.sqlite")
    feed(b, [("A", i, i) for i in range(20)])
    b.split_lanes(at(30).timestamp())
    assert b.next_batch(100, live=True) is None


# ---- upgrade and kill ---------------------------------------------------------------------------------

OLD_SCHEMA = """
CREATE TABLE signal (id INTEGER PRIMARY KEY AUTOINCREMENT, address TEXT NOT NULL, ts TEXT NOT NULL, value TEXT NOT NULL,
    ts_source TEXT NOT NULL DEFAULT 'source', read_at REAL, kept INTEGER NOT NULL DEFAULT 0, gap_at TEXT);
CREATE TABLE stats (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE seen (address TEXT PRIMARY KEY, ts TEXT NOT NULL);
CREATE TABLE mark (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE gap (start TEXT PRIMARY KEY, stop TEXT NOT NULL, reason TEXT NOT NULL, addresses TEXT NOT NULL);
CREATE TABLE batch (batch_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, first_id INTEGER NOT NULL, last_id INTEGER NOT NULL);
"""


def test_an_upgrade_keeps_everything_in_the_old_buffer(tmp_path):
    p = tmp_path / "connection-a.sqlite"
    db = sqlite3.connect(p)
    db.executescript(OLD_SCHEMA)
    want = [("A", at(i).isoformat(), json.dumps(i * 1.5)) for i in range(50)]
    db.executemany("INSERT INTO signal (address, ts, value, read_at) VALUES (?, ?, ?, ?)",
                   [(a, t, v, at(0).timestamp()) for a, t, v in want])
    db.execute("INSERT INTO batch VALUES ('frozen-before', 3, 1, 10)")
    db.execute("INSERT INTO stats VALUES ('seq', 3)")
    db.execute("INSERT INTO gap VALUES (?, ?, 'link', '[]')", (at(-9).isoformat(), at(-1).isoformat()))
    db.commit()
    db.close()

    b = SignalBuffer(p, **SMALL)
    first = b.next_batch(10)
    assert first["batch_id"] == "frozen-before" and sent(first["items"]) == want[:10]
    feed(b, [("A", 99, 99)])                                             # packs the old rows
    assert b.gaps()[0]["reason"] == "link"
    assert sent(drain(b, 10))[:50] == want


KILLED = """
    import os, sys
    from datetime import datetime, timedelta, timezone
    from collector.mapping import buffer as B
    from collector.sources.base import Value
    T0 = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
    where, die_in = sys.argv[1], sys.argv[2]
    b = B.SignalBuffer(where, pack_at=20, pack_rows=10, max_rows=45 if die_in == "_grow_drop_gap" else None)
    calls = [0]
    real = getattr(B.SignalBuffer, die_in)
    def dying(self, *a, **kw):
        out = real(self, *a, **kw)
        calls[0] += 1
        if calls[0] == 3:
            os._exit(9)                    # no clean-up, no commit: the process is gone
        return out
    setattr(B.SignalBuffer, die_in, dying)
    for i in range(500):
        b.add([Value("A", i, T0 + timedelta(seconds=i))], now=T0.timestamp() + i)
        print(i, flush=True)
"""


@pytest.mark.parametrize("die_in", ["_write_chunk", "_pack", "_grow_drop_gap"])
def test_a_process_killed_in_the_middle_of_packing_loses_nothing(tmp_path, die_in):
    p = tmp_path / "connection-a.sqlite"
    src = str(Path(__file__).resolve().parents[2] / "src")
    r = subprocess.run([sys.executable, "-c", textwrap.dedent(KILLED), str(p), die_in], capture_output=True, text=True,
                       timeout=60, env={**__import__("os").environ, "PYTHONPATH": src})
    assert r.returncode == 9, r.stderr
    committed = int(r.stdout.split()[-1]) + 1
    b = SignalBuffer(p, pack_at=20, pack_rows=10, max_rows=45 if die_in == "_grow_drop_gap" else None)
    got = [i["value"] for i in drain(b, 7)]
    assert got == list(range(committed))[-len(got):] and len(got) + b.dropped == committed
    assert die_in == "_grow_drop_gap" or len(got) == committed


def test_a_weekend_backlog_drains_while_new_values_go_out_beside_it(tmp_path):
    """Through the uplink: after two days offline the values read now reach the server with the first calls."""
    import httpx

    from collector.mapping.uplink import Uplink

    batches: list[list[int]] = []

    def api(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/signals"):
            batches.append([i["value"] for i in json.loads(req.content)["items"]])
        return httpx.Response(200, json={})

    b = SignalBuffer(tmp_path / "connection-a.sqlite", pack_at=2_000, pack_rows=1_000)
    old = 12_000
    fill(b, [("count", i, i) for i in range(old)])
    now = 2 * 86_400
    fill(b, [("count", old + i, now - 30 + i) for i in range(10)])
    up = Uplink(httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(api)), "c",
                clock=lambda: 0.0, wall=lambda: at(now).timestamp())
    assert up.flush(b).sent == old + 10 and b.count() == 0
    assert batches[0] == list(range(old, old + 10))                 # what the line does now, first
    assert [v for batch in batches[1:] for v in batch] == list(range(old))


def test_thinned_and_refused_values_are_told_to_the_server(tmp_path):
    import httpx

    from collector.mapping.uplink import Uplink

    calls: list[tuple[str, dict]] = []
    old_api = [True]

    def api(req: httpx.Request) -> httpx.Response:
        what, body = req.url.path.rsplit("/", 1)[1], json.loads(req.content)
        if what == "gaps" and old_api[0] and "thinned" in body["items"][0]:
            return httpx.Response(422)                                  # an API that does not know the field yet
        calls.append((what, body))
        return httpx.Response(400 if what == "signals" and old_api[0] else 200, json={})

    values = noisy(20_000)
    empty, data = sizes(tmp_path, values[:30_000])
    b = limited(tmp_path / "tight", empty + int(data * 0.8))
    fill(b, values[:30_000])
    mark = b.thinned_stretches()
    assert mark
    up = Uplink(httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(api)), "c",
                clock=lambda: 0.0, wall=lambda: at(10_000).timestamp())
    up.flush(b)
    assert b.thinned_stretches() == mark                                # kept until a server takes it
    refused = [i for what, body in calls if what == "gaps" for i in body["items"] if "refused" in i["reason"]]
    assert refused                                                       # a refused batch is a gap the server is told of
    old_api[0] = False
    up.flush(b)
    assert b.thinned_stretches() == [] and b.gaps() == []
    told = [i for what, body in calls if what == "gaps" for i in body["items"]]
    assert any(i.get("thinned") == mark[0]["removed"] for i in told)
