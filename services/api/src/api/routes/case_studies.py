"""Case study builder (brief 136): a pilot's measured results become a one-page case study the plant approves.

GET    /case-studies                                 the company's studies and its ended pilots
GET    /plans/{id}/case-study/preview                which results a study may show, and why the others may not
POST   /plans/{id}/case-studies                      build a draft from the ended pilot's measured results
GET    /case-studies/{id}                            a study with its metrics, sources and approval record
PATCH  /case-studies/{id}                            edit the words, anonymized label or plant name (draft only)
POST   /case-studies/{id}/send                       send for approval: a signed link for the plant contact
POST   /case-studies/{id}/publish                    approved -> published (never from demo data)
POST   /case-studies/{id}/withdraw                   at any time; it disappears from the site at once
GET    /case-studies/{id}/pdf                        the one-page PDF
GET    /public/case-study-approvals/{token}          what the plant contact is asked to approve (no login)
POST   /public/case-study-approvals/{token}/approve  approve, optionally with a quote in their own words
POST   /public/case-study-approvals/{token}/request-changes
GET    /public/case-studies                          published studies: the references library and landing page

Which results a study may show is ``rules.case_study`` (measured only, each with a data window and its source; never
an estimate). HTTP clients never pass numbers in: the route reads the facts, the rule selects, the store saves. The
quote is only ever the approver's own words. No LLM here. Nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from rules.case_study import (
    CASE_STUDY_SOURCE, RULE_VERSION, CaseMetric, metrics_from_facts, publish_blocker, word_problems,
)

from ..db import tenant_db
from ..deps import require

log = logging.getLogger("api.case_studies")
router = APIRouter(tags=["case-studies"])

PUBLIC_PATH = "/public/case-studies"
APPROVAL_PATH = "/settings/case-studies/approve"
PUBLIC_CACHE = "public, max-age=60"   # short: a withdrawn study must leave the site quickly even through a CDN
NOTICE = ("Only measured results with their data window and source are shown; never an estimate. Anonymized unless "
          "the plant approves its name. Nothing is published until the plant approves it.")

CaseStudyStatus = Literal["draft", "sent_for_approval", "approved", "published", "withdrawn"]


def _repo():
    from store import case_studies  # not re-exported by store/__init__ yet (see PR integration notes)

    return case_studies


def _plans():
    from store import plans

    return plans


def _approval_db() -> AbstractContextManager[Any]:
    import store

    from ..db import get_engine
    return store.service_session(get_engine())


def get_approval_db() -> Callable[[], AbstractContextManager[Any]]:
    """A service session for the signed-link routes (the plant contact has no account). Overridable in tests."""
    return _approval_db


def _public_from_db() -> list[Any]:
    from store.public_lookup import public_session

    from ..db import get_engine
    with public_session(get_engine()) as s:
        return _repo().public_studies(s)


def get_public_case_studies() -> Callable[[], list[Any]]:
    """Overridable in tests. Reads published studies in a READ ONLY transaction."""
    return _public_from_db


# ---- schemas --------------------------------------------------------------------------------------

class CaseStudyWindowOut(BaseModel):
    start: date
    end: date


class CaseStudyMetricOut(BaseModel):
    key: str
    label: str
    value: float
    unit: str
    before: Optional[float] = None
    after: Optional[float] = None
    window: Optional[CaseStudyWindowOut] = None
    before_window: Optional[CaseStudyWindowOut] = None
    source: Optional[str] = None
    evidence: list[str] = []
    note: str = ""


class CaseStudyExcludedOut(BaseModel):
    key: str
    label: str
    reason: str


class CaseStudyApprovalOut(BaseModel):
    approver_name: str
    approver_role: str
    approved_at: str
    plant_name_approved: bool
    shown_as: str
    quote_given: bool


class CaseStudyOut(BaseModel):
    id: UUID
    plan_id: UUID
    status: CaseStudyStatus
    title: str
    summary: str
    anonymized: bool
    anonymized_label: str
    plant_display_name: Optional[str]
    who: str
    metrics: list[CaseStudyMetricOut]
    excluded: list[CaseStudyExcludedOut]
    rule_version: str
    quote_text: Optional[str]
    quote_by: Optional[str]
    quote_approved_at: Optional[datetime]
    contact_name: Optional[str]
    contact_email: Optional[str]
    sent_at: Optional[datetime]
    link_expires_at: Optional[datetime]
    change_request: Optional[str]
    approval: Optional[CaseStudyApprovalOut]
    approved_at: Optional[datetime]
    published_at: Optional[datetime]
    withdrawn_at: Optional[datetime]
    demo_data: bool
    public: bool
    created_at: datetime
    updated_at: datetime
    notice: str = NOTICE


class CaseStudyPilotOut(BaseModel):
    plan_id: UUID
    plant_id: UUID
    start_date: date
    end_date: date
    studies: int


class CaseStudiesOut(BaseModel):
    studies: list[CaseStudyOut]
    ended_pilots: list[CaseStudyPilotOut]
    demo_data: bool
    source: str = CASE_STUDY_SOURCE


class CaseStudyPreviewOut(BaseModel):
    plan_id: UUID
    shown: list[CaseStudyMetricOut]
    excluded: list[CaseStudyExcludedOut]
    rule_version: str = RULE_VERSION
    source: str = CASE_STUDY_SOURCE


class CaseStudyCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    summary: str = Field(default="", max_length=1200)
    anonymized_label: Optional[str] = Field(default=None, max_length=120,
                                            description='e.g. "A packaging plant in the Southeast"')


class CaseStudyPatchIn(BaseModel):
    title: Optional[str] = Field(default=None, max_length=160)
    summary: Optional[str] = Field(default=None, max_length=1200)
    anonymized: Optional[bool] = None
    anonymized_label: Optional[str] = Field(default=None, max_length=120)
    plant_display_name: Optional[str] = Field(default=None, max_length=120)


class CaseStudySendIn(BaseModel):
    contact_name: str = Field(min_length=1, max_length=120)
    contact_email: Optional[str] = Field(default=None, max_length=200)


class CaseStudySentOut(BaseModel):
    study: CaseStudyOut
    token: str = Field(description="Shown once. Only its SHA-256 is stored.")
    approval_path: str


class CaseStudyApprovalViewOut(BaseModel):
    """What the plant contact sees on the signed link: exactly what would be published."""
    id: UUID
    who: str
    title: str
    summary: str
    anonymized: bool
    plant_display_name: Optional[str]
    metrics: list[CaseStudyMetricOut]
    contact_name: Optional[str]
    link_expires_at: Optional[datetime]
    notice: str = NOTICE


class CaseStudyApproveIn(BaseModel):
    approver_name: str = Field(min_length=1, max_length=120)
    approver_role: str = Field(min_length=1, max_length=120)
    quote_text: Optional[str] = Field(default=None, max_length=600, description="In the approver's own words")
    plant_name_approved: bool = False


class CaseStudyChangesIn(BaseModel):
    approver_name: str = Field(min_length=1, max_length=120)
    note: str = Field(min_length=1, max_length=1000)


class CaseStudyAnswerOut(BaseModel):
    status: CaseStudyStatus
    message: str


class PublicCaseStudyMetricOut(BaseModel):
    label: str
    value: float
    unit: str
    before: Optional[float] = None
    after: Optional[float] = None
    window: Optional[CaseStudyWindowOut] = None
    before_window: Optional[CaseStudyWindowOut] = None


class PublicCaseStudyOut(BaseModel):
    id: UUID
    who: str
    title: str
    summary: str
    metrics: list[PublicCaseStudyMetricOut]
    quote: Optional[str]
    quote_by: Optional[str]
    published_on: date


class PublicCaseStudiesOut(BaseModel):
    studies: list[PublicCaseStudyOut]
    source: str = CASE_STUDY_SOURCE


# ---- mapping --------------------------------------------------------------------------------------

def _metric_out(m: dict[str, Any]) -> CaseStudyMetricOut:
    return CaseStudyMetricOut(**{k: m[k] for k in CaseStudyMetricOut.model_fields if m.get(k) is not None})


def _approval_out(a: Optional[dict[str, Any]]) -> Optional[CaseStudyApprovalOut]:
    if not a:
        return None
    return CaseStudyApprovalOut(**{k: a.get(k) for k in CaseStudyApprovalOut.model_fields})


def study_out(st: Any) -> CaseStudyOut:
    return CaseStudyOut(
        id=st.id, plan_id=st.plan_id, status=st.status, title=st.title, summary=st.summary, anonymized=st.anonymized,
        anonymized_label=st.anonymized_label, plant_display_name=st.plant_display_name, who=st.who,
        metrics=[_metric_out(m) for m in st.metrics],
        excluded=[CaseStudyExcludedOut(**{k: e.get(k, "") for k in ("key", "label", "reason")}) for e in st.excluded],
        rule_version=st.rule_version, quote_text=st.quote_text, quote_by=st.quote_by,
        quote_approved_at=st.quote_approved_at, contact_name=st.contact_name, contact_email=st.contact_email,
        sent_at=st.sent_at, link_expires_at=st.token_expires_at if st.status == "sent_for_approval" else None,
        change_request=st.change_request, approval=_approval_out(st.approval), approved_at=st.approved_at,
        published_at=st.published_at, withdrawn_at=st.withdrawn_at, demo_data=st.demo_data,
        public=st.status == "published", created_at=st.created_at, updated_at=st.updated_at)


def _public_out(p: Any) -> PublicCaseStudyOut:
    return PublicCaseStudyOut(
        id=p.id, who=p.who, title=p.title, summary=p.summary, quote=p.quote, quote_by=p.quote_by,
        published_on=p.published_on,
        metrics=[PublicCaseStudyMetricOut(**{k: m[k] for k in PublicCaseStudyMetricOut.model_fields
                                             if m.get(k) is not None}) for m in p.metrics])


def page_of(st: Any) -> Any:
    from ..reports.case_study_pdf import CaseStudyPage

    return CaseStudyPage(who=st.who, title=st.title, summary=st.summary, metrics=st.metrics, quote=st.quote_text,
                         quote_by=st.quote_by, status=st.status,
                         approved_on=st.approved_at.date() if st.approved_at else None, source=CASE_STUDY_SOURCE)


def _selection(facts: Any) -> Any:
    return metrics_from_facts(start=facts.start_date, end=facts.end_date, baseline=facts.baseline,
                              orders=facts.orders, results=facts.results, projects=facts.projects,
                              line_ref=f"plan:{facts.plan_id}")


def _all(fn: Callable[..., Any], s: Any, pages: int = 20, **kw: Any) -> list[Any]:
    out, cursor = [], None
    for _ in range(pages):                                # bounded
        page = fn(s, cursor=cursor, limit=50, **kw)
        out += page.items
        cursor = page.next_cursor
        if not cursor:
            break
    return out


# ---- routes: tenant -------------------------------------------------------------------------------

@router.get("/case-studies", response_model=CaseStudiesOut)
def list_case_studies(principal=Depends(require("plant:read"))) -> CaseStudiesOut:
    with tenant_db(principal) as s:
        studies = _all(_repo().list_studies, s)
        plans = [p for p in _all(_plans().list_plans, s, pages=10) if p.kind == "pilot" and p.status == "ended"]
        demo = _repo().is_demo(s)
    pilots = [CaseStudyPilotOut(plan_id=p.id, plant_id=p.plant_id, start_date=p.start_date, end_date=p.end_date,
                                studies=sum(1 for x in studies if x.plan_id == p.id)) for p in plans]
    return CaseStudiesOut(studies=[study_out(x) for x in reversed(studies)], ended_pilots=pilots, demo_data=demo)


@router.get("/plans/{plan_id}/case-study/preview", response_model=CaseStudyPreviewOut)
def preview(plan_id: UUID, principal=Depends(require("plant:read"))) -> CaseStudyPreviewOut:
    with tenant_db(principal) as s:
        sel = _selection(_repo().pilot_facts(s, plan_id))
    return CaseStudyPreviewOut(plan_id=plan_id, shown=[_metric_out(m.model_dump(mode="json")) for m in sel.shown],
                               excluded=[CaseStudyExcludedOut(**e.model_dump()) for e in sel.excluded])


@router.post("/plans/{plan_id}/case-studies", response_model=CaseStudyOut, status_code=201)
def create_case_study(plan_id: UUID, body: CaseStudyCreateIn,
                      principal=Depends(require("plant:write"))) -> CaseStudyOut:
    """A draft from the ended pilot's measured results, chosen by rules.case_study (the body carries words only)."""
    with tenant_db(principal) as s:
        sel = _selection(_repo().pilot_facts(s, plan_id))
        st = _repo().create(s, plan_id, title=body.title, summary=body.summary,
                            anonymized_label=body.anonymized_label, rule_version=sel.rule_version,
                            metrics=[m.model_dump(mode="json") for m in sel.shown],
                            excluded=[e.model_dump() for e in sel.excluded])
    log.info("case study drafted", extra={"metrics": len(st.metrics), "excluded": len(st.excluded)})
    return study_out(st)


