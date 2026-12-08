"""Improvement and automation proposals with cost and payback (brief 78).

GET  /lines/{id}/proposals                 proposals for the line (cards: loss, option, payback, sources)
POST /lines/{id}/proposals/generate        top losses (rules.kpi) -> AI options (cited) -> payback (rules) -> drafts
GET  /proposals/top                        dashboard tile "Top opportunity" (best worst-case 3-year net, open)
GET  /proposals/{id}                       one proposal with its status history
PUT  /proposals/{id}/inputs                a person edits the payback inputs; rules.payback recomputes
POST /proposals/{id}/status                accept, reject, reopen or mark done (history kept)
POST /proposals/{id}/work-order            an accepted proposal becomes a work order in this app
POST /payback/calculate                    the calculator alone, for live editing (nothing stored)

AI proposes and cites (ai.features.proposals); it never states money and never says a part is compatible.
rules.payback computes every money number from inputs shown and editable, and its version is stored with
each proposal. Read-only toward the plant: work orders live in this app, nothing goes to the CMMS, MES or PLC.
Generation runs in the request (bounded: at most 5 losses, one model call each, like troubleshooting).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Literal, Optional, Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules.payback import (
    CALCULATOR_VERSION, PAYBACK_SOURCE, PaybackInputError, PaybackInputs, PaybackResult, Range, ValuePerMinute,
)

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["proposals"])
log = logging.getLogger("api.proposals")

MAX_DAYS = 92
MAX_WORK_ORDERS = 10
MAX_FAULT_CODES = 5
MAX_DRIFT = 5
MAX_PARTS = 10
MAX_STOCK_ROWS = 2000
AI_LABEL = "AI suggestion · estimated · needs review"

Status = Literal["draft", "accepted", "rejected", "done"]
Horizon = Literal["short", "long"]


# ---- schemas ------------------------------------------------------------------------------

class SourceOut(BaseModel):
    id: str
    kind: Literal["loss", "work_order", "part", "drift", "manual", "machine"]
    label: str
    detail: str = ""
    href: Optional[str] = None


class StatusChangeOut(BaseModel):
    from_status: Optional[Status]
    to_status: Status
    reason: Optional[str]
    changed_by: Optional[UUID]
    changed_at: datetime


class LossRef(BaseModel):
    key: str
    label: str
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    machine_href: Optional[str]
    minutes: float = Field(description="Unplanned stop minutes in the window the proposal was made from")
    events: int
    window_days: float
    minutes_per_week: float


class ProposalOut(BaseModel):
    id: UUID
    line_id: UUID
    loss: LossRef
    horizon: Horizon
    category: str
    title: str
    what: str
    why: str
    risks: list[str]
    sources: list[SourceOut] = Field(description="Evidence the option cites: loss data, work orders, parts, manuals")
    status: Status
    origin: Literal["ai", "manual"]
    label: str = Field(description="How to read it: an AI suggestion with estimated money, for a person to review")
    model: Optional[str]
    inputs: PaybackInputs = Field(description="Every payback input, editable")
    payback: PaybackResult = Field(description="Computed by rules.payback from the inputs; estimates, not guarantees")
    calculator_version: str
    work_order_id: Optional[UUID]
    work_order_external_id: Optional[str]
    created_at: datetime
    updated_at: datetime
    history: Optional[list[StatusChangeOut]] = None


class ProposalPage(BaseModel):
    items: list[ProposalOut]
    next_cursor: Optional[str] = None
    calculator_version: str
    source: str


class GenerateIn(BaseModel):
    days: int = Field(default=14, ge=1, le=MAX_DAYS, description="Loss window length in days")
    end: Optional[datetime] = Field(default=None, description="Window end (UTC); default now")
    max_losses: int = Field(default=3, ge=1, le=5)
    value: Optional[ValuePerMinute] = Field(
        default=None, description="Value of a recovered minute; default: each machine's downtime cost per hour / 60")
    labour_rate_per_hour: float = Field(default=0, ge=0, le=100000)


class LossResult(BaseModel):
    loss: LossRef
    ai_status: Literal["ok", "not_configured", "failed"]
    message: Optional[str]
    proposals: int
    dropped: list[str] = Field(description="Options the fixed rules removed, with why")


class GenerateOut(BaseModel):
    items: list[ProposalOut]
    losses: list[LossResult]
    window_start: datetime
    window_end: datetime
    ai_status: Literal["ok", "not_configured", "failed", "no_losses"]


class StatusIn(BaseModel):
    status: Status
    reason: Optional[str] = Field(default=None, max_length=1000)


class TopOpportunityOut(BaseModel):
    proposal: Optional[ProposalOut]
    href: Optional[str]


# ---- mapping ------------------------------------------------------------------------------

def _loss_ref(p: Any) -> LossRef:
    from rules.payback import weekly_minutes

    return LossRef(key=p.loss_key, label=p.loss_label, machine_id=p.machine_id, machine_name=p.machine_name,
                   machine_href=f"/machines/{p.machine_id}" if p.machine_id else None, minutes=p.loss_minutes,
                   events=p.loss_events, window_days=p.loss_window_days,
                   minutes_per_week=weekly_minutes(p.loss_minutes, p.loss_window_days))


def proposal_out(p: Any, history: Optional[Sequence[Any]] = None) -> ProposalOut:
    return ProposalOut(
        id=p.id, line_id=p.line_id, loss=_loss_ref(p), horizon=p.horizon, category=p.category, title=p.title,
        what=p.what, why=p.why, risks=list(p.risks), sources=[SourceOut(**s) for s in p.sources], status=p.status,
        origin=p.origin, label=AI_LABEL if p.origin == "ai" else "Entered by a person · estimated", model=p.model,
        inputs=PaybackInputs.model_validate(p.inputs), payback=PaybackResult.model_validate(p.result),
        calculator_version=p.calculator_version, work_order_id=p.work_order_id,
        work_order_external_id=p.work_order_external_id, created_at=p.created_at, updated_at=p.updated_at,
        history=None if history is None else [
            StatusChangeOut(from_status=h.from_status, to_status=h.to_status, reason=h.reason,
                            changed_by=h.changed_by, changed_at=h.changed_at) for h in history])


def _repo():
    from store import proposals  # not re-exported by store/__init__ yet (see PR notes)

    return proposals


def _calc(inputs: PaybackInputs) -> PaybackResult:
    from rules.payback import calculate

    try:
        return calculate(inputs)
    except PaybackInputError as e:
        raise HTTPException(422, str(e)) from None


# ---- machine facts (best effort, bounded) ---------------------------------------------------

def _fmt_date(d: Any) -> str:
    return d.date().isoformat() if isinstance(d, datetime) else (str(d) if d else "undated")


def load_machine_facts(s: Any, machine_id: UUID, reason_code: Optional[str]):
    """Facts the model may cite for one machine: work orders, key parts with lifecycle and shelf stock,
    process drift flags and manual pages from the confirmed fault-code library. A missing section means
    fewer sources, never a failed request."""
    import store
    from ai.features.proposals import MachineFacts, Source
    from parser import normalize_catalog_number

    from .risk import shelf_count

    machine = store.machines.get(s, machine_id)     # 404 for another tenant's machine

    def safe(fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except store.StoreNotFound:
            raise
        except Exception as exc:  # noqa: BLE001 - one missing section never fails the proposals
            log.warning("proposals_facts_section_failed", extra={"error_class": type(exc).__name__})
            return default

    sources: list[Source] = []
    orders = safe(lambda: store.risk_scores.machine_history(s, machine_id), [])
    code_key = (reason_code or "").strip().casefold()
    picked = [w for w in orders if code_key and (w.failure_code or "").strip().casefold() == code_key]
    picked += [w for w in reversed(orders) if w not in picked]
    for w in picked[:MAX_WORK_ORDERS]:
        bits = [x for x in (w.description, f"failure code {w.failure_code}" if w.failure_code else None,
                            f"{w.downtime_minutes} min down" if w.downtime_minutes else None, w.type) if x]
        sources.append(Source(id=f"wo:{w.external_id}", kind="work_order",
                              label=f"Work order {w.external_id} ({_fmt_date(w.opened_at)})",
                              detail="; ".join(bits)[:300], href=f"/machines/{machine_id}"))

    kparts = safe(lambda: store.risk_scores.key_parts(s, machine_id), [])[:MAX_PARTS]
    life = safe(lambda: store.catalog.latest_lifecycle(s, [k.catalog_part_id for k in kparts]), {}) if kparts else {}

    def stock():
        ids = store.risk_scores.plant_storeroom_ids(s, machine_id)
        if not ids:
            return None
        out: list = []
        for sid in ids:
            out += [r.item for r in store.storeroom.list(s, sid, limit=500).items]
            if len(out) >= MAX_STOCK_ROWS:
                break
        return out

    items = safe(stock, None) if kparts else None
    for k in kparts:
        rec = life.get(k.catalog_part_id)
        status = getattr(rec, "status", None) or "unknown"
        shelf = f"{shelf_count(k, items)} on the shelf" if items is not None else "no storeroom checked"
        base, _ = normalize_catalog_number(k.catalog_number)
        sources.append(Source(id=f"part:{base}", kind="part",
                              label=" ".join(x for x in (k.manufacturer, k.catalog_number, k.description) if x)[:200],
                              detail=f"lifecycle {status}; {shelf}", href=f"/machines/{machine_id}"))

    params = safe(lambda: store.process_params.list_parameters(s, machine_id, limit=100).items, [])
    for p in [p for p in params if p.status in ("drifting", "out_of_spec")][:MAX_DRIFT]:
        unit = f" {p.unit}" if p.unit else ""
        cpk = f"Cpk {p.cpk:.2f}; " if p.cpk is not None else ""
        sources.append(Source(id=f"drift:{p.id}", kind="drift",
                              label=f"Process {p.name}: {p.status.replace('_', ' ')}",
                              detail=f"{cpk}{p.flag_count} SPC flags; last value {p.last_value:g}{unit}"
                              if p.last_value is not None else f"{cpk}{p.flag_count} SPC flags",
                              href=f"/machines/{machine_id}"))

    faults = safe(lambda: store.fault_codes.list_for_machine(s, machine_id), [])
    faults = sorted(faults, key=lambda f: (f.code_key.casefold() != code_key, f.code_key))[:MAX_FAULT_CODES]
    for f in faults:
        manual = getattr(f, "document_filename", None) or "Manual"
        sources.append(Source(id=f"manual:{f.id}", kind="manual", label=f"{manual} p{f.page}: {f.code}",
                              detail=" ".join(x for x in (f.meaning, f.remedy) if x)[:300] or f.quote[:300],
                              href=f"/machines/{machine_id}"))
    return machine, MachineFacts(machine_id=str(machine_id), name=machine.name, oem=getattr(machine, "oem", None),
                                 model=getattr(machine, "model", None), category=getattr(machine, "category", None),
                                 sources=tuple(sources))


def get_facts_loader() -> Callable[[Any, UUID, Optional[str]], Any]:
    """Overridable in tests. (session, machine_id, reason_code) -> (machine, MachineFacts)."""
    return load_machine_facts


def get_proposals_llm():
    """The provider, or None when none is configured (no options then; people can still edit by hand)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.proposals import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


