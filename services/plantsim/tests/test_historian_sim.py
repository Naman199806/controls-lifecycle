"""The simulated PI Web API and InfluxDB (90 days of the sample line): the data is the line's ground truth, the collector's backfill
reads all of it through each, and neither historian ever sees a write. SYNTHETIC data."""
from __future__ import annotations

from datetime import timedelta

import httpx
import pytest

from collector.mapping.buffer import SignalBuffer
from collector.sources import ReadOnlyHttp
from collector.sources.historian import Backfill, InfluxHistory, InfluxReadOnlyHttp, PiHistory, suggest_historian_mappings
from plantsim.servers.historian import DAYS, LABEL, TAGS, HistorianSim


@pytest.fixture(scope="module")
def sim():
    return HistorianSim()


def fresh(sim: HistorianSim) -> HistorianSim:
    sim.requests.clear()
    sim.writes.clear()
    sim.fail_next = sim.pages_served = 0
    return sim


def drain(buf: SignalBuffer) -> dict[str, list[tuple[str, object]]]:
    out: dict[str, list] = {}
    while (b := buf.next_batch(50_000)) is not None:
        for i in b["items"]:
            out.setdefault(i["address"], []).append((i["ts"], i["value"]))
        buf.ack(b["batch_id"])
    return out


def pi(sim):
    return PiHistory(ReadOnlyHttp("https://pi.sample.test/piwebapi", transport=sim.pi_transport()))


def influx(sim):
    return InfluxHistory(InfluxReadOnlyHttp("https://influx.sample.test", org=sim.org, token=sim.token, transport=sim.influx_transport()),
                         bucket=sim.bucket)


def test_it_is_labelled_synthetic_and_covers_90_days(sim):
    assert "SAMPLE" in LABEL
    span = sim.truth.end - sim.truth.start
    assert span == timedelta(days=DAYS)
    state = sim.values("State")
    assert state[0][0] == sim.truth.start and state[-1][0] < sim.truth.end and len(state) > 5000


def test_series_agree_with_the_ground_truth(sim):
    gt = sim.truth
    codes = {s.start: s for s in gt.segments}
    assert all((codes[ts].reason_code or "OK") == f for (ts, _), (_t, f) in zip(sim.values("State"), sim.values("FaultCode")))
    for ts, good in sim.values("GoodCount")[::4000]:
        i = max(i for i, s in enumerate(gt.segments) if s.start <= ts)
        run = sum((s.end - s.start).total_seconds() for s in gt.segments[:i] if s.state == "running")
        seg = gt.segments[i]
        if seg.state == "running":
            run += (ts - seg.start).total_seconds()
        assert good == int(run * gt.spec.rate_per_min / 60.0 * (1 - gt.spec.reject_rate))
    goods = [v for _t, v in sim.values("GoodCount")]
    assert goods == sorted(goods)                                  # a counter only goes up


@pytest.mark.parametrize("make", [pi, influx], ids=["pi_web_api", "influx_v2"])
def test_backfill_of_90_days_returns_every_value_exactly_once(sim, make, tmp_path):
    fresh(sim)
    reader = make(sim)
    tags = reader.tags()
    assert len(tags) == len(TAGS)
    buf = SignalBuffer(tmp_path / "b.sqlite", max_rows=5_000_000)
    bf = Backfill(reader, buf, tmp_path / "s.json", connection_id="c1", page_size=2000, requests_per_second=1000,
                  high_water=5_000_000, sleep=lambda s: None)
    r = bf.run([t.address for t in tags], sim.truth.start, sim.truth.end + timedelta(seconds=1))
    assert r.status == "done" and r.tags_done == len(TAGS)
    got = drain(buf)
    for t in tags:
        leaf = t.name.split(".")[-1]
        want = [(ts.isoformat(), v) for ts, v in sim.values(leaf)]
        assert [(a, b) for a, b in got[t.address]] == want, leaf
    assert sim.writes == []
    assert {m for m, _p, _q in sim.requests} <= {"GET", "POST"}
    if make is pi:
        assert {m for m, _p, _q in sim.requests} == {"GET"}
    assert r.pages == sim.pages_served


