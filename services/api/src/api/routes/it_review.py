"""IT / OT review before a pilot's clock starts (brief 116), and the pilot clock itself.

Plant admin (signed in):
GET    /plans/{id}/clock                              the pilot's stage (proposed -> IT review -> active -> results ->
                                                      decision) and the days left (rules.pricing.pilot_clock)
GET    /plans/{id}/it-review                          the review, every question and answer, the reviewer's link
POST   /plans/{id}/it-review/send                     hold the clock and make the signed link for IT (expires)
POST   /plans/{id}/it-review/not-needed               no review needed: recorded with your name, the clock starts today
DELETE /plans/{id}/it-review/link                     stop the current link working
POST   /plans/{id}/it-review/questions/{qid}/answer   answer a reviewer's question, with links to documents

IT reviewer (public, no login: the signed, expiring link is the credential):
GET    /public/it-review/{token}                      the security pack, read-only proof, checklist and Q&A
POST   /public/it-review/{token}/questions            ask a question
POST   /public/it-review/{token}/decision             approve (with name: the pilot clock starts) or decline

The link is ``/it-review/<review id>.<expiry>.<HMAC>``; the HMAC covers the review id, the expiry and the review's
link nonce, so a new link (or "stop link") makes older ones fail. Fixed rules decide the clock; nothing here
writes to a PLC, MES or CMMS, and no AI is involved.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field
from rules.pricing import PRICE_BOOK, STAGE_LABELS, PricingInputError, pilot_clock, pilot_dates

from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["it-review"])

DEV_LINK_SECRET = "dev-it-review-link-secret"          # APP_ENV dev/test only
TOKEN_PATTERN = r"^[0-9a-f]{32}\.[0-9]{9,11}\.[0-9a-f]{64}$"
DEFAULT_DAYS, MAX_DAYS = 14, 30
SECURITY_PAGE = "https://racklore.ai/security.html"
ReviewStatus = Literal["not_started", "pack_sent", "questions", "approved", "declined"]
Stage = Literal["proposed", "it_review", "active", "results", "decision", "cancelled"]


def _repo():
    from store import it_review  # not re-exported by store/__init__ yet (see PR notes)

    return it_review


def _plans():
    from store import plans

    return plans


def get_review_today() -> date:
    """Overridable in tests: the day a decision is made, so the pilot's day 1."""
    return datetime.now(timezone.utc).date()


def get_review_now() -> datetime:
    """Overridable in tests: link expiry is checked against this."""
    return datetime.now(timezone.utc)


@contextmanager
def public_session() -> Iterator[Any]:
    """The service session the public link uses (the signed token names the tenant). Overridable in tests."""
    import store

    with store.service_session(get_engine()) as ss:
        yield ss


# ---- the signed link --------------------------------------------------------------------------------

def link_secret(env: Optional[dict] = None) -> Optional[str]:
    """HMAC key: IT_REVIEW_LINK_SECRET, else EXPORT_LINK_SECRET or the Supabase JWT secret; a fixed key in dev/test."""
    e = os.environ if env is None else env
    s = (e.get("IT_REVIEW_LINK_SECRET") or e.get("EXPORT_LINK_SECRET") or e.get("SUPABASE_JWT_SECRET") or "").strip()
    if s:
        return s
    return DEV_LINK_SECRET if e.get("APP_ENV", "prod") in ("dev", "test") else None


def _secret() -> str:
    s = link_secret()
    if not s:
        raise HTTPException(503, "IT review links are not configured (set IT_REVIEW_LINK_SECRET)")
    return s


def _sig(secret: str, review_id: UUID, expires: int, nonce: str) -> str:
    return hmac.new(secret.encode(), f"it-review:{review_id}:{expires}:{nonce}".encode(), hashlib.sha256).hexdigest()


def make_token(review_id: UUID, expires_at: datetime, nonce: str, secret: str) -> str:
    exp = int(expires_at.timestamp())
    return f"{review_id.hex}.{exp}.{_sig(secret, review_id, exp, nonce)}"


