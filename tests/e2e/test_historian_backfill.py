"""E2E (brief 300): read the plant's historian. A simulated PI Web API and a simulated InfluxDB hold 90 days of a sample packaging line
(SYNTHETIC, labelled as sample). The collector suggests the mapping from the historian's tag names, backfills the 90 days through
its edge buffer and uplink into the real connection routes (in-memory store stand-ins, as in test_plant_in_a_box), and the numbers
the API then stores are compared with what the line really did: every stop once, the weekly availability trend and the weekly good
counts, and the same again after a second backfill (idempotent) and after the historian restarts mid-run (resumed, no gap).

Read-only throughout: the simulated historians record any write attempt, and there must be none.
"""
from __future__ import annotations

import sys
from datetime import timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))      # plantsim is test support, not installed in the e2e job

from collector.mapping.buffer import SignalBuffer  # noqa: E402
from collector.mapping.uplink import Uplink  # noqa: E402
from collector.sources import ReadOnlyHttp  # noqa: E402
from collector.sources.historian import (Backfill, InfluxHistory, InfluxReadOnlyHttp, PiHistory,  # noqa: E402
                                         suggest_historian_mappings)
from plantsim.compare import StoredStop, TrueStop, availability, compare_stops  # noqa: E402
from plantsim.harness import ApiHarness  # noqa: E402
from plantsim.servers.historian import LABEL, HistorianSim  # noqa: E402

UTC = timezone.utc
IDEAL_CYCLE_S = 0.6                       # 100 parts a minute, as plantsim.live


def pi(sim):
    return PiHistory(ReadOnlyHttp("https://pi.sample.test/piwebapi", transport=sim.pi_transport()))


def influx(sim):
    return InfluxHistory(InfluxReadOnlyHttp("https://influx.sample.test", org=sim.org, token=sim.token,
                                            transport=sim.influx_transport()), bucket=sim.bucket)


def map_items(machine_id: str, tags) -> list[dict]:
    by = {t.name.split(".")[-1]: t.address for t in tags}
    state = {"running": [1], "stopped": [0], "idle": [2], "faulted": [3]}
    from plantsim.line import REASON_TEXT
    return [{"address": by["State"], "machine_id": machine_id, "role": "run_state", "params": state},
            {"address": by["FaultCode"], "machine_id": machine_id, "role": "fault_code", "params": {"reasons": REASON_TEXT}},
            {"address": by["GoodCount"], "machine_id": machine_id, "role": "good_count", "params": {"ideal_cycle_seconds": IDEAL_CYCLE_S}},
            {"address": by["RejectCount"], "machine_id": machine_id, "role": "reject_count", "params": {}}]


def upload(uplink: Uplink, buf: SignalBuffer) -> int:
    sent = 0
    while buf.count():
        r = uplink.flush(buf)
        assert r.error is None, r.error
        sent += r.sent
    return sent


def backfill(sim, reader, api, cid, tags, tmp, name="run", **kw):
    buf = SignalBuffer(tmp / f"{name}.sqlite", max_rows=5_000_000)
    uplink = Uplink(api.http, cid)
    bf = Backfill(reader, buf, tmp / f"{name}.json", connection_id=cid, page_size=2000, requests_per_second=1000,
                  drain=lambda: upload(uplink, buf), sleep=lambda s: None, **kw)
    res = bf.run([t.address for t in tags if t.name.split(".")[-1] in ("State", "FaultCode", "GoodCount", "RejectCount")],
                 sim.truth.start, sim.truth.end + timedelta(seconds=1))
    return res, buf, uplink


def week_starts(sim):
    t = sim.truth.start
    while t < sim.truth.end:
        yield t, min(t + timedelta(days=7), sim.truth.end)
        t += timedelta(days=7)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("historian")
    sim = HistorianSim()
    api = ApiHarness()
    api.set_clock(lambda: sim.truth.end + timedelta(hours=1))
    reader = pi(sim)
    tags = reader.tags()
    s = suggest_historian_mappings(tags, machines=[{"id": "m1", "name": "Filler"}])
    machine = api.machine("Filler")
    cid = api.connection("pi", "SAMPLEPI (simulated historian)")
    api.confirm_map(cid, map_items(machine, tags))
    api.turn_on(cid)
    res, buf, uplink = backfill(sim, reader, api, cid, tags, tmp)
    sent = upload(uplink, buf)
    yield {"sim": sim, "api": api, "cid": cid, "machine": machine, "tags": tags, "res": res, "sent": sent, "suggest": s, "tmp": tmp,
           "uplink": uplink}
    api.close()


