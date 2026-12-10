"""Job brief before, job summary after (brief 155): every stop, solved once.

GET  /incidents/{incident_id}/job-brief           at most 5 cited lines for an open (or any) stop
GET  /work-orders/{work_order_id}/job-brief       the same for a work order
GET  /incidents/{incident_id}/job-summary         the stop's confirmed summary, else its newest draft
POST /incidents/{incident_id}/job-summary/draft   draft 2 to 4 cited sentences from the fix log (stop resolved/closed)
POST /job-summaries/{summary_id}/confirm          a person confirms (as drafted or edited); only now it is filed to
                                                  line main under the machine and fault code

Records for the brief are picked by a fixed rule (``ai.features.job_brief.select_records``); AI only writes the
sentences, and only for callers with ``ai:use`` and a configured provider; otherwise fixed templates write them.
Every line cites a record it was given; the safety line is fixed text. A draft never reaches line main.
Read-only toward the plant: nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Literal, Optional
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["job-notes"])
log = logging.getLogger("api.job_notes")

Language = Literal["en", "es"]
Slot = Literal["meaning", "fixes", "part", "back_up", "safety"]


# ---- schemas ----------------------------------------------------------------------------------------

class JobBriefRecordOut(BaseModel):
    ref: str = Field(description="kind:id of the record, e.g. incident:<id>, storeroom_item:<id>")
    slot: Slot
    kind: str
    title: str
    href: str


class JobBriefLineOut(BaseModel):
    slot: Slot
    slot_label: str
    text: str
    origin: Literal["ai", "rules"] = Field(description="ai: written by AI from the records; rules: fixed template")
    cites: list[str] = Field(description="refs of the records this line rests on; always among `records`")
    source_text: Optional[str] = Field(default=None, description="Safety in Spanish: the English source sentence")


class JobBriefOut(BaseModel):
    stop_kind: Literal["incident", "work_order"]
    stop_id: UUID
    title: str
    machine_name: Optional[str]
    fault_code: Optional[str]
    is_open: bool
    language: Language
    label: str
    rule: str
    ai_status: Literal["ok", "not_configured", "failed", "no_records"]
    message: Optional[str]
    lines: list[JobBriefLineOut]
    records: list[JobBriefRecordOut]
    dropped: list[str]


class JobSummarySentenceOut(BaseModel):
    text: str
    cites: list[str] = Field(description="incident event ids")


class JobSummaryOut(BaseModel):
    id: UUID
    incident_id: UUID
    status: Literal["draft", "confirmed", "superseded"]
    origin: Literal["ai", "rules"]
    label: str
    language: Language
    draft_text: str
    sentences: list[JobSummarySentenceOut]
    text: Optional[str] = Field(description="The confirmed text (null while a draft)")
    edited: bool
    confirmed_by_name: Optional[str]
    confirmed_at: Optional[datetime]
    filed: bool = Field(description="True once filed to line main (only a confirmed summary is)")
    line_main_href: Optional[str]
    created_at: datetime


class JobSummaryView(BaseModel):
    incident_id: UUID
    stop_closed: bool = Field(description="A summary can be drafted once the stop is resolved or closed")
    summary: Optional[JobSummaryOut]


class JobSummaryDraftIn(BaseModel):
    language: Optional[str] = Field(default=None, max_length=16, description="en | es (es-MX etc. accepted)")


class JobSummaryDraftOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_events"]
    message: Optional[str]
    dropped: list[str]
    summary: Optional[JobSummaryOut]


class JobSummaryConfirmIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    text: Optional[str] = Field(default=None, min_length=1, max_length=4000,
                                description="The edited text; omit to confirm the draft as it is")


# ---- helpers ----------------------------------------------------------------------------------------

def get_job_notes_llm():
    """The provider, or None when none is configured (templates write the lines then)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _llm_for(principal: Any, llm: Any) -> Any:
    return llm if "ai:use" in principal.scopes else None