@router.get("/case-studies/{study_id}", response_model=CaseStudyOut)
def get_case_study(study_id: UUID, principal=Depends(require("plant:read"))) -> CaseStudyOut:
    with tenant_db(principal) as s:
        return study_out(_repo().get(s, study_id))


@router.patch("/case-studies/{study_id}", response_model=CaseStudyOut)
def patch_case_study(study_id: UUID, body: CaseStudyPatchIn,
                     principal=Depends(require("plant:write"))) -> CaseStudyOut:
    fields = body.model_dump(exclude_unset=True)
    if "plant_display_name" in fields and isinstance(fields["plant_display_name"], str) \
            and not fields["plant_display_name"].strip():
        fields["plant_display_name"] = None
    with tenant_db(principal) as s:
        return study_out(_repo().update(s, study_id, **fields))


def _bad_words(st: Any, names: list[str]) -> None:
    from store.errors import StoreInvalidInput

    problems = word_problems(title=st.title, summary=st.summary, anonymized=st.anonymized,
                             anonymized_label=st.anonymized_label,
                             metrics=[CaseMetric.model_validate(m) for m in st.metrics], names=names)
    if problems:
        raise StoreInvalidInput(problems[0]["message"], details={"field": problems[0]["field"], "problems": problems})


@router.post("/case-studies/{study_id}/send", response_model=CaseStudySentOut)
def send_case_study(study_id: UUID, body: CaseStudySendIn,
                    principal=Depends(require("plant:write"))) -> CaseStudySentOut:
    """Draft -> sent for approval. Every number must be a shown measured result and an anonymized study must not name
    the plant (rules.case_study). The token is returned once; the plant contact opens the approval page with it."""
    with tenant_db(principal) as s:
        cur = _repo().get(s, study_id)
        if cur.status == "draft":
            _bad_words(cur, _repo().plant_names(s, cur.plan_id))
        st, token = _repo().send_for_approval(s, study_id, contact_name=body.contact_name,
                                              contact_email=body.contact_email)
    log.info("case study sent for approval")
    return CaseStudySentOut(study=study_out(st), token=token, approval_path=f"{APPROVAL_PATH}?token={token}")