def link_path(token: str) -> str:
    return f"/it-review/{token}"


def _parse(token: str) -> tuple[UUID, int, str]:
    try:
        rid, exp, sig = token.split(".")
        return UUID(hex=rid), int(exp), sig
    except (ValueError, AttributeError):
        raise HTTPException(404, "This review link is not valid") from None


@contextmanager
def _link(token: str, now: datetime) -> Iterator[tuple[Any, Any]]:
    """Check the token (signature with the review's current nonce, then expiry); yield (service session, target)."""
    rid, exp, sig = _parse(token)
    secret = _secret()
    with public_session() as ss:
        t = _repo().link_target(ss, rid)
        nonce = t.link_nonce if t is not None else None
        good = nonce is not None and hmac.compare_digest(_sig(secret, rid, exp, nonce), sig)
        if not good:
            raise HTTPException(403, "This review link is not valid or was replaced; ask the plant for a new one")
        if now.timestamp() >= exp:
            raise HTTPException(410, "This review link has expired; ask the plant to send the pack again")
        yield ss, t


# ---- the security pack (brief 111's docs/security, summarized for the reviewer) ------------------------

class PackSectionOut(BaseModel):
    key: str
    title: str
    points: list[str]
    doc: str = Field(description="The document in the security pack that backs this section")


class PermissionOut(BaseModel):
    source: str
    we_ask_for: str
    we_never: list[str]
    proof: str = Field(description="The code and test that make it true")


class ChecklistItemOut(BaseModel):
    key: str
    label: str


PACK: list[PackSectionOut] = [
    PackSectionOut(key="data_flow", title="Data flow", doc="docs/security/data-flow.md", points=[
        "Browsers and the on-site collector talk HTTPS to the Racklore API; the collector connects out on 443 only "
        "and listens on no port.",
        "Files go to object storage by document id; parsed results go to one Postgres database in the region you choose.",
        "Nothing flows back to the plant floor: there is no path from Racklore to a controller.",
        "The collector also reports its own PC: free disk and how fast it shrinks, its memory and starts, how long "
        "Windows has run, a pending restart and its service's start setting. Nothing about people, the network or "
        "other programs."]),
    PackSectionOut(key="read_only", title="Read-only proof", doc="docs/security/read-only.md", points=[
        "No code in the product writes to a PLC, robot, HMI, MES or CMMS. Each connector is built so that it cannot, "
        "and a test fails if someone tries (see the permissions below).",
        "People write records about their own work (incidents, notes) to Racklore's database, never to equipment."]),
    PackSectionOut(key="storage", title="What is stored where", doc="docs/security/data-inventory.md", points=[
        "Company data: Postgres with row-level security per company; uploaded files: object storage, encrypted at rest.",
        "Logs carry request ids, never file contents, secrets or AI prompts.",
        "AI calls keep the model name, tokens and cost, never the prompt or the answer."]),
    PackSectionOut(key="deployment", title="Air-gapped and on-site options", doc="docs/security/README.md", points=[
        "Cloud: hosted, one region of your choice.",
        "On-site: the whole stack on one server in your plant (deploy/onprem). Nothing needs the internet; AI is off "
        "unless you turn it on. This is the air-gapped mode.",
        "Either way the collector runs on a Windows host you control and only reads."]),
    PackSectionOut(key="sub_processors", title="Sub-processors", doc="docs/security/sub-processors.md", points=[
        "On-site: none.",
        "Cloud: Supabase (database, sign-in, files), Fly.io (API and worker), Upstash (job queue, no file contents), "
        "Vercel or Netlify (web app), and, unless your company turns AI off, Anthropic or OpenAI for the text or "
        "photo of one request.",
        "Changes are announced before they take effect."]),
    PackSectionOut(key="export_deletion", title="Export and deletion", doc="docs/security/retention-and-deletion.md",
                   points=["Export everything at any time as CSV, JSON and PDF in documented formats.",
                           "At the end of a pilot or contract: export, tenant and files deleted, keys revoked, "
                           "confirmed in writing within 10 business days.",
                           "A source-code escrow with a third-party agent can be part of your order."]),
]

