"""Fault-to-logic trace (brief 92): see the PLC logic behind an error code, with live values.

GET  /machines/{id}/fault-trace?code=&tag=     fault code -> tag -> setter rungs -> conditions -> live evaluation
POST /machines/{id}/fault-trace/watch          add the trace's condition tags to the collector watch list (60 min)
POST /machines/{id}/fault-trace/explain        plain-language explanation (AI, labelled; rule summary without AI)

Fixed rules decide (``rules.fault_trace``): which tag a code means (ambiguous matches are listed, never picked),
which rungs set it, and whether each condition passes with the values the collector already sampled. Values
older than 30 s are shown as stale, never as current. The program is read from the machine's imported L5X;
Siemens AML and Mitsubishi GX Works exports carry no logic and get a clear "logic not imported" answer.

Read-only always: nothing here connects to a PLC or writes to one. The watch list only asks the on-site
collector to *read* more tags (brief 91's ``store.live_watch``; when that store is missing, watching is
reported as unavailable).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from rules import fault_trace as ft

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["fault-trace"])
log = logging.getLogger("api.fault_trace")

MAX_DEVICES = 500
MAX_PROGRAMS = 3                         # L5X documents read per machine
MAX_DOCUMENTS = 20                       # source documents looked at for their kind
MAX_PROGRAM_BYTES = 30 * 1024 * 1024
MAX_PARAMETERS = 500
CONNECTED_WINDOW = timedelta(minutes=5)  # a live source seen this recently counts as connected
WATCH_REASON = "fault_trace"


# ---- machine data -----------------------------------------------------------------------------

@dataclass
class DeviceLink:
    id: UUID
    name: str
    catalog_number: str
    vendor: str


@dataclass
class TraceContext:
    machine_id: UUID
    machine_name: str
    index: Any = None                                    # parser LogicIndex, or None
    formats: list[str] = field(default_factory=list)     # document kinds of the machine's imports
    alarm_map: list[ft.AlarmMapEntry] = field(default_factory=list)
    alarm_map_available: bool = False
    fault_text: Optional[str] = None
    values: list[ft.LiveValue] = field(default_factory=list)
    live_connected: bool = False
    devices: list[DeviceLink] = field(default_factory=list)


def _alarm_map(s: Any, machine_id: UUID) -> tuple[list[ft.AlarmMapEntry], bool]:
    """Brief 91's HMI alarm map, when that store is on this build (feature check)."""
    import store

    repo = getattr(store, "alarm_maps", None)
    lister = getattr(repo, "list", None) or getattr(repo, "list_for_machine", None)
    if lister is None:
        return [], False
    try:
        got = lister(s, machine_id)
        rows = getattr(got, "items", got)
        out = []
        for r in rows:
            code, tag = getattr(r, "fault_code", None), getattr(r, "tag", None)
            if code and tag:
                out.append(ft.AlarmMapEntry(fault_code=str(code), tag=str(tag), bit=getattr(r, "bit", None),
                                            text=getattr(r, "alarm_text", None) or getattr(r, "text", None),
                                            source=getattr(r, "source_file", None) or getattr(r, "source", None)))
        return out, True
    except Exception as exc:  # noqa: BLE001 - no alarm map: tags are found from the program alone
        log.warning("fault_trace_alarm_map_unavailable", extra={"error_class": type(exc).__name__})
        return [], False


def _live(s: Any, machine_id: UUID, now: datetime) -> tuple[list[ft.LiveValue], bool]:
    """Latest sampled value per tag (store.process_params) and whether a collector is connected."""
    import store

    sources = list(store.live.list_sources(s, machine_id=machine_id).items)
    connected = any(src.last_seen and now - _utc(src.last_seen) <= CONNECTED_WINDOW for src in sources)
    by_name: dict[str, list[str]] = {}
    for src in sources:
        for tag, name in (src.tag_map or {}).items():
            by_name.setdefault(name or tag, []).append(tag)
    out: list[ft.LiveValue] = []
    for p in store.process_params.list_parameters(s, machine_id, limit=MAX_PARAMETERS).items:
        for tag in {p.name, *by_name.get(p.name, [])}:
            out.append(ft.LiveValue(tag=tag, value=p.last_value, ts=p.last_ts))
    return out, connected


