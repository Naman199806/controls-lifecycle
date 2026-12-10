"""SOP draft from a proven fix (brief 158).

GET  /machines/{id}/sop-candidates          "Make this an SOP": the machine's faults fixed the same way 3+ times
                                            in 6 months with no SOP yet (rule sop_from_fix.repeat_fix.v1)
GET  /lines/{id}/sop-candidates             the same for every machine on a line (Line main)
POST /machines/{id}/sop-candidates/draft    draft the SOP for one fault: LOTO first, steps cited from the fixes,
                                            stored as a DRAFT in brief 95's SOP store; never published here

A fixed rule picks the fixes; the model only words the steps and every step must cite a fix; an engineer edits and
approves in the SOP editor (POST /sops/{id}/status needs review:write and rules.sop). Read-only toward PLCs, MES and
CMMS: fixes are read from incidents (brief 88) and imported work orders.
"""
from __future__ import annotations

import importlib
import logging
import time
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from rules.sop import SopDoc

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["sop-from-fix"])
log = logging.getLogger("api.sop_from_fix")

MAX_PAGES = 3                 # 3 x 200 incidents / work orders per machine, newest first
PAGE = 200
MAX_EVENTS = 150
MAX_MACHINES = 200
MAX_NOTES = 12
NOTE_KINDS = ("action", "check")
INCIDENT_WO_FORMAT = "incident"         # work orders made from incident actions: the incident already counts


# ---- schemas ------------------------------------------------------------------------------------

class SopFromFixFixOut(BaseModel):
    id: str = Field(description="What a draft cites: inc:<uuid> or wo:<uuid>")
    source: Literal["incident", "work_order"]
    title: str
    fixed_at: datetime
    minutes: Optional[int] = None
    parts: list[str] = Field(default_factory=list)
    href: Optional[str] = None


class SopFromFixCandidateOut(BaseModel):
    machine_id: UUID
    machine_name: Optional[str] = None
    line_id: Optional[UUID] = None
    fault_code: str
    way: Literal["part", "summary"]
    way_value: str
    count: int
    first_at: datetime
    last_at: datetime
    median_minutes: Optional[int] = None
    reason: str
    has_loto: bool
    rule_id: str
    rule_source: str
    fixes: list[SopFromFixFixOut]


class SopFromFixCandidateList(BaseModel):
    items: list[SopFromFixCandidateOut]
    rule_id: str
    rule_source: str
    min_fixes: int
    window_days: int


class SopFromFixDraftIn(BaseModel):
    fault_code: str = Field(min_length=1, max_length=100)


class SopFromFixDraftOut(BaseModel):
    sop_id: UUID
    line_id: UUID
    machine_id: UUID
    fault_code: str
    title: str
    status: Literal["draft"] = Field(description="Always draft: an engineer edits and approves it in the SOP editor")
    href: str
    ai_status: Literal["ok", "not_configured", "failed", "no_evidence", "skipped"]
    message: Optional[str] = None
    label: str
    steps: int
    cited_fixes: int
    dropped: int
    has_loto: bool
    manual_pages: int


# ---- dependencies -------------------------------------------------------------------------------

def _mod(name: str):
    import store

    mod = getattr(store, name, None)
    if mod is None:
        try:
            mod = importlib.import_module(f"store.{name}")
        except ImportError:
            mod = None
    return mod


def _need(name: str, what: str):
    mod = _mod(name)
    if mod is None:
        raise HTTPException(503, f"{what} are not available on this server yet")
    return mod


def get_now() -> datetime:
    return datetime.now(timezone.utc)


