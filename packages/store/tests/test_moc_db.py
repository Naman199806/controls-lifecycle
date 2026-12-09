"""Management-of-change store (brief 125) against a real Postgres with RLS. Skipped without a DB. Synthetic data."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import lines, machines, plants, tenant_session
from store import moc
from store import plc_versions as plc
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden

ROUTING = {"state": "routed", "slots": []}


@pytest.fixture
def people(engine, tenants):
    t = tenants[0]
    out = {"owner": t.user_id}
    with engine.begin() as conn:
        for name, role in (("backup", "member"), ("eng", "member"), ("tech", "member"), ("admin", "admin")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t.tenant_id, "u": uid, "r": role})
            out[name] = uid
    return {k: (lambda u=u: tenant_session(engine, t.tenant_id, u)) for k, u in out.items()}, out


def a_line(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"MOC plant {tag}")
    ln = lines.create(s, p.id, f"Line {tag}")
    m = machines.create(s, ln.id, "Capper 1")
    return ln, m


def new(s, ln, m, **kw):
    return moc.create_request(s, moc.MocIn(line_id=ln.id, machine_ids=[m.id], kind=kw.pop("kind", "plc"),
                                           title=kw.pop("title", "Change jam timer"), reason=kw.pop("reason", "Fewer jams"),
                                           requester_name=kw.pop("requester_name", "Erin Eng"),
                                           rollback_plan=kw.pop("rollback_plan", "Restore Capper_2026-11-24.L5X"), **kw))


def plc_change(s, m, tag="a"):
    v1 = plc.record_version(s, m.id, sha256=(tag * 63 + "1")[:64]).version
    v2 = plc.record_version(s, m.id, sha256=(tag * 63 + "2")[:64]).version
    return plc.save_change(s, v1.id, v2.id, {"counts": {"rungs_changed": 3}})


def test_request_lifecycle_and_refs(people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        r = new(s, ln, m)
        assert r.status == "draft" and r.ref.startswith("MOC-") and r.requested_by == ids["eng"]
        assert new(s, ln, m).ref != r.ref
        with pytest.raises(StoreInvalidInput):                       # a submitted request needs a rollback plan
            moc.submit(s, new(s, ln, m, rollback_plan=None).id, routing=ROUTING, safety=False, safety_matched=[])
        r = moc.submit(s, r.id, routing={"state": "routed"}, safety=False, safety_matched=[])
        assert r.status == "review" and r.submitted_at and r.routing == {"state": "routed"}
        with pytest.raises(StoreInvalidTransition):
            moc.update_request(s, r.id, title="edited after submission")
    with as_["owner"]() as s:
        r = moc.record_decision(s, r.id, "approve", approver_name="Olga Owner", comment=None, covering_for=None,
                                new_status="approved")
        assert r.status == "approved" and r.approved_at and [a.decision for a in r.approvals] == ["approve"]
    with as_["eng"]() as s:
        r = moc.mark_implemented(s, r.id)
        assert r.status == "implemented" and r.implemented_at
    with as_["owner"]() as s:
        with pytest.raises(TenantForbidden):                         # only the requester verifies
            moc.verify(s, r.id, note="looks fine")
    with as_["eng"]() as s:
        r = moc.verify(s, r.id, note="Ran 3 shifts, no jams", kpi_check={"label": "improved"})
        assert r.status == "verified" and r.verified_by == ids["eng"] and r.kpi_check == {"label": "improved"}
        with pytest.raises(StoreInvalidTransition):
            moc.verify(s, r.id, note="again")


def test_requester_cannot_decide_and_reject_needs_a_reason(people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        r = moc.submit(s, new(s, ln, m).id, routing=ROUTING, safety=False, safety_matched=[])
        with pytest.raises(StoreInvalidTransition):
            moc.record_decision(s, r.id, "approve", approver_name="Erin", comment=None, covering_for=None,
                                new_status="approved")
    with as_["owner"]() as s:
        with pytest.raises(StoreInvalidInput):
            moc.record_decision(s, r.id, "reject", approver_name="Olga", comment=None, covering_for=None,
                                new_status="rejected")
        r = moc.record_decision(s, r.id, "reject", approver_name="Olga", comment="Not before the audit",
                                covering_for=None, new_status="rejected")
        assert r.status == "rejected" and r.rejected_reason == "Not before the audit"
        with pytest.raises(StoreInvalidTransition):
            moc.mark_implemented(s, r.id)


def test_approvals_are_append_only(engine, people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        r = moc.submit(s, new(s, ln, m).id, routing=ROUTING, safety=False, safety_matched=[])
    with as_["owner"]() as s:
        r = moc.record_decision(s, r.id, "comment", approver_name="Olga", comment="Which shift?", covering_for=None,
                                new_status=None)
        assert r.status == "review"
        n = s.conn.execute(text("delete from moc_approval where moc_id = :m"), {"m": r.id}).rowcount
        assert n == 0                                                  # no delete policy: RLS hides every row
        n = s.conn.execute(text("update moc_approval set decision = 'approve' where moc_id = :m"), {"m": r.id}).rowcount
        assert n == 0


def test_links_need_approval_machine_match_and_flag_retroactive(people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        other = machines.create(s, ln.id, "Labeller 1")
        ch = plc_change(s, m, "a")
        r = moc.submit(s, new(s, ln, m).id, routing=ROUTING, safety=False, safety_matched=[])
        with pytest.raises(StoreInvalidTransition):                    # not approved yet
            moc.add_link(s, r.id, plc_change_id=ch.id)
    with as_["owner"]() as s:
        r = moc.record_decision(s, r.id, "approve", approver_name="Olga", comment=None, covering_for=None,
                                new_status="approved")
    with as_["eng"]() as s:
        foreign = plc_change(s, other, "b")
        with pytest.raises(StoreInvalidInput):                         # the change is on a machine the MOC doesn't cover
            moc.add_link(s, r.id, plc_change_id=foreign.id)
        link = moc.add_link(s, r.id, plc_change_id=ch.id, note="seen on the collector upload")
        assert link.plc_change_id == ch.id and link.retroactive is True    # imported before the approval
        r = moc.get_request(s, r.id)
        assert r.status == "implemented" and len(r.links) == 1         # a detected change is evidence it was made
        with pytest.raises(StoreInvalidInput):
            moc.add_link(s, r.id, plc_change_id=ch.id)                 # one link per target
        with pytest.raises(StoreInvalidInput):
            moc.add_link(s, r.id)                                      # a target is required
        late = plc_change(s, m, "c")                                   # detected after the approval
        assert moc.add_link(s, r.id, plc_change_id=late.id).retroactive is False


def test_unapproved_plc_changes_and_candidates(people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        covered, loose = plc_change(s, m, "d"), plc_change(s, m, "e")
        r = moc.submit(s, new(s, ln, m).id, routing=ROUTING, safety=False, safety_matched=[])
        flagged = moc.unapproved_plc_changes(s, ln.id)
        assert {f.change_id for f in flagged} == {covered.id, loose.id}      # nothing approved yet
    with as_["owner"]() as s:
        moc.record_decision(s, r.id, "approve", approver_name="Olga", comment=None, covering_for=None,
                            new_status="approved")
    with as_["eng"]() as s:
        flagged = moc.unapproved_plc_changes(s, ln.id)
        assert all(f.candidates and f.candidates[0].id == r.id for f in flagged)   # approved plc MOC for the machine
        moc.add_link(s, r.id, plc_change_id=covered.id)
        flagged = moc.unapproved_plc_changes(s, ln.id)
        assert [f.change_id for f in flagged] == [loose.id]
        assert flagged[0].machine_name == "Capper 1" and flagged[0].detected_at
        assert moc.unapproved_plc_changes(s, ln.id, since=datetime.now(timezone.utc) + timedelta(days=1)) == []


def test_fmea_rows_are_linked_with_their_rpn(engine, people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        fid, rid = uuid.uuid4(), uuid.uuid4()
        t = s.tenant_id
        s.conn.execute(text("insert into fmea (id, tenant_id, family_id, line_id, type, title, revision) "
                            "values (:i, :t, :i, :l, 'pfmea', 'Capper PFMEA', 'A')"), {"i": fid, "t": t, "l": ln.id})
        s.conn.execute(text("insert into fmea_row (id, tenant_id, fmea_id, position, data, severity, occurrence, "
                            "detection, rpn, ap) values (:r, :t, :f, 0, cast(:d as jsonb), 8, 5, 4, 160, 'H')"),
                       {"r": rid, "t": t, "f": fid, "d": json.dumps({"item": "Cap torque", "failure_mode": "Under-torqued"})})
        r = new(s, ln, m, fmea_row_ids=[rid])
        got = moc.get_request(s, r.id)
        assert [(x.id, x.rpn, x.ap, x.failure_mode, x.fmea_title) for x in got.fmea_rows] == \
            [(rid, 160, "H", "Under-torqued", "Capper PFMEA")]
        opts = moc.line_fmea_rows(s, ln.id, machine_ids=[m.id])
        assert [(o.ref.id, o.ref.rpn, o.machine_id) for o in opts] == [(rid, 160, None)]
        assert moc.line_fmea_rows(s, ln.id, machine_ids=[uuid.uuid4()])[0].ref.id == rid     # line-wide rows always
        with pytest.raises(StoreNotFound):
            new(s, ln, m, fmea_row_ids=[uuid.uuid4()])
        other_line, _ = a_line(s)
        with pytest.raises(StoreInvalidInput):                          # a PFMEA row from another line
            moc.create_request(s, moc.MocIn(line_id=other_line.id, machine_ids=[machines.create(s, other_line.id, "X").id],
                                            kind="plc", title="t", reason="r", requester_name="E", fmea_row_ids=[rid]))


def test_list_register_and_filters(people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        a = new(s, ln, m, kind="plc")
        b = new(s, ln, m, kind="procedure")
        moc.submit(s, b.id, routing=ROUTING, safety=False, safety_matched=[])
        assert {x.id for x in moc.list_requests(s, line_id=ln.id).items} == {a.id, b.id}
        assert [x.id for x in moc.list_requests(s, line_id=ln.id, status="review").items] == [b.id]
        assert [x.id for x in moc.list_requests(s, line_id=ln.id, kind="plc").items] == [a.id]
        assert [x.id for x in moc.list_requests(s, line_id=ln.id, machine_id=m.id, limit=1).items] == [a.id]
        reg = moc.register(s, ln.id)
        assert {x.ref for x in reg} == {a.ref, b.ref} and all(x.machine_names == ["Capper 1"] for x in reg)
        with pytest.raises(StoreInvalidInput):
            moc.list_requests(s, line_id=ln.id, status="bogus")


def test_controls_engineers_are_set_by_admins(people):
    as_, ids = people
    with as_["tech"]() as s:
        with pytest.raises(TenantForbidden):
            moc.set_controls_engineers(s, [moc.EngineerIn(user_id=ids["eng"], display_name="Erin Eng")])
    with as_["admin"]() as s:
        got = moc.set_controls_engineers(s, [moc.EngineerIn(user_id=ids["eng"], display_name="Erin Eng")])
        assert [(e.user_id, e.display_name) for e in got] == [(ids["eng"], "Erin Eng")]
        with pytest.raises(StoreInvalidInput):
            moc.set_controls_engineers(s, [moc.EngineerIn(user_id=uuid.uuid4(), display_name="Ghost")])
    with as_["tech"]() as s:
        assert [e.user_id for e in moc.list_controls_engineers(s)] == [ids["eng"]]


def test_rls_other_tenant_sees_nothing(engine, people, b):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        r = new(s, ln, m)
    with b() as s:
        with pytest.raises(StoreNotFound):
            moc.get_request(s, r.id)
        assert moc.list_requests(s).items == []
        assert s.conn.execute(text("select count(*) from moc_request")).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            moc.create_request(s, moc.MocIn(line_id=ln.id, machine_ids=[m.id], kind="plc", title="t", reason="r",
                                            requester_name="x"))
