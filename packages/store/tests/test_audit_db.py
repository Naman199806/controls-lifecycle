"""store.audit against a real Postgres with RLS (brief 101). Skipped without a database.

Covers: append-only audit_log (trigger), row-change triggers on key tables, search filters and paging,
retention purge, LOTO lifecycle, line evidence, tenant export without secrets, documented tenant deletion.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import audit, incidents, lines, machines, plants, tenant_session
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

SRC = [audit.EnergySourceIn(kind="electrical", label="Main disconnect", isolation_point="Q1, panel +A1",
                            method="Open, lock, try start"),
       audit.EnergySourceIn(kind="pneumatic", label="Air supply", isolation_point="V1 lockable dump valve",
                            method="Close and bleed to 0 bar")]


def line_and_machine(s, name="Filler"):
    p = plants.create(s, f"Audit plant {uuid.uuid4().hex[:6]}")
    ln = lines.create(s, p.id, "Line 1")
    return ln, machines.create(s, ln.id, name)


# ---- audit trail -------------------------------------------------------------------------------------

def test_record_and_search_by_person_line_date(a):
    with a() as s:
        ln, m = line_and_machine(s)
        e = audit.record(s, "incident.confirm", line_id=ln.id, machine_id=m.id, target_table="incident",
                         target_id="i-1", method="POST", route="/incidents/i-1/confirm", status_code=200,
                         request_id="req-1", detail={"k": "v"})
        assert e.user_id == s.user_id and e.source == "api" and e.line_id == ln.id
        audit.record(s, "settings.update", method="PUT", route="/settings/compliance", status_code=200)
        mine = audit.search(s, audit.AuditFilter(line_id=ln.id)).items
        assert [x.action for x in mine] == ["incident.confirm"]
        assert audit.search(s, audit.AuditFilter(user_id=s.user_id, q="settings")).items[0].action == "settings.update"
        assert audit.search(s, audit.AuditFilter(user_id=uuid.uuid4())).items == []
        future = datetime.now(timezone.utc) + timedelta(days=1)
        assert audit.search(s, audit.AuditFilter(since=future)).items == []
        assert audit.search(s, audit.AuditFilter(action="incident.")).items[0].request_id == "req-1"


def test_search_is_newest_first_and_cursor_paged(a):
    with a() as s:
        ln, _ = line_and_machine(s)
        for i in range(5):
            audit.record(s, f"test.page{i}", line_id=ln.id)
        p1 = audit.search(s, audit.AuditFilter(line_id=ln.id), limit=2)
        p2 = audit.search(s, audit.AuditFilter(line_id=ln.id), cursor=p1.next_cursor, limit=2)
        p3 = audit.search(s, audit.AuditFilter(line_id=ln.id), cursor=p2.next_cursor, limit=2)
        got = [x.action for x in p1.items + p2.items + p3.items]
        assert got == [f"test.page{i}" for i in range(4, -1, -1)] and p3.next_cursor is None
        assert len(list(audit.iter_entries(s, audit.AuditFilter(line_id=ln.id)))) == 5


def test_audit_log_is_append_only_for_every_role(a, svc):
    with a() as s:
        e = audit.record(s, "test.append_only")
    stmts = ("update audit_log set action = 'x' where id = :id", "delete from audit_log where id = :id")
    for stmt in stmts:                                   # members: no update/delete policy, nothing matches
        with a() as s:
            assert s.conn.execute(text(stmt), {"id": e.id}).rowcount == 0
    for stmt in stmts:                                   # service role bypasses RLS: the trigger refuses
        with pytest.raises(DBAPIError, match="append-only"):
            with svc() as s:
                s.conn.execute(text(stmt), {"id": e.id})
    with pytest.raises(DBAPIError, match="append-only"):
        with svc() as s:
            s.conn.execute(text("truncate audit_log"))
    with a() as s:
        assert audit.search(s, audit.AuditFilter(action="test.append_only")).items[0].id == e.id


def test_members_cannot_forge_another_actor(a, tenants):
    with pytest.raises(DBAPIError):
        with a() as s:
            s.conn.execute(text("insert into audit_log (tenant_id, user_id, action) values (:t, :u, 'forged')"),
                           {"t": s.tenant_id, "u": tenants[1].user_id})


def test_row_triggers_log_key_changes_with_line_and_no_secrets(a):
    with a() as s:
        ln, m = line_and_machine(s)
        s.conn.execute(text("insert into hmi_setting (tenant_id, machine_id, auto_open_incident) values (:t, :m, false)"),
                       {"t": s.tenant_id, "m": m.id})
        kid = uuid.uuid4()
        s.conn.execute(text("insert into api_key (id, tenant_id, name, prefix, hash, scopes, created_by) "
                            "values (:id, :t, 'collector', 'ck_abcde', :h, '{ingest:write}', :u)"),
                       {"id": kid, "t": s.tenant_id, "h": "f" * 64, "u": s.user_id})
        s.conn.execute(text("update api_key set revoked_at = now() where id = :id"), {"id": kid})
        got = audit.search(s, audit.AuditFilter(source="db")).items
        acts = [x.action for x in got]
        assert "hmi_setting.created" in acts and "api_key.created" in acts and "api_key.revoked" in acts
        hmi = next(x for x in got if x.action == "hmi_setting.created")
        assert hmi.line_id == ln.id and hmi.machine_id == m.id and hmi.user_id == s.user_id
        assert hmi.detail["auto_open_incident"] is False
        for x in got:
            assert "f" * 64 not in str(x.detail)


def test_retention_purge_keeps_recent_rows_and_has_a_floor(a, svc, engine):
    with a() as s:
        old = audit.record(s, "test.old")
        new = audit.record(s, "test.new")
        tid = s.tenant_id
        with pytest.raises(StoreInvalidInput):
            audit.put_settings(s, audit_retention_days=30)
        st = audit.put_settings(s, audit_retention_days=365)
        assert st.audit_retention_days == 365 and audit.get_settings(s).audit_retention_days == 365
    with engine.begin() as conn:                         # backdate as the table owner (tests only)
        conn.execute(text("alter table audit_log disable trigger audit_log_append_only"))
        conn.execute(text("update audit_log set at = now() - interval '400 days' where id = :id"), {"id": old.id})
        conn.execute(text("alter table audit_log enable trigger audit_log_append_only"))
    with svc() as s:
        assert audit.purge_expired(s, tid) >= 1
    with a() as s:
        ids = {x.id for x in audit.iter_entries(s, audit.AuditFilter(q="test."))}
        assert new.id in ids and old.id not in ids
    with pytest.raises(DBAPIError):                      # members cannot call the purge
        with a() as s:
            s.conn.execute(text("select audit_purge_expired(:t)"), {"t": tid})


def test_rls_keeps_audit_rows_apart(a, b):
    with a() as s:
        audit.record(s, "test.tenant_a_only")
    with b() as s:
        assert audit.search(s, audit.AuditFilter(action="test.tenant_a_only")).items == []


# ---- LOTO --------------------------------------------------------------------------------------------

def test_loto_lock_verify_release(a):
    with a() as s:
        ln, m = line_and_machine(s, "Press 2")
        assert audit.get_template(s, m.id) is None
        with pytest.raises(StoreInvalidInput):          # no template and no sources given
            audit.lock(s, m.id, "Replace die", locks=[audit.LockIn("A. Tech", "L-07")])
        tpl = audit.put_template(s, m.id, SRC, note="Both sources before any hands-on work")
        assert [e.kind for e in tpl.energy_sources] == ["electrical", "pneumatic"]
        with pytest.raises(StoreInvalidInput):          # a lock needs at least one padlock
            audit.lock(s, m.id, "Replace die", locks=[])
        r = audit.lock(s, m.id, "Replace die", locks=[audit.LockIn("A. Tech", "L-07")])
        assert r.status == "locked" and r.line_id == ln.id and r.locked_by == s.user_id
        assert [e.label for e in r.energy_sources] == ["Main disconnect", "Air supply"]
        with pytest.raises(StoreInvalidInput):          # verification needs what was checked
            audit.verify(s, r.id, "")
        v = audit.verify(s, r.id, "Try-start: no motion. Gauge 0 bar.")
        assert v.status == "verified" and v.verified_by == s.user_id and v.verified_at is not None
        with pytest.raises(StoreInvalidTransition):
            audit.verify(s, r.id, "again")
        done = audit.release(s, r.id, "Guards back, area clear")
        assert done.status == "released" and done.released_at is not None
        with pytest.raises(StoreInvalidTransition):
            audit.release(s, r.id, "twice")
        assert [x.id for x in audit.list_records(s, line_id=ln.id).items] == [r.id]
        assert audit.list_records(s, machine_id=m.id, status="locked").items == []
        acts = [x.action for x in audit.search(s, audit.AuditFilter(machine_id=m.id, source="db")).items]
        assert {"loto_record.created", "loto_record.verified", "loto_record.released"} <= set(acts)


def test_released_loto_record_is_immutable_and_never_deleted(a):
    with a() as s:
        _, m = line_and_machine(s)
        audit.put_template(s, m.id, SRC)
        r = audit.lock(s, m.id, "Belt change", locks=[audit.LockIn("B. Fitter", "L-1")])
        audit.release(s, r.id, "Job cancelled before work started")
        rid = r.id
    with pytest.raises(DBAPIError, match="released LOTO record"):
        with a() as s:
            s.conn.execute(text("update loto_record set release_note = 'edited' where id = :id"), {"id": rid})
    with a() as s:
        assert s.conn.execute(text("delete from loto_record where id = :id"), {"id": rid}).rowcount == 0
        assert audit.get_record(s, rid).release_note == "Job cancelled before work started"


def test_release_without_verification_needs_a_note(a):
    with a() as s:
        _, m = line_and_machine(s)
        r = audit.lock(s, m.id, "Inspect", locks=[audit.LockIn("C", "L-2")], energy_sources=SRC[:1])
        with pytest.raises(StoreInvalidInput):
            audit.release(s, r.id, "")


def test_loto_for_incident_and_rls(a, b):
    with a() as s:
        _, m = line_and_machine(s)
        iid = incidents.create(s, incidents.IncidentIn(title="Jam", machine_id=m.id)).id
        r = audit.lock(s, m.id, "Clear jam", locks=[audit.LockIn("D", "L-3")], energy_sources=SRC, incident_id=iid)
        assert [x.id for x in audit.list_records(s, incident_id=iid).items] == [r.id]
    with b() as s:
        with pytest.raises(StoreNotFound):
            audit.get_record(s, r.id)
        with pytest.raises(StoreNotFound):
            audit.lock(s, m.id, "x", locks=[audit.LockIn("E", "L")], energy_sources=SRC)


# ---- quality evidence -------------------------------------------------------------------------------

def test_line_evidence_maps_approved_reports_to_clauses(a):
    with a() as s:
        ln, m = line_and_machine(s)
        other_ln, _ = line_and_machine(s, "Other")
        for title, status, line in (("Jam 8D", "approved", ln.id), ("Draft 3D", "draft", ln.id),
                                    ("Elsewhere", "approved", other_ln.id)):
            s.conn.execute(text(
                "insert into problem_report (id, tenant_id, incident_id, machine_id, line_id, kind, status, title, "
                "approved_by, approved_at, created_by) values (:id, :t, :i, :m, :l, '8d', :st, :ti, :ab, :aa, :u)"),
                {"id": uuid.uuid4(), "t": s.tenant_id,
                 "i": incidents.create(s, incidents.IncidentIn(title=title, machine_id=m.id)).id, "m": m.id, "l": line, "st": status, "ti": title,
                 "ab": s.user_id if status == "approved" else None,
                 "aa": datetime.now(timezone.utc) if status == "approved" else None, "u": s.user_id})
        ev = audit.line_evidence(s, ln.id)
        reports = [i for i in ev.items if i.kind == "problem_report"]
        assert [i.title for i in reports] == ["Jam 8D", "Draft 3D"]
        assert reports[0].approved and not reports[1].approved
        assert any(c.clause == "10.2.3" for c in reports[0].clauses)
        assert ev.sources["problem_report"] == "ok"
        assert set(ev.sources) == {"problem_report", "sop", "pfmea", "training"}
        with pytest.raises(StoreNotFound):
            audit.line_evidence(s, uuid.uuid4())


# ---- tenant export and deletion ---------------------------------------------------------------------

def test_tenant_export_is_scoped_and_has_no_secrets(a, b):
    with a() as s:
        line_and_machine(s, "Exported machine")
        s.conn.execute(text("insert into api_key (id, tenant_id, name, prefix, hash, scopes, created_by) "
                            "values (:id, :t, 'k', 'ck_zzzzz', :h, '{}', :u)"),
                       {"id": uuid.uuid4(), "t": s.tenant_id, "h": "e" * 64, "u": s.user_id})
        exp = audit.export_tenant(s)
        assert "machine" in exp.tables and "audit_log" in exp.tables and "loto_record" in exp.tables
        assert any(r["name"] == "Exported machine" for r in exp.tables["machine"])
        assert all(r["tenant_id"] == str(s.tenant_id) for t in exp.tables.values() for r in t if "tenant_id" in r)
        assert all("hash" not in r for r in exp.tables["api_key"])
        assert "e" * 64 not in str(exp.tables)
    with b() as s:
        assert not any(r["name"] == "Exported machine" for r in audit.export_tenant(s).tables["machine"])


def test_documented_tenant_deletion_removes_everything(engine, svc):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Leaving Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    with tenant_session(engine, tid, uid) as s:
        _, m = line_and_machine(s)
        audit.put_template(s, m.id, SRC)
        audit.lock(s, m.id, "x", locks=[audit.LockIn("F", "L")])
        audit.record(s, "test.leaving")
    with svc() as s:
        with pytest.raises(StoreInvalidInput):
            audit.delete_tenant(s, tid, confirm_name="Wrong name")
        counts = audit.delete_tenant(s, tid, confirm_name="Leaving Co")
        assert counts["audit_log"] >= 1 and counts["loto_record"] == 1
    with engine.begin() as conn:
        for t in ("audit_log", "loto_record", "loto_template", "machine", "tenant_member"):
            assert conn.execute(text(f"select count(*) from {t} where tenant_id = :t"), {"t": tid}).scalar_one() == 0


def test_record_finds_the_line_from_a_machine_or_a_target_record(a):
    with a() as s:
        ln, m = line_and_machine(s)
        by_machine = audit.record(s, "POST /machines/{machine_id}/loto", machine_id=m.id)
        assert by_machine.line_id == ln.id
        r = audit.lock(s, m.id, "x", locks=[audit.LockIn("G", "L")], energy_sources=SRC[:1])
        by_target = audit.record(s, "POST /loto/{record_id}/release", target_table="loto", target_id=str(r.id))
        assert (by_target.line_id, by_target.machine_id) == (ln.id, m.id)
        by_line = audit.record(s, "POST /lines/{line_id}/x", target_table="lines", target_id=str(ln.id))
        assert by_line.line_id == ln.id
        unknown = audit.record(s, "POST /loto/{record_id}/release", target_table="loto", target_id="not-a-uuid")
        assert unknown.line_id is None