def get_sop_from_fix_llm():
    """The provider, or None when none is configured (the draft then keeps the record's frame only)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.sop_from_fix import FEATURE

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


# ---- the record as fixes ------------------------------------------------------------------------

def _aware(d: Optional[datetime]) -> Optional[datetime]:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _current(events: list[Any]) -> list[Any]:
    superseded = {getattr(e, "corrects", None) for e in events} - {None}
    return [e for e in events if e.id not in superseded and getattr(e, "superseded_by", None) is None][:MAX_EVENTS]


def _manual_index(s: Any, machine_id: UUID) -> dict[str, Any]:
    """Confirmed fault-code rows of the machine by id: the manual page a fix cited through ``fault_code_id``."""
    from ai.features.sop_from_fix import ManualPage

    fc = _mod("fault_codes")
    if fc is None:
        return {}
    try:
        got = fc.list_for_machine(s, machine_id)
    except Exception as exc:  # noqa: BLE001 - a missing library never blocks the candidates
        log.warning("sop_from_fix_manuals_failed", extra={"error_class": type(exc).__name__})
        return {}
    out = {}
    for r in got:
        doc, page = getattr(r, "source_document_id", None), getattr(r, "page", None)
        if getattr(r, "id", None) is not None and doc is not None and isinstance(page, int) and page > 0:
            out[str(r.id)] = ManualPage(document_id=str(doc), page=page, filename=getattr(r, "document_filename", None),
                                        code=getattr(r, "code", None))
    return out


def _confirmed_summaries(s: Any, incident_ids: list[UUID]) -> dict[str, str]:
    """Brief 155's confirmed job summaries per incident, when that store is on this server. Drafts never count."""
    jn = _mod("job_notes")
    fn = getattr(jn, "confirmed_summaries", None) if jn is not None else None
    if fn is None or not incident_ids:
        return {}
    try:
        return {str(k): v for k, v in (fn(s, incident_ids) or {}).items() if isinstance(v, str) and v.strip()}
    except Exception as exc:  # noqa: BLE001
        log.warning("sop_from_fix_summaries_failed", extra={"error_class": type(exc).__name__})
        return {}


