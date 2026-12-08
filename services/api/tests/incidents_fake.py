"""Local stand-in for brief 88's ``store.incidents``, coded against the shared data contract in
tasks/88-incident-timeline.md (incident, incident_event, incident_action; get, list_events, list_actions,
list_similar, search_resolved). Brief 89 reads incidents only through these functions. When 88 lands,
the route tests keep using this fake and the real module is covered by 88's own DB tests.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

import store


@dataclass(frozen=True)
class Incident:
    id: UUID
    tenant_id: str
    machine_id: Optional[UUID]
    line_id: Optional[UUID]
    title: str
    status: str
    severity: int
    fault_code: Optional[str]
    started_at: datetime
    resolved_at: Optional[datetime]
    closed_at: Optional[datetime]
    downtime_event_id: Optional[UUID]
    opened_by: Optional[UUID]
    owner_id: Optional[UUID]
    summary: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class IncidentEvent:
    id: UUID
    incident_id: UUID
    ts: datetime
    author_id: Optional[UUID]
    kind: str
    text: str
    result: Optional[str] = None
    data: dict[str, Any] = field(default_factory=dict)
    corrects: Optional[UUID] = None
    created_at: Optional[datetime] = None


@dataclass(frozen=True)
class IncidentAction:
    id: UUID
    incident_id: UUID
    kind: str
    title: str
    owner_id: Optional[UUID]
    due_on: Optional[date]
    status: str
    source_event_id: Optional[UUID]
    created_at: datetime
    done_at: Optional[datetime] = None


class FakeIncidents:
    def __init__(self):
        self.incidents: dict[UUID, Incident] = {}
        self.events: dict[UUID, list[IncidentEvent]] = {}
        self.actions: dict[UUID, list[IncidentAction]] = {}

    # -- test helpers (not part of the contract) --
    def add(self, s, *, machine_id=None, line_id=None, title="Incident", status="resolved", severity=2,
            fault_code=None, started_at=None, resolved_at=None, summary=None) -> Incident:
        now = datetime.now(timezone.utc)
        inc = Incident(id=uuid4(), tenant_id=str(s.tenant_id), machine_id=machine_id, line_id=line_id, title=title,
                       status=status, severity=severity, fault_code=fault_code, started_at=started_at or now,
                       resolved_at=resolved_at, closed_at=None, downtime_event_id=None, opened_by=UUID(str(s.user_id)),
                       owner_id=UUID(str(s.user_id)), summary=summary, created_at=now)
        self.incidents[inc.id] = inc
        return inc

    def log(self, inc, kind, text, *, ts, result=None, data=None, corrects=None) -> IncidentEvent:
        ev = IncidentEvent(id=uuid4(), incident_id=inc.id, ts=ts, author_id=inc.opened_by, kind=kind, text=text,
                           result=result, data=data or {}, corrects=corrects, created_at=ts)
        self.events.setdefault(inc.id, []).append(ev)
        return ev

    def act(self, inc, kind, title, *, status="open", due_on=None, source_event_id=None) -> IncidentAction:
        a = IncidentAction(id=uuid4(), incident_id=inc.id, kind=kind, title=title, owner_id=inc.owner_id,
                           due_on=due_on, status=status, source_event_id=source_event_id,
                           created_at=datetime.now(timezone.utc))
        self.actions.setdefault(inc.id, []).append(a)
        return a

    # -- the contract --
    def get(self, s, incident_id):
        inc = self.incidents.get(UUID(str(incident_id)))
        if inc is None or str(inc.tenant_id) != str(s.tenant_id):
            raise store.StoreNotFound(f"incident {incident_id} not found")
        return inc

    def list_events(self, s, incident_id):
        self.get(s, incident_id)
        return sorted(self.events.get(UUID(str(incident_id)), []), key=lambda e: e.ts)

    def list_actions(self, s, incident_id):
        self.get(s, incident_id)
        return list(self.actions.get(UUID(str(incident_id)), []))

    def list_similar(self, s, machine_id, fault_code, text, limit=10):
        code = (fault_code or "").strip().casefold()
        out = [i for i in self.incidents.values() if str(i.tenant_id) == str(s.tenant_id) and i.machine_id == machine_id
               and code and (i.fault_code or "").strip().casefold() == code]
        return sorted(out, key=lambda i: i.started_at, reverse=True)[:limit]

    def search_resolved(self, s, query, limit=10):
        q = (query or "").casefold()
        return [i for i in self.incidents.values() if str(i.tenant_id) == str(s.tenant_id)
                and i.status in ("resolved", "closed") and q in i.title.casefold()][:limit]