PERMISSIONS: list[PermissionOut] = [
    PermissionOut(source="File upload", we_ask_for="Files a person chooses to upload, or a read-only share the "
                  "collector watches (PLC projects, robot and HMI backups, manuals, CSV exports).",
                  we_never=["move, change or delete a file in your share", "connect to the device the file came from"],
                  proof="services/collector/src/collector/scanner.py; docs/collector.md"),
    PermissionOut(source="OPC UA", we_ask_for="A read-only OPC UA user: read, browse and subscribe on the nodes you map.",
                  we_never=["write a value", "call a method", "run with a user that could write (the collector "
                            "checks every mapped node and refuses)"],
                  proof="services/collector/src/collector/opcua/readonly.py; "
                        "services/collector/tests/opcua/test_opcua_readonly.py"),
    PermissionOut(source="SQL database", we_ask_for="A read-only login and an allow-list of SELECT statements by name.",
                  we_never=["run anything but an allow-listed SELECT", "commit a transaction (it is always rolled back)"],
                  proof="services/collector/src/collector/sql/guard.py; services/collector/tests/sql/test_sql_source.py"),
    PermissionOut(source="Historian (PI Web API, Canary)", we_ask_for="A read token or read-only identity for the "
                  "points you choose: browse, read value, read recorded values.",
                  we_never=["write or annotate a value", "send anything but GET requests"],
                  proof="services/collector/src/collector/sources/historian.py; "
                        "services/collector/src/collector/sources/http.py"),
]

CHECKLIST: list[ChecklistItemOut] = [
    ChecklistItemOut(key="data_flow", label="I read the data flow: outbound HTTPS 443 only, no inbound port"),
    ChecklistItemOut(key="read_only", label="I checked the permissions: read-only for every source we connect"),
    ChecklistItemOut(key="storage", label="I know what is stored where, and for how long"),
    ChecklistItemOut(key="deployment", label="We chose cloud or on-site (air-gapped) hosting"),
    ChecklistItemOut(key="sub_processors", label="The sub-processors are acceptable (or we run on-site)"),
    ChecklistItemOut(key="export_deletion", label="We can export and delete our data"),
]
CHECKLIST_KEYS = frozenset(c.key for c in CHECKLIST)


# ---- schemas ----------------------------------------------------------------------------------------

class PilotClockOut(BaseModel):
    plan_id: UUID
    stage: Stage
    stage_label: str
    stages: list[Stage]
    review_status: Optional[ReviewStatus]
    clock_started: bool
    start: Optional[date]
    end: Optional[date]
    results_due: Optional[date]
    day: Optional[int]
    days_left: Optional[int]
    pilot_days: int
    budget_year_start: Optional[date]
    message: str


class ItQuestionOut(BaseModel):
    id: UUID
    question: str
    asked_by_name: str
    asked_at: datetime
    answer: Optional[str]
    answered_by: Optional[str]
    answered_at: Optional[datetime]
    doc_links: list[str]


class ItQuestionAdminOut(ItQuestionOut):
    asked_by_email: Optional[str]


class ItReviewOut(BaseModel):
    id: UUID
    plan_id: UUID
    status: ReviewStatus
    reviewer_name: Optional[str]
    reviewer_email: Optional[str]
    approved_on: Optional[date]
    clock_start: Optional[date]
    not_needed: bool
    notes: Optional[str]
    pack_sent_at: Optional[datetime]
    decided_at: Optional[datetime]
    link_expires_at: Optional[datetime]


class ItReviewAdminOut(BaseModel):
    review: Optional[ItReviewOut]
    questions: list[ItQuestionAdminOut]
    open_questions: int
    link: Optional[str] = Field(description="The reviewer's link (path on the web app) while it is valid")
    clock: PilotClockOut


