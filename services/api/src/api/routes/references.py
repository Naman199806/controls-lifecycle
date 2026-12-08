"""Design-partner program, reference stories and reference calls (brief 119).

GET    /references                          the program terms, the company's stories, its call agreement, ended pilots
POST   /plans/{id}/reference-story          draft a story from the ended pilot's CONFIRMED results (AI words it)
GET    /reference-stories/{id}              a story with its metrics and their evidence
PATCH  /reference-stories/{id}              the plant edits: words, quote, named or anonymised
POST   /reference-stories/{id}/submit       draft -> plant review (every number must be a confirmed one)
POST   /reference-stories/{id}/send-back    plant review -> draft
POST   /reference-stories/{id}/approve      a person approves with their name; only now is it public
POST   /reference-stories/{id}/withdraw     removed everywhere, at once
GET    /references/call                     the company's agreement to take reference calls
PUT    /references/call                     who can be called, consent (by whom), availability
POST   /references/call/status              active | paused | withdrawn
GET    /public/references                   approved stories for the landing page's Customers page (no login)

Every number in a story comes from a confirmed pilot result or criterion (store.references.unbacked_numbers, a fixed
rule); the AI only words it, from those facts, and never writes a quote. Prospects never see the plant's contact:
call requests go to the founder through the landing page form. Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import html
import logging
import time
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from rules.pricing import CRITERIA_BY_KEY, PRICE_BOOK

from ..db import tenant_db
from ..deps import require

log = logging.getLogger("api.references")
router = APIRouter(tags=["references"])

PUBLIC_PATH = "/public/references"
#: Short: a withdrawn story must leave the Customers page quickly even through a CDN.
PUBLIC_CACHE = "public, max-age=60"
STORY_LABEL = "Worded from confirmed pilot results only. The plant edits, chooses named or anonymised, and approves."

StoryStatus = Literal["draft", "plant_review", "approved", "withdrawn"]
CallStatus = Literal["active", "paused", "withdrawn"]
AiStatus = Literal["ok", "not_configured", "failed", "skipped"]

#: The design-partner program. docs/commercial/design-partners.md says the same (a test keeps them equal).
PROGRAM_TITLE = "Design-partner program"
PROGRAM_GIVE = [
    f"A free {PRICE_BOOK.pilot_days}-day pilot on one line.",
    "A discounted first year if you go ahead, written on the order form.",
    "A direct line to the founder during the pilot and the first year.",
]
PROGRAM_ASK = [
    "Feedback during the pilot: what works, what does not, what is missing.",
    "A reference call now and then, arranged by the founder, at most as often as you set.",
    "A one-page story from your confirmed pilot results, anonymised unless you choose otherwise.",
]
PROGRAM_PROMISES = [
    "Nothing is published until a person at your plant approves it with their name.",
    "Every number in the story comes from a result your plant confirmed.",
    "You can withdraw the story at any time; it is removed everywhere.",
    "Prospects never get your contact details; the founder sets up each call with you first.",
]


def _repo():
    from store import references  # not re-exported by store/__init__ yet (see PR notes)

    return references


def _plans():
    from store import plans

    return plans


def get_story_llm():
    """The provider, or None when none is configured (the story is then drafted from fixed templates)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade to the template draft, never 503
        return None


def criteria_info() -> dict[str, tuple[str, str]]:
    """Criterion key -> (label template with {t} for the agreed target, unit), from rules.pricing."""
    return {k: (c.template, c.unit) for k, c in CRITERIA_BY_KEY.items()}


# ---- schemas --------------------------------------------------------------------------------------

class ProgramOut(BaseModel):
    title: str = PROGRAM_TITLE
    you_get: list[str] = Field(default_factory=lambda: list(PROGRAM_GIVE))
    we_ask: list[str] = Field(default_factory=lambda: list(PROGRAM_ASK))
    promises: list[str] = Field(default_factory=lambda: list(PROGRAM_PROMISES))


class StoryMetricOut(BaseModel):
    key: str
    label: str
    value: float
    unit: Optional[str] = None
    target: Optional[float] = None
    met: Optional[bool] = None
    source: str
    evidence: list[str] = []
    confirmed_at: Optional[str] = None


class StoryOut(BaseModel):
    id: UUID
    plan_id: UUID
    status: StoryStatus
    anonymised: bool
    anonymised_label: Optional[str]
    display_name: Optional[str]
    who: Optional[str]
    title: str
    problem: str
    found: str
    quote: Optional[str]
    quote_by: Optional[str]
    metrics: list[StoryMetricOut]
    ai_model: Optional[str]
    approved_by_name: Optional[str]
    approved_at: Optional[datetime]
    withdrawn_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    public: bool
    label: str = STORY_LABEL


class StoryDraftOut(BaseModel):
    story: StoryOut
    ai_status: AiStatus
    ai_message: Optional[str] = None


