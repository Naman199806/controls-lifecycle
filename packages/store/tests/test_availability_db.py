"""store.availability against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid

from parser import Device, StoreroomItem
from store import availability, catalog, devices, lines, machines, plants, storeroom

SRC = "https://vendor.example/lifecycle/AV-IB16"


def dev(name, raw, vendor="Rockwell Automation"):
    from parser import normalize_catalog_number
    base, series = normalize_catalog_number(raw)
    return Device(name=name, catalog_number=base, series=series, raw_catalog_number=raw, vendor=vendor,
                  firmware=None, parent=None, slot=1, address=None, keying=None)


def item(raw, qty, bin_=None, min_qty=None):
    from parser import normalize_catalog_number
    base, series = normalize_catalog_number(raw)
    return StoreroomItem(catalog_number=base, raw_catalog_number=raw, series=series, description=None,
                         manufacturer="Rockwell Automation", qty_on_hand=qty, bin_location=bin_, min_qty=min_qty,
                         unit_cost=None)


def world(s, tag):
    p1 = plants.create(s, f"Plant 1 {tag}")
    p2 = plants.create(s, f"Akron {tag}")
    m = machines.create(s, lines.create(s, p1.id, "Line").id, f"Press {tag}", criticality=4)
    devices.upsert_from_ingest(s, m.id, None, [dev("Input 1", f"AV{tag}-IB16/A"), dev("Input 2", f"AV{tag}-IB16/A"),
                                               dev("CPU", f"AV{tag}-L61/B")])
    a = storeroom.create(s, f"Storeroom A {tag}", plant_id=p1.id)
    storeroom.replace_items(s, a.id, [item(f"AV{tag}-IB16/A", 3, "12", min_qty=2), item(f"AV{tag}-IB16/B", 5),
                                      item(f"av{tag}-ib16 / a", 1, "13")])
    b = storeroom.create(s, f"Akron stores {tag}", plant_id=p2.id)
    storeroom.replace_items(s, b.id, [item(f"AV{tag}-IB16/A", 2, "4")])
    return p1, p2, m, a, b


def test_for_catalog_numbers_reads_shelf_installed_and_lifecycle(a, svc):
    tag = uuid.uuid4().hex[:6].upper()
    with svc() as s:
        catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=f"AV{tag}-IB16/A",
                                 status="end_of_life", source_url=SRC)
    with a() as s:
        p1, p2, m, room_a, room_b = world(s, tag)
        ib16, l61, none = availability.for_catalog_numbers(
            s, [f"AV{tag}-IB16/A", f"AV{tag}-L61/B", f"AV{tag}-NOPE"])
    assert sum(r.quantity for r in ib16.shelf) == 6                     # 3 + 1 (same part, odd spelling) + 2
    by_room = {}
    for r in ib16.shelf:
        by_room.setdefault(r.storeroom_id, []).append(r)
    assert {r.bin for r in by_room[room_a.id]} == {"12", "13"}
    assert by_room[room_b.id][0].plant_id == p2.id and by_room[room_b.id][0].plant_name == f"Akron {tag}"
    assert any(r.min_qty == 2 for r in by_room[room_a.id])
    assert sum(r.quantity for r in ib16.other_series) == 5              # series B never counted
    assert len(ib16.installed) == 2 and ib16.installed[0].machine_id == m.id
    assert ib16.lifecycle.status == "end_of_life" and ib16.lifecycle.source_url == SRC
    assert l61.shelf == () and len(l61.installed) == 1 and l61.lifecycle is None
    assert none.shelf == () and none.installed == () and none.lifecycle is None


def test_rls_other_tenant_sees_nothing(a, b):
    tag = uuid.uuid4().hex[:6].upper()
    with a() as s:
        world(s, tag)
    with b() as s:
        [part] = availability.for_catalog_numbers(s, [f"AV{tag}-IB16/A"])
    assert part.shelf == () and part.installed == () and part.other_series == ()


def test_like_wildcards_are_literal(a):
    tag = uuid.uuid4().hex[:6].upper()
    with a() as s:
        world(s, tag)
        [part] = availability.for_catalog_numbers(s, [f"AV{tag}-I%"])
    assert part.shelf == () and part.installed == ()
