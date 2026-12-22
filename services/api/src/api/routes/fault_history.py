"""Fault knowledge that compounds (brief 242): "last time this happened, here is what fixed it".

GET  /fault-history/last-time                 up to 3 past fixes for a ticket, a machine, or a fault code / alarm text, each with why it matched
POST /fault-history/explain                   the same fixes in plain words, citing each one (AI explains only; it never ranks or judges a part)
GET  /tickets/{ticket_id}/fault-fix           the three close-with-fix fields, prefilled from the ticket
PUT  /tickets/{ticket_id}/fault-fix           save cause, what fixed it and parts of a ticket closed as fixed
POST /tickets/{ticket_id}/fault-fix/skip      skip the question (counted)
GET  /plants/{plant_id}/fault-fix-stats       how many closed tickets carry a fix, were skipped, or were not asked
GET  /lines/{line_id}/repeat-faults           faults that came back within 30 days of their fix, and whether the last fix held

Matching and the repeat rule are fixed rules in ``rules.fault_match``; no model is involved in either. Read-only toward
PLCs, MES and CMMS.
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules.fault_match import (
    LOOKBACK_DAYS, MAX_PANEL, METHOD_VERSION, REPEAT_DAYS, FixRecord, Match, Occurrence, Subject, match_fixes, repeat_faults,
)

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["fault-history"])
log = logging.getLogger("api.fault_history")


class SubjectIn(BaseModel):
    ticket_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    fault_code: Optional[str] = Field(default=None, max_length=80)
    alarm_text: Optional[str] = Field(default=None, max_length=200)


class FixOut(BaseModel):
    id: UUID
    ticket_id: UUID
    ticket_number: int
    title: str
    rule: Literal["machine_code", "model_code", "alarm_text"]
    why: str
    cause: str
    fix_text: str
    parts: list[str]
    minutes: Optional[int]
    fixed_by: str
    fixed_at: datetime
    href: str = Field(description="The original ticket")


class LastTimeOut(BaseModel):
    fault_code: Optional[str]
    alarm_text: Optional[str]
    method: str = METHOD_VERSION
    items: list[FixOut] = Field(max_length=MAX_PANEL)


class ExplainLineOut(BaseModel):
    text: str
    cites: list[UUID] = Field(description="Fix ids from the list the panel shows")


class ExplainOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_fixes"]
    message: Optional[str]
    label: str
    lines: list[ExplainLineOut]


class FaultFixIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    cause: str = Field(default="", max_length=300)
    fix_text: str = Field(default="", max_length=1000)
    parts: list[str] = Field(default_factory=list, max_length=12)
    minutes: Optional[int] = Field(default=None, ge=0, le=100000)


class SkipIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)


class FaultFixOut(BaseModel):
    ticket_id: UUID
    answered: Optional[Literal["fixed", "skipped"]]
    cause: str
    fix_text: str
    parts: list[str]
    minutes: Optional[int]


class StatsOut(BaseModel):
    days: int
    closed: int
    written: int
    skipped: int
    not_asked: int


class RepeatItemOut(BaseModel):
    machine_id: Optional[UUID]
    machine: Optional[str]
    fault_code: Optional[str]
    alarm_text: Optional[str]
    times: int
    recurrences: int
    days_between: list[float]
    last_fix: Literal["held", "watching", "unfixed"]
    last_occurred_at: datetime
    tickets: list[dict[str, Any]]


class RepeatOut(BaseModel):
    window_days: int = REPEAT_DAYS
    lookback_days: int
    method: str = METHOD_VERSION
    repeat_faults: int = Field(description="How many faults came back (the count 224's repeat-faults KPI reads)")
    recurrences: int
    items: list[RepeatItemOut]


def _repo():
    from store import fault_history

    return fault_history


@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    if principal.user_id is None:
        raise HTTPException(403, "This is for signed-in people.")
    with tenant_db(principal) as s:
        yield s


def _s(v: Any) -> Optional[str]:
    return str(v) if v is not None else None


def _resolve(s: Any, body: SubjectIn) -> Subject:
    """The ticket or machine gives the subject; a fault code or alarm text given by the caller wins."""
    repo = _repo()
    base: dict[str, Any] = {"ticket_id": None, "machine_id": None, "model": None, "fault_code": None, "alarm_text": None}
    if body.ticket_id:
        base = repo.subject_for_ticket(s, body.ticket_id)
    elif body.machine_id and not (body.fault_code or body.alarm_text):
        base = repo.subject_for_machine(s, body.machine_id)
    elif body.machine_id:
        base = {**repo.subject_for_machine(s, body.machine_id), "fault_code": None, "alarm_text": None, "ticket_id": None}
    if body.fault_code or body.alarm_text:
        base = {**base, "fault_code": body.fault_code or None, "alarm_text": body.alarm_text or None}
    return Subject(machine_id=_s(base["machine_id"]), model=base["model"], fault_code=base["fault_code"], alarm_text=base["alarm_text"],
                   ticket_id=_s(base["ticket_id"]))


def _find(s: Any, subject: Subject) -> list[tuple[Match, dict[str, Any]]]:
    cands = _repo().candidates(s, fault_code=subject.fault_code, alarm_text=subject.alarm_text)
    by_id = {str(c["id"]): c for c in cands}
    fixes = [FixRecord(id=str(c["id"]), ticket_id=str(c["ticket_id"]), machine_id=_s(c["machine_id"]), model=c["model"], fault_code=c["fault_code"],
                       alarm_text=c["alarm_text"], cause=c["cause"], fix_text=c["fix_text"], parts=tuple(c["parts"]), minutes=c["minutes"],
                       fixed_by=c["fixed_by_name"], fixed_at=c["fixed_at"], href=f"/tickets/{c['ticket_id']}") for c in cands]
    return [(m, by_id[m.fix.id]) for m in match_fixes(subject, fixes)]


def _fix_out(m: Match, row: dict[str, Any]) -> FixOut:
    f = m.fix
    return FixOut(id=UUID(f.id), ticket_id=UUID(f.ticket_id), ticket_number=row["number"], title=row["title"], rule=m.rule, why=m.why,
                  cause=f.cause, fix_text=f.fix_text, parts=list(f.parts), minutes=f.minutes, fixed_by=f.fixed_by, fixed_at=f.fixed_at, href=f.href)


def _subject_in(ticket_id: Optional[UUID], machine_id: Optional[UUID], fault_code: Optional[str], alarm_text: Optional[str]) -> SubjectIn:
    return SubjectIn(ticket_id=ticket_id, machine_id=machine_id, fault_code=fault_code, alarm_text=alarm_text)


@router.get("/fault-history/last-time", response_model=LastTimeOut)
def last_time(ticket_id: Optional[UUID] = None, machine_id: Optional[UUID] = None, fault_code: Optional[str] = Query(default=None, max_length=80),
              alarm_text: Optional[str] = Query(default=None, max_length=200), principal=Depends(require("plant:read"))) -> LastTimeOut:
    with _db(principal, "plant:read") as s:
        subject = _resolve(s, _subject_in(ticket_id, machine_id, fault_code, alarm_text))
        found = _find(s, subject)
    return LastTimeOut(fault_code=subject.fault_code, alarm_text=subject.alarm_text, items=[_fix_out(m, row) for m, row in found])


def get_fault_history_llm():
    """The provider, or None when none is configured (the panel still shows the fixes)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.fault_history_summary import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model, input_tokens=usage.input_tokens,
                                      output_tokens=usage.output_tokens, latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


