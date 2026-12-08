"""store.plc_versions against a real Postgres with RLS (brief 97). Skipped without a database."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import documents, lines, machines, plants
from store import incidents as inc
from store import plc_versions as pv
from store import problem_reports as pr
from store.errors import StoreInvalidInput, StoreNotFound

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def sha(tag: str) -> str:
    return hashlib.sha256(tag.encode()).hexdigest()


def machine(s, name="Capper 1"):
    ln = lines.create(s, plants.create(s, f"PLC plant {uuid.uuid4().hex[:6]}").id, "Line 4")
    return ln, machines.create(s, ln.id, name)


def doc(s, tag):
    return documents.create(s, "l5x", f"{tag}.L5X", sha(tag), 100, f"t/{uuid.uuid4().hex}")


def downtime(s, m, ln, start, minutes=10, code="E-104", planned=False):
    s.conn.execute(text(
        "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, "
        "planned) values (:t, :l, :m, :k, :a, :b, :c, :p)"),
        {"t": s.tenant_id, "l": ln.id, "m": m.id, "k": uuid.uuid4().hex, "a": start,
         "b": start + timedelta(minutes=minutes), "c": code, "p": planned})


def test_record_dedupes_by_hash_and_links_previous(a):
    with a() as s:
        _, m = machine(s)
        d1 = doc(s, f"v1-{uuid.uuid4()}")
        first = pv.record_version(s, m.id, sha256=d1.sha256, document_id=d1.id, filename="Capper.L5X",
                                  controller_name="Capper_Cell", counts={"rungs": 10}, imported_at=T0)
        assert first.created and first.previous is None
        assert first.version.imported_by == s.user_id and first.version.source == "upload"
        again = pv.record_version(s, m.id, sha256=d1.sha256.upper(), document_id=d1.id, source="collector")
        assert not again.created and again.version.id == first.version.id
        d2 = doc(s, f"v2-{uuid.uuid4()}")
        second = pv.record_version(s, m.id, sha256=d2.sha256, document_id=d2.id, source="collector",
                                   note="Jam timer shortened", imported_at=T0 + timedelta(days=2))
        assert second.created and second.previous.id == first.version.id
        page = pv.list_versions(s, m.id, limit=1)
        assert [v.id for v in page.items] == [second.version.id] and page.next_cursor
        rest = pv.list_versions(s, m.id, cursor=page.next_cursor)
        assert [v.id for v in rest.items] == [first.version.id] and rest.next_cursor is None
        assert pv.get_version(s, first.version.id).counts == {"rungs": 10}
        assert pv.set_note(s, first.version.id, " baseline ").note == "baseline"


def test_validation(a):
    with a() as s:
        _, m = machine(s)
        with pytest.raises(StoreInvalidInput):
            pv.record_version(s, m.id, sha256="nothex")
        with pytest.raises(StoreInvalidInput):
            pv.record_version(s, m.id, sha256=sha("x"), source="plc")          # never read from a PLC
        with pytest.raises(StoreInvalidInput):
            pv.record_version(s, m.id, sha256=sha("x"), note="n" * 1001)
        with pytest.raises(StoreInvalidInput):
            pv.record_version(s, m.id, sha256=sha("x"), imported_at=datetime(2026, 1, 1))
        with pytest.raises(StoreNotFound):
            pv.record_version(s, uuid.uuid4(), sha256=sha("x"))


def test_changes_and_evidence_links(a):
    with a() as s:
        ln, m = machine(s)
        v1 = pv.record_version(s, m.id, sha256=sha(f"a{uuid.uuid4()}"), imported_at=T0).version
        v2 = pv.record_version(s, m.id, sha256=sha(f"b{uuid.uuid4()}"), imported_at=T0 + timedelta(days=1)).version
        c = pv.save_change(s, v1.id, v2.id, {"counts": {"rungs_changed": 3}})
        again = pv.save_change(s, v1.id, v2.id, {"counts": {"rungs_changed": 4}})
        assert again.id == c.id and again.summary["counts"]["rungs_changed"] == 4
        assert pv.find_change(s, v1.id, v2.id).id == c.id and pv.find_change(s, v2.id, v1.id) is None
        assert [x.id for x in pv.list_changes(s, [m.id])] == [c.id]
        with pytest.raises(StoreInvalidInput):
            pv.save_change(s, v1.id, v1.id, {})
        _, other = machine(s, "Filler")
        v3 = pv.record_version(s, other.id, sha256=sha(f"c{uuid.uuid4()}")).version
        with pytest.raises(StoreInvalidInput):
            pv.save_change(s, v1.id, v3.id, {})

        incident = inc.create(s, inc.IncidentIn(title="Capper jams since Tuesday", machine_id=m.id))
        link, created = pv.attach(s, c.id, incident_id=incident.id, note="started after v2")
        assert created and link.incident_id == incident.id and link.created_by == s.user_id
        same, created = pv.attach(s, c.id, incident_id=incident.id)
        assert not created and same.id == link.id
        report = pr.create(s, pr.ReportIn(incident_id=incident.id, kind="8d", title="Capper jams"))
        link2, _ = pv.attach(s, c.id, problem_report_id=report.id)
        assert [x.id for x in pv.list_links(s, c.id)] == [link.id, link2.id]
        assert [x.id for x in pv.links_for_incident(s, incident.id)] == [link.id]
        with pytest.raises(StoreInvalidInput):
            pv.attach(s, c.id)
        with pytest.raises(StoreInvalidInput):
            pv.attach(s, c.id, incident_id=incident.id, problem_report_id=report.id)
        with pytest.raises(StoreNotFound):
            pv.attach(s, c.id, incident_id=uuid.uuid4())


def test_timeline_facts(a):
    with a() as s:
        ln, m = machine(s)
        downtime(s, m, ln, T0 + timedelta(hours=1))
        downtime(s, m, ln, T0 + timedelta(hours=2), planned=True)            # planned stops are not faults
        downtime(s, m, ln, T0 + timedelta(days=9))                          # outside the window
        got = pv.fault_events(s, [m.id], T0, T0 + timedelta(days=7))
        assert [(e.reason_code, e.minutes) for e in got] == [("E-104", 10.0)]
        inc.create(s, inc.IncidentIn(title="Jam", machine_id=m.id, started_at=T0 + timedelta(hours=1)))
        assert [i.title for i in pv.incidents_between(s, [m.id], T0, T0 + timedelta(days=1))] == ["Jam"]
        _, m2 = machine(s, "Labeller")
        assert pv.get_machine(s, m.id).line_id == ln.id
        assert [x.name for x in pv.line_machines(s, ln.id)] == ["Capper 1"]
        assert pv.fault_events(s, [], T0, T0) == []


def test_rls_keeps_tenants_apart(a, b):
    with a() as s:
        ln, m = machine(s)
        v1 = pv.record_version(s, m.id, sha256=sha(f"rls{uuid.uuid4()}")).version
        v2 = pv.record_version(s, m.id, sha256=sha(f"rls2{uuid.uuid4()}")).version
        c = pv.save_change(s, v1.id, v2.id, {})
    with b() as s:
        with pytest.raises(StoreNotFound):
            pv.get_version(s, v1.id)
        with pytest.raises(StoreNotFound):
            pv.get_change(s, c.id)
        with pytest.raises(StoreNotFound):
            pv.list_versions(s, m.id)
        with pytest.raises(StoreNotFound):
            pv.record_version(s, m.id, sha256=sha("theirs"))
        assert pv.all_versions(s, [m.id]) == [] and pv.list_changes(s, [m.id]) == []
        assert s.conn.execute(text("select count(*) from plc_version")).scalar_one() == 0
        assert s.conn.execute(text("select count(*) from plc_change")).scalar_one() == 0
        assert s.conn.execute(text("select count(*) from plc_change_link")).scalar_one() == 0
