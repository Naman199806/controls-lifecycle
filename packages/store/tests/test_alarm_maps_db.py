"""store.alarm_maps against a real Postgres with RLS (brief 91). Skipped when no database is available."""
from __future__ import annotations

import types
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy import text

import store.fault_codes as fault_codes
from parser.hmi import AlarmDef, AlarmInterval, AlarmMapResult, alarm_intervals, parse_alarm_config, parse_alarm_log
from store import EvidenceIn, alarm_maps, devices, documents, extractions, lines, live, machines, plants
from store.errors import StoreInvalidInput, StoreNotFound

FIX = Path(__file__).resolve().parents[2] / "parser" / "tests" / "hmi" / "fixtures"
T0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)


def machine(s, name="Filler 3"):
    p = plants.create(s, f"HMI plant {uuid.uuid4().hex[:6]}")
    return machines.create(s, lines.create(s, p.id, "Line 1").id, name)


def library(s, m, code="101", meaning="Infeed jam", causes=("Bottle down at star wheel",),
            remedy="Clear the infeed; check sensor B12", page=42):
    from parser.documents.fault_codes import normalize_fault_code

    doc = documents.create(s, "manual", "Filler manual.pdf", uuid.uuid4().hex * 2, 1234, f"ref-{uuid.uuid4().hex}")
    body = {"machine_id": str(m.id), "code": code, "code_key": normalize_fault_code(code), "meaning": meaning,
            "causes": list(causes), "remedy": remedy, "page": page, "line": 3, "line_end": 3, "origin": "rule"}
    x = extractions.propose(s, source_kind="manual_pdf", target_table="fault_code", source_document_id=doc.id,
                            payload=body, confidence=0.95, model=None,
                            evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": page}, "q")])
    return fault_codes.confirm(s, x.id, s.user_id)


def ftview():
    return parse_alarm_config((FIX / "hmi_ftview_alarms.xml").read_bytes(), filename="filler.xml")


def test_save_review_confirm(a):
    with a() as s:
        m = machine(s)
        library(s, m, "101")
        res = alarm_maps.save_map(s, m.id, "filler.xml", ftview())
        assert (res.created, res.updated, res.unchanged) == (4, 0, 0) and len(res.bad_rows) == 1
        page = alarm_maps.list_map(s, m.id)
        assert [r.alarm_number for r in page.items] == ["12", "101", "104", "301"]       # numeric order
        assert all(r.status == "proposed" and r.source_file == "filler.xml" for r in page.items)
        rv = alarm_maps.review(s, m.id)
        assert (rv.total, rv.proposed, rv.confirmed, rv.matched) == (4, 4, 0, 1)
        assert rv.unmatched_codes == ["104", "12", "301"]
        assert alarm_maps.confirmed_defs(s, m.id) == []
        assert alarm_maps.confirm(s, m.id, [page.items[1].id]) == 1
        assert [d.number for d in alarm_maps.confirmed_defs(s, m.id)] == ["101"]
        assert alarm_maps.confirm(s, m.id) == 3
        defs = {d.number: d for d in alarm_maps.confirmed_defs(s, m.id)}
        assert defs["104"] == AlarmDef(number="104", text="Low air pressure", tag="[PLC1]Filler_Alarms", bit=3,
                                       trigger="bit", severity=2, source_row=defs["104"].source_row, fault_code="104")
        # re-import: same rows are unchanged, a changed text goes back to proposed
        changed = ftview()
        changed.alarms[0] = AlarmDef(**{**changed.alarms[0].__dict__, "text": "Infeed jam (star wheel)"})
        res = alarm_maps.save_map(s, m.id, "filler-v2.xml", changed)
        assert (res.created, res.updated, res.unchanged) == (0, 1, 3)
        assert alarm_maps.alarm_for_code(s, m.id, "101").status == "proposed"
        # a person maps an alarm to the manual's code
        row = alarm_maps.set_fault_code(s, alarm_maps.alarm_for_code(s, m.id, "104").id, "E-104")
        assert row.fault_code == "E-104" and row.status == "proposed"
        assert alarm_maps.alarm_for_code(s, m.id, "E-104").alarm_number == "104"


def test_paging_and_validation(a):
    with a() as s:
        m = machine(s)
        alarm_maps.save_map(s, m.id, "w.csv", parse_alarm_config((FIX / "hmi_wincc_alarms.csv").read_bytes()))
        p1 = alarm_maps.list_map(s, m.id, limit=2)
        p2 = alarm_maps.list_map(s, m.id, limit=2, cursor=p1.next_cursor)
        assert [r.alarm_number for r in p1.items + p2.items] == ["1", "2", "17"] and p2.next_cursor is None
        with pytest.raises(StoreInvalidInput):
            alarm_maps.list_map(s, m.id, status="maybe")
        with pytest.raises(StoreInvalidInput):
            alarm_maps.save_map(s, m.id, "x", AlarmMapResult(format="excel"))
        with pytest.raises(StoreInvalidInput):
            alarm_maps.set_fault_code(s, p1.items[0].id, "")
        with pytest.raises(StoreNotFound):
            alarm_maps.save_map(s, uuid.uuid4(), "x", AlarmMapResult(format="wincc"))


def test_history_import_becomes_downtime(a):
    with a() as s:
        m = machine(s)
        alarm_maps.save_map(s, m.id, "filler.xml", ftview())
        log = parse_alarm_log((FIX / "hmi_ftview_alarm_log.csv").read_bytes())
        iv = alarm_intervals(log) + [AlarmInterval(number="999", text="Unknown", start=T0, end=T0 + timedelta(minutes=1),
                                                   source_row=9)]
        res = alarm_maps.import_history(s, m.id, "alarmlog.csv", iv)
        assert (res.intervals, res.imported, res.still_active, res.unmapped) == (4, 3, 1, ["999"])
        got = s.conn.execute(text("select reason_code, reason_text, source, is_open, ended_at - started_at as d, "
                                  "line_id from downtime_event where machine_id = :m order by started_at"),
                             {"m": m.id}).all()
        assert [(r.reason_code, r.source, r.is_open) for r in got] == [
            ("101", "file", False), ("104", "file", False), ("999", "file", False)]
        assert got[0].d == timedelta(minutes=4) and got[0].reason_text == "Infeed jam" and got[0].line_id is not None
        again = alarm_maps.import_history(s, m.id, "alarmlog.csv", iv)
        assert again.imported == 3
        n = s.conn.execute(text("select count(*) from downtime_event where machine_id = :m"), {"m": m.id}).scalar_one()
        assert n == 3                                                    # re-import updates, never duplicates


def test_tokens_hash_resolve_revoke(a, b, svc):
    with a() as s:
        m = machine(s)
        tok, plain = alarm_maps.create_token(s, m.id, "Line 1 HMI")
        assert plain.startswith("hmi_") and tok.prefix == plain[:8] and not tok.revoked
        stored = s.conn.execute(text("select token_hash from hmi_view_token where id = :i"), {"i": tok.id}).scalar_one()
        assert stored == alarm_maps.hash_token(plain) and plain not in stored
        assert [t.id for t in alarm_maps.list_tokens(s, m.id)] == [tok.id]
        user = s.user_id
    with svc() as v:
        g = alarm_maps.resolve_token(v, plain)
        assert g.machine_id == m.id and g.user_id == user and g.token_id == tok.id
        assert alarm_maps.resolve_token(v, plain + "x") is None
        assert alarm_maps.resolve_token(v, "rk_live_nope") is None
    with b() as s:
        with pytest.raises(StoreNotFound):
            alarm_maps.revoke_token(s, tok.id)                            # other tenant
        with pytest.raises(StoreNotFound):
            alarm_maps.create_token(s, m.id)
    with a() as s:
        assert alarm_maps.list_tokens(s, m.id)[0].last_used_at is not None
        r1 = alarm_maps.revoke_token(s, tok.id)
        r2 = alarm_maps.revoke_token(s, tok.id)
        assert r1.revoked and r1.revoked_at == r2.revoked_at
    with svc() as v:
        assert alarm_maps.resolve_token(v, plain) is None


def test_settings_default_on(a):
    with a() as s:
        m = machine(s)
        assert alarm_maps.get_settings(s, m.id).auto_open_incident is True
        assert alarm_maps.set_settings(s, m.id, auto_open_incident=False).auto_open_incident is False
        assert alarm_maps.set_settings(s, m.id, auto_open_incident=True).auto_open_incident is True
        with pytest.raises(StoreInvalidInput):
            alarm_maps.set_settings(s, m.id, auto_open_incident="yes")


# ---- incidents hook, with a stand-in for brief 88's store.incidents ----------------------------------

@dataclass
class _Inc:
    id: uuid.UUID
    title: str
    status: str
    started_at: datetime
    fault_code: Optional[str]
    fix_text: Optional[str] = None


def fake_incidents(open_=()):
    made = list(open_)

    @dataclass(frozen=True)
    class IncidentIn:
        title: str
        machine_id: uuid.UUID = None
        severity: int = 2
        fault_code: Optional[str] = None
        started_at: Optional[datetime] = None

    def list_incidents(s, *, status=None, machine_id=None, limit=None, **_):
        return types.SimpleNamespace(items=[i for i in made if i.status in status])

    def create(s, p):
        i = _Inc(uuid.uuid4(), p.title, "open", p.started_at, p.fault_code)
        made.append(i)
        return i

    def list_similar(s, machine_id, fault_code, text_, limit=5):
        return [types.SimpleNamespace(incident=_Inc(uuid.uuid4(), "old", "resolved", T0, fault_code,
                                                    fix_text="Replaced infeed sensor B12"))]

    return types.SimpleNamespace(IncidentIn=IncidentIn, list_incidents=list_incidents, create=create,
                                 list_similar=list_similar, made=made)


def test_auto_open_incident(a):
    with a() as s:
        m = machine(s)
        alarm_maps.save_map(s, m.id, "filler.xml", ftview())
        inc = fake_incidents()
        ev = [live.StateEventIn("running", T0), live.StateEventIn("faulted", T0 + timedelta(minutes=1), "101")]
        opened = alarm_maps.on_live_events(s, m.id, ev, incidents=inc)
        assert len(opened) == 1 and opened[0].title == "101: Infeed jam" and opened[0].fault_code == "101"
        assert alarm_maps.on_live_events(s, m.id, ev, incidents=inc) == []            # one already open
        m2 = machine(s, "Capper")
        alarm_maps.set_settings(s, m2.id, auto_open_incident=False)
        assert alarm_maps.on_live_events(s, m2.id, ev, incidents=fake_incidents()) == []
        # brief 88 not installed: nothing happens, nothing fails
        if alarm_maps.incidents_module() is None:
            assert alarm_maps.maybe_open_incident(s, m.id, "101", T0) is None


def test_hmi_view_assembles_the_answer(a):
    with a() as s:
        m = machine(s)
        library(s, m, "101", remedy="Clear the infeed; if the sensor is dead replace 42EF-D2MPAK-F4")
        alarm_maps.save_map(s, m.id, "filler.xml", ftview())
        from parser import Device
        devices.upsert_from_ingest(s, m.id, None, [Device(
            name="B12", catalog_number="42EF-D2MPAK-F4", series=None, raw_catalog_number="42EF-D2MPAK-F4",
            vendor="Rockwell Automation", firmware=None, parent=None, slot=None, address=None, keying=None)],
            source="manual")
        room = s.conn.execute(text(
            "insert into storeroom (tenant_id, plant_id, name) select :t, l.plant_id, 'Storeroom A' from line l "
            "join machine m on m.line_id = l.id where m.id = :m returning id"), {"t": s.tenant_id, "m": m.id}).scalar_one()
        s.conn.execute(text("insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, quantity, bin) "
                            "values (:t, :r, '42EF-D2MPAK-F4', 3, '12')"), {"t": s.tenant_id, "r": room})
        # earlier stop with the same code, then the live fault now
        live.save_events(s, "opcua", m.id, [live.StateEventIn("faulted", T0 - timedelta(days=2), "101"),
                                             live.StateEventIn("running", T0 - timedelta(days=2) + timedelta(minutes=12))])
        empty = alarm_maps.view(s, m.id, incidents=fake_incidents())
        assert empty.state == "running" and empty.fault_code is None and empty.faults == ()
        live.save_events(s, "opcua", m.id, [live.StateEventIn("faulted", T0, "101")])
        inc = fake_incidents([_Inc(uuid.uuid4(), "101: Infeed jam", "open", T0, "101")])
        v = alarm_maps.view(s, m.id, incidents=inc)
        assert v.machine_name == "Filler 3" and v.line_name == "Line 1" and v.state == "faulted"
        assert v.fault_code == "101" and v.alarm_text == "Infeed jam"
        assert v.faults[0].meaning == "Infeed jam" and v.faults[0].page == 42 and v.faults[0].manual == "Filler manual.pdf"
        assert v.faults[0].causes == ("Bottle down at star wheel",)
        assert [(x.catalog_number, x.on_shelf) for x in v.spares] == [("42EF-D2MPAK-F4", 3)]
        assert v.spares[0].locations == ("Storeroom A (bin 12): 3",)
        assert v.seen_before.count == 1 and v.seen_before.last_minutes == 12.0
        assert v.seen_before.fixes == ("Replaced infeed sensor B12",)
        assert v.open_incident.title == "101: Infeed jam"


def test_view_unknown_code_and_rls(a, b):
    with a() as s:
        m = machine(s)
        live.save_events(s, "opcua", m.id, [live.StateEventIn("faulted", T0, "E-77", "Mystery")])
        v = alarm_maps.view(s, m.id, incidents=fake_incidents())
        assert v.fault_code == "E-77" and v.alarm_text == "Mystery" and v.faults == () and v.notes
        alarm_maps.save_map(s, m.id, "filler.xml", ftview())
    with b() as s:
        with pytest.raises(StoreNotFound):
            alarm_maps.view(s, m.id)
        assert alarm_maps.list_tokens(s, m.id) == []
        with pytest.raises(StoreNotFound):
            alarm_maps.list_map(s, m.id)
        assert alarm_maps.confirmed_defs(s, m.id) == []