class ItReviewPublicOut(BaseModel):
    plant_name: str
    line_name: Optional[str]
    status: ReviewStatus
    reviewer_name: Optional[str]
    link_expires_at: Optional[datetime]
    pilot_days: int
    clock_message: str
    pack: list[PackSectionOut]
    permissions: list[PermissionOut]
    checklist: list[ChecklistItemOut]
    questions: list[ItQuestionOut]
    security_page: str = SECURITY_PAGE


class ItSendIn(BaseModel):
    reviewer_name: Optional[str] = Field(default=None, max_length=120)
    reviewer_email: Optional[str] = Field(default=None, max_length=254)
    expires_in_days: int = Field(default=DEFAULT_DAYS, ge=1, le=MAX_DAYS)


class ItNotNeededIn(BaseModel):
    by_name: str = Field(min_length=1, max_length=120, description="Who at the plant says no review is needed")
    notes: Optional[str] = Field(default=None, max_length=2000)


class ItAnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)
    answered_by: Optional[str] = Field(default=None, max_length=120, description="Your name; your email when empty")
    doc_links: list[str] = Field(default_factory=list, max_length=10)


class ItAskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    name: str = Field(min_length=1, max_length=120)
    email: Optional[str] = Field(default=None, max_length=254)


class ItDecisionIn(BaseModel):
    decision: Literal["approved", "declined"]
    name: str = Field(min_length=1, max_length=120)
    email: Optional[str] = Field(default=None, max_length=254)
    notes: Optional[str] = Field(default=None, max_length=2000)
    checklist: list[str] = Field(default_factory=list, max_length=20, description="Checklist keys the reviewer ticked")


# ---- mapping ----------------------------------------------------------------------------------------

def _need(principal: Any, scope: str) -> None:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")


def clock_for(plan: Any, review: Any, today: date) -> PilotClockOut:
    """rules.pricing.pilot_clock from the stored plan and review. A pilot with no review row and an active / ended
    status started before IT reviews existed: its own dates are its clock."""
    status = review.status if review is not None else None
    if review is not None:
        start = review.clock_start
    else:
        start = plan.start_date if plan.status in ("active", "ended") else None
    try:
        c = pilot_clock(plan_status=plan.status, review_status=status, clock_start=start, today=today,
                        fiscal_year_start_month=plan.fiscal_year_start_month)
    except PricingInputError as e:
        raise HTTPException(409, e.message) from None
    return PilotClockOut(plan_id=plan.id, stage=c.stage, stage_label=STAGE_LABELS[c.stage],
                         stages=["proposed", "it_review", "active", "results", "decision"], review_status=c.review_status,
                         clock_started=c.clock_started, start=c.start, end=c.end, results_due=c.results_due, day=c.day,
                         days_left=c.days_left, pilot_days=PRICE_BOOK.pilot_days, budget_year_start=c.budget_year_start,
                         message=c.message)


def _review_out(r: Any) -> ItReviewOut:
    return ItReviewOut(id=r.id, plan_id=r.plan_id, status=r.status, reviewer_name=r.reviewer_name,
                       reviewer_email=r.reviewer_email, approved_on=r.approved_on, clock_start=r.clock_start,
                       not_needed=r.not_needed, notes=r.notes, pack_sent_at=r.pack_sent_at, decided_at=r.decided_at,
                       link_expires_at=r.link_expires_at)


def _q(q: Any, *, admin: bool) -> Any:
    base = dict(id=q.id, question=q.question, asked_by_name=q.asked_by_name, asked_at=q.asked_at, answer=q.answer,
                answered_by=q.answered_by, answered_at=q.answered_at, doc_links=q.doc_links)
    return ItQuestionAdminOut(**base, asked_by_email=q.asked_by_email) if admin else ItQuestionOut(**base)


def _link_for(r: Any, now: datetime) -> Optional[str]:
    if r is None or not r.link_nonce or r.link_expires_at is None or r.link_expires_at <= now:
        return None
    secret = link_secret()
    return link_path(make_token(r.id, r.link_expires_at, r.link_nonce, secret)) if secret else None


