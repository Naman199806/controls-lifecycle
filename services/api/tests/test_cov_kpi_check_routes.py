"""Coverage for api.routes.kpi_check (brief 267): windows, notes, bases, cross-tenant 404."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
import store

from api.routes import kpi_check as kc
from cov267_api_helpers import READ, client_for, install_session, principal, repo
from v3_harness import TENANT_B, USER_B

LID = uuid.uuid4()
T0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)


def _run(i=0, shift="A", basis="rated", plant=0.9, ended_hours=8):
    s = T0 + timedelta(days=i)
    return N(line_id=LID, machine_id=None, shift=shift, started_at=s, ended_at=s + timedelta(hours=ended_hours), good=800,
             scrap=20, ideal_cycle_seconds=30.0, source_file="counts.csv", source_row=i + 2, plant_availability=plant,
             plant_performance=plant, plant_quality=plant, plant_oee=plant, ideal_cycle_basis=basis)


def _event(i=0):
    s = T0 + timedelta(days=i, hours=2)
    return N(line_id=LID, machine_id=None, started_at=s, ended_at=s + timedelta(minutes=30), planned=False, oee_loss=None,
             reason_code="JAM", reason_text="Jam", source_file="stops.csv", source_row=i + 2)


def _kpis(monkeypatch, runs, events=(), names=None, **kw):
    kpis = N(runs_for_line=lambda s, lid, a, b, **k: runs, events_for_line=lambda s, lid, a, b, **k: list(events),
             line_names=lambda s, ids: names if names is not None else {LID: "Line 4"}, **kw)
    monkeypatch.setattr(store, "kpis", kpis, raising=False)


def _client(monkeypatch):
    install_session(monkeypatch)
    return client_for(kc.router, scopes=READ)


def test_check_with_plant_values_mixed_basis_and_coverage_warning(monkeypatch):
    c, _ = _client(monkeypatch)
    _kpis(monkeypatch, [_run(0, "A", "rated"), _run(1, None, "derived", plant=0.5, ended_hours=2)], [_event(0)])
    r = c.get(f"/lines/{LID}/kpi-check", params={"from": "2026-12-01", "to": "2026-12-10T00:00:00Z"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["line"]["name"] == "Line 4" and b["ideal_cycle_basis"] == "mixed" and b["has_plant_values"]
    assert b["data"] == {"runs": 2, "events": 1} and len(b["shifts"]) == 2 and len(b["tiles"]) == 4
    assert b["shifts"][0]["label"].endswith("A") and b["shifts"][1]["label"] == "2026-12-02"
    assert any(s["misses"] for s in b["shifts"])


def test_notes_when_no_counts_no_plant_values_and_a_capped_read(monkeypatch):
    c, _ = _client(monkeypatch)
    _kpis(monkeypatch, [], names={})
    monkeypatch.setattr(store, "lines", N(get=lambda s, i: N(name="Fallback")))
    b = c.get(f"/lines/{LID}/kpi-check").json()
    assert b["line"]["name"] == "Fallback" and b["ideal_cycle_basis"] == "unknown" and b["data"]["runs"] == 0
    assert "No production counts" in b["notes"][0]
    _kpis(monkeypatch, [_run(0, plant=None)])
    b = c.get(f"/lines/{LID}/kpi-check").json()
    assert not b["has_plant_values"] and any("nothing to compare" in n for n in b["notes"])
    _kpis(monkeypatch, [_run(0), _run(1)], MAX_READ=2)
    b = c.get(f"/lines/{LID}/kpi-check").json()
    assert any("first 2 shifts" in n for n in b["notes"])


def test_window_validation_and_naive_dates():
    assert kc._when(None, "from") is None
    assert kc._when("2026-12-01", "from") == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert kc._when("2026-12-01T05:00:00+02:00", "from") == datetime(2026, 12, 1, 3, tzinfo=timezone.utc)
    with pytest.raises(Exception) as e:
        kc._when("garbage", "from")
    assert e.value.status_code == 422


def test_bad_window_is_422_and_a_missing_line_is_404(monkeypatch):
    c, who = _client(monkeypatch)
    _kpis(monkeypatch, [])
    assert c.get(f"/lines/{LID}/kpi-check", params={"from": "x"}).status_code == 422
    assert c.get(f"/lines/{LID}/kpi-check", params={"from": "2026-12-05", "to": "2026-12-01"}).status_code == 422
    assert c.get(f"/lines/{LID}/kpi-check", params={"from": "2025-01-01", "to": "2026-12-01"}).status_code == 422
    assert c.get("/lines/not-a-uuid/kpi-check").status_code == 422
    monkeypatch.setattr(store, "kpis", N(runs_for_line=lambda *a, **k: (_ for _ in ()).throw(store.StoreNotFound("line")),
                                         events_for_line=None, line_names=None), raising=False)
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    assert c.get(f"/lines/{LID}/kpi-check").status_code == 404
