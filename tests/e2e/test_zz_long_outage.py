"""Brief 362 end to end: the collector's real buffer and uplink against the real routes (in-memory store). A backlog is
packed, sent beside the live values, and the line's stops and counts come out as if nothing had happened; a thinned
stretch shows in the connection's health log."""
from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api" / "tests"))

from test_connections_routes import NOW, _derived, env, t, wizard_to_mapped  # noqa: F401 - env is a fixture

from collector.mapping.buffer import SignalBuffer
from collector.mapping.uplink import Uplink
from collector.sources.base import Value


def day():
    out = []
    for m in range(360):                                          # 02:00 to 08:00
        at = t(2 + m // 60, m % 60)
        out.append(Value("ns=2;s=Filler3.Good", m * 20, at))
        if m % 47 == 0:
            out.append(Value("ns=2;s=Filler3.State", 3 if m else 1, at))
        if m % 47 == 9:
            out.append(Value("ns=2;s=Filler3.State", 1, at))
    return out


def fill(path, values) -> SignalBuffer:
    b = SignalBuffer(path, pack_at=100, pack_rows=50)
    for v in values:
        b.add([v], now=v.ts.timestamp())
    return b


def test_a_backlog_sent_after_an_outage_gives_the_same_numbers(env, tmp_path):
    c, _who, _conns, kpis, _inc, ids = env
    usual, after = wizard_to_mapped(c, ids), wizard_to_mapped(c, ids)
    for cid in (usual, after):
        assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    values = day()
    up = Uplink(c, usual, wall=lambda: (values[-1].ts + timedelta(seconds=30)).timestamp(), late_after_s=10**9)
    for i in range(0, len(values), 30):                           # as a working link: a little at a time
        b = SignalBuffer(tmp_path / "usual.sqlite")
        b.add(values[i:i + 30], now=(NOW - timedelta(seconds=1)).timestamp())
        assert up.flush(b).error is None
        b.close()

    b = fill(tmp_path / "connection-after.sqlite", values)
    r = Uplink(c, after, wall=NOW.timestamp).flush(b)             # the server is back hours later
    assert r.error is None and r.sent == len(values) and b.count() == 0
    b.close()
    assert _derived(kpis, after) == _derived(kpis, usual) and _derived(kpis, after)[0]


def test_a_thinned_stretch_reaches_the_health_log(env, tmp_path):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    speeds = [Value("speed", 400 + (i * 37 % 101) / 7, t(2) + timedelta(seconds=i)) for i in range(600)]
    b = fill(tmp_path / "connection-a.sqlite", speeds)
    b.set_thinnable(["speed"])
    while b._thin_one():
        pass
    b._db.commit()
    removed = b.thinned
    assert removed and Uplink(c, cid).flush(b).error is None and b.thinned_stretches() == []
    events = c.get(f"/connections/{cid}/events").json()["items"]
    assert [e["detail"]["values_removed"] for e in events if "values_removed" in e["detail"]] == [removed]
