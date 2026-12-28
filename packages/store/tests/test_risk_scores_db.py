"""store.risk_scores against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from parser import Device
from store import catalog, devices, lines, machines, plants, risk_scores, storeroom
from store.errors import StoreInvalidInput, StoreNotFound

SRC = "https://vendor.example/lifecycle/1756-IB16"


def dev(name, cat, series="B", vendor="Rockwell Automation"):
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=f"{cat}/{series}",
                  vendor=vendor, firmware=None, parent=None, slot=1, address=None, keying=None)


def machine(s, tag):
    p = plants.create(s, f"Risk plant {tag}")
    ln = lines.create(s, p.id, "Line")
    m = machines.create(s, ln.id, f"Press {tag}", criticality=4)
    return p, m


def test_save_and_latest_round_trip_newest_wins(a):
    tag = uuid.uuid4().hex[:6]
    with a() as s:
        _, m = machine(s, tag)
        assert risk_scores.latest(s, m.id) is None and risk_scores.latest_scores(s, [m.id]) == {}
        risk_scores.save(s, m.id, score=40, components={"devices": [{"device_name": "A", "score": 40}]})
    with a() as s:
        s.conn.execute(text("update risk_score set computed_at = computed_at - interval '1 hour' "
                            "where machine_id = :m"), {"m": m.id})
        second = risk_scores.save(s, m.id, score=75, components={"devices": [], "weights_version": "w"})
    with a() as s:
        got = risk_scores.latest(s, m.id)
        assert risk_scores.latest_scores(s, [m.id, uuid.uuid4()]) == {m.id: 75}
        assert risk_scores.latest_scores(s, []) == {}
    assert got is not None and got.id == second.id
    assert got.score == 75 and got.components == {"devices": [], "weights_version": "w"}
    assert got.machine_id == m.id and got.computed_at.tzinfo is not None


def test_rls_other_tenant_cannot_read_or_write(a, b):
    tag = uuid.uuid4().hex[:6]
    with a() as s:
        _, m = machine(s, tag)
        risk_scores.save(s, m.id, score=10, components={})
    with b() as s:
        with pytest.raises(StoreNotFound):
            risk_scores.latest(s, m.id)
        with pytest.raises(StoreNotFound):
            risk_scores.save(s, m.id, score=10, components={})
        assert risk_scores.latest_scores(s, [m.id]) == {}
        assert s.conn.execute(text("select count(*) from risk_score where machine_id = :m"),
                              {"m": m.id}).scalar_one() == 0


@pytest.mark.parametrize("score", [-1, 101, 4.5])
def test_score_out_of_range_rejected(a, score):
    with a() as s:
        _, m = machine(s, uuid.uuid4().hex[:6])
        with pytest.raises(StoreInvalidInput):
            risk_scores.save(s, m.id, score=score, components={})


def test_plant_storeroom_ids_only_same_plant(a):
    tag = uuid.uuid4().hex[:6]
    with a() as s:
        p, m = machine(s, tag)
        other, _ = machine(s, tag + "x")
        r1 = storeroom.create(s, "Crib 1", plant_id=p.id)
        r2 = storeroom.create(s, "Crib 2", plant_id=p.id)
        storeroom.create(s, "Elsewhere", plant_id=other.id)
        assert risk_scores.plant_storeroom_ids(s, m.id) == sorted([r1.id, r2.id])


def test_resolve_parts_link_then_series_then_base(a, svc):
    with svc() as s:
        catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number="1756-IB16/B",
                                 status="end_of_life", source_url=SRC)
        base_only = catalog.ensure_part(s, "Rockwell Automation", "1756-OB16E")
        catalog.ensure_part(s, "Siemens", "1756-IF8/B")     # other vendor: never used
    with a() as s:
        _, m = machine(s, uuid.uuid4().hex[:6])
        ds = {d.device.name: d for d in devices.upsert_from_ingest(s, m.id, None, [
            dev("In", "1756-IB16"), dev("Out", "1756-OB16E", series="C"), dev("Analog", "1756-IF8"),
            dev("Nope", "9999-ZZ")])}
        parts = risk_scores.resolve_parts(s, list(ds.values()))
        lc = catalog.latest_lifecycle(s, sorted(set(parts.values()), key=str))
    assert parts[ds["Out"].id] == base_only
    assert ds["Analog"].id not in parts and ds["Nope"].id not in parts
    assert lc[parts[ds["In"].id]].status == "end_of_life"
