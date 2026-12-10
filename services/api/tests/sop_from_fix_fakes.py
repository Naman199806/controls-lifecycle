"""In-memory stand-ins for what brief 158 reads (shared by its route and e2e tests): incidents with
``list_incidents``, imported work orders, LOTO templates and confirmed fault-code rows with their manual page.
Synthetic data only. The real repositories are covered by their own DB tests."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Optional
from uuid import UUID, uuid4

import store
from incidents_fake import FakeIncidents


class FixIncidents(FakeIncidents):
    """FakeIncidents plus brief 88's ``list_incidents`` (newest first, offset cursor)."""

    def list_incidents(self, s, *, status=None, machine_id=None, line_id=None, cursor=None, limit=None):
        wanted = [status] if isinstance(status, str) else list(status or [])
        got = [i for i in self.incidents.values() if str(i.tenant_id) == str(s.tenant_id)
               and (not wanted or i.status in wanted)
               and (machine_id is None or str(i.machine_id) == str(machine_id))
               and (line_id is None or str(i.line_id) == str(line_id))]
        got.sort(key=lambda i: i.started_at, reverse=True)
        n = limit or 50
        start = int(cursor) if cursor else 0
        return store.Page(items=got[start:start + n], next_cursor=str(start + n) if start + n < len(got) else None)


@dataclass(frozen=True)
class WorkOrder:
    id: UUID
    tenant: str
    machine_id: UUID
    external_id: str
    opened_at: datetime
    closed_at: Optional[datetime]
    description: Optional[str]
    failure_code: Optional[str]
    raw_part_ref: Optional[str]
    part_ref: Optional[str]
    downtime_minutes: Optional[int]
    type: str = "corrective"
    source_format: Optional[str] = "generic_csv"

    @property
    def is_failure(self) -> bool:
        return self.type == "corrective" or (bool(self.failure_code) and self.type != "preventive")


class FakeWorkOrders:
    def __init__(self):
        self.rows: list[WorkOrder] = []

    def add(self, s, machine_id, *, closed_at, failure_code, part=None, description="", minutes=None,
            type_="corrective", source_format="generic_csv") -> WorkOrder:
        w = WorkOrder(id=uuid4(), tenant=str(s.tenant_id), machine_id=machine_id, external_id=f"WO-{len(self.rows) + 1}",
                      opened_at=closed_at - timedelta(hours=1), closed_at=closed_at, description=description,
                      failure_code=failure_code, raw_part_ref=part, part_ref=part, downtime_minutes=minutes,
                      type=type_, source_format=source_format)
        self.rows.append(w)
        return w

    def list_by_machine(self, s, machine_id, cursor=None, limit=None):
        got = sorted((w for w in self.rows if w.tenant == str(s.tenant_id) and str(w.machine_id) == str(machine_id)),
                     key=lambda w: w.opened_at, reverse=True)
        n = limit or 50
        start = int(cursor) if cursor else 0
        return store.Page(items=got[start:start + n], next_cursor=str(start + n) if start + n < len(got) else None)


class FakeAudit:
    """store.audit.get_template only."""

    def __init__(self):
        self.templates: dict[str, SimpleNamespace] = {}

    def put(self, machine_id, sources):
        t = SimpleNamespace(id=uuid4(), machine_id=machine_id, note=None, updated_by=None,
                            updated_at=datetime.now(timezone.utc),
                            energy_sources=tuple(SimpleNamespace(kind=k, label=label, isolation_point=p, method="")
                                                 for k, label, p in sources))
        self.templates[str(machine_id)] = t
        return t

    def get_template(self, s, machine_id):
        return self.templates.get(str(machine_id))


class FakeFaultCodePages:
    """store.fault_codes.list_for_machine with ids, documents and pages (a fix cites one by ``fault_code_id``)."""

    def __init__(self):
        self.by_machine: dict[str, list] = {}

    def add(self, machine_id, code, *, page, filename="manual.pdf"):
        r = SimpleNamespace(id=uuid4(), code=code, meaning="", source_document_id=uuid4(), page=page,
                            document_filename=filename)
        self.by_machine.setdefault(str(machine_id), []).append(r)
        return r

    def list_for_machine(self, s, machine_id, limit=500):
        return list(self.by_machine.get(str(machine_id), []))[:limit]