class StoryPatchIn(BaseModel):
    title: Optional[str] = Field(default=None, max_length=160)
    problem: Optional[str] = Field(default=None, max_length=1500)
    found: Optional[str] = Field(default=None, max_length=2500)
    quote: Optional[str] = Field(default=None, max_length=600)
    quote_by: Optional[str] = Field(default=None, max_length=120)
    anonymised: Optional[bool] = None
    anonymised_label: Optional[str] = Field(default=None, max_length=120)
    display_name: Optional[str] = Field(default=None, max_length=120)


class StoryApproveIn(BaseModel):
    approved_by_name: str = Field(min_length=1, max_length=120)


class ReferenceCallIn(BaseModel):
    contact_name: str = Field(min_length=1, max_length=120)
    contact_role: str = Field(min_length=1, max_length=120)
    contact_email: Optional[str] = Field(default=None, max_length=200)
    consent: Literal[True] = Field(description="The person agrees to take reference calls arranged by the founder")
    consent_by_name: str = Field(min_length=1, max_length=120)
    availability: str = Field(min_length=1, max_length=300)
    max_calls_per_quarter: int = Field(default=2, ge=1, le=12)
    story_id: Optional[UUID] = None


class ReferenceCallStatusIn(BaseModel):
    status: CallStatus


class ReferenceCallOut(BaseModel):
    id: UUID
    story_id: Optional[UUID]
    contact_name: str
    contact_role: str
    contact_email: Optional[str]
    consent_by_name: str
    consented_at: datetime
    availability: str
    max_calls_per_quarter: int
    status: CallStatus
    updated_at: datetime


class EndedPilotOut(BaseModel):
    plan_id: UUID
    plant_id: UUID
    start_date: date
    end_date: date
    stories: int


class ReferencesOut(BaseModel):
    program: ProgramOut
    stories: list[StoryOut]
    call: Optional[ReferenceCallOut]
    ended_pilots: list[EndedPilotOut]


class PublicMetricOut(BaseModel):
    label: str
    value: float
    unit: Optional[str] = None
    target: Optional[float] = None
    met: Optional[bool] = None


class PublicStoryOut(BaseModel):
    id: UUID
    who: str
    title: str
    problem: str
    found: str
    quote: Optional[str]
    quote_by: Optional[str]
    metrics: list[PublicMetricOut]
    approved_on: date
    call_available: bool


class PublicReferencesOut(BaseModel):
    stories: list[PublicStoryOut]
    call_request: str = "Ask for a reference call on racklore.ai/customers.html; the founder sets it up with the plant."


# ---- mapping --------------------------------------------------------------------------------------

def _story_out(st: Any) -> StoryOut:
    return StoryOut(
        id=st.id, plan_id=st.plan_id, status=st.status, anonymised=st.anonymised, anonymised_label=st.anonymised_label,
        display_name=st.display_name, who=st.who, title=st.title, problem=st.problem, found=st.found, quote=st.quote,
        quote_by=st.quote_by, metrics=[StoryMetricOut(**{k: m.get(k) for k in StoryMetricOut.model_fields
                                                         if m.get(k) is not None}) for m in st.metrics],
        ai_model=st.ai_model, approved_by_name=st.approved_by_name, approved_at=st.approved_at,
        withdrawn_at=st.withdrawn_at, created_at=st.created_at, updated_at=st.updated_at,
        public=st.status == "approved")


def _call_out(c: Any) -> Optional[ReferenceCallOut]:
    if c is None:
        return None
    return ReferenceCallOut(id=c.id, story_id=c.story_id, contact_name=c.contact_name, contact_role=c.contact_role,
                            contact_email=c.contact_email, consent_by_name=c.consent_by_name,
                            consented_at=c.consented_at, availability=c.availability,
                            max_calls_per_quarter=c.max_calls_per_quarter, status=c.status, updated_at=c.updated_at)


def _public_out(p: Any) -> PublicStoryOut:
    return PublicStoryOut(id=p.id, who=p.who, title=p.title, problem=p.problem, found=p.found, quote=p.quote,
                          quote_by=p.quote_by, approved_on=p.approved_on, call_available=p.call_available,
                          metrics=[PublicMetricOut(label=m.label, value=m.value, unit=m.unit, target=m.target,
                                                   met=m.met) for m in p.metrics])


def _all_stories(s: Any) -> list[Any]:
    out, cursor = [], None
    for _ in range(20):                                   # bounded: 20 pages of 50
        page = _repo().list_stories(s, cursor=cursor, limit=50)
        out += page.items
        cursor = page.next_cursor
        if not cursor:
            break
    return out


