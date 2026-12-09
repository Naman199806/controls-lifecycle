"""IT / OT review of a pilot (brief 116): the security pack link, the reviewer's questions and the plant's answers,
and the reviewer's decision. Approving (or the plant saying no review is needed) starts the pilot's clock.

Two kinds of caller:

* the plant admin, in a tenant session (RLS): :func:`get_for_plan`, :func:`send_pack`, :func:`revoke_link`,
  :func:`mark_not_needed`, :func:`questions`, :func:`answer`;
* the reviewer, through the public signed link: the API checks the link's signature and expiry first, then calls
  :func:`link_target`, :func:`public_view`, :func:`ask` and :func:`decide` in the service session, always naming
  the tenant and the review the link was signed for.

Dates (day 1 and the last day of the pilot) are ``rules.pricing``'s job; the caller passes them in. Every question
and answer is kept. Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from . import plans
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

STATUSES = ("not_started", "pack_sent", "questions", "approved", "declined")
OPEN = ("pack_sent", "questions")
MAX_QUESTIONS = 200
MAX_QUESTION = 2000
MAX_ANSWER = 4000
MAX_NOTES = 2000
MAX_NAME = 120
MAX_LINKS = 10
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{1,63}$")
NONCE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
DOC_LINK = re.compile(r"^(docs/[A-Za-z0-9_./-]{1,200}\.md|https://racklore\.ai/[A-Za-z0-9_./#?=&-]{0,200})$")


@dataclass(frozen=True)
class ItReview:
    id: UUID
    plan_id: UUID
    status: str
    reviewer_name: Optional[str]
    reviewer_email: Optional[str]
    approved_on: Optional[date]
    clock_start: Optional[date]
    not_needed: bool
    notes: Optional[str]
    link_nonce: Optional[str]
    link_expires_at: Optional[datetime]
    pack_sent_at: Optional[datetime]
    decided_at: Optional[datetime]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Question:
    id: UUID
    review_id: UUID
    question: str
    asked_by_name: str
    asked_by_email: Optional[str]
    asked_at: datetime
    answer: Optional[str]
    answered_by: Optional[str]
    answered_at: Optional[datetime]
    doc_links: list[str]


@dataclass(frozen=True)
class LinkTarget:
    """What the API needs to check a public link: the tenant, the current nonce and when the link expires."""
    tenant_id: UUID
    review_id: UUID
    plan_id: UUID
    link_nonce: Optional[str]
    link_expires_at: Optional[datetime]
    status: str


@dataclass(frozen=True)
class PublicView:
    review: ItReview
    questions: list[Question]
    plant_name: str
    line_name: Optional[str]
    plan_status: str


def _bad(name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name})


def _text(name: str, v: Optional[str], limit: int, *, required: bool = True) -> Optional[str]:
    v = (v or "").strip()
    if not v:
        if required:
            raise _bad(name, f"{name.replace('_', ' ')} is required")
        return None
    if len(v) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} must be at most {limit} characters")
    return v


def _email(name: str, v: Optional[str]) -> Optional[str]:
    v = (v or "").strip() or None
    if v is not None and not EMAIL.match(v):
        raise _bad(name, "that is not an email address")
    return v


def _links(v: Sequence[str]) -> list[str]:
    out = [str(x).strip() for x in (v or []) if str(x).strip()]
    if len(out) > MAX_LINKS:
        raise _bad("doc_links", f"at most {MAX_LINKS} document links")
    for x in out:
        if not DOC_LINK.match(x):
            raise _bad("doc_links", "a document link is a docs/*.md path or a https://racklore.ai page")
    return out


_R = ("id, plan_id, status, reviewer_name, reviewer_email, approved_on, clock_start, not_needed, notes, link_nonce, "
      "link_expires_at, pack_sent_at, decided_at, created_by, created_at, updated_at")
_Q = ("id, review_id, question, asked_by_name, asked_by_email, asked_at, answer, answered_by, answered_at, "
      "doc_links")


def _review(r: Any) -> ItReview:
    return ItReview(id=r.id, plan_id=r.plan_id, status=r.status, reviewer_name=r.reviewer_name,
                    reviewer_email=r.reviewer_email, approved_on=r.approved_on, clock_start=r.clock_start,
                    not_needed=r.not_needed, notes=r.notes, link_nonce=r.link_nonce,
                    link_expires_at=r.link_expires_at, pack_sent_at=r.pack_sent_at, decided_at=r.decided_at,
                    created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def _question(r: Any) -> Question:
    links = r.doc_links if isinstance(r.doc_links, list) else json.loads(r.doc_links or "[]")
    return Question(id=r.id, review_id=r.review_id, question=r.question, asked_by_name=r.asked_by_name,
                    asked_by_email=r.asked_by_email, asked_at=r.asked_at, answer=r.answer, answered_by=r.answered_by,
                    answered_at=r.answered_at, doc_links=list(links))


def _by_id(s: Any, tenant_id: UUID, review_id: UUID) -> ItReview:
    r = one_or_none(s, f"select {_R} from it_review where id = :id and tenant_id = :t", id=review_id, t=tenant_id)
    if r is None:
        raise StoreNotFound(f"IT review {review_id} not found", details={"table": "it_review", "id": str(review_id)})
    return _review(r)


def _pilot(s: TenantSession, plan_id: UUID) -> plans.Plan:
    plan = plans.get_plan(s, plan_id)                  # StoreNotFound through RLS for another tenant
    if plan.kind != "pilot":
        raise _bad("plan", "only a pilot has an IT review")
    return plan


# ---- the plant admin (tenant session) --------------------------------------------------------------

def get_for_plan(s: TenantSession, plan_id: UUID) -> Optional[ItReview]:
    r = one_or_none(s, f"select {_R} from it_review where plan_id = :p", p=plan_id)
    return _review(r) if r else None


def send_pack(s: TenantSession, plan_id: UUID, *, nonce: str, expires_at: datetime,
              reviewer_name: Optional[str] = None, reviewer_email: Optional[str] = None) -> ItReview:
    """Make (or renew) the reviewer's link: a new nonce, so any older link stops working. The pilot must be waiting
    (proposed: hold its clock first with ``plans.hold_clock``). A declined review is opened again."""
    if not NONCE.match(nonce or ""):
        raise _bad("nonce", "link nonce must be 16 to 64 URL-safe characters")
    name = _text("reviewer_name", reviewer_name, MAX_NAME, required=False)
    email = _email("reviewer_email", reviewer_email)
    plan = _pilot(s, plan_id)
    cur = get_for_plan(s, plan_id)
    if cur is not None and cur.status == "approved":
        raise StoreInvalidTransition("IT already approved this pilot; its clock is running",
                                     details={"status": cur.status})
    if plan.status != "proposed":
        raise StoreInvalidTransition(f"a {plan.status} pilot is not waiting for an IT review; hold its clock first",
                                     details={"plan_status": plan.status})
    if cur is None:
        execute(s, "insert into it_review (id, tenant_id, plan_id, status, reviewer_name, reviewer_email, link_nonce, "
                   "link_expires_at, pack_sent_at, created_by) values (:id, :t, :p, 'pack_sent', :n, :e, :nc, :x, now(), "
                   ":u)", id=uuid7(), t=s.tenant_id, p=plan_id, n=name, e=email, nc=nonce, x=expires_at,
                u=s.user_id)
    else:
        status = "questions" if cur.status == "questions" else "pack_sent"
        execute(s, "update it_review set status = :st, reviewer_name = coalesce(:n, reviewer_name), "
                   "reviewer_email = coalesce(:e, reviewer_email), link_nonce = :nc, link_expires_at = :x, "
                   "pack_sent_at = now(), decided_at = case when status = 'declined' then null else decided_at end, "
                   "updated_at = now() where id = :id",
                st=status, n=name, e=email, nc=nonce, x=expires_at, id=cur.id)
    got = get_for_plan(s, plan_id)
    assert got is not None
    return got


def revoke_link(s: TenantSession, plan_id: UUID) -> ItReview:
    cur = get_for_plan(s, plan_id)
    if cur is None:
        raise StoreNotFound(f"no IT review for plan {plan_id}", details={"table": "it_review"})
    execute(s, "update it_review set link_nonce = null, link_expires_at = null, updated_at = now() where id = :id",
            id=cur.id)
    return _by_id(s, s.tenant_id, cur.id)


def mark_not_needed(s: TenantSession, plan_id: UUID, *, by_name: str, on: date, clock_start: date,
                    clock_end: date, notes: Optional[str] = None) -> ItReview:
    """The plant says no IT review is needed: recorded as approved (not_needed, by whom) and the clock starts."""
    name = _text("by_name", by_name, MAX_NAME)
    note = _text("notes", notes, MAX_NOTES, required=False) or "No IT review needed (the plant said so)."
    _pilot(s, plan_id)
    cur = get_for_plan(s, plan_id)
    if cur is not None and cur.status == "approved":
        raise StoreInvalidTransition("this pilot's IT review is already approved", details={"status": cur.status})
    plans.start_clock(s, tenant_id=s.tenant_id, plan_id=plan_id, start=clock_start, end=clock_end)
    if cur is None:
        execute(s, "insert into it_review (id, tenant_id, plan_id, status, reviewer_name, approved_on, clock_start, "
                   "not_needed, notes, decided_at, created_by) values (:id, :t, :p, 'approved', :n, :on, :cs, true, "
                   ":no, now(), :u)", id=uuid7(), t=s.tenant_id, p=plan_id, n=name, on=on, cs=clock_start, no=note,
                u=s.user_id)
    else:
        execute(s, "update it_review set status = 'approved', reviewer_name = :n, approved_on = :on, "
                   "clock_start = :cs, not_needed = true, notes = :no, link_nonce = null, link_expires_at = null, "
                   "decided_at = now(), updated_at = now() where id = :id",
                n=name, on=on, cs=clock_start, no=note, id=cur.id)
    got = get_for_plan(s, plan_id)
    assert got is not None
    return got


def questions(s: Any, review_id: UUID, *, tenant_id: Optional[UUID] = None) -> list[Question]:
    """Every question, oldest first (RLS scopes a tenant session; the service session names the tenant)."""
    where = "review_id = :r" + (" and tenant_id = :t" if tenant_id is not None else "")
    return [_question(r) for r in rows(s, f"select {_Q} from it_review_question where {where} order by id limit :n",
                                       r=review_id, t=tenant_id, n=MAX_QUESTIONS)]


def answer(s: TenantSession, question_id: UUID, *, answer: str, answered_by: str,
           doc_links: Sequence[str] = ()) -> Question:
    """The plant answers (or corrects its answer to) a question. The question itself never changes."""
    text_ = _text("answer", answer, MAX_ANSWER)
    by = _text("answered_by", answered_by, MAX_NAME)
    links = _links(doc_links)
    r = one_or_none(s, f"update it_review_question set answer = :a, answered_by = :b, answered_by_user = :u, "
                       f"answered_at = now(), doc_links = cast(:l as jsonb) where id = :id returning {_Q}",
                    a=text_, b=by, u=s.user_id, l=json.dumps(links), id=question_id)
    if r is None:
        raise StoreNotFound(f"question {question_id} not found",
                            details={"table": "it_review_question", "id": str(question_id)})
    return _question(r)


# ---- the reviewer (service session, after the API checked the signed link) --------------------------

def link_target(ss: ServiceSession, review_id: UUID) -> Optional[LinkTarget]:
    r = one_or_none(ss, "select tenant_id, id, plan_id, link_nonce, link_expires_at, status from it_review "
                        "where id = :id", id=review_id)
    if r is None:
        return None
    return LinkTarget(tenant_id=r.tenant_id, review_id=r.id, plan_id=r.plan_id, link_nonce=r.link_nonce,
                      link_expires_at=r.link_expires_at, status=r.status)


def public_view(ss: ServiceSession, tenant_id: UUID, review_id: UUID) -> PublicView:
    review = _by_id(ss, tenant_id, review_id)
    r = one_or_none(ss, "select p.status, pl.name as plant_name, l.name as line_name from plan p "
                        "join plant pl on pl.id = p.plant_id left join line l on l.id = p.line_id "
                        "where p.id = :p and p.tenant_id = :t", p=review.plan_id, t=tenant_id)
    if r is None:
        raise StoreNotFound(f"plan {review.plan_id} not found", details={"table": "plan"})
    return PublicView(review=review, questions=questions(ss, review_id, tenant_id=tenant_id),
                      plant_name=r.plant_name, line_name=r.line_name, plan_status=r.status)


def ask(ss: ServiceSession, tenant_id: UUID, review_id: UUID, *, question: str, name: str,
        email: Optional[str]) -> Question:
    q = _text("question", question, MAX_QUESTION)
    who = _text("name", name, MAX_NAME)
    mail = _email("email", email)
    cur = _by_id(ss, tenant_id, review_id)
    if cur.status not in OPEN:
        raise StoreInvalidTransition(f"this review is {cur.status}; ask the plant to send the pack again",
                                     details={"status": cur.status})
    n = one_or_none(ss, "select count(*) as n from it_review_question where review_id = :r and tenant_id = :t",
                    r=review_id, t=tenant_id).n
    if n >= MAX_QUESTIONS:
        raise _bad("question", f"at most {MAX_QUESTIONS} questions per review")
    r = one_or_none(ss, f"insert into it_review_question (id, tenant_id, review_id, question, asked_by_name, "
                        f"asked_by_email) values (:id, :t, :r, :q, :n, :e) returning {_Q}",
                    id=uuid7(), t=tenant_id, r=review_id, q=q, n=who, e=mail)
    execute(ss, "update it_review set status = 'questions', reviewer_name = coalesce(reviewer_name, :n), "
                "reviewer_email = coalesce(reviewer_email, :e), updated_at = now() where id = :id and tenant_id = :t",
            n=who, e=mail, id=review_id, t=tenant_id)
    return _question(r)


def decide(ss: ServiceSession, tenant_id: UUID, review_id: UUID, *, approve: bool, name: str, email: Optional[str],
           notes: Optional[str], on: date, clock_start: Optional[date], clock_end: Optional[date]) -> ItReview:
    """The reviewer approves (the pilot's clock starts on ``clock_start``) or declines, with their name. The link
    keeps working read-only until it expires (questions and decisions are refused once decided); a declined review
    is re-opened by the plant sending the pack again, with a new link."""
    who = _text("name", name, MAX_NAME)
    mail = _email("email", email)
    note = _text("notes", notes, MAX_NOTES, required=False)
    cur = _by_id(ss, tenant_id, review_id)
    if cur.status not in OPEN:
        raise StoreInvalidTransition(f"this review is already {cur.status}", details={"status": cur.status})
    if approve:
        if clock_start is None or clock_end is None:
            raise _bad("clock_start", "approving starts the pilot clock: day 1 and the last day are required")
        plans.start_clock(ss, tenant_id=tenant_id, plan_id=cur.plan_id, start=clock_start, end=clock_end)
    n = execute(ss, "update it_review set status = :st, reviewer_name = :n, reviewer_email = coalesce(:e, reviewer_email), "
                    "notes = coalesce(:no, notes), approved_on = :on, clock_start = :cs, decided_at = now(), "
                    "updated_at = now() "
                    "where id = :id and tenant_id = :t and status in ('pack_sent', 'questions')",
                st="approved" if approve else "declined", n=who, e=mail, no=note, on=on if approve else None,
                cs=clock_start if approve else None, id=review_id, t=tenant_id)
    if n != 1:
        raise StoreInvalidTransition("the review changed meanwhile; reload it", details={"id": str(review_id)})
    return _by_id(ss, tenant_id, review_id)


__all__ = ["ItReview", "LinkTarget", "MAX_QUESTIONS", "OPEN", "PublicView", "Question", "STATUSES", "answer", "ask",
           "decide", "get_for_plan", "link_target", "mark_not_needed", "public_view", "questions", "revoke_link",
           "send_pack"]
