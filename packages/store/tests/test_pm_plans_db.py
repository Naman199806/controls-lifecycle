"""PM plans and PFMEA repository (brief 94) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import pm_plans as pm
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 1, tzinfo=timezone.utc)


def setup(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"PM plant {tag}")
    ln = lines.create(s, p.id, "Pack line 4")
    return ln, machines.create(s, ln.id, f"Palletizer {tag}")


def incident(s, ln, m, at, code="E-101", severity=2, minutes=45, title="Gripper drops cartons"):
    iid = uuid.uuid4()
    s.conn.execute(text(
        "insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, fault_code, started_at, "
        "resolved_at, fix_text) values (:id, :t, :m, :l, :title, 'resolved', :sev, :c, :st, "
        ":st + make_interval(mins => :mins), 'Fixed')"),
        {"id": iid, "t": s.tenant_id, "m": m.id, "l": ln.id, "c": code, "st": at, "sev": severity, "mins": minutes,
         "title": title})
    return iid


def work_order(s, m, at, wo_type, ext, *, downtime=None, source_format="maximo", code=None):
    wid = uuid.uuid4()
    s.conn.execute(text(
        "insert into work_order (id, tenant_id, machine_id, external_id, opened_at, wo_type, downtime_minutes, "
        "source_format, failure_code, description) values (:id, :t, :m, :e, :at, :ty, :dt, :sf, :fc, 'Work')"),
        {"id": wid, "t": s.tenant_id, "m": m.id, "e": ext, "at": at, "ty": wo_type, "dt": downtime, "sf": source_format,
         "fc": code})
    return wid


def task_in(m, **kw):
    d = dict(machine_id=m.id, title="Replace vacuum cups", source="csv", kind="replacement", interval_days=60,
             failure_mode="Cups worn", fault_codes=["e-101", "E-101", " "], external_id="PM-1")
    d.update(kw)
    return pm.TaskIn(**d)


def test_tasks_create_import_update_and_review(a):
    with a() as s:
        ln, m = setup(s)
        t = pm.create_task(s, task_in(m))
        assert (t.line_id, t.status, t.fault_codes, t.machine_name) == (ln.id, "active", ["E-101"], m.name)
        imp = pm.import_tasks(s, [task_in(m, interval_days=45), task_in(m, external_id="PM-2", title="Grease axis")])
        assert [x.id for x in imp.updated] == [t.id] and imp.updated[0].interval_days == 45
        assert len(imp.created) == 1
        assert [x.title for x in pm.list_tasks(s, line_id=ln.id).items] == ["Replace vacuum cups", "Grease axis"]
        u = pm.update_task(s, t.id, interval_days=30, kind="inspection")
        assert (u.interval_days, u.kind) == (30, "inspection")
        with pytest.raises(StoreInvalidInput):
            pm.create_task(s, task_in(m, external_id=None, source="manual_ai", status="suggested"))   # uncited
        sug = pm.create_task(s, task_in(m, external_id=None, source="manual_ai", status="suggested",
                                        citation={"document_id": "d", "page": 12, "line": 4, "quote": "Every 500 h"}))
        assert [x.id for x in pm.list_tasks(s, machine_id=m.id, status="suggested").items] == [sug.id]
        with pytest.raises(StoreInvalidInput):
            pm.review_task(s, sug.id, accept=False)                     # needs a reason
        ok = pm.review_task(s, sug.id, accept=True)
        assert ok.status == "active" and ok.reviewed_by is not None and ok.citation["page"] == 12
        with pytest.raises(StoreInvalidTransition):
            pm.review_task(s, sug.id, accept=True)
        r = pm.retire_task(s, t.id, reason="Machine rebuilt")
        assert r.status == "retired"


def test_failures_merge_incidents_and_corrective_work_orders(a):
    with a() as s:
        ln, m = setup(s)
        incident(s, ln, m, T0 + timedelta(days=10), minutes=60)
        work_order(s, m, T0 + timedelta(days=40), "corrective", "WO-1", downtime=30, code="E-101")
        work_order(s, m, T0 + timedelta(days=41), "corrective", "WO-2", source_format=None)
        s.conn.execute(text("update work_order set source_format = 'incident' where external_id = 'WO-2'"))
        work_order(s, m, T0 + timedelta(days=50), "preventive", "PM-A")
        work_order(s, m, T0 + timedelta(days=80), "preventive", "PM-B")
        got = pm.failures(s, m.id, since=T0, until=END)
        assert [(f.source, f.repair_minutes) for f in got] == [("incident", 60.0), ("work_order", 30.0)]
        assert got[0].fault_code == "E-101" and got[0].severity == 2
        assert [w.external_id for w in pm.preventive_work_orders(s, m.id)] == ["PM-A", "PM-B"]
        assert pm.drift_events(s, m.id, since=T0, until=END) == 0
        assert [x.id for x in pm.line_machines(s, ln.id)] == [m.id]


def test_recommendations_supersede_decide_and_export(a):
    with a() as s:
        ln, m = setup(s)
        t = pm.create_task(s, task_in(m))

        def rec(**kw):
            d = dict(machine_id=m.id, title=t.title, action="shorten", data_status="ok", rule_id="PM-R3",
                     policy_version="pm-reliability-1.0", window_start=T0, window_end=END, pm_task_id=t.id,
                     current_interval_days=60, proposed_interval_days=26, detail={"reasons": ["x"]})
            d.update(kw)
            return pm.RecommendationIn(**d)

        first = pm.save_analysis(s, m.id, [rec()])
        second = pm.save_analysis(s, m.id, [rec(), rec(pm_task_id=None, action="add", title="New PM for E-9",
                                                       fault_code="E-9", current_interval_days=None, rule_id="PM-R6")])
        assert pm.get_recommendation(s, first[0].id).status == "superseded"
        assert second[0].task_external_id == "PM-1" and second[0].detail == {"reasons": ["x"]}
        with pytest.raises(StoreInvalidInput):
            pm.save_analysis(s, m.id, [rec(action="add")])            # an add has no task
        page = pm.list_recommendations(s, line_id=ln.id, status="proposed")
        assert sorted(r.id for r in page.items) == sorted(r.id for r in second)  # same-millisecond UUIDv7s: order not guaranteed
        with pytest.raises(StoreInvalidInput):
            pm.decide(s, second[1].id, accept=False)
        acc = pm.decide(s, second[0].id, accept=True)
        assert acc.status == "accepted" and acc.decided_at is not None
        pm.decide(s, second[1].id, accept=False, reason="Covered by the OEM service")
        with pytest.raises(StoreInvalidTransition):
            pm.decide(s, second[0].id, accept=False, reason="again")
        out = pm.export_accepted(s, ln.id)
        assert [r.id for r in out] == [second[0].id]
        assert pm.export_accepted(s, ln.id) == []                       # exported once
        assert [r.id for r in pm.export_accepted(s, ln.id, include_exported=True, mark=False)] == [second[0].id]


def _scores(s=6, o=7, d=5):
    return pm.Scores(severity=s, occurrence=o, detection=d, rpn=s * o * d, action_priority="M")


def test_pfmea_rows_from_data_with_links_and_versions(a):
    with a() as s:
        ln, m = setup(s)
        i1 = incident(s, ln, m, T0 + timedelta(days=10))
        i2 = incident(s, ln, m, T0 + timedelta(days=50), code="e-101", severity=1, title="Drops again")
        incident(s, ln, m, T0 + timedelta(days=60), code="X-2", severity=4)
        modes = pm.failure_modes(s, ln.id, since=T0, until=END)
        top = modes[0]
        assert (top.fault_code, top.failures, top.worst_severity, top.title) == ("E-101", 2, 1, "Drops again")
        assert top.latest_incident_id == i2 and set(top.incident_ids) == {i1, i2}
        assert pm.approved_causes(s, ln.id) == []

        it = pm.create_item(s, pm.PfmeaIn(line_id=ln.id, machine_id=m.id, fault_code="E-101", origin="data",
                                          content={"failure_mode": "Drops"}, scores=_scores(),
                                          basis={"occurrence": {"rating": 7}}, incident_id=i2,
                                          incident_ids=[str(i1), str(i2)]))
        assert (it.status, it.origin, it.rpn, it.incident_id) == ("proposed", "data", 210, i2)
        with pytest.raises(StoreInvalidInput):                           # one open data row per failure mode
            pm.create_item(s, pm.PfmeaIn(line_id=ln.id, machine_id=m.id, fault_code="e-101", origin="data",
                                         content={}, scores=_scores()))
        assert pm.find_data_item(s, ln.id, m.id, "e-101").id == it.id
        it = pm.refresh_basis(s, it.id, {"occurrence": {"rating": 8}})
        assert it.basis["occurrence"]["rating"] == 8 and it.occurrence == 7    # the engineer's rating stays
        with pytest.raises(StoreInvalidTransition):
            pm.set_item_status(s, it.id, "approved")                     # proposed -> draft first
        it = pm.update_item(s, it.id, content={"failure_mode": "Carton dropped"}, scores=_scores(7, 7, 5))
        assert (it.status, it.version, it.severity) == ("draft", 1, 7)
        it = pm.set_item_status(s, it.id, "approved")
        assert it.approved_by is not None
        it = pm.update_item(s, it.id, content={"failure_mode": "Carton dropped"}, scores=_scores(7, 6, 5))
        assert (it.status, it.version, it.approved_at) == ("draft", 2, None)
        mine = pm.create_item(s, pm.PfmeaIn(line_id=ln.id, content={"failure_mode": "Label skew"},
                                            scores=pm.Scores(None, None, None, None, None)))
        assert mine.status == "draft"
        with pytest.raises(StoreInvalidTransition):
            pm.discard_item(s, mine.id)
        assert {x.id for x in pm.list_items(s, ln.id).items} == {it.id, mine.id}
        with pytest.raises(StoreInvalidInput):
            pm.create_item(s, pm.PfmeaIn(line_id=ln.id, content={}, scores=pm.Scores(11, None, None, None, None)))


def test_approved_causes_from_problem_reports(a):
    with a() as s:
        ln, m = setup(s)
        iid = incident(s, ln, m, T0 + timedelta(days=5), code="Q-77")   # a code no other suite uses
        rid = uuid.uuid4()
        s.conn.execute(text(
            "insert into problem_report (id, tenant_id, incident_id, machine_id, line_id, fault_code, kind, status, "
            "title, root_cause, root_cause_category, permanent_fixes, approved_at) values (:id, :t, :i, :m, :l, "
            "'Q-77', '8d', 'approved', 'Drops', 'Worn vacuum cups', 'material', '[\"Cup swap on PM\"]', now())"),
            {"id": rid, "t": s.tenant_id, "i": iid, "m": m.id, "l": ln.id})
        (c,) = pm.approved_causes(s, ln.id)
        assert c.incident_id == iid
        assert (c.report_id, c.root_cause, c.permanent_fixes) == (rid, "Worn vacuum cups", ["Cup swap on PM"])
        it = pm.create_item(s, pm.PfmeaIn(line_id=ln.id, machine_id=m.id, fault_code="Q-77", origin="data",
                                          content={}, scores=_scores(), problem_report_id=rid, incident_id=iid))
        assert it.problem_report_id == rid and it.report_incident_id == iid


def test_rls_hides_everything_from_another_tenant(a, b):
    with a() as s:
        ln, m = setup(s)
        t = pm.create_task(s, task_in(m))
        (r,) = pm.save_analysis(s, m.id, [pm.RecommendationIn(
            machine_id=m.id, title="x", action="keep", data_status="not_enough_data", rule_id="PM-R1",
            policy_version="v", window_start=T0, window_end=END, pm_task_id=t.id)])
        it = pm.create_item(s, pm.PfmeaIn(line_id=ln.id, content={}, scores=pm.Scores(None, None, None, None, None)))
    with b() as s:
        for fn, arg in ((pm.get_task, t.id), (pm.get_recommendation, r.id), (pm.get_item, it.id)):
            with pytest.raises(StoreNotFound):
                fn(s, arg)
        with pytest.raises(StoreNotFound):
            pm.list_tasks(s, line_id=ln.id)
        with pytest.raises(StoreNotFound):
            pm.create_task(s, task_in(m, external_id="X"))
        with pytest.raises(StoreNotFound):
            pm.create_item(s, pm.PfmeaIn(line_id=ln.id, content={}, scores=pm.Scores(None, None, None, None, None)))
        assert s.conn.execute(text("select count(*) from pm_task")).scalar() == 0
        assert s.conn.execute(text("select count(*) from pfmea_item")).scalar() == 0