# ---- generation -----------------------------------------------------------------------------

def _window(body: GenerateIn) -> tuple[datetime, datetime]:
    end = body.end or datetime.now(timezone.utc)
    end = end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end.astimezone(timezone.utc)
    return end - timedelta(days=body.days), end


def _machine_value(machine: Any) -> Optional[ValuePerMinute]:
    cost = getattr(machine, "downtime_cost_per_hour", None)
    if cost is None:
        return None
    per_min = float(Decimal(str(cost)) / 60)
    return ValuePerMinute(method="flat", rate_per_minute=round(per_min, 4),
                          note=f"Machine downtime cost per hour ({float(cost):g}) / 60, as entered on the machine")


def _losses(s: Any, line_id: UUID, start: datetime, end: datetime, top: int):
    import store
    from rules.kpi import Stop, pareto

    store.lines.get(s, line_id)                      # 404 for another tenant's line
    events = store.kpis.events_for_line(s, line_id, start, end)
    stops = [Stop(line_id=str(e.line_id) if e.line_id else None,
                  machine_id=str(e.machine_id) if e.machine_id else None, start=e.started_at, end=e.ended_at,
                  planned=e.planned, reason_code=e.reason_code, reason_text=e.reason_text,
                  ref=f"{e.source_file} row {e.source_row}") for e in events]
    names = {str(e.machine_id): e.machine_name for e in events if e.machine_id and e.machine_name}
    missing = sorted({e.machine_id for e in events if e.machine_id and str(e.machine_id) not in names}, key=str)
    if missing:
        names.update({str(k): v for k, v in store.kpis.machine_names(s, missing).items()})
    return pareto(stops, "machine_reason", start=start, end=end)[:top], names