def _pilot(s: Any, plan_id: UUID) -> Any:
    plan = _plans().get_plan(s, plan_id)
    if plan.kind != "pilot":
        raise HTTPException(422, "Only a pilot has an IT review and a pilot clock")
    return plan


def _admin(s: Any, plan: Any, today: date, now: datetime) -> ItReviewAdminOut:
    r = _repo().get_for_plan(s, plan.id)
    qs = _repo().questions(s, r.id) if r is not None else []
    return ItReviewAdminOut(review=_review_out(r) if r else None, questions=[_q(q, admin=True) for q in qs],
                            open_questions=sum(1 for q in qs if q.answer is None), link=_link_for(r, now),
                            clock=clock_for(plan, r, today))


def _who(principal: Any, given: Optional[str]) -> str:
    name = (given or "").strip() or (principal.email or "").strip() or "Plant admin"
    return name[:120]


# ---- routes: the plant admin ----------------------------------------------------------------------------

@router.get("/plans/{plan_id}/clock", response_model=PilotClockOut)
def get_pilot_clock(plan_id: UUID, principal=Depends(require("plant:read")),
                    today: date = Depends(get_review_today)) -> PilotClockOut:
    with tenant_db(principal) as s:
        plan = _pilot(s, plan_id)
        return clock_for(plan, _repo().get_for_plan(s, plan_id), today)


@router.get("/plans/{plan_id}/it-review", response_model=ItReviewAdminOut)
def get_it_review(plan_id: UUID, principal=Depends(require("plant:read")), today: date = Depends(get_review_today),
                  now: datetime = Depends(get_review_now)) -> ItReviewAdminOut:
    with tenant_db(principal) as s:
        return _admin(s, _pilot(s, plan_id), today, now)


@router.post("/plans/{plan_id}/it-review/send", response_model=ItReviewAdminOut)
def send_it_pack(plan_id: UUID, body: ItSendIn, principal=Depends(require("plant:write")),
                 today: date = Depends(get_review_today), now: datetime = Depends(get_review_now)) -> ItReviewAdminOut:
    """Hold the pilot's clock and make a new signed link for IT (any older link stops working)."""
    _need(principal, "plant:write")
    _secret()
    expires = (now + timedelta(days=body.expires_in_days)).replace(microsecond=0)
    with tenant_db(principal) as s:
        _pilot(s, plan_id)
        _plans().hold_clock(s, plan_id)
        _repo().send_pack(s, plan_id, nonce=secrets.token_urlsafe(24), expires_at=expires,
                          reviewer_name=body.reviewer_name, reviewer_email=body.reviewer_email)
        return _admin(s, _plans().get_plan(s, plan_id), today, now)


@router.post("/plans/{plan_id}/it-review/not-needed", response_model=ItReviewAdminOut)
def it_review_not_needed(plan_id: UUID, body: ItNotNeededIn, principal=Depends(require("plant:write")),
                         today: date = Depends(get_review_today),
                         now: datetime = Depends(get_review_now)) -> ItReviewAdminOut:
    """The plant says no IT review is needed: recorded with the name given, and the clock starts today."""
    _need(principal, "plant:write")
    d = pilot_dates(today)
    with tenant_db(principal) as s:
        _pilot(s, plan_id)
        _plans().hold_clock(s, plan_id)
        _repo().mark_not_needed(s, plan_id, by_name=body.by_name, on=today, clock_start=d.start, clock_end=d.end,
                                notes=body.notes)
        return _admin(s, _plans().get_plan(s, plan_id), today, now)


@router.delete("/plans/{plan_id}/it-review/link", response_model=ItReviewAdminOut)
def stop_it_link(plan_id: UUID, principal=Depends(require("plant:write")), today: date = Depends(get_review_today),
                 now: datetime = Depends(get_review_now)) -> ItReviewAdminOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        plan = _pilot(s, plan_id)
        _repo().revoke_link(s, plan_id)
        return _admin(s, plan, today, now)