def _incident_fixes(s: Any, machine_id: UUID, since: datetime, manuals: dict[str, Any]) -> list[Any]:
    from ai.features.sop_from_fix import Fix

    inc = _mod("incidents")
    if inc is None or not hasattr(inc, "list_incidents"):
        return []
    found: list[Any] = []
    cursor = None
    for _ in range(MAX_PAGES):
        page = inc.list_incidents(s, status=["resolved", "closed"], machine_id=machine_id, cursor=cursor, limit=PAGE)
        found.extend(page.items)
        cursor = page.next_cursor
        oldest = min((_aware(i.started_at) for i in page.items), default=None)
        if not cursor or (oldest is not None and oldest < since):
            break
    summaries = _confirmed_summaries(s, [i.id for i in found if i.fault_code])
    out = []
    for i in found:
        fixed_at = _aware(getattr(i, "resolved_at", None) or getattr(i, "closed_at", None))
        if not i.fault_code or fixed_at is None or fixed_at < since:
            continue
        notes: list[str] = []
        fix_text = getattr(i, "fix_text", None)
        if fix_text:
            notes.append(fix_text.strip())
        parts: list[str] = []
        pages: list[Any] = []
        for e in _current(list(inc.list_events(s, i.id))):
            data = getattr(e, "data", None) or {}
            if e.kind == "part_used":
                cat = data.get("raw") or data.get("catalog")
                if isinstance(cat, str) and cat.strip() and cat.strip() not in parts:
                    parts.append(cat.strip()[:80])
                if e.text:
                    notes.append(f"Part used: {e.text}")
            elif e.kind in NOTE_KINDS and getattr(e, "result", None) == "worked" and e.text:
                notes.append(e.text)
            ref = data.get("fault_code_id")
            if isinstance(ref, str) and ref in manuals and manuals[ref] not in pages:
                pages.append(manuals[ref])
        started = _aware(i.started_at)
        minutes = int((fixed_at - started).total_seconds() // 60) if started and fixed_at >= started else None
        out.append(Fix(id=f"inc:{i.id}", source="incident", machine_id=str(machine_id), fault_code=i.fault_code,
                       fixed_at=fixed_at, title=i.title, notes=tuple(n[:400] for n in notes[:MAX_NOTES]),
                       parts=tuple(parts[:10]), minutes=minutes, summary=summaries.get(str(i.id)),
                       manual_pages=tuple(pages), href=f"/incidents/{i.id}"))
    return out


def _work_order_fixes(s: Any, machine_id: UUID, since: datetime) -> list[Any]:
    from ai.features.sop_from_fix import Fix

    wo = _mod("work_orders")
    if wo is None or not hasattr(wo, "list_by_machine"):
        return []
    out = []
    cursor = None
    for _ in range(MAX_PAGES):
        page = wo.list_by_machine(s, machine_id, cursor=cursor, limit=PAGE)
        for w in page.items:
            closed = _aware(getattr(w, "closed_at", None))
            if (closed is None or closed < since or not w.failure_code or not getattr(w, "is_failure", True)
                    or getattr(w, "source_format", None) == INCIDENT_WO_FORMAT):
                continue
            part = getattr(w, "raw_part_ref", None) or getattr(w, "part_ref", None)
            out.append(Fix(id=f"wo:{w.id}", source="work_order", machine_id=str(machine_id), fault_code=w.failure_code,
                           fixed_at=closed, title=(w.description or f"Work order {w.external_id}")[:200],
                           notes=(w.description[:400],) if w.description else (),
                           parts=(part.strip()[:80],) if part and part.strip() else (),
                           minutes=w.downtime_minutes, href=f"/work-orders?q={w.external_id}" if w.external_id else None))
        cursor = page.next_cursor
        oldest = min((_aware(w.opened_at) for w in page.items if w.opened_at), default=None)
        if not cursor or (oldest is not None and oldest < since):
            break
    return out


def _existing_sops(s: Any, line_id: UUID, machine_id: UUID) -> list[tuple[str, Optional[str]]]:
    sops = _mod("sops")
    if sops is None:
        return []
    out: list[tuple[str, Optional[str]]] = []
    cursor = None
    for _ in range(MAX_PAGES):
        page = sops.list_for_line(s, line_id, kind="sop", machine_id=machine_id, cursor=cursor, limit=PAGE)
        out.extend((str(x.machine_id), x.fault_code) for x in page.items if x.machine_id and x.fault_code)
        cursor = page.next_cursor
        if not cursor:
            break
    return out


def _loto(s: Any, machine: Any) -> Optional[Any]:
    from ai.features.sop_from_fix import LotoProcedure

    audit = _mod("audit")
    if audit is None or not hasattr(audit, "get_template"):
        return None
    try:
        t = audit.get_template(s, machine.id)
    except Exception as exc:  # noqa: BLE001 - no template is "no LOTO procedure on file", never an error
        log.warning("sop_from_fix_loto_failed", extra={"error_class": type(exc).__name__})
        return None
    if t is None or not getattr(t, "energy_sources", None):
        return None
    return LotoProcedure(id=str(t.id), href=f"/lines/{machine.line_id}/loto",
                         sources=tuple((e.label, e.isolation_point) for e in t.energy_sources))


def _machine_candidates(s: Any, machine: Any, now: datetime) -> tuple[list[Any], list[Any], Optional[Any]]:
    """(candidates, fixes, LOTO procedure) for one machine."""
    from datetime import timedelta

    from ai.features.sop_from_fix import WINDOW_DAYS, find_candidates

    since = now - timedelta(days=WINDOW_DAYS)
    fixes = (_incident_fixes(s, machine.id, since, _manual_index(s, machine.id))
             + _work_order_fixes(s, machine.id, since))
    if not fixes:
        return [], [], None
    existing = _existing_sops(s, machine.line_id, machine.id) if machine.line_id else []
    cands = find_candidates(fixes, existing_sops=existing, now=now)
    return cands, fixes, (_loto(s, machine) if cands else None)


def _candidate_out(c: Any, machine: Any, loto: Optional[Any]) -> SopFromFixCandidateOut:
    from ai.features.sop_from_fix import RULE_SOURCE

    return SopFromFixCandidateOut(
        machine_id=machine.id, machine_name=getattr(machine, "name", None), line_id=machine.line_id,
        fault_code=c.fault_code, way=c.way, way_value=c.way_value, count=c.count, first_at=c.first_at,
        last_at=c.last_at, median_minutes=c.median_minutes, reason=c.reason, has_loto=loto is not None,
        rule_id=c.rule_id, rule_source=RULE_SOURCE,
        fixes=[SopFromFixFixOut(id=f.id, source=f.source, title=f.title, fixed_at=f.fixed_at, minutes=f.minutes,
                                parts=list(f.parts), href=f.href) for f in c.fixes])


def _list(items: list[SopFromFixCandidateOut]) -> SopFromFixCandidateList:
    from ai.features.sop_from_fix import MIN_FIXES, RULE_ID, RULE_SOURCE, WINDOW_DAYS

    return SopFromFixCandidateList(items=items, rule_id=RULE_ID, rule_source=RULE_SOURCE, min_fixes=MIN_FIXES,
                                   window_days=WINDOW_DAYS)


# ---- routes -------------------------------------------------------------------------------------

@router.get("/machines/{machine_id}/sop-candidates", response_model=SopFromFixCandidateList)
def machine_sop_candidates(machine_id: UUID, principal=Depends(require("plant:read")),
                           now: datetime = Depends(get_now)) -> SopFromFixCandidateList:
    import store

    with tenant_db(principal) as s:
        m = store.machines.get(s, machine_id)
        cands, _, loto = _machine_candidates(s, m, now)
    return _list([_candidate_out(c, m, loto) for c in cands])


@router.get("/lines/{line_id}/sop-candidates", response_model=SopFromFixCandidateList)
def line_sop_candidates(line_id: UUID, principal=Depends(require("plant:read")),
                        now: datetime = Depends(get_now)) -> SopFromFixCandidateList:
    import store

    items: list[SopFromFixCandidateOut] = []
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        machines = store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items
        for m in machines:
            cands, _, loto = _machine_candidates(s, m, now)
            items.extend(_candidate_out(c, m, loto) for c in cands)
    items.sort(key=lambda x: (-x.count, -x.last_at.timestamp(), x.machine_name or "", x.fault_code))
    return _list(items)


@router.post("/machines/{machine_id}/sop-candidates/draft", response_model=SopFromFixDraftOut, status_code=201)
def draft_sop_from_fix(machine_id: UUID, body: SopFromFixDraftIn, principal=Depends(require("plant:write")),
                       llm=Depends(get_sop_from_fix_llm), now: datetime = Depends(get_now)) -> SopFromFixDraftOut:
    import store
    from ai.features.sop_from_fix import FEATURE, candidate_for, draft_from_fixes

    sops = _need("sops", "SOPs")
    with tenant_db(principal) as s:
        m = store.machines.get(s, machine_id)
        if not m.line_id:
            raise HTTPException(422, "The machine is on no line; SOPs belong to a line")
        _, fixes, _ = _machine_candidates(s, m, now)
        existing = _existing_sops(s, m.line_id, m.id)
        c = candidate_for(fixes, machine_id=str(m.id), fault_code=body.fault_code, existing_sops=existing, now=now)
        if c is None:
            raise HTTPException(409, "Not a candidate: this fault needs the same fix 3 times in 6 months on this "
                                     "machine and no SOP for it yet")
        loto = _loto(s, m)
    use_ai = llm if principal.has_scope("ai:use") else None
    started = time.monotonic()
    d = draft_from_fixes(use_ai, c, machine_name=getattr(m, "name", None), loto=loto)
    _log_usage(principal, d.model, d.usage, int((time.monotonic() - started) * 1000))
    meta = d.meta()
    if llm is not None and use_ai is None:
        meta.update(ai_status="skipped", message="Your access has no ai:use scope, so the AI did not word the steps.")
    try:
        doc = SopDoc.model_validate(d.doc)
    except ValidationError as e:       # passed the post-checks; still never trusted further than the shape
        first = e.errors()[0]
        raise HTTPException(422, f"Invalid draft at {'.'.join(str(x) for x in first.get('loc', ()))}") from None
    newest_incident = next((f.id[4:] for f in c.fixes if f.source == "incident"), None)
    with tenant_db(principal) as s:
        x = sops.create(s, sops.SopIn(
            line_id=m.line_id, kind="sop", title=d.title, machine_id=m.id, fault_code=c.fault_code,
            content=doc.model_dump(mode="json"), source_incident_id=UUID(newest_incident) if newest_incident else None,
            draft_meta=meta))
    log.info("sop_from_fix_drafted", extra={"event": FEATURE, "code": meta["ai_status"]})
    return SopFromFixDraftOut(
        sop_id=x.id, line_id=x.line_id, machine_id=m.id, fault_code=c.fault_code, title=x.title, status="draft",
        href=f"/lines/{x.line_id}/sops/{x.id}", ai_status=meta["ai_status"], message=meta.get("message"),
        label=d.label, steps=len(doc.steps), cited_fixes=c.count, dropped=len(d.dropped), has_loto=loto is not None,
        manual_pages=len(d.manual_pages))
