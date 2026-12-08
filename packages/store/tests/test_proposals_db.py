"""Improvement proposal repository (brief 78) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import proposals as pr
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

RESULT = {"net_3yr": {"low": 12000.5, "high": 40000}, "payback_months": {"low": 1.5, "high": 6}}
INPUTS = {"loss_minutes_per_week": 210, "expected_reduction": {"low": 0.3, "high": 0.6}}


def line_with_machine(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Proposal plant {tag}")
    ln = lines.create(s, p.id, "Filler line 1")
    return ln, machines.create(s, ln.id, f"Filler {tag}")


def item(line_id, machine_id, **kw):
    d = dict(line_id=line_id, machine_id=machine_id, loss_key=f"{machine_id}|JAM", loss_label="Filler · JAM",
             loss_minutes=420, loss_events=21, loss_window_days=14, horizon="short", category="fix",
             title="Realign the infeed guide rails", what="Set the rail gap and lock it.", why="21 jams",
             inputs=INPUTS, result=RESULT, calculator_version="payback-1.0", risks=["Other formats"],
             sources=[{"id": "loss", "kind": "loss", "label": "Loss data"}], model="fake-model-1")
    d.update(kw)
    return pr.ProposalIn(**d)


def test_create_get_list_and_history(a):
    with a() as s:
        ln, m = line_with_machine(s)
        p = pr.create(s, item(ln.id, m.id))
        assert (p.status, p.horizon, p.machine_name, p.origin) == ("draft", "short", m.name, "ai")
        assert p.inputs == INPUTS and p.result == RESULT and p.sources[0]["id"] == "loss"
        assert p.risks == ["Other formats"] and p.calculator_version == "payback-1.0"
        q = pr.create(s, item(ln.id, None, category="automation", horizon="long", title="Servo infeed",
                              result={"net_3yr": None}))
        assert q.machine_id is None and q.machine_name is None
        page = pr.list_for_line(s, ln.id)
        assert [x.id for x in page.items] == [p.id, q.id]
        assert [x.id for x in pr.list_for_line(s, ln.id, status="draft", limit=1).items] == [p.id]
        h = pr.history(s, p.id)
        assert [(x.from_status, x.to_status) for x in h] == [(None, "draft")]


def test_status_flow_and_history(a):
    with a() as s:
        ln, m = line_with_machine(s)
        p = pr.create(s, item(ln.id, m.id))
        with pytest.raises(StoreInvalidTransition):
            pr.set_status(s, p.id, "done")
        pr.set_status(s, p.id, "accepted", reason="Cheap and quick")
        done = pr.set_status(s, p.id, "done")
        assert done.status == "done"
        with pytest.raises(StoreInvalidTransition):
            pr.set_status(s, p.id, "draft")
        with pytest.raises(StoreInvalidInput):
            pr.set_status(s, p.id, "maybe")
        h = pr.history(s, p.id)
        assert [(x.from_status, x.to_status, x.reason) for x in h] == [
            (None, "draft", None), ("draft", "accepted", "Cheap and quick"), ("accepted", "done", None)]
        assert h[1].changed_by is not None
        r = pr.create(s, item(ln.id, m.id))
        pr.set_status(s, r.id, "rejected", reason="Line is being replaced next year")
        assert pr.set_status(s, r.id, "draft").status == "draft"


def test_update_inputs_only_while_open(a):
    with a() as s:
        ln, m = line_with_machine(s)
        p = pr.create(s, item(ln.id, m.id))
        new = {"net_3yr": {"low": 99, "high": 120}, "payback_months": {"low": 2, "high": 3}}
        got = pr.update_inputs(s, p.id, inputs={"x": 1}, result=new, calculator_version="payback-1.1")
        assert (got.inputs, got.result, got.calculator_version) == ({"x": 1}, new, "payback-1.1")
        assert got.updated_at >= p.updated_at
        pr.set_status(s, p.id, "rejected")
        with pytest.raises(StoreInvalidTransition):
            pr.update_inputs(s, p.id, inputs={}, result={}, calculator_version="payback-1.0")


def test_accepted_proposal_becomes_one_work_order(a):
    with a() as s:
        ln, m = line_with_machine(s)
        p = pr.create(s, item(ln.id, m.id, category="pm_change"))
        with pytest.raises(StoreInvalidTransition):
            pr.create_work_order(s, p.id)
        pr.set_status(s, p.id, "accepted")
        w = pr.create_work_order(s, p.id)
        assert w.work_order_id is not None and w.work_order_external_id.startswith("PROP-")
        again = pr.create_work_order(s, p.id)
        assert again.work_order_id == w.work_order_id
        wo = s.conn.execute(text("select machine_id, wo_type, source_format, match_status, description, failure_code "
                                 "from work_order where id = :id"), {"id": w.work_order_id}).one()
        assert (wo.machine_id, wo.wo_type, wo.source_format, wo.match_status) == (m.id, "preventive", "proposal",
                                                                                  "manual")
        assert wo.failure_code is None and "Realign" in wo.description and str(p.id) in wo.description


def test_validation(a):
    with a() as s:
        ln, m = line_with_machine(s)
        other_ln, other_m = line_with_machine(s)
        with pytest.raises(StoreInvalidInput):
            pr.create(s, item(ln.id, m.id, category="retrofit", horizon="short"))
        with pytest.raises(StoreInvalidInput):
            pr.create(s, item(ln.id, m.id, category="magic"))
        with pytest.raises(StoreInvalidInput):
            pr.create(s, item(ln.id, other_m.id))          # machine on another line
        with pytest.raises(StoreInvalidInput):
            pr.create(s, item(ln.id, m.id, title=" "))
        with pytest.raises(StoreNotFound):
            pr.create(s, item(uuid.uuid4(), None))
        with pytest.raises(StoreNotFound):
            pr.get(s, uuid.uuid4())


def test_top_open_ranks_by_worst_case_net(a):
    with a() as s:
        ln, m = line_with_machine(s)
        before = {x.id for x in pr.top_open(s, limit=20)}
        lo = pr.create(s, item(ln.id, m.id, result={"net_3yr": {"low": 10, "high": 20}}))
        hi = pr.create(s, item(ln.id, m.id, result={"net_3yr": {"low": 10 ** 9, "high": 2 * 10 ** 9}}))
        none = pr.create(s, item(ln.id, m.id, result={}))
        top = pr.top_open(s, limit=20)
        assert top[0].id == hi.id
        mine = [x.id for x in top if x.id not in before]
        assert mine.index(lo.id) < mine.index(none.id)
        pr.set_status(s, hi.id, "rejected")
        assert pr.top_open(s)[0].id != hi.id


def test_rls_isolates_tenants(a, b):
    with a() as s:
        ln, m = line_with_machine(s)
        p = pr.create(s, item(ln.id, m.id))
    with b() as s:
        with pytest.raises(StoreNotFound):
            pr.get(s, p.id)
        with pytest.raises(StoreNotFound):
            pr.list_for_line(s, ln.id)
        with pytest.raises(StoreNotFound):
            pr.set_status(s, p.id, "accepted")
        with pytest.raises(StoreNotFound):
            pr.create(s, item(ln.id, None))                 # another tenant's line
        assert all(x.id != p.id for x in pr.top_open(s, limit=20))
        n = s.conn.execute(text("select count(*) from improvement_proposal_status where proposal_id = :p"),
                           {"p": p.id}).scalar_one()
        assert n == 0