@pytest.mark.parametrize("make", [pi, influx], ids=["pi_web_api", "influx_v2"])
def test_a_historian_restart_mid_backfill_resumes_without_a_gap_or_a_repeat(sim, make, tmp_path):
    fresh(sim)
    reader = make(sim)
    addrs = [t.address for t in reader.tags()][:2]
    buf = SignalBuffer(tmp_path / "b.sqlite", max_rows=5_000_000)
    bf = Backfill(reader, buf, tmp_path / "s.json", page_size=1000, requests_per_second=1000, high_water=5_000_000, sleep=lambda s: None)
    first = bf.run(addrs, sim.truth.start, sim.truth.start + timedelta(days=30), max_pages=4)
    assert first.status == "paused"
    sim.fail_next = 1                                                  # the historian restarts
    mid = bf.run(addrs, sim.truth.start, sim.truth.start + timedelta(days=30))
    assert mid.status == "failed" and "SourceUnavailable" in mid.error
    done = bf.run(addrs, sim.truth.start, sim.truth.start + timedelta(days=30))
    assert done.status == "done"
    got = drain(buf)
    for a in addrs:
        rows = got[a]
        assert len(rows) == len({ts for ts, _v in rows})              # no repeats
        leaf = a.replace("\\", ".").replace("/", ".").split(".")[-1]
        end = sim.truth.start + timedelta(days=30)
        assert rows == [(ts.isoformat(), v) for ts, v in sim.values(leaf) if ts < end]


def test_bad_quality_readings_are_skipped_and_counted(tmp_path):
    sim = HistorianSim(bad_every=7)
    reader = pi(sim)
    good = next(t.address for t in reader.tags() if t.name.endswith("GoodCount"))
    buf = SignalBuffer(tmp_path / "b.sqlite", max_rows=5_000_000)
    r = Backfill(reader, buf, tmp_path / "s.json", page_size=5000, requests_per_second=1000, high_water=5_000_000,
                 sleep=lambda s: None).run([good], sim.truth.start, sim.truth.start + timedelta(days=10))
    assert r.skipped_bad > 0 and r.added + r.skipped_bad - r.dropped_by_guards.get("duplicate_dropped", 0) == r.read


def test_the_simulated_historians_record_and_refuse_a_write(sim):
    fresh(sim)
    pi_http = httpx.Client(transport=sim.pi_transport(), base_url="https://pi.sample.test/piwebapi")
    assert pi_http.post("/streams/P1State/value", json={"Value": 1}).status_code == 405
    ix = httpx.Client(transport=sim.influx_transport(), base_url="https://influx.sample.test")
    assert ix.post("/api/v2/write", params={"org": sim.org}, content="m f=1").status_code == 405
    bad = ix.post("/api/v2/query", params={"org": sim.org}, headers={"Authorization": f"Token {sim.token}"},
                  json={"query": 'from(bucket: "plant") |> range(start: -1h) |> to(bucket: "other")'})
    assert bad.status_code == 400
    assert len(sim.writes) == 3


def test_influx_needs_the_token_and_org(sim):
    fresh(sim)
    ix = httpx.Client(transport=sim.influx_transport(), base_url="https://influx.sample.test")
    body = {"query": 'from(bucket: "plant") |> range(start: -1h) |> limit(n: 1)'}
    assert ix.post("/api/v2/query", params={"org": sim.org}, json=body).status_code == 401
    assert ix.post("/api/v2/query", params={"org": "nope"}, json=body, headers={"Authorization": f"Token {sim.token}"}).status_code == 404


def test_historian_tag_names_map_to_the_line_roles(sim):
    fresh(sim)
    s = suggest_historian_mappings(pi(sim).tags())
    (m,) = s.machines
    assert m.machine == "Filler"
    assert m.best("good_count").address.endswith("Filler.GoodCount")
    assert m.best("run_state").address.endswith("Filler.Running")