@router.post("/fault-history/explain", response_model=ExplainOut)
def explain(body: SubjectIn, principal=Depends(require("plant:read")), llm=Depends(get_fault_history_llm)) -> ExplainOut:
    llm = llm if principal.has_scope("ai:use") else None
    from ai.features.fault_history_summary import AI_LABEL, PastFix, summarize

    with _db(principal, "plant:read") as s:
        subject = _resolve(s, body)
        found = _find(s, subject)
    fixes = [PastFix(id=m.fix.id, why=m.why, cause=m.fix.cause, fix_text=m.fix.fix_text, parts=m.fix.parts, minutes=m.fix.minutes,
                     fixed_by=m.fix.fixed_by, fixed_on=m.fix.fixed_at.date().isoformat()) for m, _ in found]
    started = time.monotonic()
    got = summarize(llm, " ".join(x for x in (subject.fault_code, subject.alarm_text) if x) or "fault", fixes)
    _log_usage(principal, got.model, got.usage, int((time.monotonic() - started) * 1000))
    return ExplainOut(ai_status=got.ai_status, message=got.message, label=AI_LABEL if got.lines else got.label,
                      lines=[ExplainLineOut(text=ln.text, cites=[UUID(c) for c in ln.cites]) for ln in got.lines])


@router.get("/tickets/{ticket_id}/fault-fix", response_model=FaultFixOut)
def get_fault_fix(ticket_id: UUID, principal=Depends(require("plant:read"))) -> FaultFixOut:
    with _db(principal, "plant:read") as s:
        return FaultFixOut(**_repo().prefill(s, ticket_id))


