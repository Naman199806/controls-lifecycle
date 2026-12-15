"""Data you can trust (brief 214): is a signal telling the truth, before anyone reads a KPI?

    GET /lines/{line_id}/data-quality?hours=24    the line's data health: a trust label per KPI (trusted / check this
                                                  with the reason / not enough data), per machine, the signals with
                                                  problems and since when, minutes of KPI affected, and where to fix

Fixed rules (``rules.data_quality``): frozen tags, gaps, counter resets and rollovers, impossible values, Bad quality,
clock drift and duplicate stops. A KPI computed across a gap shows the gap; nothing is filled in. A frozen signal during
production raises ONE in-app notification to the Controls team (worker job ``scan_data_quality``).

Read-only toward plant systems; no LLM anywhere in this module.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["data-quality"])

DEFAULT_HOURS = 24
MAX_HOURS = 24 * 7
KpiName = Literal["availability", "performance", "quality", "oee"]


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


class GapOut(BaseModel):
    start: datetime
    end: datetime
    minutes: float


class TrustOut(BaseModel):
    status: Literal["trusted", "check", "not_enough_data"]
    label: str
    reasons: list[str] = Field(description="Why it says check this or not enough data, in plain words")
    gaps: list[GapOut] = Field(description="Gaps the KPI was computed across. They are shown, never filled in")
    minutes_affected: float = Field(description="Minutes of the window the problems cover, overlaps counted once")


class FindingOut(BaseModel):
    code: str
    title: str
    severity: Literal["problem", "note"]
    address: str
    machine_id: Optional[str]
    machine_name: Optional[str]
    role: str
    role_label: str
    since: datetime
    end: Optional[datetime] = Field(description="null while it is still going on")
    ongoing: bool
    minutes: float
    detail: str
    during_production: bool
    fix: Optional[Literal["connection", "mapping"]] = Field(description="Where to fix it")
    fix_link: Optional[str]


class SignalOut(BaseModel):
    address: str
    machine_id: str
    machine_name: Optional[str]
    role: str
    role_label: str
    samples: int
    last_seen: Optional[datetime]
    last_value: Optional[str]
    status: Literal["ok", "note", "problem"]
    findings: list[FindingOut]


class MachineTrustOut(BaseModel):
    machine_id: str
    machine_name: Optional[str]
    kpis: dict[str, TrustOut]


class DataQualityOut(BaseModel):
    line_id: UUID
    line_name: str
    window_start: datetime
    window_end: datetime
    hours: int
    monitored: bool = Field(description="false when the line has no live connection turned on")
    truncated: bool = Field(description="true when the window held more values than are read at once")
    kpis: dict[str, TrustOut] = Field(description="availability, performance, quality, oee for the whole line")
    machines: list[MachineTrustOut]
    signals: list[SignalOut]
    problems: list[FindingOut] = Field(description="Every finding, problems first, newest first")
    summary: str


def _store():
    from store import data_quality
    return data_quality


def _trust(t: Any) -> TrustOut:
    return TrustOut(status=t.status, label=t.label, reasons=list(t.reasons),
                    gaps=[GapOut(start=a, end=b, minutes=round((b - a).total_seconds() / 60, 1)) for a, b in t.gaps],
                    minutes_affected=t.minutes_affected)


def _fix_link(line_id: UUID, fix: Optional[str]) -> Optional[str]:
    if fix == "connection":
        return "/settings/integrations/connections"
    if fix == "mapping":
        return f"/lines/{line_id}/data"
    return None


def _finding(f: Any, now: datetime, line_id: UUID, names: dict[str, Optional[str]]) -> FindingOut:
    from rules import data_quality as dq

    return FindingOut(code=f.code, title=f.title, severity=f.severity, address=f.address,
                      machine_id=f.machine_id or None, machine_name=names.get(f.machine_id), role=f.role,
                      role_label=dq.ROLE_LABELS.get(f.role, ""), since=f.start, end=f.end, ongoing=f.ongoing,
                      minutes=f.minutes(now), detail=f.detail, during_production=f.producing, fix=f.fix,
                      fix_link=_fix_link(line_id, f.fix))


def build(inputs: Any, *, hours: int, now: datetime) -> DataQualityOut:
    """The page's answer from the store's inputs. Shared with tests; no database in here."""
    from rules import data_quality as dq

    start = now - timedelta(hours=hours)
    a = dq.assess_inputs(inputs, start=start, end=now, now=now)
    names = {str(m.machine_id): m.machine_name for m in inputs.signals}
    findings = [_finding(f, now, inputs.line_id, names) for f in a.findings]
    by_addr: dict[str, list[FindingOut]] = {}
    for f in findings:
        by_addr.setdefault(f.address, []).append(f)
    signals = []
    for q in a.signals:
        fs = by_addr.get(q.spec.address, [])
        status = "problem" if any(f.severity == "problem" for f in fs) else "note" if fs else "ok"
        last = None if q.last_value is None else (f"{q.last_value:g}" if isinstance(q.last_value, (int, float))
                                                  else str(q.last_value))
        signals.append(SignalOut(address=q.spec.address, machine_id=q.spec.machine_id, machine_name=q.spec.machine_name,
                                 role=q.spec.role, role_label=dq.ROLE_LABELS.get(q.spec.role, q.spec.role),
                                 samples=q.samples, last_seen=q.last_ts, last_value=last, status=status, findings=fs))
    problems = sorted(findings, key=lambda f: (f.severity != "problem", -f.since.timestamp()))
    n = sum(1 for s in signals if s.status == "problem")
    monitored = bool(inputs.connection_ids)
    if not monitored:
        summary = "No live connection is turned on for this line, so there is no data to check yet."
    elif n:
        summary = f"{n} of {len(signals)} signals have a problem. KPIs that use them say check this."
    else:
        summary = f"All {len(signals)} signals look clean for the last {hours} h."
    machines = [MachineTrustOut(machine_id=mid, machine_name=names.get(mid), kpis={k: _trust(t) for k, t in ks.items()})
                for mid, ks in sorted(a.machine_kpis.items(), key=lambda x: names.get(x[0]) or "")]
    return DataQualityOut(line_id=inputs.line_id, line_name=inputs.line_name, window_start=start, window_end=now,
                          hours=hours, monitored=monitored, truncated=inputs.truncated,
                          kpis={k: _trust(t) for k, t in a.kpis.items()}, machines=machines, signals=signals,
                          problems=problems, summary=summary)


def _read(principal: Any, line_id: UUID, hours: int) -> DataQualityOut:
    now = _now()
    with tenant_db(principal) as s:
        inputs = _store().line_inputs(s, line_id, now - timedelta(hours=hours), now + timedelta(minutes=10))
    return build(inputs, hours=hours, now=now)


@router.get("/lines/{line_id}/data-quality", response_model=DataQualityOut)
async def line_data_quality(line_id: UUID, hours: int = Query(default=DEFAULT_HOURS, ge=1, le=MAX_HOURS),
                            principal=Depends(require("plant:read"))) -> DataQualityOut:
    """Trust label per KPI, the signals with problems (since when, minutes affected), and where to fix each."""
    return await run_in_threadpool(_read, principal, line_id, hours)


__all__ = ["router"]