def generate(principal: Any, line_id: UUID, body: GenerateIn, llm: Any,
             facts_loader: Callable[[Any, UUID, Optional[str]], Any]) -> GenerateOut:
    from ai.features.proposals import LossContext, LossFacts, propose
    from rules.payback import calculate, default_inputs, weekly_minutes

    start, end = _window(body)
    days = body.days
    with tenant_db(principal) as s:
        top, names = _losses(s, line_id, start, end, body.max_losses)
        contexts, machines = [], {}
        for row in top:
            facts = None
            if row.machine_id:
                machine, facts = facts_loader(s, UUID(row.machine_id), row.reason_code)
                machines[row.machine_id] = machine
            name = names.get(row.machine_id) if row.machine_id else None
            label = row.label.replace(row.machine_id, name, 1) if row.machine_id and name else row.label
            contexts.append(LossContext(loss=LossFacts(
                key=row.key, label=label, machine_id=row.machine_id, machine_name=name, reason_code=row.reason_code,
                reason_text=row.reason_text, minutes=row.minutes, events=row.events, share=row.share,
                window_days=days), machine=facts))
    if not contexts:
        return GenerateOut(items=[], losses=[], window_start=start, window_end=end, ai_status="no_losses")

    started = time.monotonic()
    results = propose(llm, contexts, max_losses=body.max_losses)
    ms = int((time.monotonic() - started) * 1000)
    model = next((r.model for r in results if r.model), None)
    from ai.core.llm import Usage
    usage = Usage(sum(r.usage.input_tokens for r in results), sum(r.usage.output_tokens for r in results))
    _log_usage(principal, model, usage, ms)

    to_save = []
    for r in results:
        loss = r.loss
        machine = machines.get(loss.machine_id) if loss.machine_id else None
        value = body.value or (_machine_value(machine) if machine is not None else None)
        per_week = weekly_minutes(loss.minutes, loss.window_days)
        for o in r.options:
            inputs = default_inputs(
                o.category, loss_minutes_per_week=per_week, value=value,
                labour_hours=Range(low=o.labour_hours[0], high=o.labour_hours[1]) if o.labour_hours else None,
                install_downtime_minutes=(Range(low=o.install_downtime_minutes[0], high=o.install_downtime_minutes[1])
                                          if o.install_downtime_minutes else None),
                labour_rate_per_hour=body.labour_rate_per_hour)
            result = calculate(inputs)
            to_save.append(_repo().ProposalIn(
                line_id=line_id, machine_id=UUID(loss.machine_id) if loss.machine_id else None, loss_key=loss.key,
                loss_label=loss.label[:300], loss_minutes=loss.minutes, loss_events=loss.events,
                loss_window_days=loss.window_days, horizon=o.horizon, category=o.category, title=o.title[:200],
                what=o.what[:2000], why=o.why[:2000], risks=list(o.risks),
                sources=[{"id": x.id, "kind": x.kind, "label": x.label, "detail": x.detail, "href": x.href}
                         for x in o.sources],
                inputs=inputs.model_dump(mode="json"), result=result.model_dump(mode="json"),
                calculator_version=result.calculator_version, origin="ai", model=r.model))
    saved: list[Any] = []
    if to_save:
        with tenant_db(principal) as s:
            saved = _repo().create_many(s, to_save)
    by_loss: dict[str, int] = {}
    for p in saved:
        by_loss[p.loss_key] = by_loss.get(p.loss_key, 0) + 1
    statuses = {r.ai_status for r in results}
    overall = "ok" if "ok" in statuses else ("not_configured" if statuses == {"not_configured"} else "failed")
    losses = []
    for r in results:
        loss = r.loss
        mid = UUID(loss.machine_id) if loss.machine_id else None
        losses.append(LossResult(
            loss=LossRef(key=loss.key, label=loss.label, machine_id=mid, machine_name=loss.machine_name,
                         machine_href=f"/machines/{mid}" if mid else None, minutes=loss.minutes, events=loss.events,
                         window_days=loss.window_days, minutes_per_week=weekly_minutes(loss.minutes, loss.window_days)),
            ai_status=r.ai_status, message=r.message, proposals=by_loss.get(loss.key, 0),
            dropped=[f"{d.title}: {d.reason}" if d.title else d.reason for d in r.dropped]))
    return GenerateOut(items=[proposal_out(p) for p in saved], losses=losses, window_start=start, window_end=end,
                       ai_status=overall)