@router.put("/tickets/{ticket_id}/fault-fix", response_model=FaultFixOut)
def put_fault_fix(ticket_id: UUID, body: FaultFixIn, principal=Depends(require("plant:write"))) -> FaultFixOut:
    with _db(principal, "plant:write") as s:
        _repo().record_fix(s, ticket_id, (UUID(str(principal.user_id)), body.your_name.strip()), cause=body.cause, fix_text=body.fix_text,
                           parts=body.parts, minutes=body.minutes)
        return FaultFixOut(**_repo().prefill(s, ticket_id))


@router.post("/tickets/{ticket_id}/fault-fix/skip", response_model=FaultFixOut)
def skip_fault_fix(ticket_id: UUID, body: SkipIn, principal=Depends(require("plant:write"))) -> FaultFixOut:
    with _db(principal, "plant:write") as s:
        _repo().skip_fix(s, ticket_id, (UUID(str(principal.user_id)), body.your_name.strip()))
        return FaultFixOut(**_repo().prefill(s, ticket_id))


@router.get("/plants/{plant_id}/fault-fix-stats", response_model=StatsOut)
def fault_fix_stats(plant_id: UUID, days: int = Query(default=30, ge=1, le=365), principal=Depends(require("plant:read"))) -> StatsOut:
    with _db(principal, "plant:read") as s:
        return StatsOut(**_repo().stats(s, plant_id, days=days))


@router.get("/lines/{line_id}/repeat-faults", response_model=RepeatOut)
def line_repeat_faults(line_id: UUID, lookback_days: int = Query(default=LOOKBACK_DAYS, ge=7, le=365),
                       principal=Depends(require("plant:read"))) -> RepeatOut:
    now = datetime.now(timezone.utc)
    with _db(principal, "plant:read") as s:
        repo = _repo()
        rows = repo.occurrences(s, line_id=line_id, since=now - timedelta(days=lookback_days))
        names = repo.machine_names(s, list({r["machine_id"] for r in rows if r["machine_id"]}))
    occ = [Occurrence(id=str(r["id"]), machine_id=_s(r["machine_id"]), line_id=_s(r["line_id"]), fault_code=r["fault_code"], alarm_text=r["alarm_text"],
                      label=f"#{r['number']} {r['title']}", occurred_at=r["occurred_at"], fixed_at=r["fixed_at"], href=f"/tickets/{r['id']}") for r in rows]
    found = repeat_faults(occ, now=now, lookback_days=lookback_days)
    items = [RepeatItemOut(machine_id=UUID(f.machine_id) if f.machine_id else None, machine=names.get(UUID(f.machine_id)) if f.machine_id else None,
                           fault_code=f.fault_code, alarm_text=f.alarm_text, times=f.times, recurrences=f.recurrences, days_between=f.days_between,
                           last_fix=f.last_fix, last_occurred_at=f.last_occurred_at,
                           tickets=[{"id": o.id, "label": o.label, "href": o.href, "occurred_at": o.occurred_at, "fixed_at": o.fixed_at} for o in f.occurrences])
             for f in found]
    return RepeatOut(lookback_days=lookback_days, repeat_faults=len(items), recurrences=sum(i.recurrences for i in items), items=items)
