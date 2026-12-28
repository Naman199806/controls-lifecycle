"""Brief 366: a source's clock, what is said about it and the correction, with in-memory stores. The real tables are in
tests/e2e/test_zz_source_clock.py. Synthetic data only."""
from __future__ import annotations

from datetime import timedelta

import pytest

from api.routes import connections as routes
from api.routes import source_clock as clock_routes
from test_connections_routes import env, iso, wizard_to_mapped, NOW, _derived  # noqa: F401 - env is a fixture
from v3_harness import principal

STATE, GOOD = "ns=2;s=Filler3.State", "ns=2;s=Filler3.Good"
BEHIND = timedelta(minutes=7)


def measured(low, *, method="subscription"):
    return {"method": method, "values": 500, "buckets": 40, "span_s": 600, "low_s": low, "typical_s": low}


@pytest.fixture
def world(env, monkeypatch):
    c, who, conns, kpis, _inc, ids = env
    for route in clock_routes.router.routes:                         # signed in as the same person as the rest
        for dep in route.dependant.dependencies:
            if dep.name == "principal":
                c.app.dependency_overrides[dep.call] = lambda: who.current
    c.app.include_router(clock_routes.router)
    monkeypatch.setattr(clock_routes, "_now", lambda: NOW)
    return c, who, conns, kpis, ids


def heartbeat(c, cid, block="none", status="up"):
    body = {"status": status, "sent_at": iso(NOW)}
    if block != "none":
        body["source_clock"] = block
    r = c.post(f"/connections/{cid}/collector/health", json=body)
    assert r.status_code == 200, r.text


def clock_of(c, ids, cid):
    r = c.get("/clocks", params={"line_id": str(ids["line"])})
    assert r.status_code == 200, r.text
    return next(x for x in r.json()["items"] if x["connection_id"] == cid)


def on(c, ids):
    cid = wizard_to_mapped(c, ids)
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    return cid


def shift(c, cid, *, behind=BEHIND):
    """Two hours ending now, a stop from 60 to 50 minutes ago, stamped by a clock that is `behind`."""
    def at(minutes_ago):
        return NOW - timedelta(minutes=minutes_ago) - behind
    items = [(STATE, at(120), 1), (STATE, at(60), 2), (STATE, at(50), 1)]
    items += [(GOOD, at(120 - m), m * 10) for m in range(0, 121)]
    r = c.post(f"/connections/{cid}/collector/signals",
               json={"items": [{"address": a, "ts": iso(t), "value": v} for a, t, v in items]})
    assert r.status_code == 200, r.text


def stops(kpis, cid):
    return [e for e in kpis.events if e.source_file == f"conn:{cid}"]


def test_no_heartbeat_and_an_older_collector_cannot_tell(world):
    c, _w, _conns, _k, ids = world
    cid = on(c, ids)
    assert (clock_of(c, ids, cid)["verdict"], clock_of(c, ids, cid)["reason"]) == ("cannot_tell", "not_heard")
    heartbeat(c, cid)
    got = clock_of(c, ids, cid)
    assert (got["verdict"], got["reason"]) == ("cannot_tell", "older_collector")
    assert got["machines"]


def test_a_source_behind_is_said_and_kept_while_the_source_is_down(world):
    c, _w, _conns, _k, ids = world
    cid = on(c, ids)
    heartbeat(c, cid, measured(421))
    got = clock_of(c, ids, cid)
    assert (got["verdict"], got["offset_s"], got["residual_s"]) == ("behind", 421, 421)
    heartbeat(c, cid, status="down")
    assert clock_of(c, ids, cid)["verdict"] == "behind"
    assert c.get("/clocks", params={"machine_id": str(ids["filler"])}).json()["items"][0]["verdict"] == "behind"


def test_accepting_moves_the_numbers_keeps_stored_times_and_undo_puts_them_back(world):
    c, _w, conns, kpis, ids = world
    cid = on(c, ids)
    shift(c, cid)
    heartbeat(c, cid, measured(420))
    before = stops(kpis, cid)
    assert [e.started_at for e in before] == [NOW - timedelta(minutes=60) - BEHIND]
    stored = dict(next(iter(conns.signals.values())))

    r = c.post(f"/connections/{cid}/clock-correction",
               json={"seconds": 420, "from": iso(NOW - timedelta(hours=3))})
    assert r.status_code == 201, r.text
    assert r.json()["correction"]["seconds"] == 420 and r.json()["residual_s"] == 0
    moved = stops(kpis, cid)
    assert [e.started_at for e in moved] == [NOW - timedelta(minutes=60)]
    assert [e.id for e in moved] == [e.id for e in before]                   # the same stop: what is on it stays
    assert next(iter(conns.signals.values())) == stored                      # no raw value changed
    assert conns.clocks.audit[-1][0] == "accepted"

    again = c.post(f"/connections/{cid}/clock-correction", json={"seconds": 60, "from": iso(NOW)})
    assert again.status_code == 422 and "undo it first" in again.text

    r = c.delete(f"/connections/{cid}/clock-correction")
    assert r.status_code == 200 and r.json()["correction"] is None
    back = stops(kpis, cid)
    assert [(e.id, e.started_at) for e in back] == [(e.id, e.started_at) for e in before]
    assert c.delete(f"/connections/{cid}/clock-correction").status_code == 404


def test_new_values_are_corrected_and_a_clock_set_right_ends_it(world):
    c, _w, _conns, kpis, ids = world
    cid = on(c, ids)
    assert c.post(f"/connections/{cid}/clock-correction",
                  json={"seconds": 420, "from": iso(NOW - timedelta(hours=3))}).status_code == 201
    shift(c, cid)
    assert [e.started_at for e in stops(kpis, cid)] == [NOW - timedelta(minutes=60)]
    heartbeat(c, cid, measured(1))
    assert clock_of(c, ids, cid)["residual_s"] == -419                        # the correction is now the error
    r = c.post(f"/connections/{cid}/clock-correction/end", json={"at": iso(NOW)})
    assert r.status_code == 200, r.text
    assert r.json()["correction"]["until_ts"] and r.json()["residual_s"] == 1
    assert [e.started_at for e in stops(kpis, cid)] == [NOW - timedelta(minutes=60)]


@pytest.mark.parametrize("seconds, hours_ago", [(0, 1), (100_000, 1), (420, 24 * 20), (420, -2)])
def test_a_correction_outside_the_limits_is_refused(world, seconds, hours_ago):
    c, _w, _conns, _k, ids = world
    cid = on(c, ids)
    r = c.post(f"/connections/{cid}/clock-correction",
               json={"seconds": seconds, "from": iso(NOW - timedelta(hours=hours_ago))})
    assert r.status_code == 422, r.text


def test_the_end_cannot_be_in_the_future(world):
    c, _w, _conns, _k, ids = world
    cid = on(c, ids)
    assert c.post(f"/connections/{cid}/clock-correction/end",
                  json={"at": iso(NOW + timedelta(hours=1))}).status_code == 422


def test_another_company_sees_and_changes_nothing(world):
    c, who, _conns, _k, ids = world
    cid = on(c, ids)
    heartbeat(c, cid, measured(420))
    who.current = principal(tenant="00000000-0000-0000-0000-0000000000ff")
    assert c.get("/clocks", params={"line_id": str(ids["line"])}).json()["items"] == []
    assert c.post(f"/connections/{cid}/clock-correction",
                  json={"seconds": 420, "from": iso(NOW)}).status_code == 404
