"""Problem report repository (brief 89) against a real Postgres with RLS. Skipped without a database.

The incident table is brief 88's (0025). When it is present, the helper inserts a contract-shaped incident
row so the FK holds; until then incident ids are plain UUIDs (0026 adds the FK only when the table exists).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import problem_reports as pr
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

T0 = datetime(2026, 11, 20, 2, 10, tzinfo=timezone.utc)
D = {"D1": {"text": {"what": "Gripper drops cartons"}}, "D2": {}, "D3": {}}
RCA = {"root_causes": [{"statement": "Worn cups", "category": "material",
                        "evidence": [{"kind": "event", "ref": "ev-1", "label": "Vacuum 0.2 bar"}]}]}


def setup(s, tag=None, *, model=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"PS plant {tag}")
    ln = lines.create(s, p.id, "Pack line 4")
    return ln, machines.create(s, ln.id, f"Palletizer {tag}", oem="Acme Robotics" if model else None, model=model)


def incident(s, ln, m, code="E-101", started=T0):
    iid = uuid.uuid4()
    if s.conn.execute(text("select to_regclass('public.incident')")).scalar() is not None:
        s.conn.execute(text(
            "insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, fault_code, started_at, "
            "opened_by, resolved_at, fix_text) values (:id, :t, :m, :l, 'Drops', 'resolved', 2, :c, :st, :u, "
            ":st + interval '1 hour', 'Replaced the worn gripper pad')"),
            {"id": iid, "t": s.tenant_id, "m": m.id, "l": ln.id, "c": code, "st": started, "u": s.user_id})
    return iid


def item(ln, m, iid, **kw):
    d = dict(incident_id=iid, kind="3d", title="Palletizer drops cartons", machine_id=m.id, line_id=ln.id,
             fault_code="E-101", started_at=T0, disciplines=D, rca={},
             draft_meta={"model": "fake-model-1", "fields": {"D1.what": ["ev:1"]}})
    d.update(kw)
    return pr.ReportIn(**d)


def test_create_get_update_and_list(a):
    with a() as s:
        ln, m = setup(s)
        iid = incident(s, ln, m)
        r = pr.create(s, item(ln, m, iid))
        assert (r.status, r.kind, r.version, r.machine_name, r.fault_code) == ("draft", "3d", 1, m.name, "E-101")
        assert r.disciplines["D1"]["text"]["what"] == "Gripper drops cartons"
        assert r.draft_meta["fields"] == {"D1.what": ["ev:1"]} and r.approved_by is None
        with pytest.raises(StoreInvalidInput):
            pr.create(s, item(ln, m, iid))                      # one 3D per incident
        r8 = pr.create(s, item(ln, m, iid, kind="8d", disciplines={}))
        got = pr.update_content(s, r.id, disciplines={"D1": {"text": {"what": "Drops"}}}, rca=RCA, title="Drops")
        assert got.title == "Drops" and got.rca == RCA and got.updated_at >= r.updated_at
        assert [x.id for x in pr.list_for_incident(s, iid)] == [r.id, r8.id]
        assert [x.id for x in pr.list_for_line(s, ln.id).items] == [r.id, r8.id]
        assert [x.id for x in pr.list_for_line(s, ln.id, status="draft", limit=1).items] == [r.id]
        rec = {"recurring": True, "matches": [], "window_days": 90, "message": "x"}
        assert pr.set_recurrence(s, r.id, rec).recurrence == rec


def test_review_approve_reopen_keeps_versions(a):
    with a() as s:
        ln, m = setup(s)
        r = pr.create(s, item(ln, m, incident(s, ln, m), rca=RCA))
        with pytest.raises(StoreInvalidTransition):
            pr.set_status(s, r.id, "approved")
        pr.set_status(s, r.id, "in_review")
        with pytest.raises(StoreInvalidTransition):
            pr.update_content(s, r.id, disciplines=D, rca=RCA)   # frozen while in review
        ok = pr.set_status(s, r.id, "approved", knowledge={"root_cause": "Worn cups", "root_cause_category": "material",
                                                           "permanent_fixes": ["Cup PM every 4 months"]})
        assert ok.status == "approved" and ok.approved_by is not None and ok.approved_at is not None
        assert (ok.root_cause, ok.root_cause_category, ok.permanent_fixes) == (
            "Worn cups", "material", ["Cup PM every 4 months"])
        back = pr.set_status(s, r.id, "draft", reason="New evidence from the night shift")
        assert back.version == 2 and back.approved_at is None and back.status == "draft"
        h = pr.history(s, r.id)
        assert [(x.from_status, x.to_status, x.version) for x in h] == [
            (None, "draft", 1), ("draft", "in_review", 1), ("in_review", "approved", 1), ("approved", "draft", 2)]
        assert h[3].reason == "New evidence from the night shift"
        v1 = pr.approved_version(s, r.id, 1)
        assert v1.snapshot["rca"] == RCA and v1.changed_by is not None
        with pytest.raises(StoreNotFound):
            pr.approved_version(s, r.id, 2)
        with pytest.raises(StoreInvalidInput):
            pr.set_status(s, r.id, "closed")


def test_confirmed_knowledge_ranks_same_machine_and_code_then_same_model(a):
    with a() as s:
        ln, m = setup(s, model="PX-9")
        _, twin = setup(s, model="PX-9")
        _, other = setup(s)
        approved = {}
        for name, machine, code in (("same", m, "e-101"), ("twin", twin, "E-101"), ("othercode", m, "E-555"),
                                    ("othermachine", other, "E-101")):
            r = pr.create(s, item(ln, machine, incident(s, ln, machine, code), fault_code=code, rca=RCA,
                                  title=f"Report {name}"))
            pr.set_status(s, r.id, "in_review")
            approved[name] = pr.set_status(s, r.id, "approved", knowledge={
                "root_cause": f"Cause {name}", "root_cause_category": "material", "permanent_fixes": ["PM"]})
        draft = pr.create(s, item(ln, m, incident(s, ln, m), title="Still a draft"))
        got = pr.confirmed_knowledge(s, machine_id=m.id, fault_code=" E-101 ")
        assert [k.root_cause for k in got] == ["Cause same", "Cause twin", "Cause othercode"]
        assert [k.match for k in got] == ["machine_and_fault_code", "model_and_fault_code", "machine"]
        assert got[0].report_id == approved["same"].id and got[0].version == 1 and got[0].permanent_fixes == ["PM"]
        assert draft.id not in {k.report_id for k in got}
        assert [k.root_cause for k in pr.confirmed_knowledge(s, fault_code="E-101", limit=10)] == [
            "Cause same", "Cause twin", "Cause othermachine"]


def test_occurrences_for_recurrence(a):
    with a() as s:
        ln, m = setup(s)
        r = pr.create(s, item(ln, m, incident(s, ln, m), started_at=T0 - timedelta(days=20)))
        pr.update_content(s, r.id, disciplines=D, rca=RCA)
        pr.set_status(s, r.id, "in_review")
        pr.set_status(s, r.id, "approved", knowledge={"root_cause": "Worn", "root_cause_category": "material",
                                                      "permanent_fixes": []})
        got = pr.occurrences(s, m.id, since=T0 - timedelta(days=90))
        assert [(o.incident_id, o.root_cause_category) for o in got] == [(r.incident_id, "material")]
        assert pr.occurrences(s, m.id, since=T0 - timedelta(days=10)) == []


def test_rls_hides_other_tenant(a, b):
    with a() as s:
        ln, m = setup(s)
        r = pr.create(s, item(ln, m, incident(s, ln, m)))
    with b() as s:
        with pytest.raises(StoreNotFound):
            pr.get(s, r.id)
        assert r.id not in {k.report_id for k in pr.confirmed_knowledge(s, fault_code="E-101")}
        with pytest.raises(StoreNotFound):
            pr.list_for_line(s, ln.id)
        assert s.conn.execute(text("select count(*) from problem_report_revision where report_id = :r"),
                              {"r": r.id}).scalar() == 0


def test_validation(a):
    with a() as s:
        ln, m = setup(s)
        iid = incident(s, ln, m)
        with pytest.raises(StoreInvalidInput):
            pr.create(s, item(ln, m, iid, kind="5d"))
        with pytest.raises(StoreInvalidInput):
            pr.create(s, item(ln, m, iid, title=" "))
        with pytest.raises(StoreNotFound):
            pr.create(s, item(ln, m, iid, machine_id=uuid.uuid4()))
