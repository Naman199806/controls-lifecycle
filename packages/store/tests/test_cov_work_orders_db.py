"""Coverage for store.work_orders: lists, cursors, manual match, history, errors (404/422), cross-tenant."""
from __future__ import annotations

import uuid

import pytest
from parser import Device

from store import devices, lines, machines, plants
from store import work_orders as wo
from store.errors import StoreInvalidCursor, StoreInvalidInput, StoreNotFound

CSV = ("WONUM,DESCRIPTION,ASSETNUM,WORKTYPE,REPORTDATE,ACTFINISH,FAILURECODE\n"
       "{p}-1,Bottle jam,{m1},CM,2026-12-06 07:10,2026-12-06 08:45,F201\n"
       "{p}-2,Carton jam,{m1},CM,2026-12-07 07:10,2026-12-07 08:45,F202\n"
       "{p}-3,Unknown asset,ZZ-MYSTERY-{p},CM,2026-12-15 10:00,2026-12-15 11:00,X1\n")


def _tag():
    return uuid.uuid4().hex[:6]


def _device(s, machine_id, cat):
    ds = devices.upsert_from_ingest(s, machine_id, None, [Device("CPU", cat, None, cat, "Rockwell Automation", "33.1",
                                                               None, 0, None, None, False, True)], source="manual")
    return ds[0] if isinstance(ds, list) else ds


def test_lists_cursor_manual_match_and_history(a, b):
    tag = _tag()
    with a() as s:
        p = plants.create(s, f"WO {tag}")
        ln = lines.create(s, p.id, f"Line {tag}")
        m1, m2 = machines.create(s, ln.id, f"Filler {tag}"), machines.create(s, ln.id, f"Packer {tag}")
        d1 = _device(s, m1.id, "1756-L83E")
        res = wo.import_csv(s, CSV.format(p=tag, m1=f"Filler {tag}").encode(), "wo.csv")
        assert (res.imported_rows, res.matched_rows) == (3, 2)
        assert wo.get_import(s, res.id).filename == "wo.csv"
        with pytest.raises(StoreNotFound):
            wo.get_import(s, uuid.uuid4())
        page = wo.list_by_machine(s, m1.id, None, 1)
        assert len(page.items) == 1 and page.next_cursor
        nxt = wo.list_by_machine(s, m1.id, page.next_cursor, 1)
        assert nxt.items[0].id != page.items[0].id
        with pytest.raises(StoreInvalidCursor):
            wo.list_by_machine(s, m1.id, "garbage", 1)
        unmatched = [w for w in wo.list_unmatched(s, None, 50).items if w.external_id == f"{tag}-3"]
        assert len(unmatched) == 1
        w = unmatched[0]
        assert wo.get(s, w.id).external_id == f"{tag}-3"
        with pytest.raises(StoreNotFound):
            wo.get(s, uuid.uuid4())
        # manual matching
        with pytest.raises(StoreInvalidInput):
            wo.set_match(s, w.id)
        with pytest.raises(StoreNotFound):
            wo.set_match(s, uuid.uuid4(), machine_id=m1.id)
        with pytest.raises(StoreNotFound):
            wo.set_match(s, w.id, device_id=uuid.uuid4())
        with pytest.raises(StoreInvalidInput):
            wo.set_match(s, w.id, machine_id=m2.id, device_id=d1.id)       # the device is on m1
        with pytest.raises(StoreNotFound):
            wo.set_match(s, w.id, machine_id=uuid.uuid4())
        got = wo.set_match(s, w.id, device_id=d1.id)
        assert got.machine_id == m1.id and got.device_id == d1.id and got.match_status == "manual"
        assert wo.set_match(s, w.id, machine_id=m2.id).match_status == "manual"
        wo.set_match(s, w.id, machine_id=m1.id, device_id=d1.id)
        assert [x.external_id for x in wo.list_by_device(s, d1.id, None, 10).items] == [f"{tag}-3"]
        hist = wo.history_for_devices(s, [d1.id, uuid.uuid4()])
        assert [x.external_id for x in hist[d1.id]] == [f"{tag}-3"]
        assert wo.history_for_devices(s, []) == {}
        with pytest.raises(StoreNotFound):
            wo.list_by_machine(s, uuid.uuid4())
        with pytest.raises(StoreNotFound):
            wo.list_by_device(s, uuid.uuid4())
        # re-import keeps the person's match
        wo.import_csv(s, CSV.format(p=tag, m1=f"Filler {tag}").encode(), "wo.csv")
        assert wo.get(s, w.id).match_status == "manual"
        ms, ds = wo.match_candidates(s)
        assert str(m1.id) in {c.id for c in ms} and str(d1.id) in {c.id for c in ds}
    with b() as s:                                                         # tenant B sees none of it
        assert wo.history_for_devices(s, [d1.id]) == {d1.id: []}
        for call in (lambda: wo.get(s, w.id), lambda: wo.get_import(s, res.id), lambda: wo.list_by_machine(s, m1.id),
                     lambda: wo.list_by_device(s, d1.id), lambda: wo.set_match(s, w.id, machine_id=m1.id)):
            with pytest.raises(StoreNotFound):
                call()
        assert [x for x in wo.list_unmatched(s, None, 50).items if x.external_id.startswith(tag)] == []
        assert wo.match_candidates(s) == ([], [])


def test_import_with_a_document_must_be_visible(a, b):
    with a() as s:
        with pytest.raises(StoreNotFound):
            wo.import_csv(s, CSV.format(p=_tag(), m1="x").encode(), "wo.csv", document_id=uuid.uuid4())
