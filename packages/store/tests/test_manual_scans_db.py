"""store.manual_scans (brief 332) against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid

import pytest

import store.fault_codes as fault_codes
import store.manual_parts as manual_parts
import store.manual_scans as manual_scans
from store import EvidenceIn, StoreNotFound, documents, extractions, lines, machines, plants


def setup(s):
    p = plants.create(s, "Scan plant")
    m = machines.create(s, lines.create(s, p.id, "Line").id, "Cap press")
    d = documents.create(s, "manual", "scan.pdf", uuid.uuid4().hex * 2, 99, f"ref-{uuid.uuid4().hex}")
    return m, d


def register(s, m, d, scans=(2, 3)):
    return manual_scans.register(s, m.id, d.id, page_count=4, pages_read=4, text_pages=4 - len(scans),
                                 scan_pages=list(scans))


def test_progress_is_counted_once_per_page_and_survives_a_second_upload(a):
    with a() as s:
        m, d = setup(s)
        row, start = register(s, m, d)
        assert start and (row.scan_state, row.scan_pages, row.scan_done) == ("reading", (2, 3), 0)
        assert manual_scans.advance(s, row.id, expected_done=0, parts=3, carry_parts="Item  Part No.  Description")
        assert not manual_scans.advance(s, row.id, expected_done=0, parts=3)      # a second run of the same page
        again, start = register(s, m, d)
        assert not start and (again.scan_done, again.parts_found) == (1, 3)
        assert manual_scans.advance(s, row.id, expected_done=1, failed=True)
        done = manual_scans.get(s, m.id, d.id)
        assert (done.scan_state, done.scan_done, done.scan_failed, done.carry_parts) == ("done", 2, 1, None)
        assert [r.document_id for r in manual_scans.list_for_machine(s, m.id)] == [d.id]


def test_a_manual_that_gave_no_rows_is_still_listed_and_unreadable_is_tried_again(a):
    with a() as s:
        m, d = setup(s)
        row, _ = register(s, m, d)
        manual_scans.set_state(s, row.id, "unavailable")
        assert [(x.document_id, x.proposed) for x in manual_parts.list_manuals(s, m.id)] == [(d.id, 0)]
        _, start = register(s, m, d)
        assert start


def test_a_fault_code_typed_by_hand_is_stored_as_such(a):
    with a() as s:
        m, d = setup(s)
        x = extractions.propose(
            s, source_kind="manual_pdf", target_table="fault_code", source_document_id=d.id, confidence=1,
            payload={"machine_id": str(m.id), "origin": "hand", "code": "E-7", "code_key": "E7",
                     "meaning": "Guard open", "causes": [], "remedy": None, "page": 3},
            evidence=[EvidenceIn("text_span", {"page": 3}, "Added by hand from page 3: E-7")])
        assert fault_codes.confirm(s, x.id, s.user_id).origin == "hand"


def test_other_tenant_sees_nothing(a, b):
    with a() as s:
        m, d = setup(s)
        register(s, m, d)
    with b() as s:
        with pytest.raises(StoreNotFound):
            manual_scans.list_for_machine(s, m.id)
        assert manual_scans.get(s, m.id, d.id) is None


def test_pages_that_gave_no_rows_are_listed_once_with_their_reason(a):
    """Brief 348."""
    with a() as s:
        m, d = setup(s)
        row, _ = register(s, m, d)
        assert row.unread_tables == ()
        assert manual_scans.advance(s, row.id, expected_done=0, unread="coarse")
        assert not manual_scans.advance(s, row.id, expected_done=0, unread="coarse")     # the same page again
        assert manual_scans.advance(s, row.id, expected_done=1)
        assert manual_scans.get(s, m.id, d.id).unread_tables == ({"page": 2, "reason": "coarse"},)
