"""store.oem on a real Postgres with RLS (brief 100). Synthetic data only.

OEM users must never read tenant tables, other OEMs' rows, or a plant's sharing choices; plants read only
published publications; oem_field_stat refuses rows over fewer than 3 plants."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import StoreInvalidTransition, StoreNotFound, service_session, tenant_session
from store import oem
from store.errors import StoreInvalidInput
from store.oem import OemForbidden, oem_session


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


FAULTS = {"codes": [{"code": "E-101", "meaning": "Infeed jam", "causes": ["Bottle down"], "remedy": "Clear infeed"},
                    {"code": "E-7", "meaning": "Guard open"}]}


def _user(conn) -> uuid.UUID:
    uid = uuid.uuid4()
    conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
    return uid


def make_tenant(engine, name):
    with engine.begin() as conn:
        uid = _user(conn)
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
        pid = conn.execute(text("insert into plant (tenant_id, name) values (:t, 'Plant 1') returning id"),
                           {"t": tid}).scalar_one()
        lid = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'Line 1') returning id"),
                           {"t": tid, "p": pid}).scalar_one()
    return tid, uid, lid


def make_machine(engine, tid, lid, oem_name, model, name="Filler 3"):
    with engine.begin() as conn:
        return conn.execute(text("insert into machine (tenant_id, line_id, name, oem, model) values (:t, :l, :n, :o, :m) "
                                 "returning id"), {"t": tid, "l": lid, "n": name, "o": oem_name, "m": model}).scalar_one()


def make_incident(engine, tid, mid, code, days_ago, parts=(), category=None):
    iid = uuid.uuid4()
    started = NOW - timedelta(days=days_ago)
    with engine.begin() as conn:
        conn.execute(text("insert into incident (id, tenant_id, machine_id, title, fault_code, started_at) "
                          "values (:i, :t, :m, 'Stop', :c, :s)"), {"i": iid, "t": tid, "m": mid, "c": code, "s": started})
        for cat in parts:
            conn.execute(text("insert into incident_event (id, tenant_id, incident_id, ts, kind, data, backdate_reason) "
                              "values (:e, :t, :i, :ts, 'part_used', cast(:d as jsonb), 'synthetic')"),
                         {"e": uuid.uuid4(), "t": tid, "i": iid, "ts": started,
                          "d": f'{{"catalog": "{cat}", "qty": 1}}'})
        if category:
            conn.execute(text("insert into problem_report (id, tenant_id, incident_id, machine_id, fault_code, kind, "
                              "status, title, root_cause, root_cause_category, approved_at) values "
                              "(:p, :t, :i, :m, :c, '3d', 'approved', 'RCA', 'secret text about Jim', :cat, :a)"),
                         {"p": uuid.uuid4(), "t": tid, "i": iid, "m": mid, "c": code, "cat": category, "a": started})
    return iid


@pytest.fixture
def org(engine):
    """An active OEM org with an owner (not a tenant member) and a product."""
    name = f"Krones Test {uuid.uuid4().hex[:6]}"
    with service_session(engine) as s:
        o, code = oem.create_org(s, name)
    with engine.begin() as conn:
        owner = _user(conn)
    with service_session(engine) as s:
        m = oem.redeem_invite(s, code, owner)
    assert m.org.status == "active" and m.role == "owner"
    with oem_session(engine, owner) as s:
        prod = oem.create_product(s, o.id, "FX-200", family="Fillers")
    return o, owner, prod, name


def test_invite_is_one_time_and_hashed(engine):
    with service_session(engine) as s:
        o, code = oem.create_org(s, f"Invite OEM {uuid.uuid4().hex[:6]}")
        assert o.status == "invited" and code.startswith("oem_")
        stored = s.conn.execute(text("select code_hash from oem_invite where oem_org_id = :o"), {"o": o.id}).scalar_one()
        assert code not in stored and len(stored) == 64
    with engine.begin() as conn:
        u1, u2 = _user(conn), _user(conn)
    with service_session(engine) as s:
        oem.redeem_invite(s, code, u1)
    with pytest.raises(StoreNotFound), service_session(engine) as s:
        oem.redeem_invite(s, code, u2)                                # used
    with pytest.raises(StoreNotFound), service_session(engine) as s:
        oem.redeem_invite(s, "oem_not-a-real-code", u2)


def test_plant_user_cannot_join_an_oem(engine, tenants):
    with service_session(engine) as s:
        _o, code = oem.create_org(s, f"Plant Join OEM {uuid.uuid4().hex[:6]}")
    with pytest.raises(OemForbidden), service_session(engine) as s:
        oem.redeem_invite(s, code, tenants[0].user_id)


def test_oem_user_reads_no_tenant_tables(engine, org, tenants):
    o, owner, _prod, name = org
    tid, _uid, lid = make_tenant(engine, "Plant for RLS")
    mid = make_machine(engine, tid, lid, name, "FX-200")
    make_incident(engine, tid, mid, "E-101", 3)
    with tenant_session(engine, tid, _uid) as ts:
        oem.set_share(ts, o.id, fault_counts=True, part_failures=True, mtbf=True, fixes=True)
    with oem_session(engine, owner) as s:
        for table in ("tenant", "tenant_member", "plant", "line", "machine", "incident", "incident_event",
                      "problem_report", "fault_code", "document", "tenant_oem_share", "device", "work_order"):
            n = s.conn.execute(text(f"select count(*) from {table}")).scalar_one()
            assert n == 0, table
        with pytest.raises(DBAPIError):                         # no write either
            s.conn.execute(text("insert into tenant_oem_share (tenant_id, oem_org_id, share_mtbf) "
                                "values (:t, :o, true)"), {"t": tid, "o": o.id})


def test_oem_sees_only_its_own_org(engine, org):
    o, owner, prod, _name = org
    with service_session(engine) as s:
        other, code = oem.create_org(s, f"Other OEM {uuid.uuid4().hex[:6]}")
    with engine.begin() as conn:
        rival = _user(conn)
    with service_session(engine) as s:
        oem.redeem_invite(s, code, rival)
    with oem_session(engine, rival) as s:
        assert [m.org.id for m in oem.my_orgs(s)] == [other.id]
        assert s.conn.execute(text("select count(*) from oem_product where oem_org_id = :o"), {"o": o.id}).scalar_one() == 0
        assert s.conn.execute(text("select count(*) from oem_org where id = :o"), {"o": o.id}).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            oem.list_products(s, o.id)
        with pytest.raises(StoreNotFound):
            oem.create_publication(s, o.id, prod.id, "manual", "Steal", {"url": "https://x.example/m.pdf"})


def test_viewer_cannot_publish(engine, org):
    o, owner, prod, _ = org
    with service_session(engine) as s:
        _inv, code = oem.create_member_invite(s, o.id, owner, "viewer", label="QA")
    with engine.begin() as conn:
        viewer = _user(conn)
    with service_session(engine) as s:
        assert oem.redeem_invite(s, code, viewer).role == "viewer"
    with oem_session(engine, viewer) as s:
        assert [p.model for p in oem.list_products(s, o.id)] == ["FX-200"]
        with pytest.raises(OemForbidden):
            oem.create_product(s, o.id, "FX-300")
    with pytest.raises(OemForbidden), service_session(engine) as s:
        oem.create_member_invite(s, o.id, viewer, "owner")


def test_publication_versions_and_plant_visibility(engine, org):
    o, owner, prod, name = org
    tid, uid, lid = make_tenant(engine, "Plant pubs")
    mid = make_machine(engine, tid, lid, f" {name.upper()} ", "fx-200 ")          # case and spaces differ
    make_machine(engine, tid, lid, "Someone Else", "FX-200", name="Other filler")
    with oem_session(engine, owner) as s:
        pub = oem.create_publication(s, o.id, prod.id, "fault_code_set", "FX-200 fault codes", FAULTS)
        assert pub.status == "draft" and pub.current_version == 1 and pub.body["codes"][0]["code"] == "E-101"
    with tenant_session(engine, tid, uid) as ts:
        assert oem.line_publications(ts, lid) == []                                 # drafts are private
        assert oem.machine_fault_codes(ts, mid) == []
    with oem_session(engine, owner) as s:
        oem.publish(s, pub.id)
        with pytest.raises(StoreInvalidTransition):
            oem.publish(s, pub.id)
        v2 = oem.add_version(s, pub.id, {"codes": FAULTS["codes"] + [{"code": "E-9", "remedy": "Reset"}]},
                             notes="adds E-9")
        assert v2.current_version == 2 and [v.version for v in v2.versions] == [2, 1]
        for sql in ("update oem_publication_version set notes = 'x' where publication_id = :p",   # insert-only:
                    "delete from oem_publication_version where publication_id = :p"):          # no policy, no rows
            assert s.conn.execute(text(sql), {"p": pub.id}).rowcount == 0
    with tenant_session(engine, tid, uid) as ts:
        lp = oem.line_publications(ts, lid)
        assert len(lp) == 1 and [m.id for m in lp[0].machines] == [mid]
        assert lp[0].publication.oem_name == name and lp[0].publication.current_version == 2
        got = oem.get_publication(ts, pub.id)
        assert [v.version for v in got.versions] == [2]                              # only the current one
        codes = oem.machine_fault_codes(ts, mid)
        assert [c.code_key for c in codes] == ["E101", "E7", "E9"]
        assert all(c.origin == "oem" and c.rank < oem.ORIGIN_RANK["ai"] for c in codes)
        assert [c.code for c in oem.machine_fault_codes(ts, mid, code="e 101")] == ["E-101"]
    with oem_session(engine, owner) as s:
        oem.withdraw(s, pub.id)
    with tenant_session(engine, tid, uid) as ts:
        assert oem.line_publications(ts, lid) == []
        with pytest.raises(StoreNotFound):
            oem.get_publication(ts, pub.id)


def test_other_tenant_cannot_see_a_line(engine, org, tenants):
    tid, uid, lid = make_tenant(engine, "Plant line")
    with tenant_session(engine, tenants[0].tenant_id, tenants[0].user_id) as ts, pytest.raises(StoreNotFound):
        oem.line_publications(ts, lid)


def test_bodies_are_validated(engine, org):
    o, owner, prod, _ = org
    with oem_session(engine, owner) as s:
        with pytest.raises(StoreInvalidInput):
            oem.create_publication(s, o.id, prod.id, "manual", "M", {"url": "http://insecure.example/m.pdf"})
        with pytest.raises(StoreInvalidInput):
            oem.create_publication(s, o.id, prod.id, "service_bulletin", "B", {"summary": "x"})   # no severity
        with pytest.raises(StoreInvalidInput):
            oem.create_publication(s, o.id, prod.id, "fault_code_set", "F",
                                   {"codes": [{"code": "E1", "meaning": "a"}, {"code": "e-1", "meaning": "b"}]})
        b = oem.create_publication(s, o.id, prod.id, "service_bulletin", "Replace seal kit",
                                   {"summary": "Seal kit lot 42 may leak", "action": "Replace", "extra": "dropped"},
                                   severity="urgent")
        assert b.severity == "urgent" and "extra" not in b.body


def test_share_opt_in_update_and_revoke(engine, org):
    o, _owner, _prod, _ = org
    tid, uid, _lid = make_tenant(engine, "Plant share")
    with tenant_session(engine, tid, uid) as ts:
        mine = {sh.oem_org_id: sh for sh in oem.list_shares(ts)}
        assert mine[o.id].opted_in is False
        sh = oem.set_share(ts, o.id, fault_counts=True, mtbf=True)
        assert sh.opted_in and sh.fault_counts and sh.mtbf and not sh.fixes
        first = sh.opted_in_at
        sh = oem.set_share(ts, o.id, fault_counts=True, mtbf=False, fixes=True)
        assert sh.fixes and not sh.mtbf and sh.opted_in_at == first
        sh = oem.revoke_share(ts, o.id)
        assert not sh.opted_in and not (sh.fault_counts or sh.part_failures or sh.mtbf or sh.fixes)
        assert sh.revoked_at is not None
        sh = oem.set_share(ts, o.id, part_failures=True)
        assert sh.opted_in and sh.revoked_at is None
        assert not oem.set_share(ts, o.id).opted_in                                    # nothing shared = revoked


def test_field_contributions_respect_each_plants_choices(engine, org):
    o, _owner, prod, name = org
    plants = []
    for i, flags in enumerate([dict(fault_counts=True, part_failures=True, mtbf=True, fixes=True),
                               dict(fault_counts=True), dict(mtbf=True), None]):
        tid, uid, lid = make_tenant(engine, f"Contrib {i}")
        mid = make_machine(engine, tid, lid, name, "FX-200")
        make_incident(engine, tid, mid, "E-101", 30, parts=["1756-IF8"], category="machine")
        make_incident(engine, tid, mid, "E-101", 10, parts=["1756-IF8"])
        make_incident(engine, tid, mid, "E-101", 900)                                 # outside the window
        if flags:
            with tenant_session(engine, tid, uid) as ts:
                oem.set_share(ts, o.id, **flags)
        plants.append(tid)
    with service_session(engine) as s:
        got = {c.plant_key: c for c in oem.field_contributions(s, o.id, window_days=365)}
    assert set(got) == {str(t) for t in plants[:3]}                                   # the 4th never opted in
    full, faults_only, mtbf_only = (got[str(t)] for t in plants[:3])
    assert full.fault_counts == {"E-101": 2} and full.product_id == prod.id
    assert full.part_intervals_days == {"1756-IF8": [20.0]}
    assert full.failures == 2 and full.operating_days == 365.0
    assert full.fix_categories == {"E-101": {"machine": 1}}
    assert faults_only.fault_counts == {"E-101": 2} and not faults_only.part_intervals_days
    assert faults_only.failures == 0 and not faults_only.fix_categories
    assert mtbf_only.failures == 2 and not mtbf_only.fault_counts
    assert "Jim" not in repr(got)


def test_field_stat_table_refuses_small_groups(engine, org):
    o, owner, prod, _ = org
    with service_session(engine) as s, pytest.raises(DBAPIError):
        s.conn.execute(text("insert into oem_field_stat (id, oem_org_id, product_id, kind, key, plant_count, "
                            "event_count, window_days) values (:i, :o, :p, 'fault_code', 'E1', 2, 5, 365)"),
                       {"i": uuid.uuid4(), "o": o.id, "p": prod.id})
    with service_session(engine) as s, pytest.raises(DBAPIError):
        s.conn.execute(text("insert into oem_field_stat (id, oem_org_id, product_id, kind, key, plant_count, "
                            "event_count, window_days) values (:i, :o, :p, 'fault_code', 'Jim was here', 3, 5, 365)"),
                       {"i": uuid.uuid4(), "o": o.id, "p": prod.id})


def test_replace_and_read_field_stats(engine, org, tenants):
    from types import SimpleNamespace as NS
    o, owner, prod, _ = org
    stats = [NS(kind="fault_code", model="FX-200", key="E101", category=None, plant_count=3, count=7, value=None),
             NS(kind="mtbf", model="FX-200", key="", category=None, plant_count=4, count=9, value=120.5),
             NS(kind="fault_code", model="Unknown", key="E1", category=None, plant_count=3, count=1, value=None)]
    with service_session(engine) as s:
        assert oem.replace_field_stats(s, o.id, stats, window_days=365, product_ids={"FX-200": prod.id}) == 2
        assert oem.replace_field_stats(s, o.id, stats[:1], window_days=365, product_ids={"FX-200": prod.id}) == 1
    with oem_session(engine, owner) as s:
        rows = oem.list_field_stats(s, o.id)
        assert [(r.kind, r.key, r.plant_count, r.event_count) for r in rows] == [("fault_code", "E101", 3, 7)]
    with tenant_session(engine, tenants[0].tenant_id, tenants[0].user_id) as ts:
        assert ts.conn.execute(text("select count(*) from oem_field_stat")).scalar_one() == 0


def test_bulletin_reach_counts_companies(engine, org):
    o, owner, prod, name = org
    for i in range(2):
        tid, _uid, lid = make_tenant(engine, f"Reach {i}")
        make_machine(engine, tid, lid, name, "FX-200")
        make_machine(engine, tid, lid, name, "FX-200", name="Second filler")
    with oem_session(engine, owner) as s:
        b = oem.create_publication(s, o.id, prod.id, "service_bulletin", "SB-1", {"summary": "Check seals"},
                                   severity="advisory")
    with service_session(engine) as s:
        assert oem.bulletin_reach(s, b.id) == 2
