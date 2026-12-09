"""Line readiness (brief 126): how well Racklore knows one line, and the short list that makes it better.

GET /lines/{id}/readiness   score 0-100 with weighted parts, the top 10 fixes ranked by answers unlocked, and
                            "what I can answer today / can't yet" per machine

Read-only. Counts come from ``store.readiness``; the score, ranking and wording from ``rules.readiness``
(deterministic). No LLM, nothing is written anywhere, and nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from rules import readiness as rd

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["readiness"])


class ReadinessPartOut(BaseModel):
    key: str
    label: str
    weight: int = Field(description="Points this part is worth out of 100")
    have: int
    total: int
    points: float = Field(description="Points earned: weight x have/total")


class ReadinessFixOut(BaseModel):
    rank: int
    kind: str
    text: str
    unlocks: int = Field(description="Answers this fix makes possible")
    points: float = Field(description="Score it would add")
    machine_id: Optional[UUID] = None
    machine_name: Optional[str] = None
    href: str = Field(description="Where in the app to do it")


class ReadinessCapabilityOut(BaseModel):
    text: str
    fix_kind: Optional[str] = None


class ReadinessMachineOut(BaseModel):
    machine_id: UUID
    name: str
    can: list[ReadinessCapabilityOut]
    cannot: list[ReadinessCapabilityOut]


class ReadinessOut(BaseModel):
    line_id: UUID
    line_name: str
    score: int = Field(ge=0, le=100)
    parts: list[ReadinessPartOut]
    fixes: list[ReadinessFixOut] = Field(description="Top 10, ranked by answers unlocked")
    fixes_total: int
    machines: list[ReadinessMachineOut]


def _href(line_id: UUID, kind: str, machine_id: Optional[UUID]) -> str:
    m = f"/machines/{machine_id}" if machine_id else f"/lines/{line_id}"
    return {
        "upload_manual": f"{m}/manuals" if machine_id else f"/lines/{line_id}",
        "load_plc": m, "match_parts": m, "add_spare_stock": m, "add_guide": f"/lines/{line_id}/hub",
        "connect_kpi": f"/lines/{line_id}/kpis", "set_stewards": f"/lines/{line_id}/hub/stewards",
        "import_fault_history": f"/lines/{line_id}/kpis", "add_machines": f"/lines/{line_id}",
    }.get(kind, m)


def to_facts(c) -> rd.LineFacts:
    """Store counts -> rules facts (ids become strings, the rules module never sees UUID types)."""
    return rd.LineFacts(
        line_id=str(c.line_id), line_name=c.line_name, kpi_feed=c.kpi_feed, steward_owner=c.steward_owner,
        steward_backup=c.steward_backup, fault_months=c.fault_months,
        machines=[rd.MachineFacts(str(m.machine_id), m.name, m.has_manual, m.has_plc, m.parts_total,
                                  m.parts_matched, m.parts_stocked, m.fault_events, m.fault_months, m.has_guide)
                  for m in c.machines])


def readiness_out(line_id: UUID, r: rd.ReadinessResult) -> ReadinessOut:
    def mid(x: Optional[str]) -> Optional[UUID]:
        return UUID(x) if x else None

    return ReadinessOut(
        line_id=line_id, line_name=r.line_name, score=r.score, fixes_total=r.fixes_total,
        parts=[ReadinessPartOut(key=p.key, label=p.label, weight=p.weight, have=p.have, total=p.total,
                                points=round(p.points, 1)) for p in r.parts],
        fixes=[ReadinessFixOut(rank=f.rank, kind=f.kind, text=f.text, unlocks=f.unlocks, points=f.points,
                               machine_id=mid(f.machine_id), machine_name=f.machine_name,
                               href=_href(line_id, f.kind, mid(f.machine_id))) for f in r.fixes],
        machines=[ReadinessMachineOut(
            machine_id=UUID(m.machine_id), name=m.name,
            can=[ReadinessCapabilityOut(text=c.text) for c in m.can],
            cannot=[ReadinessCapabilityOut(text=c.text, fix_kind=c.fix_kind) for c in m.cannot])
            for m in r.machines])


@router.get("/lines/{line_id}/readiness", response_model=ReadinessOut, operation_id="line_readiness")
def line_readiness(line_id: UUID, principal=Depends(require("plant:read"))) -> ReadinessOut:
    from store import readiness as store_readiness
    with tenant_db(principal) as s:
        counts = store_readiness.line_facts(s, line_id)
    return readiness_out(line_id, rd.score_line(to_facts(counts)))
