"""In-memory stand-in for store.work_orders (uses the real parser matcher). Shared by route and e2e tests."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID, uuid4

import store
from parser.workorders import DeviceCandidate, MachineCandidate, WorkOrderMatcher


@dataclass(frozen=True)
class FakeWO:
    id: UUID
    tenant: str
    external_id: str
    opened_at: datetime
    closed_at: datetime | None
    asset_ref: str | None
    part_ref: str | None
    raw_part_ref: str | None
    description: str | None
    failure_code: str | None
    downtime_minutes: int | None
    type: str
    machine_id: UUID | None
    device_id: UUID | None
    match_status: str
    match_method: str | None
    match_reason: str | None
    source_file: str
    source_format: str
    source_row: int
    import_id: UUID

    @property
    def is_failure(self):
        return self.type == "corrective" or (bool(self.failure_code) and self.type != "preventive")


@dataclass(frozen=True)
class FakeImport:
    id: UUID
    tenant: str
    filename: str
    format: str
    total_rows: int
    imported_rows: int
    rejected_rows: int
    matched_rows: int
    rejected: list
    created_at: datetime | None = None


class FakeWorkOrders:
    def __init__(self, db):
        self.db = db
        self.orders: list[FakeWO] = []
        self.imports: list[FakeImport] = []

    def save_import(self, s, filename, result, *, document_id=None, threshold=None):
        machines = [MachineCandidate(str(r.id), r.name) for r in self.db.visible(s, "machine")]
        devices = [DeviceCandidate(str(r.id), str(r.machine_id), r.device.name, r.device.catalog_number,
                                   r.device.series) for r in self.db.visible(s, "device")]
        matcher = WorkOrderMatcher(machines, devices)
        imp_id, matched = uuid4(), 0
        for o in result.orders:
            m = matcher.match(o)
            matched += m.matched
            self.orders.append(FakeWO(
                id=uuid4(), tenant=s.tenant_id, external_id=o.external_id, opened_at=o.opened_at,
                closed_at=o.closed_at, asset_ref=o.asset_ref, part_ref=o.part_ref, raw_part_ref=o.raw_part_ref,
                description=o.description, failure_code=o.failure_code, downtime_minutes=o.downtime_minutes,
                type=o.type, machine_id=UUID(m.machine_id) if m.machine_id else None,
                device_id=UUID(m.device_id) if m.device_id else None,
                match_status="matched" if m.matched else "unmatched", match_method=m.machine_method,
                match_reason=m.reason, source_file=filename, source_format=result.format,
                source_row=o.source_row, import_id=imp_id))
        imp = FakeImport(imp_id, s.tenant_id, filename, result.format, result.total_rows, len(result.orders),
                         len(result.rejected), matched,
                         [{"row": r.row_number, "reason": r.reason} for r in result.rejected])
        self.imports.append(imp)
        return imp

    def _mine(self, s):
        return [o for o in self.orders if o.tenant == s.tenant_id]

    def get_import(self, s, import_id):
        for i in self.imports:
            if i.tenant == s.tenant_id and i.id == import_id:
                return i
        raise store.StoreNotFound("work order import not found")

    def list_by_machine(self, s, machine_id, cursor=None, limit=None):
        self.db.get(s, "machine", machine_id)
        return self.db.page([o for o in self._mine(s) if o.machine_id == machine_id], cursor, limit)

    def list_by_device(self, s, device_id, cursor=None, limit=None):
        self.db.get(s, "device", device_id)
        return self.db.page([o for o in self._mine(s) if o.device_id == device_id], cursor, limit)

    def list_unmatched(self, s, cursor=None, limit=None):
        return self.db.page([o for o in self._mine(s) if o.match_status == "unmatched"], cursor, limit)

    def set_match(self, s, work_order_id, *, machine_id=None, device_id=None):
        for i, o in enumerate(self.orders):
            if o.tenant == s.tenant_id and o.id == work_order_id:
                if machine_id is not None:
                    self.db.get(s, "machine", machine_id)
                self.orders[i] = replace(o, machine_id=machine_id, device_id=device_id, match_status="manual",
                                         match_method="manual", match_reason="matched by a person")
                return self.orders[i]
        raise store.StoreNotFound("work order not found")