def _utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def load_trace_context(s: Any, machine_id: UUID, tenant_id: str, code: str) -> TraceContext:
    """Program, alarm map, fault meaning and live values for one machine. Bounded; parts degrade, never fail."""
    import store
    from jobqueue import get_documents
    from parser.formats.logic_trace import build_logic_index

    machine = store.machines.get(s, machine_id)       # 404 for a missing or other-tenant machine
    stored = list(store.devices.list_by_machine(s, machine_id, limit=MAX_DEVICES).items)
    ctx = TraceContext(machine_id=machine.id, machine_name=machine.name,
                       devices=[DeviceLink(d.id, d.device.name, d.device.catalog_number, d.device.vendor)
                                for d in stored])
    formats = {d.source for d in stored if getattr(d, "source", None)}
    doc_ids = list(dict.fromkeys(d.source_document_id for d in stored if getattr(d, "source_document_id", None)))
    programs_read = 0
    for doc_id in doc_ids[:MAX_DOCUMENTS]:
        try:
            doc = store.documents.get(s, doc_id)
            kind = getattr(doc, "kind", None)
            if kind:
                formats.add(kind)
            if kind not in ("l5x", None) or programs_read >= MAX_PROGRAMS or (ctx.index and ctx.index.has_logic):
                continue
            programs_read += 1
            ref = doc.storage_ref
            if ref.startswith(f"{tenant_id}/"):        # machine ingest stores "<tenant>/<ref>"
                ref = ref[len(tenant_id) + 1:]
            raw = get_documents().get(ref, tenant_id)
            if len(raw) > MAX_PROGRAM_BYTES:
                continue
            ix = build_logic_index(raw)
            if ctx.index is None or (ix.has_logic and not ctx.index.has_logic):
                ctx.index = ix
        except store.StoreNotFound:
            continue
        except Exception as exc:  # noqa: BLE001 - not an L5X or unreadable: "logic not imported"
            log.warning("fault_trace_program_unreadable", extra={"error_class": type(exc).__name__})
    ctx.formats = sorted(formats)

    ctx.alarm_map, ctx.alarm_map_available = _alarm_map(s, machine_id)
    try:
        rows = store.fault_codes.lookup(s, machine_id, code) if code else []
        ctx.fault_text = next((r.meaning for r in rows if r.meaning), None)
    except Exception as exc:  # noqa: BLE001 - no fault library: match from the program alone
        log.warning("fault_trace_library_unavailable", extra={"error_class": type(exc).__name__})
    try:
        ctx.values, ctx.live_connected = _live(s, machine_id, datetime.now(timezone.utc))
    except Exception as exc:  # noqa: BLE001 - no live data: the trace is shown without values
        log.warning("fault_trace_live_unavailable", extra={"error_class": type(exc).__name__})
    return ctx


def get_trace_loader() -> Callable[[Any, UUID, str], TraceContext]:
    """Overridable in tests. Returns (principal, machine_id, code) -> TraceContext."""
    def _load(principal, machine_id: UUID, code: str) -> TraceContext:
        with tenant_db(principal) as s:
            return load_trace_context(s, machine_id, principal.tenant_id, code)
    return _load


@dataclass
class WatchResult:
    available: bool
    tags: list[str]
    expires_at: Optional[datetime] = None


def get_watcher() -> Callable[[Any, UUID, list[str]], WatchResult]:
    """Overridable in tests. Adds tags to brief 91's collector watch list (reason fault_trace, 60 min TTL)."""
    def _watch(principal, machine_id: UUID, tags: list[str]) -> WatchResult:
        import store

        repo = getattr(store, "live_watch", None)
        if repo is None or not hasattr(repo, "add"):
            return WatchResult(available=False, tags=tags)
        with tenant_db(principal) as s:
            store.machines.get(s, machine_id)
            repo.add(s, machine_id, tags, WATCH_REASON, ttl_minutes=ft.WATCH_TTL_MINUTES)
        return WatchResult(available=True, tags=tags,
                           expires_at=datetime.now(timezone.utc) + timedelta(minutes=ft.WATCH_TTL_MINUTES))
    return _watch