def _ended_pilots(s: Any, stories: list[Any]) -> list[EndedPilotOut]:
    out, cursor = [], None
    for _ in range(10):
        page = _plans().list_plans(s, cursor=cursor, limit=100)
        for p in page.items:
            if p.kind == "pilot" and p.status == "ended":
                out.append(EndedPilotOut(plan_id=p.id, plant_id=p.plant_id, start_date=p.start_date,
                                         end_date=p.end_date, stories=sum(1 for x in stories if x.plan_id == p.id)))
        cursor = page.next_cursor
        if not cursor:
            break
    return out


# ---- routes: tenant -------------------------------------------------------------------------------

@router.get("/references", response_model=ReferencesOut)
def get_references(principal=Depends(require("plant:read"))) -> ReferencesOut:
    with tenant_db(principal) as s:
        stories = _all_stories(s)
        return ReferencesOut(program=ProgramOut(), stories=[_story_out(x) for x in reversed(stories)],
                             call=_call_out(_repo().get_call(s)), ended_pilots=_ended_pilots(s, stories))


def _forbidden_names(s: Any, plan_id: UUID) -> list[str]:
    import store

    names: list[str] = []
    try:
        plan = _plans().get_plan(s, plan_id)
        names.append(store.plants.get(s, plan.plant_id).name)
        if plan.line_id is not None:
            names.append(store.lines.get(s, plan.line_id).name)
    except Exception:  # noqa: BLE001 - the names only tighten the AI check; pilot_facts raises the real error
        pass
    return [n for n in names if n and len(n.strip()) >= 3]


@router.post("/plans/{plan_id}/reference-story", response_model=StoryDraftOut, status_code=201)
def draft_story(plan_id: UUID, principal=Depends(require("plant:write")),
                llm=Depends(get_story_llm)) -> StoryDraftOut:
    """Draft a story from the ended pilot's confirmed facts. The AI words it when allowed and configured; any
    failed check falls back to a fixed-template draft from the same facts. The metrics are read by the store."""
    from ai.features.case_study import draft, facts_from_metrics, fallback

    info = criteria_info()
    with tenant_db(principal) as s:
        facts = _repo().pilot_facts(s, plan_id, criteria_info=info)
        forbidden = _forbidden_names(s, plan_id)
    prompt_facts = facts_from_metrics(facts.metrics, facts.goals)
    if not principal.has_scope("ai:use"):
        res, status, msg = None, "skipped", "Drafted from fixed templates (no AI access for this account)."
    else:
        t0 = time.monotonic()
        res = draft(llm, prompt_facts, forbidden_names=forbidden)
        _log_usage(principal, res.model, res.usage, int((time.monotonic() - t0) * 1000))
        status, msg = res.ai_status, res.message
    chosen = res if res is not None and res.ai_status == "ok" else fallback(prompt_facts)
    with tenant_db(principal) as s:
        st = _repo().create_story(s, plan_id, criteria_info=info, title=chosen.title, problem=chosen.problem or "",
                                  found=chosen.found or "", ai_model=chosen.model)
    log.info("reference story drafted", extra={"ai_status": status, "metrics": len(st.metrics)})
    return StoryDraftOut(story=_story_out(st), ai_status=status, ai_message=msg)


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.case_study import FEATURE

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


@router.get("/reference-stories/{story_id}", response_model=StoryOut)
def get_story(story_id: UUID, principal=Depends(require("plant:read"))) -> StoryOut:
    with tenant_db(principal) as s:
        return _story_out(_repo().get_story(s, story_id))


@router.patch("/reference-stories/{story_id}", response_model=StoryOut)
def patch_story(story_id: UUID, body: StoryPatchIn, principal=Depends(require("plant:write"))) -> StoryOut:
    fields = body.model_dump(exclude_unset=True)
    for k in ("quote", "quote_by", "anonymised_label", "display_name"):
        if k in fields and isinstance(fields[k], str) and not fields[k].strip():
            fields[k] = None                                   # an emptied field clears it
    with tenant_db(principal) as s:
        return _story_out(_repo().update_story(s, story_id, **fields))


@router.post("/reference-stories/{story_id}/submit", response_model=StoryOut)
def submit_story(story_id: UUID, principal=Depends(require("plant:write"))) -> StoryOut:
    with tenant_db(principal) as s:
        return _story_out(_repo().submit_for_review(s, story_id))


@router.post("/reference-stories/{story_id}/send-back", response_model=StoryOut)
def send_back_story(story_id: UUID, principal=Depends(require("plant:write"))) -> StoryOut:
    with tenant_db(principal) as s:
        return _story_out(_repo().send_back(s, story_id))


@router.post("/reference-stories/{story_id}/approve", response_model=StoryOut)
def approve_story(story_id: UUID, body: StoryApproveIn, principal=Depends(require("plant:write"))) -> StoryOut:
    with tenant_db(principal) as s:
        st = _repo().approve(s, story_id, approved_by_name=body.approved_by_name)
    log.info("reference story approved", extra={"anonymised": st.anonymised})
    return _story_out(st)