def stored(w) -> list[StoredStop]:
    return [StoredStop(e.started_at, e.ended_at, e.reason_code) for e in w["api"].stops(w["cid"], w["machine"])]


def test_it_is_sample_data(world):
    assert "SAMPLE" in LABEL and world["sim"].truth.end - world["sim"].truth.start == timedelta(days=90)


def test_mapping_is_suggested_from_the_historian_tag_names(world):
    (m,) = world["suggest"].machines
    assert m.machine_id == "m1"
    assert m.best("good_count").address.endswith("Filler.GoodCount") and m.best("run_state").address.endswith("Filler.Running")
    assert m.best("good_count").evidence


def test_ninety_days_arrive_and_every_stop_is_stored_once(world):
    sim = world["sim"]
    assert world["res"].status == "done"
    cmp = compare_stops([TrueStop(s.start, s.end, s.reason_code or "OK") for s in sim.truth.stops], stored(world), tol_s=5.0)
    assert cmp.lost == [] and cmp.duplicates == [] and cmp.extra == [], (cmp.lost[:3], cmp.extra[:3])
    assert cmp.matched == cmp.truth and cmp.truth > 3000


def test_the_weekly_trend_shows_the_history(world):
    sim, got = world["sim"], stored(world)
    weeks = list(week_starts(sim))
    assert len(weeks) >= 12
    for a, b in weeks:
        want = availability([(s.start, s.end) for s in sim.truth.stops], a, b)
        have = availability([(s.start, s.end) for s in got], a, b)
        assert abs(want - have) <= 0.01, (a.date(), want, have)
    runs = world["api"].runs(world["cid"], world["machine"])
    good_truth = sim.truth.totals["good"]
    assert abs(sum(r.good for r in runs) - good_truth) <= good_truth * 0.001 + 1


def test_a_second_backfill_changes_nothing(world, tmp_path):
    api, sim = world["api"], world["sim"]
    before_stops, before_good = len(stored(world)), sum(r.good for r in api.runs(world["cid"], world["machine"]))
    res, buf, uplink = backfill(sim, pi(sim), api, world["cid"], world["tags"], tmp_path, name="again")
    upload(uplink, buf)
    assert res.status == "done"
    assert len(stored(world)) == before_stops
    assert sum(r.good for r in api.runs(world["cid"], world["machine"])) == before_good
    assert len(api.signals(world["cid"])) == len({k for k in api.signals(world["cid"])})


def test_the_historian_saw_only_reads(world):
    assert world["sim"].writes == [] and {m for m, _p, _q in world["sim"].requests} == {"GET"}


def test_influx_history_gives_the_same_stops(tmp_path):
    sim = HistorianSim()
    api = ApiHarness()
    try:
        api.set_clock(lambda: sim.truth.end + timedelta(hours=1))
        reader = influx(sim)
        tags = reader.tags()
        machine = api.machine("Filler")
        cid = api.connection("pi", "Influx (simulated; the API has no influx kind yet)")
        api.confirm_map(cid, map_items(machine, tags))
        api.turn_on(cid)
        sim.fail_next = 1                                           # the historian restarts during the run
        res, buf, uplink = backfill(sim, reader, api, cid, tags, tmp_path)
        assert res.status == "failed"
        res, buf, uplink = backfill(sim, reader, api, cid, tags, tmp_path)         # same state file: resumes
        upload(uplink, buf)
        assert res.status == "done"
        got = [StoredStop(e.started_at, e.ended_at, e.reason_code) for e in api.stops(cid, machine)]
        cmp = compare_stops([TrueStop(s.start, s.end, s.reason_code or "OK") for s in sim.truth.stops], got, tol_s=5.0)
        assert cmp.lost == [] and cmp.duplicates == [] and cmp.extra == []
        assert sim.writes == []
    finally:
        api.close()