# ---- routes -------------------------------------------------------------------------------

@router.get("/lines/{line_id}/proposals", response_model=ProposalPage)
def list_line_proposals(line_id: UUID, status: Optional[Status] = None, cursor: Optional[str] = None,
                        limit: int = Query(default=50, ge=1, le=200),
                        principal=Depends(require("plant:read"))) -> ProposalPage:
    with tenant_db(principal) as s:
        page = _repo().list_for_line(s, line_id, status=status, cursor=cursor, limit=limit)
    return ProposalPage(items=[proposal_out(p) for p in page.items], next_cursor=page.next_cursor,
                        calculator_version=CALCULATOR_VERSION, source=PAYBACK_SOURCE)


@router.post("/lines/{line_id}/proposals/generate", response_model=GenerateOut)
def generate_line_proposals(line_id: UUID, body: GenerateIn, principal=Depends(require("ai:use")),
                            llm=Depends(get_proposals_llm), facts_loader=Depends(get_facts_loader)) -> GenerateOut:
    for scope in ("plant:read", "plant:write"):     # reads the line's losses, writes draft proposals
        if not principal.has_scope(scope):
            raise HTTPException(403, f"Missing scope: {scope}")
    try:
        return generate(principal, line_id, body, llm, facts_loader)
    except PaybackInputError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/proposals/top", response_model=TopOpportunityOut)
