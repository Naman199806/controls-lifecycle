"""In-memory stand-in for store.availability on top of v3_harness.FakeDB (per-tenant rows).

Builds the real ShelfRow / InstalledRow / LifecycleFact rows from the fake storerooms, devices and an
optional alerts_fake catalog, then runs the real ``assemble``: the same counting rule as the database
version. The SQL and RLS are covered by packages/store/tests/test_availability_db.py.
"""
from __future__ import annotations

import store
import store.availability as real


class FakeAvailability:
    PartStock = real.PartStock
    MAX_PARTS = real.MAX_PARTS
    request_keys = staticmethod(real.request_keys)
    assemble = staticmethod(real.assemble)

    def __init__(self, db, alerts=None):
        self.db = db
        self.alerts = alerts          # alerts_fake.FakeAlerts: its confirm_lifecycle() plays the catalog
        self.calls = 0

    def _plant_name(self, s, plant_id):
        if plant_id is None:
            return None
        return self.db.get(s, "plant", plant_id).name

    def for_catalog_numbers(self, s, catalog_numbers):
        self.calls += 1
        keys = real.request_keys(catalog_numbers)
        shelf = []
        for r in self.db.visible(s, "storeroom_item"):
            room = self.db.get(s, "storeroom", r.storeroom_id)
            it = r.item
            shelf.append(real.ShelfRow(
                storeroom_id=room.id, storeroom_name=room.name, plant_id=room.plant_id,
                plant_name=self._plant_name(s, room.plant_id), bin=it.bin_location,
                raw_catalog_number=it.raw_catalog_number, manufacturer=it.manufacturer,
                quantity=int(it.qty_on_hand or 0), min_qty=it.min_qty))
        installed = []
        for r in self.db.visible(s, "device"):
            m = self.db.get(s, "machine", r.machine_id)
            ln = self.db.get(s, "line", m.line_id)
            d = r.device
            installed.append(real.InstalledRow(
                device_id=r.id, device_name=d.name, machine_id=m.id, machine_name=m.name, plant_id=ln.plant_id,
                plant_name=self._plant_name(s, ln.plant_id), raw_catalog_number=d.raw_catalog_number,
                vendor=d.vendor))
        lifecycle = {}
        for (vendor, base, series), (status, url, checked) in (getattr(self.alerts, "catalog", None) or {}).items():
            lifecycle[(base, series)] = real.LifecycleFact(
                catalog_number=base, series=series, manufacturer=vendor, status=status, source_url=url,
                checked_on=checked, last_time_buy=None)
        return real.assemble(keys, shelf, installed, lifecycle)


def install_fake_availability(monkeypatch, db, alerts=None) -> FakeAvailability:
    fake = FakeAvailability(db, alerts)
    monkeypatch.setattr(store, "availability", fake, raising=False)
    return fake
