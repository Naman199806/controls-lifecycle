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
