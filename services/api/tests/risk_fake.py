"""In-memory stand-ins for store.risk_scores, store.catalog.latest_lifecycle and
store.work_orders.history_for_devices, on top of v3_harness.FakeDB. Shared by route and e2e tests.
DB-backed behaviour is covered in packages/store/tests/test_risk_scores_db.py."""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import store
from parser import normalize_catalog_number
from store.risk_scores import EquipmentPart, KeyPartRow
from work_orders_fake import FakeWorkOrders

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@dataclass(frozen=True)
class FakeLifecycle:
    id: UUID
    catalog_part_id: UUID
    status: str
    source_url: str
    checked_on: date
    last_time_buy: date | None = None
    end_of_service: date | None = None


class FakeCatalog:
    """Shared catalog: parts keyed by (vendor, base, series); newest record per part wins."""

    def __init__(self):
        self.parts: dict[tuple[str, str, str | None], UUID] = {}
        self.categories: dict[UUID, str] = {}
        self.names: dict[UUID, tuple[str, str, str | None]] = {}
        self.records: list[FakeLifecycle] = []

    def part(self, vendor, catalog_number, category=None) -> UUID:
        """A catalog part by vendor + catalog number (normalized), created if missing."""
        base, series = normalize_catalog_number(catalog_number)
        pid = self.parts.setdefault((vendor.casefold(), base, series), uuid4())
        self.names[pid] = (vendor, base, series)
        if category and pid not in self.categories:
            self.categories[pid] = category
        return pid

    def equipment(self, vendor, model, status, source_url, checked_on=date(2026, 6, 1)) -> FakeLifecycle:
        """A whole machine model (category equipment) with a lifecycle record."""
        pid = self.part(vendor, model, "equipment")
        rec = FakeLifecycle(uuid4(), pid, status, source_url, checked_on)
        self.records.append(rec)
        return rec

    def record(self, vendor, base, series, status, source_url, checked_on=date(2026, 6, 1)) -> FakeLifecycle:
        part = self.parts.setdefault((vendor.casefold(), base, series), uuid4())
        self.names.setdefault(part, (vendor, base, series))
        rec = FakeLifecycle(uuid4(), part, status, source_url, checked_on)
        self.records.append(rec)
        return rec

    def latest_lifecycle(self, s, part_ids):
        out = {}
        for r in sorted(self.records, key=lambda r: (r.checked_on, str(r.id))):
            if r.catalog_part_id in set(part_ids):
                out[r.catalog_part_id] = r
        return out


class FakeRiskScores:
    def __init__(self, db, catalog: FakeCatalog):
        self.db, self.catalog = db, catalog
        self.rows: list[SimpleNamespace] = []
        self.tick = 0
        self.manual_parts: dict[str, list[UUID]] = {}   # machine id -> confirmed catalog part ids
        self.descriptions: dict[UUID, str | None] = {}
        self.work_orders = None                          # set by install_fake_risk

    def _machine(self, s, machine_id):
        return self.db.get(s, "machine", machine_id)   # StoreNotFound across tenants

    def save(self, s, machine_id, *, score, components):
        self._machine(s, machine_id)
        assert isinstance(score, int) and 0 <= score <= 100
        json.dumps(components)    # must be JSON-serializable, like the jsonb column
        self.tick += 1
        row = SimpleNamespace(id=uuid4(), tenant=s.tenant_id, machine_id=machine_id, score=score,
                              components=copy.deepcopy(components), computed_at=T0 + timedelta(minutes=self.tick))
        self.rows.append(row)
        return row

    def latest(self, s, machine_id):
        self._machine(s, machine_id)
        mine = [r for r in self.rows if r.tenant == s.tenant_id and str(r.machine_id) == str(machine_id)]
        return max(mine, key=lambda r: r.computed_at, default=None)

    def plant_storeroom_ids(self, s, machine_id):
        m = self._machine(s, machine_id)
        line = self.db.get(s, "line", m.line_id)
        return sorted((r.id for r in self.db.visible(s, "storeroom") if str(r.plant_id) == str(line.plant_id)),
                      key=str)

    def resolve_parts(self, s, devices):
        out = {}
        for d in devices:
            dv = d.device
            key = (dv.vendor.casefold(), dv.catalog_number, dv.series)
            hit = self.catalog.parts.get(key) or self.catalog.parts.get((key[0], key[1], None))
            if hit:
                out[d.id] = hit
        return out


    def equipment_part(self, s, oem, model):
        if not (oem or "").strip() or not (model or "").strip():
            return None
        base, series = normalize_catalog_number(model.strip())
        pid = self.catalog.parts.get((oem.strip().casefold(), base, series))
        if pid is None or self.catalog.categories.get(pid) != "equipment":
            return None
        vendor, b, ser = self.catalog.names[pid]
        return EquipmentPart(id=pid, manufacturer=vendor, model=b, series=ser)

    def confirm_manual_part(self, machine_id, vendor, catalog_number, description=None, category="consumable"):
        pid = self.catalog.part(vendor, catalog_number, category)
        self.manual_parts.setdefault(str(machine_id), [])
        if pid not in self.manual_parts[str(machine_id)]:
            self.manual_parts[str(machine_id)].append(pid)
        self.descriptions[pid] = description
        return pid

    def key_parts(self, s, machine_id):
        self._machine(s, machine_id)
        out = []
        for pid in self.manual_parts.get(str(machine_id), []):
            vendor, base, series = self.catalog.names[pid]
            out.append(KeyPartRow(catalog_part_id=pid, manufacturer=vendor, catalog_number=base, series=series,
                                  description=self.descriptions.get(pid)))
        return sorted(out, key=lambda k: (k.catalog_number, k.series or "", str(k.catalog_part_id)))

    def machine_history(self, s, machine_id):
        self._machine(s, machine_id)
        return [o for o in sorted(self.work_orders.orders, key=lambda o: (o.opened_at, str(o.id)))
                if o.tenant == s.tenant_id and str(o.machine_id) == str(machine_id)]


class FakeWorkOrdersWithHistory(FakeWorkOrders):
    def history_for_devices(self, s, device_ids):
        out = {d: [] for d in device_ids}
        for o in sorted(self.orders, key=lambda o: (o.opened_at, str(o.id))):
            if o.tenant == s.tenant_id and o.device_id in out:
                out[o.device_id].append(o)
        return out


def install_fake_risk(monkeypatch, db):
    """Patch store.catalog.latest_lifecycle, store.risk_scores and store.work_orders. Returns the fakes."""
    cat = FakeCatalog()
    risk = FakeRiskScores(db, cat)
    wo = FakeWorkOrdersWithHistory(db)
    risk.work_orders = wo
    monkeypatch.setattr(store.catalog, "latest_lifecycle", cat.latest_lifecycle)
    monkeypatch.setattr(store, "risk_scores", risk, raising=False)
    monkeypatch.setattr(store, "work_orders", wo, raising=False)
    return SimpleNamespace(catalog=cat, risk=risk, work_orders=wo)
