"""SOP / OPL / skills repository (brief 95) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import sops
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

T0 = datetime(2026, 11, 20, 2, 10, tzinfo=timezone.utc)
DOC = {"kind": "sop", "hazards": [{"kind": "pinch", "text": "Gripper closes"}], "ppe": ["Gloves"],
       "tools": ["Hex key"], "steps": [{"id": "s1", "kind": "isolate", "text": "Lock out"},
                                       {"id": "s2", "kind": "hands_on", "text": "Swap cups"},
                                       {"id": "s3", "kind": "verify", "text": "Vacuum 0.6 bar"}]}


def setup(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"SOP plant {tag}")
    ln = lines.create(s, p.id, "Pack line 4")
    return ln, machines.create(s, ln.id, f"Palletizer {tag}")


def item(ln, m, **kw):
    d = dict(line_id=ln.id, kind="sop", title="Change the vacuum cups", machine_id=m.id, fault_code=" e-101 ",
             content=DOC, draft_meta={"ai_status": "ok", "items": {"steps[1]": {"origin": "ai", "cites": ["ev:1"]}}})
    d.update(kw)
    return sops.SopIn(**d)


def test_create_edit_review_approve_reopen_keeps_versions(a):
    with a() as s:
        ln, m = setup(s)
        x = sops.create(s, item(ln, m))
        assert (x.status, x.version, x.fault_code, x.machine_name, x.line_name) == ("draft", 1, "E-101", m.name,
                                                                                    "Pack line 4")
        assert x.content["steps"][1]["text"] == "Swap cups" and x.draft_meta["ai_status"] == "ok"
        x = sops.update_content(s, x.id, content={**DOC, "tools": ["Hex key", "Torque wrench"]}, title="Cups")
        assert x.title == "Cups" and x.content["tools"][1] == "Torque wrench"
        with pytest.raises(StoreInvalidTransition):
            sops.set_status(s, x.id, "approved")
        sops.set_status(s, x.id, "in_review")
        with pytest.raises(StoreInvalidTransition):
            sops.update_content(s, x.id, content=DOC)
        ok = sops.set_status(s, x.id, "approved")
        assert ok.approved_by is not None and ok.approved_at is not None
        back = sops.set_status(s, x.id, "draft", reason="New cup model")
        assert (back.version, back.status, back.approved_at) == (2, "draft", None)
        h = sops.history(s, x.id)
        assert [(r.from_status, r.to_status, r.version) for r in h] == [
            (None, "draft", 1), ("draft", "in_review", 1), ("in_review", "approved", 1), ("approved", "draft", 2)]
        assert sops.approved_version(s, x.id, 1).snapshot["content"]["tools"][1] == "Torque wrench"
        with pytest.raises(StoreNotFound):
            sops.approved_version(s, x.id, 2)


def test_list_filters_and_fault_match(a):
    with a() as s:
        ln, m = setup(s)
        _, other = setup(s)
        iid = uuid.uuid4()
        a1 = sops.create(s, item(ln, m, source_incident_id=iid))
        a2 = sops.create(s, item(ln, m, kind="opl", fault_code=None, title="Cracked cup lip"))
        draft = sops.create(s, item(ln, m, fault_code="E-202"))
        for x in (a1, a2):
            sops.set_status(s, x.id, "in_review")
            sops.set_status(s, x.id, "approved")
        assert [x.id for x in sops.list_for_line(s, ln.id).items] == [a1.id, a2.id, draft.id]
        assert [x.id for x in sops.list_for_line(s, ln.id, kind="opl").items] == [a2.id]
        assert [x.id for x in sops.list_for_line(s, ln.id, status="draft").items] == [draft.id]
        assert [x.id for x in sops.list_for_line(s, ln.id, limit=1).items] == [a1.id]
        assert [x.id for x in sops.for_fault(s, machine_id=m.id, fault_code="E-101")] == [a1.id, a2.id]
        assert [x.id for x in sops.for_fault(s, machine_id=m.id, fault_code="E-999")] == [a2.id]
        assert sops.for_fault(s, machine_id=other.id, fault_code="E-101") == []
        assert [x.id for x in sops.list_for_source(s, incident_id=iid)] == [a1.id]
        with pytest.raises(StoreInvalidInput):
            sops.list_for_line(s, ln.id, kind="manual")


def test_validation(a):
    with a() as s:
        ln, m = setup(s)
        _, elsewhere = setup(s)
        with pytest.raises(StoreInvalidInput):
            sops.create(s, item(ln, m, kind="wi"))
        with pytest.raises(StoreInvalidInput):
            sops.create(s, item(ln, m, title=" "))
        with pytest.raises(StoreInvalidInput):
            sops.create(s, item(ln, elsewhere))                  # machine on another line
        with pytest.raises(StoreNotFound):
            sops.create(s, item(ln, m, line_id=uuid.uuid4()))


def test_people_skills_levels_and_signoffs(a):
    with a() as s:
        ln, m = setup(s)
        ana = sops.add_person(s, ln.id, "Ana", shift="Day", role="Technician")
        ben = sops.add_person(s, ln.id, "Ben", shift="night")
        assert ana.shift == "day"
        defs = [{"key": f"machine:{m.id}", "name": "Palletizer · run, reset and fix", "kind": "machine",
                 "machine_id": str(m.id)},
                {"key": f"fault:{m.id}:E-101", "name": "Palletizer · fault E-101", "kind": "fault_code",
                 "machine_id": str(m.id), "fault_code": "E-101"}]
        sk = sops.sync_skills(s, ln.id, defs)
        assert sorted(k.key for k in sk) == sorted(d["key"] for d in defs)         # ids from one millisecond: any order
        sk = sops.sync_skills(s, ln.id, [{**defs[0], "name": "Renamed"}])          # idempotent, renames
        sk = sorted(sk, key=lambda k: k.key != defs[0]["key"])                     # the machine skill first
        assert len(sk) == 2 and sk[0].name == "Renamed"
        lv = sops.confirm_level(s, ana.id, sk[0].id, 3, evidence=[{"kind": "incident_fixed", "ref": "i1"}], note="ok")
        assert (lv.level, lv.skill_key, lv.evidence[0]["ref"]) == (3, sk[0].key, "i1") and lv.confirmed_by
        lv = sops.confirm_level(s, ana.id, sk[0].id, 4)
        assert lv.level == 4 and [x.level for x in sops.list_levels(s, ln.id)] == [4]
        with pytest.raises(StoreInvalidInput):
            sops.confirm_level(s, ana.id, sk[0].id, 5)
        x = sops.create(s, item(ln, m))
        with pytest.raises(StoreInvalidTransition):
            sops.sign_off(s, x.id, ben.id)                       # not approved yet
        sops.set_status(s, x.id, "in_review")
        sops.set_status(s, x.id, "approved")
        so = sops.sign_off(s, x.id, ben.id, trainer_person_id=ana.id, note="Observed on nights")
        assert (so.person_name, so.trainer_name, so.sop_version, so.fault_code) == ("Ben", "Ana", 1, "E-101")
        with pytest.raises(StoreInvalidInput):
            sops.sign_off(s, x.id, ben.id)                       # once per version
        with pytest.raises(StoreInvalidInput):
            sops.sign_off(s, x.id, ana.id, trainer_person_id=ana.id)
        assert [o.id for o in sops.list_signoffs(s, x.id)] == [so.id]
        assert [o.id for o in sops.signoffs_for_line(s, ln.id)] == [so.id]
        gone = sops.update_person(s, ben.id, active=False)
        assert not gone.active and [p.name for p in sops.list_people(s, ln.id)] == ["Ana"]
        assert len(sops.list_people(s, ln.id, include_inactive=True)) == 2


def test_incident_work_reads_who_fixed_what(a, tenants):
    with a() as s:
        ln, m = setup(s)
        if s.conn.execute(text("select to_regclass('public.incident')")).scalar() is None:
            pytest.skip("incident table (0025) not present")
        helper = tenants[1].user_id                       # any existing user: the author FK is auth.users
        iid = uuid.uuid4()
        s.conn.execute(text(
            "insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, fault_code, started_at, "
            "opened_by, owner_id, resolved_at, fix_text) values (:id, :t, :m, :l, 'Drops', 'resolved', 2, 'E-101', "
            ":st, :u, :u, :st + interval '1 hour', 'Cups')"),
            {"id": iid, "t": s.tenant_id, "m": m.id, "l": ln.id, "st": T0, "u": s.user_id})
        s.conn.execute(text(
            "insert into incident_event (id, tenant_id, incident_id, ts, author_id, kind, text, backdate_reason) values "
            "(:id, :t, :i, :ts, :a, 'note', 'held the arm', 'logged after')"),
            {"id": uuid.uuid4(), "t": s.tenant_id, "i": iid, "ts": T0 + timedelta(minutes=5), "a": helper})
        got = {(w.user_id, w.role) for w in sops.incident_work(s, ln.id)}
        assert got == {(s.user_id, "fixed"), (helper, "assisted")}


def test_rls_hides_other_tenant(a, b):
    with a() as s:
        ln, m = setup(s)
        x = sops.create(s, item(ln, m))
        p = sops.add_person(s, ln.id, "Ana", shift="day")
    with b() as s:
        with pytest.raises(StoreNotFound):
            sops.get(s, x.id)
        with pytest.raises(StoreNotFound):
            sops.list_for_line(s, ln.id)
        with pytest.raises(StoreNotFound):
            sops.get_person(s, p.id)
        assert sops.for_fault(s, machine_id=m.id, fault_code="E-101") == []
        for t in ("sop_revision", "skill_person", "skill", "person_skill", "sop_signoff"):
            assert s.conn.execute(text(f"select count(*) from {t}")).scalar() == 0, t