def _log_usage(principal: Any, feature: str, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=feature, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _language(raw: Optional[str]) -> str:
    from ai.features.job_brief import normalize_language

    return normalize_language(raw)


def _stop_href(kind: str, id_: Any) -> str:
    return f"/incidents/{id_}" if kind == "incident" else f"/work-orders?wo={id_}"


def to_ai_inputs(inp: Any, *, back_up: Any = None) -> tuple[Any, list[Any]]:
    """Store facts -> the fixed selection rule's records. Pure (no database), so it is tested on its own."""
    from ai.features import job_brief as jb

    st = inp.stop
    mid = str(st.machine_id) if st.machine_id else None
    line = str(st.line_id) if st.line_id else None
    stop = jb.StopFacts(ref=f"{st.kind}:{st.id}", machine_id=mid, machine=st.machine_name, fault_code=st.fault_code,
                        started_at=st.started_at, title=st.title)
    history = [jb.PastStop(
        ref=f"{p.kind}:{p.id}", href=_stop_href(p.kind, p.id), machine_id=str(p.machine_id) if p.machine_id else None,
        fault_code=p.fault_code, started_at=p.started_at, title=p.title, fix_text=p.fix_text,
        confirmed_summary=p.confirmed_summary,
        summary_href=f"/lines/{line}/hub/{p.summary_library_item_id}" if line and p.summary_library_item_id else None,
        parts=tuple(jb.PartUse(catalog=x.catalog, qty=x.qty, event_id=str(x.event_id) if x.event_id else None)
                    for x in p.parts),
        status=p.status) for p in inp.past]
    code_q = quote(st.fault_code or "")
    meanings = [jb.FaultMeaning(ref=f"fault_code:{m.id}", href=f"/machines/{mid}/troubleshoot?code={code_q}",
                                code=m.code, meaning=m.meaning, page=m.page, source=m.filename)
                for m in inp.meanings]
    bins = {c: jb.Bin(ref=f"storeroom_item:{b.id}", href=f"/spares?q={quote(c)}", catalog=c, bin=b.bin,
                      on_hand=b.on_hand) for c, b in inp.bins.items()}
    loto = None
    if inp.loto is not None:
        href = f"/lines/{line}/loto?machine={mid}" if line else f"/machines/{mid}"
        loto = jb.LotoProcedure(ref=f"loto_template:{inp.loto.id}", href=href,
                                energy_sources=inp.loto.energy_sources, kinds=tuple(inp.loto.kinds))
    return stop, jb.select_records(stop, history, meanings=meanings, bins=bins, loto=loto, back_up=back_up)


def back_up_time(inp: Any) -> Any:
    """Brief 152's expected back-up time for this stop, as an ``ai.features.job_brief.BackUpTime``. Not wired yet:
    brief 152 is not merged (see the PR's integration notes); until then the brief has no back-up line."""
    return None


def _brief(principal: Any, inp: Any, language: Optional[str], llm: Any) -> JobBriefOut:
    from ai.features import job_brief as jb

    stop, records = to_ai_inputs(inp, back_up=back_up_time(inp))
    lang = _language(language)
    started = time.monotonic()
    r = jb.write_brief(_llm_for(principal, llm), stop, records, lang)
    _log_usage(principal, jb.FEATURE, r.model, r.usage, int((time.monotonic() - started) * 1000))
    labels = jb.SLOT_LABELS[r.language]
    st = inp.stop
    return JobBriefOut(
        stop_kind=st.kind, stop_id=st.id, title=st.title, machine_name=st.machine_name, fault_code=st.fault_code,
        is_open=st.is_open, language=r.language, label=jb.LABEL, rule=jb.RULE, ai_status=r.ai_status,
        message=r.message,
        lines=[JobBriefLineOut(slot=ln.slot, slot_label=labels[ln.slot], text=ln.text, origin=ln.origin,
                               cites=list(ln.cites), source_text=ln.source_text) for ln in r.lines],
        records=[JobBriefRecordOut(ref=x.ref, slot=x.slot, kind=x.kind, title=x.title, href=x.href) for x in r.records],
        dropped=list(r.dropped))


def summary_out(j: Any) -> JobSummaryOut:
    from ai.features.job_brief import SUMMARY_LABEL, SUMMARY_RULES_LABEL

    sentences = [JobSummarySentenceOut(text=str(x.get("text", "")), cites=[str(c) for c in x.get("cites", [])])
                 for x in (j.body.get("sentences") or []) if isinstance(x, dict)]
    if j.status == "confirmed":
        label = f"Confirmed by {j.confirmed_by_name}" + (" (edited)" if j.edited else "")
    else:
        label = SUMMARY_LABEL if j.origin == "ai" else SUMMARY_RULES_LABEL
    href = f"/lines/{j.line_id}/hub/{j.library_item_id}" if j.library_item_id and j.line_id else None
    return JobSummaryOut(id=j.id, incident_id=j.incident_id, status=j.status, origin=j.origin, label=label,
                         language=j.language, draft_text=j.draft_text, sentences=sentences, text=j.text,
                         edited=j.edited, confirmed_by_name=j.confirmed_by_name, confirmed_at=j.confirmed_at,
                         filed=j.library_item_id is not None, line_main_href=href, created_at=j.created_at)


def _event_detail(e: Any) -> str:
    d = e.data
    if e.kind == "measurement":
        return f"{d.get('value')} {d.get('unit') or ''}".strip()
    if e.kind == "part_used":
        series = f"/{d['series']}" if d.get("series") else ""
        return f"{d.get('catalog')}{series} x{d.get('qty', 1)}"
    if e.kind == "handover":
        return f"from {d.get('from')} to {d.get('to')}"
    return ""


# ---- routes -----------------------------------------------------------------------------------------

@router.get("/incidents/{incident_id}/job-brief", response_model=JobBriefOut)
def incident_job_brief(incident_id: UUID, language: Optional[str] = Query(default=None, max_length=16),
                       principal=Depends(require("plant:read")), llm=Depends(get_job_notes_llm)) -> JobBriefOut:
    from store import job_notes

    with tenant_db(principal) as s:
        inp = job_notes.brief_inputs(s, job_notes.stop_for_incident(s, incident_id))
    return _brief(principal, inp, language, llm)


@router.get("/work-orders/{work_order_id}/job-brief", response_model=JobBriefOut)
def work_order_job_brief(work_order_id: UUID, language: Optional[str] = Query(default=None, max_length=16),
                         principal=Depends(require("plant:read")), llm=Depends(get_job_notes_llm)) -> JobBriefOut:
    from store import job_notes

    with tenant_db(principal) as s:
        inp = job_notes.brief_inputs(s, job_notes.stop_for_work_order(s, work_order_id))
    return _brief(principal, inp, language, llm)


@router.get("/incidents/{incident_id}/job-summary", response_model=JobSummaryView)
def incident_job_summary(incident_id: UUID, principal=Depends(require("plant:read"))) -> JobSummaryView:
    from store import job_notes

    with tenant_db(principal) as s:
        stop = job_notes.stop_for_incident(s, incident_id)
        cur = job_notes.current(s, incident_id)
    return JobSummaryView(incident_id=incident_id, stop_closed=not stop.is_open,
                          summary=summary_out(cur) if cur else None)


@router.post("/incidents/{incident_id}/job-summary/draft", response_model=JobSummaryDraftOut)
def draft_job_summary(incident_id: UUID, body: JobSummaryDraftIn, principal=Depends(require("plant:write")),
                      llm=Depends(get_job_notes_llm)) -> JobSummaryDraftOut:
    from ai.features import job_brief as jb
    from store import incidents, job_notes

    with tenant_db(principal) as s:
        stop = job_notes.stop_for_incident(s, incident_id)
        if stop.is_open:
            raise HTTPException(409, "Resolve the stop first: the summary is drafted from its fix log.")
        i = incidents.get(s, incident_id)
        events = incidents.list_events(s, incident_id)
    ctx = jb.JobContext(
        title=i.title, machine=i.machine_name, fault_code=i.fault_code, started_at=i.started_at,
        resolved_at=i.resolved_at, fix_text=i.fix_text,
        events=tuple(jb.LogEvent(id=str(e.id), ts=e.ts, kind=e.kind, text=e.text, result=e.result,
                                 detail=_event_detail(e), author=e.data.get("author_name"),
                                 corrected=e.superseded_by is not None) for e in events))
    started = time.monotonic()
    d = jb.draft_summary(_llm_for(principal, llm), ctx, _language(body.language))
    _log_usage(principal, jb.SUMMARY_FEATURE, d.model, d.usage, int((time.monotonic() - started) * 1000))
    if not d.sentences:
        return JobSummaryDraftOut(ai_status=d.ai_status, message=d.message, dropped=list(d.dropped), summary=None)
    with tenant_db(principal) as s:
        j = job_notes.save_draft(s, incident_id, draft_text=d.text, body=d.body(), origin=d.origin,
                                 language=d.language, model=d.model)
    return JobSummaryDraftOut(ai_status=d.ai_status, message=d.message, dropped=list(d.dropped), summary=summary_out(j))


@router.post("/job-summaries/{summary_id}/confirm", response_model=JobSummaryOut)
def confirm_job_summary(summary_id: UUID, body: JobSummaryConfirmIn,
                        principal=Depends(require("plant:write"))) -> JobSummaryOut:
    from store import job_notes

    with tenant_db(principal) as s:
        j = job_notes.confirm(s, summary_id, confirmed_by_name=body.your_name, text=body.text)
    return summary_out(j)