def top_opportunity(principal=Depends(require("plant:read"))) -> TopOpportunityOut:
    with tenant_db(principal) as s:
        top = _repo().top_open(s, limit=1)
    if not top:
        return TopOpportunityOut(proposal=None, href=None)
    p = top[0]
    return TopOpportunityOut(proposal=proposal_out(p), href=f"/lines/{p.line_id}/proposals#{p.id}")


@router.get("/proposals/{proposal_id}", response_model=ProposalOut)
def get_proposal(proposal_id: UUID, principal=Depends(require("plant:read"))) -> ProposalOut:
    with tenant_db(principal) as s:
        p = _repo().get(s, proposal_id)
        h = _repo().history(s, proposal_id)
    return proposal_out(p, h)


@router.put("/proposals/{proposal_id}/inputs", response_model=ProposalOut)
def update_proposal_inputs(proposal_id: UUID, body: PaybackInputs,
                           principal=Depends(require("plant:write"))) -> ProposalOut:
    result = _calc(body)
    with tenant_db(principal) as s:
        p = _repo().update_inputs(s, proposal_id, inputs=body.model_dump(mode="json"),
                                          result=result.model_dump(mode="json"),
                                          calculator_version=result.calculator_version)
        h = _repo().history(s, proposal_id)
    return proposal_out(p, h)


@router.post("/proposals/{proposal_id}/status", response_model=ProposalOut)
def set_proposal_status(proposal_id: UUID, body: StatusIn, principal=Depends(require("plant:write"))) -> ProposalOut:
    if body.status == "rejected" and not (body.reason or "").strip():
        raise HTTPException(422, "Say why the proposal is rejected")
    with tenant_db(principal) as s:
        p = _repo().set_status(s, proposal_id, body.status, reason=(body.reason or "").strip() or None)
        h = _repo().history(s, proposal_id)
    return proposal_out(p, h)


@router.post("/proposals/{proposal_id}/work-order", response_model=ProposalOut)
def proposal_work_order(proposal_id: UUID, principal=Depends(require("plant:write"))) -> ProposalOut:
    with tenant_db(principal) as s:
        p = _repo().create_work_order(s, proposal_id)
        h = _repo().history(s, proposal_id)
    return proposal_out(p, h)


@router.post("/payback/calculate", response_model=PaybackResult)
def calculate_payback(body: PaybackInputs, principal=Depends(require("plant:read"))) -> PaybackResult:
    return _calc(body)


__all__ = ["AI_LABEL", "GenerateIn", "GenerateOut", "ProposalOut", "generate", "get_facts_loader",
           "get_proposals_llm", "load_machine_facts", "proposal_out", "router"]
