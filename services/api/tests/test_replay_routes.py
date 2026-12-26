"""Brief 313: the shift replay route on a real Postgres (all migrations, RLS)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import cov_pg
import pytest

from api.routes import replay as routes

NOW = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
DAY = datetime(2026, 12, 7, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("replay")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import live, machines, tenant_session

    _, line = cov_pg.plant_line(engine, tenants[0], "Replay plant", "Replay line")
    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        filler, capper = (machines.create(s, line, n).id for n in ("Filler", "Capper"))
        ev = lambda state, minutes, code=None: live.StateEventIn(state, DAY + timedelta(minutes=minutes), code, code)  # noqa: E731
        live.save_events(s, "mqtt", filler, [ev("running", 14 * 60), ev("faulted", 15 * 60, "JAM"),
                                             ev("running", 15 * 60 + 12)])
        live.save_samples(s, "mqtt", capper, [live.SampleIn("Buffer level", DAY + timedelta(minutes=14 * 60 + m), 10 + m)
                                              for m in range(3)])
    return {"line": line, "filler": str(filler), "capper": str(capper)}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    return c, who


def test_newest_shift_with_history_has_the_stop_records_and_buffer(api, world):
    c, _ = api
    r = c.get(f"/lines/{world['line']}/replay")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["shift"] == d["shifts"][0] and d["shift"]["start"].startswith("2026-12-07T14:00")
    by_id = {m["id"]: m for m in d["machines"]}
    stop = by_id[world["filler"]]["stops"][0]
    assert stop["state"] == "faulted" and stop["reason_code"] == "JAM" and stop["ended_at"].startswith("2026-12-07T15:12")
    capper = by_id[world["capper"]]
    assert capper["seen"][0][0].startswith("2026-12-07T14:00") and capper["stops"] == []
    assert [p["value"] for p in capper["buffers"][0]["points"]] == [10, 11, 12]
    assert "idle time is not stored" in d["basis"]


def test_a_chosen_shift_and_a_bad_start(api, world):
    c, _ = api
    d = c.get(f"/lines/{world['line']}/replay", params={"start": "2026-12-06T15:00:00Z"}).json()
    assert d["shift"]["day"] == "2026-12-06" and all(m["stops"] == [] for m in d["machines"])
    assert c.get(f"/lines/{world['line']}/replay", params={"start": "soon"}).status_code == 422
    assert c.get(f"/lines/{world['line']}/replay", params={"start": "2027-01-01T00:00:00Z"}).status_code == 422


def test_another_tenant_gets_404(api, tenants, world):
    c, who = api
    cov_pg.act(who, tenants[1])
    assert c.get(f"/lines/{world['line']}/replay").status_code == 404


# ---- motion (brief 341) ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def counted(engine, tenants):
    from store import connections, machines, tenant_session

    _, line = cov_pg.plant_line(engine, tenants[0], "Motion plant", "Motion line")
    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        filler, capper = (machines.create(s, line, n).id for n in ("Filler", "Capper"))
        cid = connections.create(s, line, "opcua", "Sample PLC").id
        connections.save_map(s, cid, [
            connections.MapIn("good", filler, "good_count", {"ideal_cycle_seconds": 0.6}),
            connections.MapIn("state", filler, "run_state", {"running": [1], "stopped": [0]})])
        connections.set_status(s, cid, "on")
        at = lambda minutes: NOW - timedelta(minutes=10 - minutes)  # noqa: E731
        connections.save_signals(s, cid, [connections.SignalIn("good", at(m), m * 90) for m in range(10)]
                                 + [connections.SignalIn("state", at(0), 1)], received_at=NOW)
    return {"line": line, "filler": str(filler), "capper": str(capper), "connection": cid}


def test_motion_gives_the_measured_rate_and_says_what_has_no_counter(api, counted):
    c, _ = api
    r = c.get(f"/lines/{counted['line']}/motion")
    assert r.status_code == 200, r.text
    by_id = {m["id"]: m for m in r.json()["machines"]}
    filler, capper = by_id[counted["filler"]], by_id[counted["capper"]]
    assert filler["counter"] and filler["running"] is True and filler["silent"] is None
    assert [x["per_min"] for x in filler["steps"]] == [90.0] and filler["old_after_seconds"] == 150
    assert capper == {**capper, "counter": False, "steps": [], "last_count_at": None, "running": None}


def test_motion_of_a_quiet_collector_says_so_live_and_not_in_a_past_window(api, engine, tenants, counted):
    from store import connections, tenant_session

    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        connections.set_health(s, counted["connection"], {"collector": "quiet", "quiet_since": NOW.isoformat()})
    c, _ = api
    live = c.get(f"/lines/{counted['line']}/motion").json()["machines"]
    assert [m["silent"] for m in live if m["counter"]] == ["quiet"]
    past = c.get(f"/lines/{counted['line']}/motion",
                 params={"start": (NOW - timedelta(hours=1)).isoformat(), "end": NOW.isoformat()}).json()["machines"]
    assert [m["silent"] for m in past if m["counter"]] == [None]


def test_motion_window_is_bounded_and_another_tenants_line_is_not_found(api, tenants, counted):
    c, who = api
    url = f"/lines/{counted['line']}/motion"
    assert c.get(url, params={"start": (NOW - timedelta(days=2)).isoformat()}).status_code == 422
    assert c.get(url, params={"start": NOW.isoformat(), "end": NOW.isoformat()}).status_code == 422
    assert c.get(url, params={"end": "soon"}).status_code == 422
    cov_pg.act(who, tenants[1])
    assert c.get(url).status_code == 404
