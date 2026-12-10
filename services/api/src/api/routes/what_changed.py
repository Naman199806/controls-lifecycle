"""What changed this week, and why (brief 157).

GET  /lines/{id}/what-changed              this week against the 4 weeks before: the changes that passed the fixed
                                           threshold, the drivers found in the records, and the card
GET  /lines/{id}/what-changed/suggestion   the same headline as a brief 154 suggestion (null when nothing changed)
POST /lines/{id}/what-changed/phrase       the card reworded by AI from the computed facts only ("AI suggestion ·
                                           needs review"), or the rule's own text when no provider or a check fails

Every number and every driver comes from ``rules.what_changed`` (fixed rules, no LLM). This file only reads the
line's records through the store and shapes HTTP: stops (the MES stop log, or failure work orders when the line
has no stop log, as in brief 140), PLC program changes (brief 97), work orders that recorded a part, production
runs (shift), and line members (who imported a PLC version). Reads only: nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
import time as clock
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from rules import impact
from rules import what_changed as wc

from ..db import tenant_db
from ..deps import require

log = logging.getLogger("api.what_changed")
router = APIRouter(tags=["what-changed"])

MAX_ORDER_PAGES = 5                 # newest work orders per machine read for part swaps (pages of the store's max)
MAX_RUNGS = 20
SOURCE_LABEL = {"stops": "the line's stop log", "work_orders": "failure work orders (no stop log)",
                "none": "no stops in either window"}
EMPTY = ("No stops in this week or the 4 weeks before. Upload a MES downtime export (Line > KPIs & losses) or the "
         "CMMS work orders to see what changed.")


# ---- schemas ----------------------------------------------------------------------------------------

class WhatChangedSourceOut(BaseModel):
    key: Literal["stops", "plc_changes", "part_swaps", "runs", "members"]
    label: str
    rows: int
    note: Optional[str] = None


class WhatChangedOut(BaseModel):
    line_id: UUID
    line: str
    plant: str
    stops_from: Literal["stops", "work_orders", "none"]
    stops_from_label: str
    result: wc.WhatChangedResult
    machine_ids: dict[str, str] = Field(description="Machine name (as in the result) -> machine id, for links")
    sources: list[WhatChangedSourceOut]
    empty: Optional[str] = None
    read_only_note: str = "Read-only: computed from your records. Nothing is written to a PLC, MES or CMMS."


class WhatChangedSuggestionOut(BaseModel):
    line_id: UUID
    suggestion: Optional[wc.WhatChangedSuggestion]


class WhatChangedPhraseOut(BaseModel):
    line_id: UUID
    label: str
    ai_status: str
    text: str
    rule_text: str
    cites: list[str]
    dropped: int


# ---- clock and model --------------------------------------------------------------------------------

def get_what_changed_today() -> date:
    """Today in UTC (overridden in tests)."""
    return datetime.now(timezone.utc).date()


def get_card_llm():
    """The provider, or None when none is configured (the card then stays the rule's own text)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


# ---- gather (store reads only) ----------------------------------------------------------------------

def _utc(t: datetime) -> datetime:
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _rungs(summary: Any) -> tuple[tuple[int, ...], tuple[str, ...]]:
    if not isinstance(summary, dict):
        return (), ()
    nums: list[int] = []
    cites: list[str] = []
    for r in summary.get("rungs") or []:
        if not isinstance(r, dict) or r.get("noise") or r.get("kind") != "rung":
            continue
        n = r.get("before_number") if r.get("change") == "removed" else r.get("after_number")
        if isinstance(n, int) and n not in nums:
            nums.append(n)
        if isinstance(r.get("citation"), str):
            cites.append(r["citation"])
    return tuple(nums[:MAX_RUNGS]), tuple(cites[:MAX_RUNGS])


def gather(s: Any, line_id: UUID, as_of: date) -> tuple[WhatChangedOut, wc.WhatChangedResult]:
    from store import kpis as kpi_store
    from store import line_members as members_store
    from store import pilot as pilot_store
    from store import plc_versions as plc_store
    from store import work_orders as wo_store

    from ..reports.line_health import line_context

    ctx = line_context(s, line_id)                                   # 404 for another company's line
    base, week = wc.windows(as_of)
    a = datetime.combine(base.start, time.min, tzinfo=timezone.utc)
    b = datetime.combine(week.end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    lo = a - timedelta(days=wc.DRIVER_DAYS)
    machines = plc_store.line_machines(s, line_id)
    names = {m.id: m.name for m in machines}
    mids = list(names)
    sources: list[WhatChangedSourceOut] = []

    # stops: the stop log, else failure work orders (brief 140)
    stops = []
    for e in kpi_store.events_for_line(s, line_id, a, b):
        if e.planned or not (a <= _utc(e.started_at) < b):
            continue
        machine = names.get(e.machine_id) if e.machine_id else None
        stops.append(impact.ImpactStop(start=e.started_at, end=e.ended_at,
                                       machine=machine or e.machine_name or e.machine_ref,
                                       fault_code=e.reason_code or e.reason_text, ref=f"downtime_event:{e.id}"))
    stops_from = "stops" if stops else "none"
    if not stops:
        orders = [impact.ImpactWorkOrder(id=str(o.id), machine=o.machine, opened_at=o.opened_at, closed_at=o.closed_at,
                                         failure_code=o.failure_code, downtime_minutes=o.downtime_minutes,
                                         type=o.type or "other")
                  for o in pilot_store.line_work_orders(s, line_id, since=a, until=b) if o.opened_at is not None]
        stops = impact.stops_from_work_orders(orders)
        stops_from = "work_orders" if stops else "none"
    sources.append(WhatChangedSourceOut(key="stops", label=f"Stops from {SOURCE_LABEL[stops_from]}", rows=len(stops)))

    # who imported a PLC version, as the line names them
    try:
        people = {m.user_id: m.display_name for m in members_store.list_for_line(s, line_id)}
    except Exception as exc:  # noqa: BLE001 - names are optional; the change is still a driver without them
        log.info("what_changed.members_unread", extra={"error_class": type(exc).__name__})
        people = {}
    sources.append(WhatChangedSourceOut(key="members", label="Line members (names on PLC changes)", rows=len(people)))

    versions = {v.id: v for v in plc_store.all_versions(s, mids)} if mids else {}
    plc = []
    for c in plc_store.list_changes(s, mids) if mids else []:
        v = versions.get(c.to_version_id)
        at = _utc(v.imported_at if v else c.created_at)
        if not (lo <= at < b):
            continue
        nums, cites = _rungs(c.summary)
        plc.append(wc.WhatChangedPlcChange(
            ref=f"plc_change:{c.id}", machine=names.get(c.machine_id, str(c.machine_id)), at=at, rungs=nums,
            citations=cites, by=people.get(v.imported_by) if v and v.imported_by else None,
            note=v.note if v else None))
    sources.append(WhatChangedSourceOut(key="plc_changes", label="PLC program changes", rows=len(plc),
                                        note=None if plc else "No PLC program changes in these weeks."))

    swaps = []
    for mid in mids:
        cursor = None
        for _ in range(MAX_ORDER_PAGES):
            page = wo_store.list_by_machine(s, mid, cursor=cursor, limit=200)
            for o in page.items:
                at = _utc(o.closed_at or o.opened_at)
                if o.raw_part_ref and lo <= at < b:
                    swaps.append(wc.WhatChangedPartSwap(ref=f"work_order:{o.id}", machine=names[mid], at=at,
                                                        part=o.part_ref or o.raw_part_ref,
                                                        work_order=o.external_id or ""))
            if not page.next_cursor or (page.items and _utc(page.items[-1].opened_at) < lo):
                break
            cursor = page.next_cursor
    sources.append(WhatChangedSourceOut(key="part_swaps", label="Work orders that recorded a part", rows=len(swaps)))

    runs = [wc.WhatChangedRun(ref=f"production_run:{r.id}", start=r.started_at, shift=r.shift)
            for r in kpi_store.runs_for_line(s, line_id, a, b)]
    sources.append(WhatChangedSourceOut(key="runs", label="Production runs (shift)", rows=len(runs),
                                        note="Production runs carry no product name yet: new products are not "
                                             "checked."))

    result = wc.compute(as_of=as_of, stops=stops, line=ctx.line, plc_changes=plc, part_swaps=swaps, runs=runs)
    out = WhatChangedOut(line_id=ctx.line_id, line=ctx.line, plant=ctx.plant, stops_from=stops_from,  # type: ignore[arg-type]
                         stops_from_label=SOURCE_LABEL[stops_from], result=result,
                         machine_ids={n: str(i) for i, n in names.items()}, sources=sources,
                         empty=EMPTY if stops_from == "none" else None)
    return out, result


def _load(principal: Any, line_id: UUID, as_of: date) -> tuple[WhatChangedOut, wc.WhatChangedResult]:
    with tenant_db(principal) as s:
        return gather(s, line_id, as_of)


def _as_of(as_of: Optional[date], today: date) -> date:
    if as_of is None:
        return today
    if as_of > today:
        raise HTTPException(422, "as_of cannot be in the future")
    if as_of < today - timedelta(days=366):
        raise HTTPException(422, "as_of can be at most a year back")
    return as_of


# ---- routes -----------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/what-changed", response_model=WhatChangedOut)
async def line_what_changed(line_id: UUID, as_of: Optional[date] = Query(None, description="Last day of the week"),
                            principal=Depends(require("plant:read")),
                            today: date = Depends(get_what_changed_today)) -> WhatChangedOut:
    out, r = await run_in_threadpool(_load, principal, line_id, _as_of(as_of, today))
    log.info("what changed", extra={"event": "what_changed.read", "changes": len(r.changes),
                                    "stops_week": r.stops_week})
    return out


@router.get("/lines/{line_id}/what-changed/suggestion", response_model=WhatChangedSuggestionOut)
async def line_what_changed_suggestion(line_id: UUID, as_of: Optional[date] = Query(None),
                                       principal=Depends(require("plant:read")),
                                       today: date = Depends(get_what_changed_today)) -> WhatChangedSuggestionOut:
    out, r = await run_in_threadpool(_load, principal, line_id, _as_of(as_of, today))
    return WhatChangedSuggestionOut(line_id=out.line_id,
                                    suggestion=wc.suggestion(r, line_href=f"/lines/{out.line_id}"))


@router.post("/lines/{line_id}/what-changed/phrase", response_model=WhatChangedPhraseOut)
async def line_what_changed_phrase(line_id: UUID, as_of: Optional[date] = Query(None),
                                   principal=Depends(require("plant:read")),
                                   today: date = Depends(get_what_changed_today),
                                   llm=Depends(get_card_llm)) -> WhatChangedPhraseOut:
    from ai.features.what_changed import phrase_card

    if not principal.has_scope("ai:use"):
        raise HTTPException(403, "Missing scope: ai:use")
    out, r = await run_in_threadpool(_load, principal, line_id, _as_of(as_of, today))
    started = clock.monotonic()
    p = await run_in_threadpool(phrase_card, llm, r)
    _log_usage(principal, p, int((clock.monotonic() - started) * 1000))
    return WhatChangedPhraseOut(line_id=out.line_id, label=p.label, ai_status=p.ai_status, text=p.text,
                                rule_text=p.rule_text, cites=p.cites, dropped=p.dropped)


def _log_usage(principal: Any, p: Any, latency_ms: int) -> None:
    if not p.model or not (p.input_tokens or p.output_tokens):
        return
    import store
    from ai.features.what_changed import FEATURE

    from .. import db

    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=p.model,
                                      input_tokens=p.input_tokens, output_tokens=p.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


__all__ = ["router", "gather", "get_card_llm", "get_what_changed_today"]
