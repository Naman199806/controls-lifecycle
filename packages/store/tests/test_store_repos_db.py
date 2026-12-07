"""Repository tests against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from parser import Device, StoreroomItem
from store import (
    EvidenceIn,
    StoreInvalidTransition,
    StoreNotFound,
    devices,
    extractions,
    lines,
    llm_call_log,
    machines,
    plants,
    storeroom,
)


def dev(name, fw="1.0", parent=None):
    return Device(name=name, catalog_number="1756-L61", series="B", raw_catalog_number="1756-L61/B",
                  vendor="Rockwell Automation", firmware=fw, parent=parent, slot=0, address=None,
                  keying=None)


def item(cat="1756-IB16", qty=2):
    return StoreroomItem(catalog_number=cat, raw_catalog_number=cat, series=None,
                         description="synthetic part", manufacturer="Rockwell Automation",
                         qty_on_hand=qty, bin_location="A1", min_qty=1, unit_cost=Decimal("10.00"))


def doc(s, kind="l5x"):
    return s.conn.execute(
        text("insert into document (tenant_id, kind, storage_path) values (:t, :k, 'x') returning id"),
        {"t": s.tenant_id, "k": kind},
    ).scalar_one()


def tree(s):
    p = plants.create(s, "Plant")
    ln = lines.create(s, p.id, "Line")
    m = machines.create(s, ln.id, "Press", criticality=3)
    return p, ln, m


def test_tenant_b_cannot_see_tenant_a_through_any_repository(a, b):
    with a() as s:
        p, ln, m = tree(s)
        d = devices.upsert_from_ingest(s, m.id, doc(s), [dev("PLC1")])[0]
        room = storeroom.create(s, "Main", p.id)
        storeroom.replace_items(s, room.id, [item()])
        x = extractions.propose(s, source_kind="nameplate_photo", target_table="device", payload={"n": 1},
                                confidence=0.9, evidence=[EvidenceIn("image_region", {"page": 1})])
    with b() as s:
        for repo, rid in ((plants, p.id), (lines, ln.id), (machines, m.id), (devices, d.id),
                          (storeroom, room.id), (extractions, x.id)):
            with pytest.raises(StoreNotFound):
                repo.get(s, rid)
        assert all(r.id != p.id for r in plants.list(s, limit=500).items)
        assert lines.list(s, plant_id=p.id).items == []
        assert machines.list(s, line_id=ln.id).items == []
        assert devices.list_by_machine(s, m.id).items == []
        assert storeroom.list(s, room.id).items == []
        assert all(e.id != x.id for e in extractions.list_pending(s, limit=500).items)
        with pytest.raises(StoreNotFound):
            lines.create(s, p.id, "intrude")
        with pytest.raises(StoreNotFound):
            devices.upsert_from_ingest(s, m.id, None, [dev("X")])
        with pytest.raises(StoreNotFound):
            storeroom.replace_items(s, room.id, [item()])
        with pytest.raises(StoreNotFound):
            extractions.reject(s, x.id, uuid.uuid4())


def test_cross_tenant_document_is_rejected(a, b):
    with a() as s:
        doc_a = doc(s)
    with b() as s:
        _, _, m = tree(s)
        with pytest.raises(StoreNotFound):
            devices.upsert_from_ingest(s, m.id, doc_a, [dev("PLC1")])
        with pytest.raises(StoreNotFound):
            extractions.propose(s, source_kind="l5x", target_table="device", payload={},
                                confidence=1, source_document_id=doc_a)


def test_pagination(b):
    with b() as s:
        ids = {plants.create(s, f"P{i}").id for i in range(5)}
    seen, cursor = [], None
    with b() as s:
        while True:
            page = plants.list(s, cursor=cursor, limit=2)
            assert len(page.items) <= 2
            seen += [p.id for p in page.items]
            cursor = page.next_cursor
            if cursor is None:
                break
    assert ids <= set(seen) and len(seen) == len(set(seen))


def test_upsert_is_idempotent(a):
    with a() as s:
        _, _, m = tree(s)
        d = doc(s)
        first = devices.upsert_from_ingest(s, m.id, d, [dev("PLC1"), dev("IO1", parent="PLC1")])
        second = devices.upsert_from_ingest(s, m.id, d, [dev("PLC1", fw="2.0"), dev("IO1", parent="PLC1")])
        assert [x.id for x in first] == [x.id for x in second]
        assert second[0].device.firmware == "2.0" and second[0].source == "l5x"
        assert len(devices.list_by_machine(s, m.id).items) == 2


def test_storeroom_replace_items(a):
    with a() as s:
        room = storeroom.create(s, "Crib")
        assert storeroom.replace_items(s, room.id, [item("A"), item("B")]) == 2
        assert storeroom.replace_items(s, room.id, [item("C")]) == 1
        assert [i.item.raw_catalog_number for i in storeroom.list(s, room.id).items] == ["C"]


def test_confirm_and_reject(a, tenants):
    reviewer = tenants[0].user_id  # reviewers are real users (FK to auth.users)
    with a() as s:
        x = extractions.propose(s, source_kind="nameplate_photo", target_table="device", payload={"k": "v"},
                                confidence=0.8, model="fake",
                                evidence=[EvidenceIn("image_region", {"x": 1}, "label text")])
        y = extractions.propose(s, source_kind="nameplate_photo", target_table="device", payload={},
                                confidence=0.5)
        pending = {e.id: e for e in extractions.list_pending(s, limit=500).items}
        assert pending[x.id].evidence[0].excerpt == "label text"
        with pytest.raises(StoreInvalidTransition):
            extractions.confirm(s, x.id, reviewer)  # no target_id
        target = uuid.uuid4()
        done = extractions.confirm(s, x.id, reviewer, target_id=target)
        assert done.status == "confirmed" and done.target_id == target
        assert extractions.reject(s, y.id, reviewer).status == "rejected"
        with pytest.raises(StoreInvalidTransition):
            extractions.reject(s, x.id, reviewer)
        assert not {x.id, y.id} & {e.id for e in extractions.list_pending(s, limit=500).items}


def test_llm_call_log_record(svc, a, tenants):
    with svc() as s:
        rid = llm_call_log.record(s, tenant_id=tenants[0].tenant_id, feature="extract", model="fake",
                                  input_tokens=10, output_tokens=5, latency_ms=12,
                                  cost_usd=Decimal("0.0001"))
    with a() as s:
        assert s.conn.execute(text("select count(*) from llm_call_log where id = :i"),
                              {"i": rid}).scalar_one() == 1