@router.post("/case-studies/{study_id}/publish", response_model=CaseStudyOut)
def publish_case_study(study_id: UUID, principal=Depends(require("plant:write"))) -> CaseStudyOut:
    from store.errors import StoreInvalidTransition

    with tenant_db(principal) as s:
        cur = _repo().get(s, study_id)
        why = publish_blocker(status=cur.status, demo_data=cur.demo_data or _repo().is_demo(s),
                              metrics=len(cur.metrics), approved=cur.approval is not None)
        if why:
            raise StoreInvalidTransition(why, details={"status": cur.status})
        st = _repo().publish(s, study_id)
    log.info("case study published", extra={"anonymized": st.anonymized})
    return study_out(st)


@router.post("/case-studies/{study_id}/withdraw", response_model=CaseStudyOut)
def withdraw_case_study(study_id: UUID, principal=Depends(require("plant:write"))) -> CaseStudyOut:
    with tenant_db(principal) as s:
        st = _repo().withdraw(s, study_id)
    log.info("case study withdrawn")
    return study_out(st)


@router.get("/case-studies/{study_id}/pdf", responses={200: {"content": {"application/pdf": {}}}})
def case_study_pdf(study_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    from ..reports.case_study_pdf import render_case_study_pdf

    with tenant_db(principal) as s:
        st = _repo().get(s, study_id)
    return Response(render_case_study_pdf(page_of(st)), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="case-study-{str(st.id)[:8]}.pdf"'})


# ---- routes: the signed approval link (no login) ----------------------------------------------------

@router.get("/public/case-study-approvals/{token}", response_model=CaseStudyApprovalViewOut)
def approval_view(token: str, response: Response,
                  db: Callable[[], AbstractContextManager[Any]] = Depends(get_approval_db)) -> CaseStudyApprovalViewOut:
    with db() as s:
        st = _repo().by_token(s, token)
    response.headers["Cache-Control"] = "no-store"
    return CaseStudyApprovalViewOut(id=st.id, who=st.who, title=st.title, summary=st.summary,
                                    anonymized=st.anonymized, plant_display_name=st.plant_display_name,
                                    metrics=[_metric_out(m) for m in st.metrics], contact_name=st.contact_name,
                                    link_expires_at=st.token_expires_at)


@router.post("/public/case-study-approvals/{token}/approve", response_model=CaseStudyAnswerOut)
def approve(token: str, body: CaseStudyApproveIn,
            db: Callable[[], AbstractContextManager[Any]] = Depends(get_approval_db)) -> CaseStudyAnswerOut:
    with db() as s:
        st = _repo().approve_by_token(s, token, approver_name=body.approver_name, approver_role=body.approver_role,
                                      quote_text=body.quote_text, plant_name_approved=body.plant_name_approved)
    log.info("case study approved", extra={"quote": st.quote_text is not None})
    return CaseStudyAnswerOut(status=st.status, message="Approved. Thank you. The study is published only after "
                                                        "this approval, and you can ask for it to be withdrawn at any time.")


@router.post("/public/case-study-approvals/{token}/request-changes", response_model=CaseStudyAnswerOut)
def request_changes(token: str, body: CaseStudyChangesIn,
                    db: Callable[[], AbstractContextManager[Any]] = Depends(get_approval_db)) -> CaseStudyAnswerOut:
    with db() as s:
        st = _repo().request_changes_by_token(s, token, approver_name=body.approver_name, note=body.note)
    return CaseStudyAnswerOut(status=st.status, message="Thank you. Your changes were sent; nothing is published.")


# ---- routes: public list -----------------------------------------------------------------------------

@router.get(PUBLIC_PATH, response_model=PublicCaseStudiesOut)
def public_case_studies(response: Response,
                        load: Callable[[], list[Any]] = Depends(get_public_case_studies)) -> PublicCaseStudiesOut:
    """Published studies for the references library and the landing customers page. No login. Withdrawn ones are
    gone at once; demo data never appears."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    response.headers["Access-Control-Allow-Origin"] = "*"
    return PublicCaseStudiesOut(studies=[_public_out(p) for p in load()])


__all__ = ["APPROVAL_PATH", "PUBLIC_PATH", "get_approval_db", "get_public_case_studies", "page_of", "router",
           "study_out"]
