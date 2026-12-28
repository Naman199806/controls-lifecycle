"""Brief 368: the reading stretches a collector sends, on the in-memory store. The whole days are in
tests/rehearsal/test_silence.py; here are the corners."""
from __future__ import annotations

from uuid import uuid4

from test_connections_routes import env, iso, t, wizard_to_mapped  # noqa: F401 - env is a fixture


def stretch(start, until, ended=None, key=None):
    return {"id": key or str(uuid4()), "start": iso(start), "until": iso(until), "ended": ended}


def health(c, cid, status="up", **body):
    r = c.post(f"/connections/{cid}/collector/health", json={"status": status, **body})
    assert r.status_code == 200, r.text
    return r.json()["health"]


def gaps(conns, cid):
    return sorted((g.start, g.end, g.reason) for k, v in conns.gaps.items() if str(k) == cid for g in v.values())


def on(c, ids):
    cid = wizard_to_mapped(c, ids)
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    return cid


def test_an_older_collector_and_a_supervisor_report(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    assert "reading" not in health(c, cid)
    assert health(c, cid, reading=[])["reading"] is True
    assert health(c, cid, "down", error="stopped")["reading"] is True            # the supervisor sends no list
    assert "reading" not in health(c, cid, "up")                                 # rolled back to an older one


def test_a_stretch_cannot_end_before_it_starts(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    r = c.post(f"/connections/{cid}/collector/health", json={"status": "up", "reading": [stretch(t(7), t(6))]})
    assert r.status_code == 422


def test_the_time_between_two_stretches_says_why_and_a_resend_changes_nothing(env):
    c, _who, conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    sent = [stretch(t(5), t(6), "stopped"), stretch(t(6, 30), t(7))]
    for _ in range(2):
        health(c, cid, reading=sent)
    assert gaps(conns, cid) == [(t(6), t(6, 30), "not read: the collector was stopped")]


def test_a_second_plant_pc_reading_the_same_source_makes_no_gap(env):
    c, _who, conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    health(c, cid, reading=[stretch(t(5), t(6))])                 # still open: no end was given
    health(c, cid, reading=[stretch(t(6, 1), t(7))])
    assert gaps(conns, cid) == []


def test_the_gap_is_placed_by_the_sources_clock_when_that_is_known_to_be_wrong(env):
    c, _who, conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    conn = next(v for k, v in conns.conns.items() if str(k) == cid)
    conn.health = {"clock": {"verdict": "behind", "offset_s": 600.0}}
    c.post(f"/connections/{cid}/collector/signals", json={
        "items": [], "reading": [stretch(t(5), t(6), "source_down"), stretch(t(6, 30), t(7))]})
    assert gaps(conns, cid) == [(t(5, 50), t(6, 20), "not read: the source could not be reached")]


def test_a_stop_ends_at_the_last_good_moment_not_the_last_value(env):
    c, _who, _conns, kpis, _inc, ids = env
    cid = on(c, ids)
    key = str(uuid4())
    r = c.post(f"/connections/{cid}/collector/signals", json={"items": [
        {"address": "ns=2;s=Filler3.State", "ts": iso(t(6)), "value": 1},
        {"address": "ns=2;s=Filler3.State", "ts": iso(t(6, 10)), "value": 0}],
        "reading": [stretch(t(6), t(6, 10), key=key)]})
    assert r.status_code == 200, r.text
    health(c, cid, "down", error="no answer", reading=[stretch(t(6), t(6, 40), "source_down", key)])
    (stop,) = [e for e in kpis.events if e.source_file == f"conn:{cid}"]
    assert (stop.started_at, stop.ended_at) == (t(6, 10), t(6, 40))
