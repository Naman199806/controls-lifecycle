"""Machine record (brief 197) against a real Postgres with RLS. Skipped without a database. Synthetic data only."""
from __future__ import annotations

import uuid

import pytest

from store import lines, machine_record as mr, machines, plants
from store.errors import StoreInvalidInput, StoreNotFound


def filler(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"Record plant {tag}").id, "Filler line 1")
    return ln, machines.create(s, ln.id, f"Filler {tag}", criticality=1)


def test_empty_record_then_update_logs_who_changed_what(a):
    with a() as s:
        _, m = filler(s)
        r = mr.get(s, m.id)
        assert r.vendor is None and r.documents == () and r.fault_codes == ()
        r = mr.update(s, m.id, {"vendor": " Krones ", "model": "Modulfill", "year_built": 2016, "firmware": "V3.2"},
                      changed_by_name="Erin Walsh")
        assert (r.vendor, r.year_built, r.updated_by_name) == ("Krones", 2016, "Erin Walsh")
        mr.update(s, m.id, {"firmware": "V3.4", "model": "Modulfill"}, changed_by_name="Sam Cole")  # model unchanged: not logged
        log = mr.changes(s, m.id)
        fw = [c for c in log if c.field == "firmware"]
        assert [(c.old_value, c.new_value, c.changed_by_name, c.kind) for c in fw] == [("V3.2", "V3.4", "Sam Cole", "firmware"), (None, "V3.2", "Erin Walsh", "firmware")]
        assert sum(c.field == "model" for c in log) == 1
        assert mr.update(s, m.id, {"vendor": "Krones"}) .vendor == "Krones"      # no change, no new log row
        assert len(mr.changes(s, m.id)) == len(log)


def test_validation(a):
    with a() as s:
        _, m = filler(s)
        with pytest.raises(StoreInvalidInput):
            mr.update(s, m.id, {"year_built": 1800})
        with pytest.raises(StoreInvalidInput):
            mr.update(s, m.id, {"serial": "x"})
        with pytest.raises(StoreInvalidInput):
            mr.update(s, m.id, {"contacts": [{"role": "boss", "name": "A"}]})
        with pytest.raises(StoreInvalidInput):
            mr.add_document(s, m.id, kind="manual", title="Manual")            # neither link nor reference
        with pytest.raises(StoreInvalidInput):
            mr.add_document(s, m.id, kind="manual", title="Manual", link="javascript:alert(1)")
        with pytest.raises(StoreNotFound):
            mr.get(s, uuid.uuid4())


def test_contacts_documents_and_fault_codes(a):
    with a() as s:
        _, m = filler(s)
        r = mr.update(s, m.id, {"contacts": [{"role": "oem", "name": "Krones service", "phone": "555-0100"},
                                             {"role": "internal_owner", "name": "Erin Walsh"}]})
        assert [c["role"] for c in r.contacts] == ["oem", "internal_owner"]
        d = mr.add_document(s, m.id, kind="plc_backup", title="PLC program backup", reference=r"\\plant-srv\backups\filler1", added_by_name="Erin")
        mr.add_document(s, m.id, kind="manual", title="Operator manual", link="https://example.com/m.pdf")
        assert {x.kind for x in mr.get(s, m.id).documents} == {"plc_backup", "manual"}
        assert any(c.kind == "plc_program" for c in mr.changes(s, m.id))      # shows in What changed
        mr.remove_document(s, d.id)
        assert len(mr.get(s, m.id).documents) == 1
        assert mr.upsert_fault_codes(s, m.id, [{"code": "F-231", "meaning": "Infeed jam", "usual_fix": "Clean the eye", "source": "Manual p.88"},
                                               {"code": "f-231", "meaning": "Infeed jam (photo-eye)"}]) == (1, 0)
        assert mr.upsert_fault_codes(s, m.id, [{"code": "F-231", "meaning": "Infeed jam v2"}, {"code": "F-9", "meaning": "Overload"}]) == (1, 1)
        codes = {c.code: c for c in mr.get(s, m.id).fault_codes}
        assert codes["F-231"].meaning == "Infeed jam v2" and set(codes) == {"F-231", "F-9"}
        mr.remove_fault_code(s, codes["F-9"].id)
        with pytest.raises(StoreInvalidInput):
            mr.upsert_fault_codes(s, m.id, [{"code": "X", "meaning": ""}])
        with pytest.raises(StoreNotFound):
            mr.remove_fault_code(s, uuid.uuid4())


def test_copy_from_twin_skips_serial_year_and_notes_and_keeps_own_codes(a):
    with a() as s:
        ln, src = filler(s)
        twin = machines.create(s, ln.id, "Filler 2", criticality=2)
        mr.update(s, src.id, {"vendor": "Krones", "model": "Modulfill", "serial_number": "SN-1", "year_built": 2016,
                              "notes": "Source notes", "firmware": "V3.4", "contacts": [{"role": "oem", "name": "Krones service"}]})
        mr.add_document(s, src.id, kind="wiring", title="Wiring pack", link="https://example.com/w.pdf")
        mr.upsert_fault_codes(s, src.id, [{"code": "F-1", "meaning": "From source"}, {"code": "F-2", "meaning": "Second"}])
        mr.update(s, twin.id, {"firmware": "V3.1", "serial_number": "SN-2"})
        mr.upsert_fault_codes(s, twin.id, [{"code": "F-1", "meaning": "Own meaning"}])
        r = mr.copy_from(s, twin.id, src.id, changed_by_name="Erin")
        assert (r.vendor, r.model, r.firmware) == ("Krones", "Modulfill", "V3.4")
        assert (r.serial_number, r.year_built, r.notes) == ("SN-2", None, None)
        assert [d.title for d in r.documents] == ["Wiring pack"] and r.contacts[0]["name"] == "Krones service"
        assert {c.code: c.meaning for c in r.fault_codes} == {"F-1": "Own meaning", "F-2": "Second"}
        assert any(c.kind == "copy" for c in mr.changes(s, twin.id))
        with pytest.raises(StoreInvalidInput):
            mr.copy_from(s, twin.id, twin.id)


def test_for_line_lists_critical_first_and_is_tenant_isolated(a, b):
    with a() as s:
        ln, m1 = filler(s)
        m2 = machines.create(s, ln.id, "Capper", criticality=3)
        mr.update(s, m2.id, {"vendor": "Sidel"})
        got = mr.for_line(s, ln.id)
        assert [m.name for m, _ in got] == ["Capper", m1.name] and got[0][1].vendor == "Sidel"
        mid = m1.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            mr.get(s, mid)
        with pytest.raises(StoreNotFound):
            mr.for_line(s, ln.id)
