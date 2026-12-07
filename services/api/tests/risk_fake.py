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
        self.records: list[FakeLifecycle] = []

    def record(self, vendor, base, series, status, source_url, checked_on=date(2026, 6, 1)) -> FakeLifecycle:
        part = self.parts.setdefault((vendor.casefold(), base, series), uuid4())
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
    monkeypatch.setattr(store.catalog, "latest_lifecycle", cat.latest_lifecycle)
    monkeypatch.setattr(store, "risk_scores", risk, raising=False)
    monkeypatch.setattr(store, "work_orders", wo, raising=False)
    return SimpleNamespace(catalog=cat, risk=risk, work_orders=wo)