def get_explain_llm():
    """The provider, or None when none is configured (the explanation then comes from the trace alone)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


# ---- schemas ----------------------------------------------------------------------------------

class PartLink(BaseModel):
    module: str
    catalog_number: Optional[str] = None
    vendor: Optional[str] = None
    device_id: Optional[UUID] = Field(default=None, description="The machine's device record, for the device page")
    effect: str


class FaultTraceOut(ft.FaultTrace):
    machine_id: UUID
    machine_name: str
    formats: list[str]
    alarm_map_available: bool
    part_links: list[PartLink]
    snapshot: dict[str, Any] = Field(description="Compact copy to attach to an incident timeline event")
    read_only_note: str = ("Read-only: values come from the collector's read-only subscription. Nothing here "
                           "writes to the PLC.")


class TraceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=80)
    tag: Optional[str] = Field(default=None, max_length=200)


class WatchOut(BaseModel):
    machine_id: UUID
    available: bool
    reason: str = WATCH_REASON
    ttl_minutes: int = ft.WATCH_TTL_MINUTES
    tags: list[str]
    expires_at: Optional[datetime] = None
    message: str


class SafetyOut(BaseModel):
    key: str
    text: str
    source: str


class ExplainOut(BaseModel):
    machine_id: UUID
    fault_code: str
    tag: Optional[str]
    label: str
    ai_status: str
    summary: str
    right_now: str
    checks: list[str]
    citations: list[str]
    safety: list[SafetyOut]
    dropped: int


# ---- helpers ----------------------------------------------------------------------------------

def _need_read(principal) -> None:
    if not principal.has_scope("plant:read"):
        raise HTTPException(403, "Missing scope: plant:read")


def _trace(ctx: TraceContext, code: str, tag: Optional[str]) -> ft.FaultTrace:
    return ft.build_fault_trace(ctx.index, code, alarm_map=ctx.alarm_map, fault_text=ctx.fault_text, tag=tag,
                                values=ctx.values, live_connected=ctx.live_connected, formats=ctx.formats)


def trace_out(ctx: TraceContext, t: ft.FaultTrace) -> FaultTraceOut:
    by_name = {d.name.casefold(): d for d in ctx.devices}
    links = []
    for p in t.parts:
        dev = by_name.get(p.module.casefold())
        links.append(PartLink(module=p.module, catalog_number=p.catalog_number, vendor=p.vendor,
                              device_id=dev.id if dev else None, effect=p.effect))
    return FaultTraceOut(**t.model_dump(), machine_id=ctx.machine_id, machine_name=ctx.machine_name,
                         formats=ctx.formats, alarm_map_available=ctx.alarm_map_available, part_links=links,
                         snapshot=ft.snapshot(t))


def _clean(code: str) -> str:
    code = (code or "").strip()
    if not code:
        raise HTTPException(422, "code is required")
    return code


# ---- routes -----------------------------------------------------------------------------------

@router.get("/machines/{machine_id}/fault-trace", response_model=FaultTraceOut)
async def fault_trace(machine_id: UUID,
                      code: str = Query(min_length=1, max_length=80, description="Fault code as the HMI shows it"),
                      tag: Optional[str] = Query(default=None, max_length=200,
                                                 description="Pick one tag when the code is ambiguous"),
                      principal=Depends(require("plant:read")),
                      loader=Depends(get_trace_loader)) -> FaultTraceOut:
    _need_read(principal)
    code = _clean(code)
    ctx = await run_in_threadpool(loader, principal, machine_id, code)
    t = _trace(ctx, code, tag)
    log.info("fault_trace", extra={"event": "fault_trace", "status": t.status, "setters": len(t.setters),
                                   "live": t.live.connected, "stale": t.live.stale})
    return trace_out(ctx, t)


@router.post("/machines/{machine_id}/fault-trace/watch", response_model=WatchOut)
async def fault_trace_watch(machine_id: UUID, body: TraceIn, principal=Depends(require("plant:read")),
                            loader=Depends(get_trace_loader), watcher=Depends(get_watcher)) -> WatchOut:
    _need_read(principal)
    code = _clean(body.code)
    ctx = await run_in_threadpool(loader, principal, machine_id, code)
    t = _trace(ctx, code, body.tag)
    if t.status != "ok" or not t.watch_tags:
        return WatchOut(machine_id=machine_id, available=False, tags=[],
                        message=t.message or "No tags to watch for this fault.")
    res = await run_in_threadpool(watcher, principal, machine_id, t.watch_tags)
    msg = (f"The collector will read {len(res.tags)} tags for {ft.WATCH_TTL_MINUTES} minutes (read-only)."
           if res.available else "Live watch is not available on this server yet: values show when the "
                                 "collector already samples these tags.")
    log.info("fault_trace.watch", extra={"event": "fault_trace.watch", "tags": len(res.tags),
                                         "available": res.available})
    return WatchOut(machine_id=machine_id, available=res.available, tags=res.tags, expires_at=res.expires_at,
                    message=msg)


@router.post("/machines/{machine_id}/fault-trace/explain", response_model=ExplainOut)
async def fault_trace_explain(machine_id: UUID, body: TraceIn, principal=Depends(require("ai:use")),
                              loader=Depends(get_trace_loader), llm=Depends(get_explain_llm)) -> ExplainOut:
    from ai.features.rung_explain import explain_rung

    _need_read(principal)
    if not principal.has_scope("ai:use"):
        raise HTTPException(403, "Missing scope: ai:use")
    code = _clean(body.code)
    ctx = await run_in_threadpool(loader, principal, machine_id, code)
    t = _trace(ctx, code, body.tag)
    started = time.monotonic()
    e = await run_in_threadpool(explain_rung, llm, t)
    _log_usage(principal, e, int((time.monotonic() - started) * 1000))
    return ExplainOut(machine_id=machine_id, fault_code=code, tag=t.tag, label=e.label, ai_status=e.ai_status,
                      summary=e.summary, right_now=e.right_now, checks=e.checks, citations=e.citations,
                      safety=[SafetyOut(**s.model_dump()) for s in e.safety], dropped=e.dropped)


def _log_usage(principal: Any, e: Any, latency_ms: int) -> None:
    import store
    from ai.features.rung_explain import FEATURE

    from .. import db

    if not e.model or not (e.usage.input_tokens or e.usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=e.model,
                                      input_tokens=e.usage.input_tokens, output_tokens=e.usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


__all__ = ["DeviceLink", "ExplainOut", "FaultTraceOut", "TraceContext", "WatchOut", "WatchResult",
           "get_explain_llm", "get_trace_loader", "get_watcher", "load_trace_context", "router", "trace_out"]
