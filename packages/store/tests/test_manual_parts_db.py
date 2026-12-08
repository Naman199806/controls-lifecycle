"""store.manual_parts against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid

import pytest

import store.manual_parts as manual_parts
from store import EvidenceIn, StoreNotFound, catalog, documents, extractions, lines, machines, plants
from store.errors import StoreInvalidInput


def machine(s, name="Servo press"):
    p = plants.create(s, "Manual plant")
    return machines.create(s, lines.create(s, p.id, "Line").id, name)


def manual(s, name="sp200.pdf"):
    return documents.create(s, "manual", name, uuid.uuid4().hex * 2, 1234, f"ref-{uuid.uuid4().hex}")


def propose(s, m, doc, pn="1756-IB16", page=2, origin="rule", **payload):
    return extractions.propose(
        s, source_kind="manual_pdf", target_table="machine_spare_part", source_document_id=doc.id,
        payload={"machine_id": str(m.id), "part_number": pn, "catalog_number": pn, "series": None,
                 "page": page, "origin": origin, **payload},
        confidence=0.95, model=None if origin == "rule" else "fake-1",
        evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": page, "line": 4}, f"2  {pn}  Input")])


def test_lists_rows_per_machine_with_evidence_and_status_filter(a):
    with a() as s:
        m, other = machine(s), machine(s, "Other")
        doc = manual(s)
        x1 = propose(s, m, doc)
        propose(s, m, doc, pn="LS-4471", page=3, origin="ai")
        propose(s, other, doc, pn="FX3U-32M")
        got = manual_parts.list_for_machine(s, m.id).items
        got = sorted(got, key=lambda p: p.extraction.payload["page"])   # ids are random: callers sort
        assert [p.extraction.payload["part_number"] for p in got] == ["1756-IB16", "LS-4471"]
        assert got[0].extraction.evidence[0].locator["page"] == 2 and got[0].catalog_manufacturer is None
        assert manual_parts.list_for_machine(s, m.id, status="confirmed").items == []
        assert len(manual_parts.list_for_machine(s, m.id, document_id=doc.id, limit=1).items) == 1
        assert manual_parts.existing_keys(s, m.id, doc.id) == {("1756-IB16", None, 2), ("LS-4471", None, 3)}
        summary = manual_parts.list_manuals(s, m.id)
        assert [(x.document_id, x.proposed, x.confirmed) for x in summary] == [(doc.id, 2, 0)]
        extractions.reject(s, x1.id, s.user_id, reason="not a spare")
        assert manual_parts.existing_keys(s, m.id, doc.id) == {("1756-IB16", None, 2), ("LS-4471", None, 3)}


def test_confirmed_rows_carry_the_catalog_part(a, svc):
    with a() as s:
        m = machine(s)
        x = propose(s, m, manual(s, "c.pdf"), pn="1756-L61/B")
    with svc() as v:
        part_id = catalog.ensure_part(v, "Rockwell Automation", "1756-L61/B")
    with a() as s:
        extractions.confirm(s, x.id, s.user_id, target_id=part_id)
        got = manual_parts.list_for_machine(s, m.id, status="confirmed").items
        assert [(p.catalog_manufacturer, p.catalog_number, p.catalog_series) for p in got] == [
            ("Rockwell Automation", "1756-L61", "B")]


def test_other_tenant_sees_nothing(a, b):
    with a() as s:
        m = machine(s)
        propose(s, m, manual(s, "t.pdf"))
    with b() as s:
        with pytest.raises(StoreNotFound):
            manual_parts.list_for_machine(s, m.id)
        with pytest.raises(StoreNotFound):
            manual_parts.list_manuals(s, m.id)


def test_bad_status(a):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            manual_parts.list_for_machine(s, machine(s).id, status="maybe")
