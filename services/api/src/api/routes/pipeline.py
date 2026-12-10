"""Founder pipeline (brief 142): conversations to letters to pilots, in one place. Platform admins only.

Scope ``admin`` (a founder's JWT with ``admin`` in app_metadata.scopes, or an operator key); a plant user gets 403.

GET    /admin/pipeline/prospects                 prospects, oldest first (cursor paged), each with its shown stage
POST   /admin/pipeline/prospects                 add one (stage "contacted")
GET    /admin/pipeline/prospects/{id}            one prospect;  PUT: edit;  DELETE: remove
POST   /admin/pipeline/prospects/{id}/stage      contacted | conversation_held (later stages come from records)
POST   /admin/pipeline/prospects/{id}/not-now    park with a reason;  DELETE: back in the pipeline
PUT    /admin/pipeline/prospects/{id}/links      link or unlink the letter of intent, pilot plan, case study
POST   /admin/pipeline/prospects/{id}/draft      AI draft of a short first message, to copy (never sent)
GET    /admin/pipeline/summary                   deck counts from records, one line each, and "due this week"
GET    /admin/pipeline/options                   types, stages, and the records that can be linked
GET    /admin/pipeline/export.csv                every prospect as CSV
POST   /admin/pipeline/import                    prospects from CSV text (duplicates skipped)

Stage rules live in ``store.pipeline`` (deterministic). Racklore never emails or messages a prospect. Nothing here
writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from ai.core.llm import LLMClient
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from ..db import get_engine
from ..deps import get_llm_dep, require

router = APIRouter(tags=["pipeline"])

ADMIN = Depends(require("admin"))
MAX_CSV_CHARS = 1_000_000
PipelineKind = Literal["plant", "manufacturing_group", "integrator", "investor_intro"]
PipelineStage = Literal["contacted", "conversation_held", "loi_sent", "loi_signed", "pilot_live",
                        "case_study_approved", "not_now"]
PipelineHandStage = Literal["contacted", "conversation_held"]


def _repo():
    from store import pipeline  # not re-exported by store/__init__ (see PR integration notes)

    return pipeline


def _draft_feature():
    from ai.features import outreach_draft

    return outreach_draft


@contextmanager
def admin_session() -> Iterator[Any]:
    """Service session: the table has no tenant and no RLS policy (platform admins only). Overridable in tests."""
    import store

    with store.service_session(get_engine()) as ss:
        yield ss


def get_pipeline_now() -> datetime:
    """Overridable in tests: 'today' for stage dates and the due-this-week list."""
    return datetime.now(timezone.utc)


def optional_llm(request: Request) -> Optional[LLMClient]:
    """The configured LLM, or None (the draft is optional). Resolves overrides so tests inject FakeLLM."""
    provider = request.app.dependency_overrides.get(get_llm_dep, get_llm_dep)
    try:
        return provider()
    except HTTPException:
        return None


def _need_admin(principal: Any) -> None:
    """Belt and braces: the dependency already checked the scope; a platform admin holds `admin`."""
    if not principal.has_scope("admin"):
        raise HTTPException(403, "Not allowed to perform this action")


def _by(principal: Any) -> Optional[UUID]:
    try:
        return UUID(str(principal.user_id)) if principal.user_id else None
    except ValueError:
        return None


# ---- models -----------------------------------------------------------------------------------------------------

class PipelineProspectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    organisation: str = Field(min_length=1, max_length=200)
    kind: PipelineKind
    person_name: Optional[str] = Field(None, max_length=200)
    person_role: Optional[str] = Field(None, max_length=200)
    city: Optional[str] = Field(None, max_length=120)
    state: Optional[str] = Field(None, max_length=120)
    source: Optional[str] = Field(None, max_length=200, description="Where the lead came from")
    notes: Optional[str] = Field(None, max_length=4000)
    next_action: Optional[str] = Field(None, max_length=300)
    next_action_on: Optional[date] = None


class PipelineStageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: PipelineHandStage
    on: Optional[date] = Field(None, description="When the conversation was held; default today")


class PipelineNotNowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)


class PipelineLinksIn(BaseModel):
    """Give a field to link (an id) or unlink (null); leave it out to keep it."""
    model_config = ConfigDict(extra="forbid")
    loi_id: Optional[UUID] = None
    plan_id: Optional[UUID] = None
    case_study_id: Optional[UUID] = None


class PipelineImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv: str = Field(min_length=1, max_length=MAX_CSV_CHARS)


class PipelineLinksOut(BaseModel):
    loi_id: Optional[UUID]
    loi_status: Optional[str]
    loi_label: Optional[str]
    loi_signed_on: Optional[date]
    plan_id: Optional[UUID]
    plan_status: Optional[str]
    plan_label: Optional[str]
    plan_start: Optional[date]
    plan_end: Optional[date]
    case_study_id: Optional[UUID]
    case_study_status: Optional[str]
    case_study_label: Optional[str]
    case_study_from_plan: bool = Field(description="Found through the linked pilot plan, not linked by hand")


class PipelineProspectOut(BaseModel):
    id: UUID
    organisation: str
    kind: PipelineKind
    person_name: Optional[str]
    person_role: Optional[str]
    city: Optional[str]
    state: Optional[str]
    source: Optional[str]
    notes: Optional[str]
    stage: PipelineStage = Field(description="Shown stage: the hand stage or what the linked records prove")
    stage_from_record: bool = Field(description="True when a linked letter, pilot or case study set the stage")
    hand_stage: PipelineHandStage
    conversation_on: Optional[date]
    not_now_reason: Optional[str]
    not_now_on: Optional[date]
    next_action: Optional[str]
    next_action_on: Optional[date]
    overdue: bool
    links: PipelineLinksOut
    created_at: datetime
    updated_at: datetime


class PipelinePageOut(BaseModel):
    items: list[PipelineProspectOut]
    next_cursor: Optional[str]


class PipelineCountsOut(BaseModel):
    prospects: int
    conversations_held: int
    lois_sent: int
    lois_signed: int
    pilots_live: int
    pilots_completed: int
    case_studies_approved: int
    by_stage: dict[str, int]


class PipelineSummaryOut(BaseModel):
    counts: PipelineCountsOut
    deck_lines: list[str] = Field(description="One plain line per count, from records only")
    deck_text: str = Field(description="deck_lines joined with newlines, for the copy button")
    due: list[PipelineProspectOut] = Field(description="Next actions due within 7 days, overdue first")
    due_days: int
    today: date


class PipelineLabelOut(BaseModel):
    key: str
    label: str


class PipelineLinkOptionOut(BaseModel):
    id: UUID
    label: str
    status: str
    detail: Optional[str]
    linked_to: Optional[UUID]


class PipelineOptionsOut(BaseModel):
    kinds: list[PipelineLabelOut]
    stages: list[PipelineLabelOut]
    hand_stages: list[str]
    lois: list[PipelineLinkOptionOut]
    plans: list[PipelineLinkOptionOut]
    case_studies: list[PipelineLinkOptionOut]
    csv_columns: list[str]


class PipelineImportLineOut(BaseModel):
    line: int
    reason: str


class PipelineImportOut(BaseModel):
    created: int
    items: list[PipelineProspectOut]
    skipped: list[PipelineImportLineOut]
    notes: list[PipelineImportLineOut]


class PipelineDraftOut(BaseModel):
    status: Literal["ok", "not_configured", "failed", "rejected"]
    subject: str
    body: str
    message: Optional[str]
    label: str
    sent_by_racklore: bool = Field(False, description="Always false: the founder copies and sends it")


# ---- helpers ----------------------------------------------------------------------------------------------------

def _out(p: Any, today: date) -> PipelineProspectOut:
    r = _repo()
    stage = r.stage_of(p)
    lk = p.links
    return PipelineProspectOut(
        id=p.id, organisation=p.organisation, kind=p.kind, person_name=p.person_name, person_role=p.person_role,
        city=p.city, state=p.state, source=p.source, notes=p.notes, stage=stage,
        stage_from_record=stage not in r.HAND_STAGES and stage != "not_now", hand_stage=p.hand_stage,
        conversation_on=p.conversation_on, not_now_reason=p.not_now_reason, not_now_on=p.not_now_on,
        next_action=p.next_action, next_action_on=p.next_action_on,
        overdue=p.next_action_on is not None and p.next_action_on < today and stage != "not_now",
        links=PipelineLinksOut(
            loi_id=lk.loi_id, loi_status=lk.loi_status, loi_label=lk.loi_label, loi_signed_on=lk.loi_signed_on,
            plan_id=lk.plan_id, plan_status=lk.plan_status, plan_label=lk.plan_label, plan_start=lk.plan_start,
            plan_end=lk.plan_end, case_study_id=lk.case_study_id, case_study_status=lk.case_study_status,
            case_study_label=lk.case_study_label, case_study_from_plan=lk.case_study_from_plan),
        created_at=p.created_at, updated_at=p.updated_at,
    )


def _store_in(b: PipelineProspectIn) -> Any:
    return _repo().ProspectIn(organisation=b.organisation, kind=b.kind, person_name=b.person_name,
                              person_role=b.person_role, city=b.city, state=b.state, source=b.source, notes=b.notes,
                              next_action=b.next_action, next_action_on=b.next_action_on)


def _opt(o: Any) -> PipelineLinkOptionOut:
    return PipelineLinkOptionOut(id=o.id, label=o.label, status=o.status, detail=o.detail, linked_to=o.linked_to)


# ---- routes -----------------------------------------------------------------------------------------------------

@router.get("/admin/pipeline/prospects", response_model=PipelinePageOut)
def list_prospects(cursor: Optional[str] = Query(None, max_length=500), limit: int = Query(100, ge=1, le=200),
                   now: datetime = Depends(get_pipeline_now), principal=ADMIN) -> PipelinePageOut:
    _need_admin(principal)
    with admin_session() as s:
        page = _repo().list_prospects(s, cursor=cursor, limit=limit)
    return PipelinePageOut(items=[_out(p, now.date()) for p in page.items], next_cursor=page.next_cursor)


@router.post("/admin/pipeline/prospects", response_model=PipelineProspectOut, status_code=201)
def create_prospect(body: PipelineProspectIn, now: datetime = Depends(get_pipeline_now),
                    principal=ADMIN) -> PipelineProspectOut:
    _need_admin(principal)
    with admin_session() as s:
        p = _repo().create(s, _store_in(body), today=now.date(), created_by=_by(principal))
    return _out(p, now.date())


@router.get("/admin/pipeline/summary", response_model=PipelineSummaryOut)
def pipeline_summary(now: datetime = Depends(get_pipeline_now), principal=ADMIN) -> PipelineSummaryOut:
    _need_admin(principal)
    r, today = _repo(), now.date()
    with admin_session() as s:
        ps = r.list_all(s)
    c = r.counts(ps)
    lines = r.deck_lines(c)
    return PipelineSummaryOut(
        counts=PipelineCountsOut(prospects=c.prospects, conversations_held=c.conversations_held, lois_sent=c.lois_sent,
                                 lois_signed=c.lois_signed, pilots_live=c.pilots_live,
                                 pilots_completed=c.pilots_completed, case_studies_approved=c.case_studies_approved,
                                 by_stage=c.by_stage),
        deck_lines=lines, deck_text="\n".join(lines), due=[_out(p, today) for p in r.due(ps, today)],
        due_days=r.DUE_DAYS, today=today)


@router.get("/admin/pipeline/options", response_model=PipelineOptionsOut)
def pipeline_options(principal=ADMIN) -> PipelineOptionsOut:
    _need_admin(principal)
    r = _repo()
    with admin_session() as s:
        lo = r.link_options(s)
    return PipelineOptionsOut(
        kinds=[PipelineLabelOut(key=k, label=r.KIND_LABEL[k]) for k in r.KINDS],
        stages=[PipelineLabelOut(key=k, label=r.STAGE_LABEL[k]) for k in r.ALL_STAGES], hand_stages=list(r.HAND_STAGES),
        lois=[_opt(o) for o in lo.lois], plans=[_opt(o) for o in lo.plans],
        case_studies=[_opt(o) for o in lo.case_studies], csv_columns=list(r.CSV_COLUMNS))


@router.get("/admin/pipeline/export.csv", responses={200: {"content": {"text/csv": {}}, "description": "CSV"}})
def export_csv(now: datetime = Depends(get_pipeline_now), principal=ADMIN) -> Response:
    _need_admin(principal)
    r = _repo()
    with admin_session() as s:
        text = r.to_csv(r.list_all(s))
    return Response(content="﻿" + text, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="racklore-pipeline-{now.date().isoformat()}.csv"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/admin/pipeline/import", response_model=PipelineImportOut)
def import_csv(body: PipelineImportIn, now: datetime = Depends(get_pipeline_now),
               principal=ADMIN) -> PipelineImportOut:
    _need_admin(principal)
    r, today = _repo(), now.date()
    got, bad = r.parse_csv(body.csv, today=today)
    with admin_session() as s:
        res = r.import_rows(s, got, today=today, created_by=_by(principal))
    skipped = sorted([*bad, *res.skipped])
    return PipelineImportOut(
        created=len(res.created), items=[_out(p, today) for p in res.created],
        skipped=[PipelineImportLineOut(line=n, reason=why) for n, why in skipped],
        notes=[PipelineImportLineOut(line=n, reason=why) for n, why in res.notes])


@router.get("/admin/pipeline/prospects/{prospect_id}", response_model=PipelineProspectOut)
def get_prospect(prospect_id: UUID, now: datetime = Depends(get_pipeline_now), principal=ADMIN) -> PipelineProspectOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().get(s, prospect_id), now.date())


@router.put("/admin/pipeline/prospects/{prospect_id}", response_model=PipelineProspectOut)
def update_prospect(prospect_id: UUID, body: PipelineProspectIn, now: datetime = Depends(get_pipeline_now),
                    principal=ADMIN) -> PipelineProspectOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().update(s, prospect_id, _store_in(body)), now.date())


@router.delete("/admin/pipeline/prospects/{prospect_id}", status_code=204)
def delete_prospect(prospect_id: UUID, principal=ADMIN) -> Response:
    _need_admin(principal)
    with admin_session() as s:
        _repo().delete(s, prospect_id)
    return Response(status_code=204)


@router.post("/admin/pipeline/prospects/{prospect_id}/stage", response_model=PipelineProspectOut)
def set_stage(prospect_id: UUID, body: PipelineStageIn, now: datetime = Depends(get_pipeline_now),
              principal=ADMIN) -> PipelineProspectOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().set_stage(s, prospect_id, body.stage, on=body.on or now.date()), now.date())


@router.post("/admin/pipeline/prospects/{prospect_id}/not-now", response_model=PipelineProspectOut)
def park(prospect_id: UUID, body: PipelineNotNowIn, now: datetime = Depends(get_pipeline_now),
         principal=ADMIN) -> PipelineProspectOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().park(s, prospect_id, body.reason, on=now.date()), now.date())


@router.delete("/admin/pipeline/prospects/{prospect_id}/not-now", response_model=PipelineProspectOut)
def unpark(prospect_id: UUID, now: datetime = Depends(get_pipeline_now), principal=ADMIN) -> PipelineProspectOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().unpark(s, prospect_id), now.date())


@router.put("/admin/pipeline/prospects/{prospect_id}/links", response_model=PipelineProspectOut)
def set_links(prospect_id: UUID, body: PipelineLinksIn, now: datetime = Depends(get_pipeline_now),
              principal=ADMIN) -> PipelineProspectOut:
    _need_admin(principal)
    given = {k: getattr(body, k) for k in body.model_fields_set}
    with admin_session() as s:
        return _out(_repo().link(s, prospect_id, **given), now.date())


@router.post("/admin/pipeline/prospects/{prospect_id}/draft", response_model=PipelineDraftOut)
def draft_message(prospect_id: UUID, llm: Optional[LLMClient] = Depends(optional_llm),
                  principal=ADMIN) -> PipelineDraftOut:
    """An AI draft of a short first message, from this record only. Shown to copy; Racklore never sends it."""
    _need_admin(principal)
    r, f = _repo(), _draft_feature()
    with admin_session() as s:
        p = r.get(s, prospect_id)
    facts = f.ProspectFacts(organisation=p.organisation, kind=r.KIND_LABEL[p.kind], person_name=p.person_name,
                            person_role=p.person_role, city=p.city, state=p.state, source=p.source, notes=p.notes,
                            stage=r.STAGE_LABEL[r.stage_of(p)])
    d = f.draft_first_message(llm, facts)
    return PipelineDraftOut(status=d.status, subject=d.subject, body=d.body, message=d.message, label=d.label)


__all__ = ["admin_session", "get_pipeline_now", "optional_llm", "router"]
