"""Brief 214: the data-health route on an in-memory store (the checks themselves are tested in rules)."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from api.routes import data_quality as route
from v3_harness import make_client

NOW = datetime(2026, 3, 10, 14, 0, tzinfo=timezone.utc)
LINE, M1, CONN = uuid4(), uuid4(), uuid4()


def mapped(address, role, **params):
    return NS(connection_id=CONN, address=address, machine_id=M1, machine_name="Filler", role=role, params=params)


def sample(address, minutes, value):
    t = NOW - timedelta(minutes=minutes)
    return NS(connection_id=CONN, address=address, ts=t, value=value, received_at=t)


def inputs(samples, signals=None, connection_ids=(CONN,), drift=None):
    return NS(line_id=LINE, line_name="Line 1", plant_id=uuid4(), connection_ids=tuple(connection_ids),
              signals=signals if signals is not None else [mapped("S", "run_state"), mapped("G", "good_count"),
                                                           mapped("R", "reject_count")],
              samples=samples, stops=[], drift_seconds=drift, truncated=False)


def clean():
    out = [sample("S", 120, 1.0)]
    for m in range(120, 0, -2):
        out += [sample("G", m, (120 - m) * 5.0), sample("R", m, 0.0)]
    return out


def test_clean_line_is_trusted_everywhere():
    out = route.build(inputs(clean()), hours=2, now=NOW)
    assert {k: t.status for k, t in out.kpis.items()} == {k: "trusted" for k in ("availability", "performance", "quality", "oee")}
    assert out.problems == [] and out.monitored and "clean" in out.summary
    assert [m.machine_name for m in out.machines] == ["Filler"]


def test_a_gap_shows_up_with_since_minutes_and_where_to_fix():
    data = [s for s in clean() if not (60 <= (NOW - s.ts).total_seconds() / 60 <= 80 and s.address in "GR")]
    out = route.build(inputs(data), hours=2, now=NOW)
    gaps = [p for p in out.problems if p.code == "gap"]
    assert {g.address for g in gaps} == {"G", "R"} and gaps[0].minutes >= 18
    assert gaps[0].fix == "connection" and gaps[0].fix_link == "/settings/integrations/connections"
    t = out.kpis["performance"]
    assert t.status == "check" and t.gaps and t.minutes_affected >= 18
    assert out.kpis["availability"].status == "trusted"
    assert next(s for s in out.signals if s.address == "G").status == "problem"


def test_mapping_problems_link_to_the_line_data_page():
    data = clean() + [sample("G", 0, -4.0)]
    out = route.build(inputs(data), hours=2, now=NOW)
    f = next(p for p in out.problems if p.code == "out_of_range")
    assert f.fix == "mapping" and f.fix_link == f"/lines/{LINE}/data"


def test_limits_come_from_the_map_params():
    signals = [mapped("S", "run_state"), mapped("G", "good_count"), mapped("R", "reject_count"),
               mapped("V", "speed", min=0, max=300)]
    data = clean() + [sample("V", m, 250.0) for m in range(120, 0, -2)] + [sample("V", 0, 900.0)]
    out = route.build(inputs(data, signals=signals), hours=2, now=NOW)
    assert [p.code for p in out.problems] == ["out_of_range"]


def test_no_connection_on_is_not_monitored():
    out = route.build(inputs([], signals=[], connection_ids=()), hours=24, now=NOW)
    assert not out.monitored and out.kpis["oee"].status == "not_enough_data"
    assert "No live connection" in out.summary


def test_not_enough_data_names_the_missing_signal():
    out = route.build(inputs([sample("S", 5, 1.0)], signals=[mapped("S", "run_state")]), hours=2, now=NOW)
    assert out.kpis["availability"].status == "trusted"
    assert out.kpis["quality"].status == "not_enough_data" and "good count" in out.kpis["quality"].reasons[0]


def test_route_reads_through_the_store_and_validates_hours(monkeypatch):
    class Store:
        def line_inputs(self, s, line_id, start, end):
            assert end > start and (end - start) >= timedelta(hours=2)
            return inputs(clean())

    @contextmanager
    def fake_db(principal):
        yield object()

    monkeypatch.setattr(route, "_store", lambda: Store())
    monkeypatch.setattr(route, "tenant_db", fake_db)
    monkeypatch.setattr(route, "_now", lambda: NOW)
    client, _who = make_client(route.router)
    r = client.get(f"/lines/{LINE}/data-quality?hours=2")
    assert r.status_code == 200, r.text
    assert r.json()["kpis"]["oee"]["status"] == "trusted"
    assert client.get(f"/lines/{LINE}/data-quality?hours=0").status_code == 422
    assert client.get(f"/lines/{LINE}/data-quality?hours=9999").status_code == 422