@router.post("/plans/{plan_id}/it-review/questions/{question_id}/answer", response_model=ItQuestionAdminOut)
def answer_it_question(plan_id: UUID, question_id: UUID, body: ItAnswerIn, principal=Depends(require("plant:write"))
                       ) -> ItQuestionAdminOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        _pilot(s, plan_id)
        r = _repo().get_for_plan(s, plan_id)
        if r is None or question_id not in {q.id for q in _repo().questions(s, r.id)}:
            raise HTTPException(404, "No such question on this pilot's IT review")
        q = _repo().answer(s, question_id, answer=body.answer, answered_by=_who(principal, body.answered_by),
                           doc_links=body.doc_links)
        return _q(q, admin=True)


# ---- routes: the IT reviewer (public, the signed link is the credential) ---------------------------------

Token = Path(pattern=TOKEN_PATTERN, max_length=120, description="The signed review link token")
_PUBLIC = {403: {"description": "Bad or replaced link"}, 404: {"description": "Malformed link"},
           410: {"description": "Link expired"}}


def _public(ss: Any, t: Any) -> ItReviewPublicOut:
    v = _repo().public_view(ss, t.tenant_id, t.review_id)
    r = v.review
    return ItReviewPublicOut(
        plant_name=v.plant_name, line_name=v.line_name, status=r.status, reviewer_name=r.reviewer_name,
        link_expires_at=r.link_expires_at, pilot_days=PRICE_BOOK.pilot_days,
        clock_message=(f"Approving starts the plant's free {PRICE_BOOK.pilot_days}-day pilot today. Until you approve, "
                       "the pilot's clock does not run."),
        pack=PACK, permissions=PERMISSIONS, checklist=CHECKLIST, questions=[_q(q, admin=False) for q in v.questions])


@router.get("/public/it-review/{token}", response_model=ItReviewPublicOut, responses=_PUBLIC)
def public_it_review(token: str = Token, now: datetime = Depends(get_review_now)) -> ItReviewPublicOut:
    with _link(token, now) as (ss, t):
        return _public(ss, t)


@router.post("/public/it-review/{token}/questions", response_model=ItReviewPublicOut, status_code=201,
             responses=_PUBLIC)
def public_it_ask(body: ItAskIn, token: str = Token, now: datetime = Depends(get_review_now)) -> ItReviewPublicOut:
    with _link(token, now) as (ss, t):
        _repo().ask(ss, t.tenant_id, t.review_id, question=body.question, name=body.name, email=body.email)
        return _public(ss, t)


@router.post("/public/it-review/{token}/decision", response_model=ItReviewPublicOut, responses=_PUBLIC)
def public_it_decide(body: ItDecisionIn, token: str = Token, now: datetime = Depends(get_review_now),
                     today: date = Depends(get_review_today)) -> ItReviewPublicOut:
    """Approve with your name (every checklist item ticked): the pilot's clock starts today. Or decline with a note."""
    unknown = set(body.checklist) - CHECKLIST_KEYS
    if unknown:
        raise HTTPException(422, f"Unknown checklist items: {', '.join(sorted(unknown))}")
    if body.decision == "approved" and set(body.checklist) != CHECKLIST_KEYS:
        raise HTTPException(422, "Tick every checklist item before you approve, or ask a question first")
    if body.decision == "declined" and not (body.notes or "").strip():
        raise HTTPException(422, "Say why you decline, so the plant can answer it")
    d = pilot_dates(today)
    with _link(token, now) as (ss, t):
        approve = body.decision == "approved"
        _repo().decide(ss, t.tenant_id, t.review_id, approve=approve, name=body.name, email=body.email,
                       notes=body.notes, on=today, clock_start=d.start if approve else None,
                       clock_end=d.end if approve else None)
        return _public(ss, t)


__all__ = ["CHECKLIST", "PACK", "PERMISSIONS", "clock_for", "link_path", "link_secret", "make_token", "router"]
