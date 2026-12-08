"""store.fault_codes against a real Postgres with RLS (brief 73). Skipped when no database is available."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

import store.fault_codes as fault_codes
from store import (
    EvidenceIn, StoreInvalidTransition, StoreNotFound, documents, extractions, lines, machines, plants,
)
from store.errors import StoreInvalidInput

QUOTE = "E-101  Servo overcurrent  Shorted motor cable  Check motor cable insulation"


def machine(s, name="Servo press", oem="Acme Press Co", model="SP-200"):
    p = plants.create(s, "Fault plant")
    m = machines.create(s, lines.create(s, p.id, "Line").id, name)
    return machines.update(s, m.id, oem=oem, model=model) if model else m


def manual(s, name="sp200.pdf"):
    return documents.create(s, "manual", name, uuid.uuid4().hex * 2, 1234, f"ref-{uuid.uuid4().hex}")


def propose(s, m, doc, code="E-101", page=12, origin="rule", quote=QUOTE, **payload):
    from parser.documents.fault_codes import normalize_fault_code

    body = {"machine_id": str(m.id), "code": code, "code_key": normalize_fault_code(code),
            "meaning": "Servo overcurrent", "causes": ["Shorted motor cable"], "remedy": "Check motor cable insulation",
            "page": page, "line": 3, "line_end": 3, "origin": origin, **payload}
    return extractions.propose(
        s, source_kind="manual_pdf", target_table="fault_code", source_document_id=doc.id, payload=body,
        confidence=0.95, model=None if origin == "rule" else "fake-1",
        evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": page, "line": 3}, quote)])


def test_proposals_per_machine_with_evidence_and_keys(a):
    with a() as s:
        m, other = machine(s), machine(s, "Other", model=None)
        doc = manual(s)
        propose(s, m, doc)
        propose(s, m, doc, code="E-102", page=12, origin="ai")
        propose(s, other, doc, code="E-9")
        got = fault_codes.list_proposals(s, m.id).items
        assert sorted(x.payload["code"] for x in got) == ["E-101", "E-102"]
        assert all(x.evidence and x.evidence[0].locator["page"] == 12 for x in got)
        assert fault_codes.list_proposals(s, m.id, status="confirmed").items == []
        assert fault_codes.existing_keys(s, m.id, doc.id) == {("E101", 12), ("E102", 12)}
        with pytest.raises(StoreInvalidInput):
            fault_codes.list_proposals(s, m.id, status="maybe")


def test_confirm_writes_the_library_row_and_lookup_finds_any_spelling(a):
    with a() as s:
        m = machine(s)
        doc = manual(s, "SP-200 manual.pdf")
        x = propose(s, m, doc)
        row = fault_codes.confirm(s, x.id, s.user_id)
        assert (row.code, row.code_key, row.page, row.line, row.quote, row.origin) == (
            "E-101", "E101", 12, 3, QUOTE, "rule")
        assert (row.machine_id, row.model, row.oem, row.causes) == (m.id, "SP-200", "Acme Press Co",
                                                                     ("Shorted motor cable",))
        assert extractions.get(s, x.id).status == "confirmed" and extractions.get(s, x.id).target_id == row.id
        (hit,) = fault_codes.lookup(s, m.id, "e 0101")
        assert hit.id == row.id and hit.document_filename == "SP-200 manual.pdf"
        assert fault_codes.lookup(s, m.id, "E-999") == [] and fault_codes.lookup(s, m.id, "--") == []
        with pytest.raises(StoreInvalidTransition):
            fault_codes.confirm(s, x.id, s.user_id)          # already confirmed


def test_rows_are_shared_by_machines_of_the_same_model(a):
    with a() as s:
        model = f"SP-{uuid.uuid4().hex[:6]}"      # the session database is shared by every test
        m1, m2 = machine(s, "Press 1", model=model), machine(s, "Press 2", model=model)
        m3 = machine(s, "Other press", model=model + "-X")
        fault_codes.confirm(s, propose(s, m1, manual(s)).id, s.user_id)
        assert [f.code for f in fault_codes.lookup(s, m2.id, "E-101")] == ["E-101"]
        assert fault_codes.lookup(s, m3.id, "E-101") == []
        assert [f.code for f in fault_codes.list_for_machine(s, m2.id)] == ["E-101"]


def test_confirm_refuses_rows_that_are_not_fault_proposals_or_lack_evidence(a):
    with a() as s:
        m = machine(s)
        doc = manual(s)
        part = extractions.propose(s, source_kind="manual_pdf", target_table="machine_spare_part",
                                   source_document_id=doc.id, payload={"machine_id": str(m.id)}, confidence=0.9)
        with pytest.raises(StoreNotFound):
            fault_codes.confirm(s, part.id, s.user_id)
        bare = extractions.propose(s, source_kind="manual_pdf", target_table="fault_code", source_document_id=doc.id,
                                   payload={"machine_id": str(m.id), "code": "E-1", "page": 1, "meaning": "x"},
                                   confidence=0.9)
        with pytest.raises(StoreInvalidTransition):
            fault_codes.confirm(s, bare.id, s.user_id)       # no quoted line


def test_machine_manuals_are_the_documents_its_proposals_came_from(a):
    with a() as s:
        m, other = machine(s), machine(s, "Other")
        faults, parts, unrelated = manual(s, "faults.pdf"), manual(s, "parts.pdf"), manual(s, "other.pdf")
        propose(s, m, faults)
        propose(s, m, faults, code="E-102")
        extractions.propose(s, source_kind="manual_pdf", target_table="machine_spare_part",
                            source_document_id=parts.id, payload={"machine_id": str(m.id)}, confidence=0.9)
        propose(s, other, unrelated)
        got = fault_codes.machine_manuals(s, m.id)
        assert sorted(x.filename for x in got) == ["faults.pdf", "parts.pdf"]
        assert all(x.storage_ref.startswith("ref-") for x in got)
        assert len(fault_codes.machine_manuals(s, m.id, limit=1)) == 1


def test_rls_keeps_tenants_apart(a, b):
    with a() as s:
        m = machine(s)
        x = propose(s, m, manual(s))
        fault_codes.confirm(s, x.id, s.user_id)
    with b() as s:
        with pytest.raises(StoreNotFound):
            fault_codes.lookup(s, m.id, "E-101")
        with pytest.raises(StoreNotFound):
            fault_codes.list_proposals(s, m.id)
        assert s.conn.execute(text("select count(*) from fault_code")).scalar() == 0


def test_table_has_rls_and_checks(engine):
    with engine.begin() as c:
        assert c.execute(text("select relrowsecurity from pg_class where relname = 'fault_code'")).scalar() is True
        policies = c.execute(text("select policyname from pg_policies where tablename = 'fault_code'")).scalars().all()
        assert policies == ["tenant_isolation"]
        cons = set(c.execute(text("select conname from pg_constraint where conrelid = 'fault_code'::regclass"))
                   .scalars())
        assert {"fault_code_links_machine_or_model", "fault_code_has_text"} <= cons
