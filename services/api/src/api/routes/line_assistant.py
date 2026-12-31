"""Ask the line (brief 87): one assistant across a line's KPIs, stops, process flags, faults, work orders,
spares, improvement proposals and robot alarms.

POST /lines/{id}/ask                 question -> short summary + evidence, every number linked to its source
GET  /lines/{id}/ask/suggestions     questions worth asking, picked by rule from the data on file, and which
                                     imports are missing

The assistant (ai.features.line_assistant) calls read-only tools over a bounded snapshot of the line loaded
here. KPIs come from rules.kpi, process flags from rules.spc (as stored), payback from rules.payback (as
stored with each proposal), fault codes and manual pages from brief 73's troubleshooting tools. Fixed rules
screen the question (safety bypass, plant writes, compatibility, other tenants' data), drop uncited lines and
numbers no tool returned, and say which import would answer a question with no data. Read-only: nothing here
writes to a PLC, robot, MES or CMMS. Without an AI provider the answer is the line's top losses (data only).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, Optional, Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["line-assistant"])
log = logging.getLogger("api.line_assistant")

LOOKBACK_DAYS = 56          # KPIs and stops loaded: this week and up to seven before it
MAX_MACHINES = 100
MAX_EVENTS = 20_000
MAX_RUNS = 20_000
MAX_PARAMS = 100
MAX_FLAGS = 50
MAX_ORDERS = 50             # newest per machine
MAX_PROPOSALS = 50
MAX_ALARM_DOCS = 20
MAX_STOCK_ROWS = 2000


# ---- schemas ------------------------------------------------------------------------------

class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class NumberRefOut(BaseModel):
    text: str = Field(description="The number as written in the evidence line")
    source: str = Field(description="Citation id that holds it")


class AskEvidenceOut(BaseModel):
    text: str
    sources: list[str] = Field(description="Citation ids; every line cites at least one")
    numbers: list[NumberRefOut] = Field(description="Each number in the line and the source it comes from")


CitationKind = Literal["kpi", "loss", "event", "events", "flag", "param", "work_order", "part", "risk", "proposal",
                       "alarm", "machine", "fault_code", "manual", "plc"]


class LineCitationOut(BaseModel):
    id: str
    kind: CitationKind
    label: str
    href: Optional[str] = None


class MissingOut(BaseModel):
    section: str
    label: str
    import_hint: str = Field(description="Which import would answer this")


class ActionOut(BaseModel):
    kind: Literal["proposal", "troubleshoot"]
    label: str
    href: str
    machine_id: Optional[str] = None
    fault_code: Optional[str] = None


class AskDroppedOut(BaseModel):
    section: Literal["summary", "evidence"]
    reason: str = Field(description="Which fixed rule removed it")
    text: str = Field(description="The start of the removed text")


class AskOut(BaseModel):
    line_id: UUID
    question: str
    refused: bool
    refusal_kind: Optional[Literal["safety", "read_only", "compatibility", "out_of_scope"]]
    refusal: Optional[str]
    summary: Optional[str] = Field(description="Two sentences at most; numbers only from tool results")
    evidence: list[AskEvidenceOut]
    citations: list[LineCitationOut]
    missing: list[MissingOut] = Field(description="Data sections with nothing on file, and the import for each")
    not_covered: Optional[str]
    actions: list[ActionOut] = Field(description="Turn into a proposal / open troubleshoot, from the cited sources")
    ai_status: Literal["used", "not_needed", "not_configured", "failed", "unparsed"]
    dropped: list[AskDroppedOut] = Field(description="Model lines the fixed rules removed, with why")
    tool_calls: list[str]
    label: str = Field(description="Trust label to show with the answer")


class SuggestionOut(BaseModel):
    question: str
    why: str


class SuggestionsOut(BaseModel):
    line_id: UUID
    items: list[SuggestionOut]
    missing: list[MissingOut]


# ---- loading the line (pure mapping first: unit-tested without a database) ------------------

def _s(v: Any) -> Optional[str]:
    return None if v is None else str(v)


def _robot_alarms(machine_id: str, docs: Sequence[Any]):
    from ai.features.line_assistant import RobotAlarm

    seen, out = set(), []
    for d in docs:
        if getattr(d, "kind", None) != "robot_alarm_csv":
            continue
        for a in (getattr(d, "metadata", None) or {}).get("alarms") or []:
            key = (a.get("code"), a.get("occurred_at"))
            if not a.get("code") or key in seen:
                continue
            seen.add(key)
            out.append(RobotAlarm(machine_id, str(a.get("code")), str(a.get("text") or ""),
                                  str(a.get("occurred_at") or ""), a.get("severity")))
    return out


def build_line_context(line: Any, *, now: datetime, plant_name: Optional[str] = None, machines: Sequence[Any] = (),
                       risk: Optional[dict[str, Optional[int]]] = None, runs: Sequence[Any] = (),
                       events: Sequence[Any] = (), params: Sequence[Any] = (), flags: Sequence[Any] = (),
                       orders: Sequence[Any] = (), parts: Sequence[Any] = (), proposals: Sequence[Any] = (),
                       alarm_docs: Optional[dict[str, Sequence[Any]]] = None, machine_tools: Any = None,
                       records: Any = None, unread: Sequence[Any] = ()):
    """Store rows -> ai.features.line_assistant.LineContext. ``orders`` are (machine_id, StoredWorkOrder);
    ``parts`` are (machine_id, KeyPartRow, lifecycle record or None, shelf count or None)."""
    from ai.features.line_assistant import (
        DowntimeEvent, LineContext, MachineRef, ProcessFlag, ProcessParam, ProductionRun, Proposal, SparePart,
        WorkOrder,
    )
    from rules.risk import LIFECYCLE_STATUSES

    risk = risk or {}
    ms = [MachineRef(str(m.id), m.name, getattr(m, "category", None), getattr(m, "oem", None),
                     getattr(m, "model", None), risk.get(str(m.id))) for m in machines]
    rs = [ProductionRun(str(r.id), _s(r.machine_id), r.shift, r.started_at, r.ended_at, int(r.good or 0),
                        int(r.scrap or 0), float(r.ideal_cycle_seconds or 0),
                        f"{r.source_file} row {r.source_row}" if r.source_file else "") for r in runs]
    es = [DowntimeEvent(str(e.id), _s(e.machine_id), e.started_at, e.ended_at, bool(e.planned), e.reason_code,
                        e.reason_text, f"{e.source_file} row {e.source_row}" if e.source_file else "") for e in events]
    ps = [ProcessParam(str(p.id), str(p.machine_id), p.name, p.unit, p.status, p.cpk, int(p.flag_count or 0),
                       p.last_value, p.lsl, p.usl) for p in params]
    fs = [ProcessFlag(str(f.id), str(f.machine_id), str(f.parameter_id), f.parameter_name, f.kind, f.rule_id,
                      f.title, f.start_ts, f.end_ts, f.citation, f.unit, f.peak, f.limit_value) for f in flags]
    ws = [WorkOrder(w.external_id, str(mid), w.opened_at, w.closed_at, w.description, w.failure_code,
                    w.downtime_minutes, w.type, w.part_ref) for mid, w in orders]
    sp = []
    for mid, kp, rec, shelf in parts:
        status = rec.status if rec is not None and rec.status in LIFECYCLE_STATUSES else "unknown"
        sp.append(SparePart(str(mid), kp.catalog_number, kp.description, kp.manufacturer, status,
                            rec.source_url if rec is not None and status != "unknown" else None, shelf))
    pr = [Proposal(str(p.id), p.title, p.category, p.horizon, p.status, p.loss_label, dict(p.result or {}),
                   _s(p.machine_id), p.calculator_version) for p in proposals]
    al = [a for mid, docs in (alarm_docs or {}).items() for a in _robot_alarms(str(mid), docs)]
    return LineContext(line_id=str(line.id), line_name=line.name, now=now, plant_name=plant_name, machines=ms,
                       runs=rs, events=es, params=ps, flags=fs, work_orders=ws, parts=sp, proposals=pr, alarms=al,
                       machine_tools=machine_tools, records=records, unread=tuple(unread))


def machine_tools_for(principal: Any) -> Callable[[str, str, dict], tuple[dict, list]]:
    """Brief 73's troubleshooting tools for any machine of the line, its context loaded once per question."""
    from ai.features.line_assistant import Citation

    from .troubleshoot import load_context

    cache: dict[str, Any] = {}

    def run(machine_id: str, name: str, args: dict) -> tuple[dict, list]:
        from ai.features.troubleshoot import execute_tool
        from ai.features.troubleshoot.tools import citations_in

        if machine_id not in cache:
            with tenant_db(principal) as s:
                cache[machine_id] = load_context(s, UUID(machine_id), principal.tenant_id)
        ctx = cache[machine_id]
        data = execute_tool(ctx, name, args)
        href = f"/machines/{machine_id}/troubleshoot"
        return data, [Citation(c.id, c.kind, c.label, href) for c in citations_in(ctx, data)]

    return run


