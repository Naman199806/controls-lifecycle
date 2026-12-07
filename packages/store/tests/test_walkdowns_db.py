"""Walkdown repository against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from parser import Device
from store import StoreInvalidTransition, StoreNotFound, devices, lines, machines, plants
from store.errors import StoreInvalidInput
from store import walkdowns
from store.walkdowns import ObservationIn

NOW = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)


def dev(name, cat="1756-IB16", parent=None):
    return Device(name=name, catalog_number=cat, series="B", raw_catalog_number=f"{cat}/B",
                  vendor="Rockwell Automation", firmware=None, parent=parent, slot=1, address=None,
                  keying=None)


def machine_with_devices(s, n=2):
    p = plants.create(s, "Walk plant")
    ln = lines.create(s, p.id, "Line")
    m = machines.create(s, ln.id, "Servo press")
    ds = devices.upsert_from_ingest(s, m.id, None, [dev(f"D{i}", parent="Rack1") for i in range(n)])
    return m, ds


def o(kind, **kw):
    return ObservationIn(id=kw.pop("id", None) or uuid.uuid4(), kind=kind, observed_at=NOW, **kw)


def test_start_record_finish_and_list(a):
    with a() as s:
        m, ds = machine_with_devices(s)
        w = walkdowns.start(s, m.id)
        assert w.status == "open" and w.machine_id == m.id and w.started_by == s.user_id
        assert w.id.version == 7
        batch = [o("confirm", device_id=ds[0].id),
                 o("wrong_part", device_id=ds[1].id, seen_catalog_number="1756-ib16d/a"),
                 o("add_device", seen_catalog_number="25B-D010N104", device_name="Drive 3", cabinet="MCC-1"),
                 o("spares", device_id=ds[0].id, spares_on_shelf=3)]
        r = walkdowns.record(s, w.id, batch)
        assert set(r.accepted) == {x.id for x in batch} and r.duplicates == []
        got = walkdowns.list_observations(s, w.id).items
        assert len(got) == 4
        wrong = next(x for x in got if x.kind == "wrong_part")
        assert wrong.seen_catalog_number == "1756-ib16d/a"
        assert wrong.seen_catalog_base == "1756-IB16D" and wrong.seen_series == "A"
        assert wrong.observed_by == s.user_id and wrong.walkdown_id == w.id
        assert walkdowns.get(s, w.id).observation_count == 4
        done = walkdowns.finish(s, w.id)
        assert done.status == "finished" and done.finished_at is not None
        assert walkdowns.finish(s, w.id).finished_at == done.finished_at  # idempotent
        listed = walkdowns.list(s, machine_id=m.id).items
        assert [x.id for x in listed] == [w.id]


def test_observations_never_touch_plc_data(a):
    with a() as s:
        m, ds = machine_with_devices(s, 1)
        w = walkdowns.start(s, m.id)
        walkdowns.record(s, w.id, [o("wrong_part", device_id=ds[0].id, seen_catalog_number="1756-OB16")])
        walkdowns.record(s, w.id, [o("missing", device_id=ds[0].id)])
        d = devices.get(s, ds[0].id)
        assert d.device.raw_catalog_number == "1756-IB16/B"
        assert d.source == "manual"


def test_retry_is_idempotent(a):
    with a() as s:
        m, ds = machine_with_devices(s, 1)
        w = walkdowns.start(s, m.id)
        same = o("confirm", device_id=ds[0].id)
        walkdowns.record(s, w.id, [same])
        r = walkdowns.record(s, w.id, [same, same])
        assert r.accepted == [] and r.duplicates == [same.id]
        assert len(walkdowns.list_observations(s, w.id).items) == 1
        # Retrying start with a client id returns the same walkdown.
        wid = walkdowns.uuid7()
        assert walkdowns.start(s, m.id, walkdown_id=wid).id == wid
        assert walkdowns.start(s, m.id, walkdown_id=wid).id == wid
        assert len(walkdowns.list(s, machine_id=m.id).items) == 2


def test_finished_walkdown_rejects_new_but_accepts_retries(a):
    with a() as s:
        m, ds = machine_with_devices(s, 1)
        w = walkdowns.start(s, m.id)
        first = o("confirm", device_id=ds[0].id)
        walkdowns.record(s, w.id, [first])
        walkdowns.finish(s, w.id)
        assert walkdowns.record(s, w.id, [first]).duplicates == [first.id]
        with pytest.raises(StoreInvalidTransition):
            walkdowns.record(s, w.id, [o("missing", device_id=ds[0].id)])


def test_device_must_belong_to_walkdown_machine(a):
    with a() as s:
        m, ds = machine_with_devices(s, 1)
        m2, ds2 = machine_with_devices(s, 1)
        w = walkdowns.start(s, m.id)
        with pytest.raises(StoreInvalidInput):
            walkdowns.record(s, w.id, [o("confirm", device_id=ds2[0].id)])
        with pytest.raises(StoreInvalidInput):
            walkdowns.start(s, m2.id, walkdown_id=w.id)


def test_latest_for_device(a):
    with a() as s:
        m, ds = machine_with_devices(s, 1)
        w = walkdowns.start(s, m.id)
        walkdowns.record(s, w.id, [o("wrong_part", device_id=ds[0].id, seen_catalog_number="1756-OB16")])
        got = walkdowns.latest_for_device(s, ds[0].id)
        assert [x.kind for x in got] == ["wrong_part"]


def test_tenant_isolation(a, b):
    with a() as s:
        m, ds = machine_with_devices(s, 1)
        w = walkdowns.start(s, m.id)
        x = o("confirm", device_id=ds[0].id)
        walkdowns.record(s, w.id, [x])
    with b() as s:
        with pytest.raises(StoreNotFound):
            walkdowns.get(s, w.id)
        with pytest.raises(StoreNotFound):
            walkdowns.start(s, m.id)
        with pytest.raises(StoreNotFound):
            walkdowns.record(s, w.id, [o("missing", device_id=ds[0].id)])
        with pytest.raises(StoreNotFound):
            walkdowns.finish(s, w.id)
        assert walkdowns.list(s, machine_id=m.id).items == []
        assert walkdowns.latest_for_device(s, ds[0].id) == []
        n = s.conn.execute(text("select count(*) from walkdown_observation")).scalar_one()
        assert n == 0


def test_pagination(a):
    with a() as s:
        m, _ = machine_with_devices(s, 0)
        ids = [walkdowns.start(s, m.id).id for _ in range(3)]
        p1 = walkdowns.list(s, machine_id=m.id, limit=2)
        p2 = walkdowns.list(s, machine_id=m.id, limit=2, cursor=p1.next_cursor)
        assert [x.id for x in p1.items + p2.items] == sorted(ids) and p2.next_cursor is None
