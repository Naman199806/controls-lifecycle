"""Readiness route (brief 126): mapping, 404, scopes. The store call is replaced by a stub (the real queries are
covered by packages/store/tests/test_readiness_db.py). The router is not in api.main yet: mounted on a local app."""
from __future__ import annotations

import uuid

from store import readiness as store_readiness
from store.errors import StoreNotFound

from api.routes import readiness as routes
from v3_harness import install_fake_store, make_client, principal

LINE = uuid.uuid4()
LAB, FIL = uuid.uuid4(), uuid.uuid4()


def counts(**kw):
    return store_readiness.LineCounts(
        line_id=LINE, line_name="Line 2", kpi_feed=False, steward_owner=True, steward_backup=False, fault_months=2,
        machines=[store_readiness.MachineCounts(LAB, "Labeller", fault_events=14, fault_months=2, parts_total=4),
                  store_readiness.MachineCounts(FIL, "Filler", has_manual=True, has_plc=True, has_guide=True,
                                                parts_total=2, parts_matched=2, parts_stocked=2, fault_events=3,
                                                fault_months=1)], **kw)


def client(monkeypatch, fn):
    install_fake_store(monkeypatch)
    monkeypatch.setattr(store_readiness, "line_facts", fn)
    return make_client(routes.router)


def test_maps_score_parts_fixes_and_machines(monkeypatch):
    c, _ = client(monkeypatch, lambda s, line_id: counts())
    r = c.get(f"/lines/{LINE}/readiness")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["line_name"] == "Line 2" and 0 <= d["score"] < 60
    assert sum(p["weight"] for p in d["parts"]) == 100
    top = d["fixes"][0]
    assert top["rank"] == 1 and top["kind"] == "upload_manual" and top["machine_id"] == str(LAB)
    assert top["text"] == "Upload the manual for Labeller: 14 past faults would get a cited answer."
    assert top["href"] == f"/machines/{LAB}/manuals"
    assert len(d["fixes"]) <= 10 and d["fixes_total"] >= len(d["fixes"])
    by = {m["name"]: m for m in d["machines"]}
    assert by["Filler"]["cannot"] == [] and by["Labeller"]["cannot"]


def test_unknown_line_is_404(monkeypatch):
    def boom(s, line_id):
        raise StoreNotFound("line not found")
    c, _ = client(monkeypatch, boom)
    assert c.get(f"/lines/{LINE}/readiness").status_code == 404


def test_bad_id_is_422(monkeypatch):
    c, _ = client(monkeypatch, lambda s, line_id: counts())
    assert c.get("/lines/not-a-uuid/readiness").status_code == 422


def test_route_only_reads():
    assert {m for r in routes.router.routes for m in r.methods} == {"GET"}