def load_line_context(s: Any, line_id: UUID, principal: Any, *, now: Optional[datetime] = None):
    """Everything the assistant may look at for one line, bounded. Each section is best effort: a missing
    section means the answer says which import would fill it, never a failed request."""
    import store
    from store import downtime as downtime_read
    from store import kpis as kpi_store

    from .risk import shelf_count

    now = now or datetime.now(timezone.utc)
    line = store.lines.get(s, line_id)          # 404 for a missing or other-tenant line

    def safe(fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - one missing section never fails the answer
            log.warning("line_assistant_section_failed", extra={"error_class": type(exc).__name__})
            return default

    plant = safe(lambda: store.plants.get(s, line.plant_id).name, None)
    machines = safe(lambda: list(store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items), [])
    start = now - timedelta(days=LOOKBACK_DAYS)
    runs = safe(lambda: kpi_store.runs_for_line(s, line_id, start, now)[:MAX_RUNS], [])
    events = safe(lambda: kpi_store.events_for_line(s, line_id, start, now)[:MAX_EVENTS], [])
    records = safe(lambda: downtime_read.line_records(s, line_id, start, now, now=now), None)
    unread = safe(lambda: kpi_store.unread_rows(s, line_id, start, now), [])
    risk, params, flags, orders, parts, alarm_docs = {}, [], [], [], [], {}
    for m in machines:
        mid = m.id
        saved = safe(lambda: store.risk_scores.latest(s, mid), None)
        risk[str(mid)] = saved.score if saved is not None else None
        params += safe(lambda: list(store.process_params.list_parameters(s, mid, limit=MAX_PARAMS).items), [])
        flags += safe(lambda: list(store.process_params.list_events(s, mid, limit=MAX_FLAGS).items), [])
        orders += [(mid, w) for w in safe(lambda: store.risk_scores.machine_history(s, mid)[-MAX_ORDERS:], [])]
        kparts = safe(lambda: store.risk_scores.key_parts(s, mid), [])
        if kparts:
            life = safe(lambda: store.catalog.latest_lifecycle(s, [k.catalog_part_id for k in kparts]), {})

            def stock():
                ids = store.risk_scores.plant_storeroom_ids(s, mid)
                if not ids:
                    return None
                out: list = []
                for sid in ids:
                    out += [r.item for r in store.storeroom.list(s, sid, limit=500).items]
                    if len(out) >= MAX_STOCK_ROWS:
                        break
                return out

            items = safe(stock, None)
            parts += [(mid, k, life.get(k.catalog_part_id), shelf_count(k, items) if items is not None else None)
                      for k in kparts]
        docs = safe(lambda: store.documents.list_for_machine(s, mid, kinds=("robot_alarm_csv",),
                                                             limit=MAX_ALARM_DOCS), [])
        if docs:
            alarm_docs[str(mid)] = docs
    proposals = safe(lambda: list(store.proposals.list_for_line(s, line_id, limit=MAX_PROPOSALS).items), [])
    return build_line_context(line, now=now, plant_name=plant, machines=machines, risk=risk, runs=runs,
                              events=events, params=params, flags=flags, orders=orders, parts=parts,
                              proposals=proposals, alarm_docs=alarm_docs, machine_tools=machine_tools_for(principal),
                              records=records, unread=unread)


def get_line_context_loader() -> Callable[[Any, UUID], Any]:
    """Overridable in tests. Returns (principal, line_id) -> LineContext."""
    def _load(principal, line_id: UUID):
        with tenant_db(principal) as s:
            return load_line_context(s, line_id, principal)
    return _load


def get_line_assistant_llm():
    """The provider, or None when none is configured (the answer then comes from the data alone)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def answer_out(line_id: UUID, a: Any) -> AskOut:
    from ai.features.line_assistant import LABEL, answer_dict

    d = answer_dict(a)
    return AskOut(line_id=line_id, question=d["question"], refused=d["refused"], refusal_kind=d["refusal_kind"],
                  refusal=d["refusal"], summary=d["summary"], evidence=d["evidence"], citations=d["citations"],
                  missing=d["missing"], not_covered=d["not_covered"], actions=d["actions"], ai_status=d["ai_status"],
                  dropped=d["dropped"], tool_calls=d["tool_calls"], label=LABEL)


def _log_usage(principal: Any, a: Any, latency_ms: int) -> None:
    import store
    from ai.features.line_assistant import FEATURE

    from .. import db

    if not a.model or not (a.usage.input_tokens or a.usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=a.model,
                                      input_tokens=a.usage.input_tokens, output_tokens=a.usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _line_and_machine_names(principal: Any, line_id: UUID) -> list[str]:
    import store

    with tenant_db(principal) as s:
        store.lines.get(s, line_id)                   # 404 for another tenant's line
        return [m.name for m in store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items]


# ---- routes -------------------------------------------------------------------------------

def _need_plant_read(principal: Any) -> None:
    if not principal.has_scope("plant:read"):      # the answer reads the line's data
        raise HTTPException(403, "Missing scope: plant:read")


@router.post("/lines/{line_id}/ask", response_model=AskOut)
def ask_line(line_id: UUID, body: AskIn, principal=Depends(require("ai:use")),
             loader=Depends(get_line_context_loader), llm=Depends(get_line_assistant_llm)) -> AskOut:
    from ai.features.line_assistant import LineContext, ask, screen_question

    _need_plant_read(principal)
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Ask a question")
    if screen_question(question).refused:
        # Refused before the line's data is read or any model is called; machine names only, so a question
        # naming a machine is not mistaken for an off-topic one.
        names = _line_and_machine_names(principal, line_id)
        screen = screen_question(question, names)
        if screen.refused:
            stub = LineContext(line_id=str(line_id), line_name="", now=datetime.now(timezone.utc))
            return answer_out(line_id, ask(None, stub, question))
    ctx = loader(principal, line_id)
    started = time.monotonic()
    a = ask(llm, ctx, question)
    _log_usage(principal, a, int((time.monotonic() - started) * 1000))
    log.info("line_assistant_answered", extra={"ai_status": a.ai_status, "tool_calls": len(a.tool_calls),
                                                "dropped": len(a.dropped)})
    return answer_out(line_id, a)


@router.get("/lines/{line_id}/ask/suggestions", response_model=SuggestionsOut)
def line_suggestions(line_id: UUID, principal=Depends(require("plant:read")),
                     loader=Depends(get_line_context_loader)) -> SuggestionsOut:
    from ai.features.line_assistant import suggestions

    got, missing = suggestions(loader(principal, line_id))
    return SuggestionsOut(line_id=line_id, items=[SuggestionOut(question=x.question, why=x.why) for x in got],
                          missing=[MissingOut(**m) for m in missing])


__all__ = ["AskOut", "SuggestionsOut", "answer_out", "build_line_context", "get_line_assistant_llm",
           "get_line_context_loader", "load_line_context", "machine_tools_for", "router"]