@router.post("/reference-stories/{story_id}/withdraw", response_model=StoryOut)
def withdraw_story(story_id: UUID, principal=Depends(require("plant:write"))) -> StoryOut:
    with tenant_db(principal) as s:
        st = _repo().withdraw(s, story_id)
    log.info("reference story withdrawn")
    return _story_out(st)


@router.get("/references/call", response_model=Optional[ReferenceCallOut])
def get_call(principal=Depends(require("plant:read"))) -> Optional[ReferenceCallOut]:
    with tenant_db(principal) as s:
        return _call_out(_repo().get_call(s))


@router.put("/references/call", response_model=ReferenceCallOut)
def put_call(body: ReferenceCallIn, principal=Depends(require("plant:write"))) -> ReferenceCallOut:
    with tenant_db(principal) as s:
        return _call_out(_repo().set_call(
            s, contact_name=body.contact_name, contact_role=body.contact_role, contact_email=body.contact_email,
            consent_by_name=body.consent_by_name, availability=body.availability,
            max_calls_per_quarter=body.max_calls_per_quarter, story_id=body.story_id))


@router.post("/references/call/status", response_model=ReferenceCallOut)
def set_call_status(body: ReferenceCallStatusIn, principal=Depends(require("plant:write"))) -> ReferenceCallOut:
    with tenant_db(principal) as s:
        return _call_out(_repo().set_call_status(s, body.status))


# ---- routes: public -------------------------------------------------------------------------------

def _public_from_db() -> list[Any]:
    from store.public_lookup import public_session

    from ..db import get_engine
    with public_session(get_engine()) as s:
        return _repo().public_stories(s)


def get_public_stories() -> Callable[[], list[Any]]:
    """Overridable in tests. Reads approved stories in a READ ONLY transaction."""
    return _public_from_db


@router.get(PUBLIC_PATH, response_model=PublicReferencesOut)
def public_references(response: Response,
                      load: Callable[[], list[Any]] = Depends(get_public_stories)) -> PublicReferencesOut:
    """Approved reference stories for the Customers page. No login, no tenant data beyond what the plant approved."""
    stories = [_public_out(p) for p in load()]
    response.headers["Cache-Control"] = PUBLIC_CACHE
    response.headers["Access-Control-Allow-Origin"] = "*"
    return PublicReferencesOut(stories=stories)


# ---- the Customers page section (rendered from the public list) ------------------------------------

START, END = "<!-- references:start -->", "<!-- references:end -->"
EMPTY = ('<div class="card" data-ref-empty><p>No published stories yet. Our first design partners are running '
         'their pilots now; each story appears here only after the plant approves it.</p></div>')


def _fmt(v: float) -> str:
    return f"{int(v):,}" if float(v).is_integer() else f"{v:,.2f}".rstrip("0").rstrip(".")


def render_customers_section(stories: list[PublicStoryOut]) -> str:
    """The stories as HTML for apps/landing/customers.html (its existing classes), every value escaped. An empty list
    gives the honest empty state: never a sample or placeholder story."""
    if not stories:
        return EMPTY
    e = html.escape
    out = ['<div class="grid-3">']
    for st in stories:
        metrics = "".join(f"<li><strong>{e(_fmt(m.value))}{(' ' + e(m.unit)) if m.unit else ''}</strong>"
                          f"<span>{e(m.label)}</span></li>" for m in st.metrics)
        quote = (f'<blockquote class="callout"><p>{e(st.quote)}</p><p class="fine">{e(st.quote_by or "")}</p>'
                 f'</blockquote>') if st.quote else ""
        call = '<p><span class="tag">Reference call available</span></p>' if st.call_available else ""
        out.append(
            f'<article class="card" data-story="{e(str(st.id))}"><p class="kicker">{e(st.who)}</p>'
            f'<h3>{e(st.title)}</h3>'
            + (f'<p>{e(st.problem)}</p>' if st.problem else "")
            + f'<p>{e(st.found)}</p><ul class="doc-list">{metrics}</ul>{quote}'
            f'<p class="fine">Approved by the plant on {st.approved_on:%B %d, %Y}. Every number is a result the plant '
            f'confirmed.</p>{call}</article>')
    out.append("</div>")
    return "".join(out)


def write_customers_page(page: str, stories: list[PublicStoryOut]) -> str:
    """customers.html with the section between the markers replaced by the current approved stories."""
    a, b = page.index(START) + len(START), page.index(END)
    return page[:a] + "\n" + render_customers_section(stories) + "\n" + page[b:]


__all__ = ["PROGRAM_ASK", "PROGRAM_GIVE", "PROGRAM_PROMISES", "PUBLIC_PATH", "get_public_stories", "get_story_llm",
           "render_customers_section", "router", "write_customers_page"]
