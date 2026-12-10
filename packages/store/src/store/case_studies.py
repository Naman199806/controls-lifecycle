"""Case studies (brief 136): an ended pilot's measured results become a one-page study the plant approves.

* ``pilot_facts`` reads the pilot plan's raw facts: results a person confirmed (brief 107), the line's CMMS work orders
  before and during the pilot, and done projects' KPI results (brief 124). Which of them may be shown is
  ``rules.case_study``'s decision (measured only, with a data window and a source; never an estimate); the API computes
  it and passes the result to ``create``. HTTP clients never pass metrics in.
* Anonymized by default. The plant's name is shown only when the plant's approver explicitly allows it.
* Status draft -> sent_for_approval -> approved (or back to draft with the plant's change request) -> published, and
  withdrawn from any of them at any time. Edits happen in draft only, so what the plant approved is what is published.
* Sending creates a signed link: a random token for the plant contact; only its SHA-256 is stored and it is used once.
  The approval page reads and answers by token in a service session (the contact has no account).
* A quote exists only as the approver typed it on the approval page, saved with their name, role and the time.
* Demo-data tenants cannot publish: the database marks their studies (``demo_data``) and a CHECK refuses publishing.
* ``public_studies`` reads published rows only; a withdrawn study leaves it at once.

Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from ._sql import Session, execute, one_or_none, paged_by_id, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .pilot import line_work_orders
from .session import TenantSession
from .walkdowns import uuid7

STATUSES = ("draft", "sent_for_approval", "approved", "published", "withdrawn")
MOVES: dict[str, tuple[str, ...]] = {
    "draft": ("sent_for_approval", "withdrawn"),
    "sent_for_approval": ("approved", "draft", "withdrawn"),
    "approved": ("published", "withdrawn"),
    "published": ("withdrawn",),
    "withdrawn": (),
}
TOKEN_PREFIX = "csa_"
TOKEN_TTL = timedelta(days=14)
BASELINE_DAYS = 90
MAX_TITLE, MAX_SUMMARY, MAX_QUOTE, MAX_NAME, MAX_NOTE = 160, 1200, 600, 120, 1000
MAX_PUBLIC = 50
MAX_METRICS = 12
DEFAULT_LABEL = "A manufacturing plant"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PilotFacts:
    """An ended pilot plan's raw facts, for ``rules.case_study.metrics_from_facts``."""
    plan_id: UUID
    plant_name: str
    line_name: Optional[str]
    start_date: date
    end_date: date
    baseline: dict[str, Any]           # the pilot's baseline (since / until give the before window)
    orders: list[Any]                  # store.pilot.LineOrder, the before window through the pilot's end
    results: list[Any]                 # confirmed pilot results (id, kind, value, unit, summary, evidence_ids)
    projects: list[tuple[UUID, dict[str, Any]]]   # done projects on the line since the start, with their result

    @property
    def names(self) -> list[str]:
        """Plant and line names: never in an anonymized study's words."""
        return [n for n in (self.plant_name, self.line_name) if n]


@dataclass(frozen=True)
class CaseStudy:
    id: UUID
    plan_id: UUID
    status: str
    title: str
    summary: str
    anonymized: bool
    anonymized_label: str
    plant_display_name: Optional[str]
    metrics: list[dict[str, Any]]
    excluded: list[dict[str, Any]]
    rule_version: str
    quote_text: Optional[str]
    quote_approver_name: Optional[str]
    quote_approver_role: Optional[str]
    quote_approved_at: Optional[datetime]
    contact_name: Optional[str]
    contact_email: Optional[str]
    token_expires_at: Optional[datetime]
    sent_at: Optional[datetime]
    change_request: Optional[str]
    approval: Optional[dict[str, Any]]
    approved_at: Optional[datetime]
    published_at: Optional[datetime]
    withdrawn_at: Optional[datetime]
    demo_data: bool
    created_at: datetime
    updated_at: datetime

    @property
    def who(self) -> str:
        """How the study names the plant: the anonymized label unless the plant approved its name."""
        return self.anonymized_label if self.anonymized else (self.plant_display_name or self.anonymized_label)

    @property
    def quote_by(self) -> Optional[str]:
        """The quote's attribution: the role only when anonymized (a name would identify the plant)."""
        if not self.quote_text:
            return None
        if self.anonymized:
            return self.quote_approver_role or "Plant approver"
        return ", ".join(x for x in (self.quote_approver_name, self.quote_approver_role) if x)


@dataclass(frozen=True)
class PublicCaseStudy:
    """A published study as anyone sees it: no tenant, plan, contact, evidence or (when anonymized) names."""
    id: UUID
    who: str
    title: str
    summary: str
    metrics: list[dict[str, Any]]
    quote: Optional[str]
    quote_by: Optional[str]
    published_on: date


# ---- helpers -------------------------------------------------------------------------------------

def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _text(name: str, v: Any, limit: int, *, required: bool = False) -> Optional[str]:
    if v is None:
        if required:
            raise _bad(name, f"{name.replace('_', ' ')} is required")
        return None
    if not isinstance(v, str):
        raise _bad(name, f"{name.replace('_', ' ')} must be text")
    v = v.strip()
    if required and not v:
        raise _bad(name, f"{name.replace('_', ' ')} is required")
    if len(v) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} is at most {limit} characters", max_length=limit)
    return v or None


def _short(name: str, v: Any, *, low: int = 1, required: bool = False) -> Optional[str]:
    v = " ".join(v.split()) if isinstance(v, str) else v
    if v is None or v == "":
        if required:
            raise _bad(name, f"{name.replace('_', ' ')} is required")
        return None
    if not isinstance(v, str) or not low <= len(v) <= MAX_NAME:
        raise _bad(name, f"{name.replace('_', ' ')} must be {low} to {MAX_NAME} characters")
    return v


# ---- facts -------------------------------------------------------------------------------------

def _start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _end(d: date) -> datetime:
    return datetime.combine(d, time.max, tzinfo=timezone.utc)


def _before_start(baseline: dict[str, Any], start: date) -> date:
    try:
        since = date.fromisoformat(str(baseline["since"])[:10])
        return min(since, start - timedelta(days=30))     # rules.impact compares the 30 days before the start
    except (KeyError, ValueError):
        return start - timedelta(days=BASELINE_DAYS)


def _plan(s: TenantSession, plan_id: UUID) -> Any:
    plan = one_or_none(s, "select p.id, p.kind, p.status, p.line_id, p.start_date, p.end_date, pl.name as plant, "
                          "l.name as line from plan p join plant pl on pl.id = p.plant_id "
                          "left join line l on l.id = p.line_id where p.id = :id", id=plan_id)
    if plan is None:
        raise StoreNotFound(f"plan {plan_id} not found", details={"table": "plan", "id": str(plan_id)})
    if plan.kind != "pilot":
        raise _bad("plan_id", "a case study is built from a pilot plan")
    if plan.status != "ended":
        raise StoreInvalidTransition("build the case study when the pilot has ended", details={"status": plan.status})
    return plan


def pilot_facts(s: TenantSession, plan_id: UUID) -> PilotFacts:
    """The ended pilot plan's raw facts. Refused before the pilot ends."""
    plan = _plan(s, plan_id)
    pilot = one_or_none(s, "select id, baseline from pilot where line_id = :l", l=plan.line_id) if plan.line_id else None
    baseline = _json(pilot.baseline, {}) if pilot else {}
    orders: list[Any] = []
    projects: list[tuple[UUID, dict[str, Any]]] = []
    if plan.line_id is not None:
        orders = line_work_orders(s, plan.line_id, since=_start(_before_start(baseline, plan.start_date)),
                                  until=_end(plan.end_date))
        projects = [(p.id, _json(p.result, {})) for p in rows(
            s, "select id, result from project where line_id = :l and status = 'done' and result is not null "
               "and completed_on >= :a order by completed_on desc, id desc limit 5", l=plan.line_id, a=plan.start_date)]
    results = [] if pilot is None else rows(
        s, "select id, kind, value, unit, summary, evidence_ids from pilot_result where pilot_id = :p "
           "and confirmed_at is not null order by id limit 200", p=pilot.id)
    return PilotFacts(plan_id=plan.id, plant_name=plan.plant, line_name=plan.line, start_date=plan.start_date,
                      end_date=plan.end_date, baseline=baseline, orders=orders, results=results, projects=projects)


def plant_names(s: TenantSession, plan_id: UUID) -> list[str]:
    r = one_or_none(s, "select pl.name as plant, l.name as line from plan p join plant pl on pl.id = p.plant_id "
                       "left join line l on l.id = p.line_id where p.id = :id", id=plan_id)
    return [] if r is None else [n for n in (r.plant, r.line) if n]


def is_demo(s: TenantSession) -> bool:
    return bool(one_or_none(s, "select case_study_tenant_is_demo(:t) as d", t=s.tenant_id).d)


# ---- studies -------------------------------------------------------------------------------------

_COLS = ("id, plan_id, status, title, summary, anonymized, anonymized_label, plant_display_name, metrics, excluded, "
         "rule_version, quote_text, quote_approver_name, quote_approver_role, quote_approved_at, contact_name, "
         "contact_email, token_expires_at, sent_at, change_request, approval, approved_at, published_at, withdrawn_at, "
         "demo_data, created_at, updated_at")


def _study(r: Any) -> CaseStudy:
    return CaseStudy(
        id=r.id, plan_id=r.plan_id, status=r.status, title=r.title, summary=r.summary, anonymized=r.anonymized,
        anonymized_label=r.anonymized_label, plant_display_name=r.plant_display_name, metrics=_json(r.metrics, []),
        excluded=_json(r.excluded, []), rule_version=r.rule_version, quote_text=r.quote_text,
        quote_approver_name=r.quote_approver_name, quote_approver_role=r.quote_approver_role,
        quote_approved_at=r.quote_approved_at, contact_name=r.contact_name, contact_email=r.contact_email,
        token_expires_at=r.token_expires_at, sent_at=r.sent_at, change_request=r.change_request,
        approval=_json(r.approval, None), approved_at=r.approved_at, published_at=r.published_at,
        withdrawn_at=r.withdrawn_at, demo_data=r.demo_data, created_at=r.created_at, updated_at=r.updated_at)


def _metric_rows(metrics: Any) -> list[dict[str, Any]]:
    """Structural check of the shown metrics the API computed with rules.case_study: each has a source and window."""
    if not isinstance(metrics, list) or not 1 <= len(metrics) <= MAX_METRICS:
        raise StoreInvalidTransition("the pilot has no measured result a case study may show yet",
                                     details={"field": "metrics"})
    for m in metrics:
        if not isinstance(m, dict) or not str(m.get("source") or "").strip() or not m.get("window") \
                or m.get("basis") != "measured":
            raise _bad("metrics", "every shown result is measured, with its source and data window")
    return metrics


def create(s: TenantSession, plan_id: UUID, *, title: str, metrics: list[dict[str, Any]],
           excluded: list[dict[str, Any]], rule_version: str, summary: str = "",
           anonymized_label: Optional[str] = None) -> CaseStudy:
    """A draft for an ended pilot plan with the metrics ``rules.case_study`` selected from ``pilot_facts``."""
    title = _text("title", title, MAX_TITLE, required=True)
    summary = _text("summary", summary, MAX_SUMMARY) or ""
    label = _short("anonymized_label", anonymized_label, low=3) or DEFAULT_LABEL
    if not rule_version or len(rule_version) > 40:
        raise _bad("rule_version", "rule version is required")
    _plan(s, plan_id)
    metrics = _metric_rows(metrics)
    sid = uuid7()
    execute(s, "insert into case_study (id, tenant_id, plan_id, title, summary, anonymized_label, metrics, excluded, "
               "rule_version, created_by) values (:id, :t, :p, :ti, :su, :la, cast(:m as jsonb), cast(:x as jsonb), "
               ":rv, :u)",
            id=sid, t=s.tenant_id, p=plan_id, ti=title, su=summary, la=label, m=json.dumps(metrics, default=str),
            x=json.dumps(list(excluded)[:60], default=str), rv=rule_version, u=s.user_id)
    return get(s, sid)


def get(s: Session, study_id: UUID) -> CaseStudy:
    r = one_or_none(s, f"select {_COLS} from case_study where id = :id", id=study_id)
    if r is None:
        raise StoreNotFound(f"case study {study_id} not found", details={"table": "case_study", "id": str(study_id)})
    return _study(r)


def list_studies(s: TenantSession, *, plan_id: Optional[UUID] = None, cursor: Optional[str] = None,
                 limit: Optional[int] = None) -> Page[CaseStudy]:
    where, params = ([], {}) if plan_id is None else (["plan_id = :p"], {"p": plan_id})
    return paged_by_id(s, "case_study", f"select {_COLS} from case_study", where, params, cursor, limit, _study)


_UNSET: Any = object()


def update(s: TenantSession, study_id: UUID, *, title: Any = _UNSET, summary: Any = _UNSET,
           anonymized: Any = _UNSET, anonymized_label: Any = _UNSET, plant_display_name: Any = _UNSET) -> CaseStudy:
    """Edits, in draft only. Metrics and the quote never change here."""
    cur = get(s, study_id)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"a {cur.status.replace('_', ' ')} study cannot be edited",
                                     details={"status": cur.status})
    sets: dict[str, Any] = {}
    if title is not _UNSET:
        sets["title"] = _text("title", title, MAX_TITLE, required=True)
    if summary is not _UNSET:
        sets["summary"] = _text("summary", summary, MAX_SUMMARY) or ""
    if anonymized is not _UNSET:
        if not isinstance(anonymized, bool):
            raise _bad("anonymized", "anonymized is true or false")
        sets["anonymized"] = anonymized
    if anonymized_label is not _UNSET:
        sets["anonymized_label"] = _short("anonymized_label", anonymized_label, low=3, required=True)
    if plant_display_name is not _UNSET:
        sets["plant_display_name"] = _short("plant_display_name", plant_display_name, low=2)
    if not sets:
        return cur
    cols = ", ".join(f"{k} = :{k}" for k in sets)
    execute(s, f"update case_study set {cols}, updated_at = now() where id = :id and status = 'draft'",
            id=study_id, **sets)
    return get(s, study_id)


def _move(s: Session, cur: CaseStudy, to: str, extra: str = "", **params: Any) -> CaseStudy:
    if to not in MOVES[cur.status]:
        raise StoreInvalidTransition(f"a {cur.status.replace('_', ' ')} study cannot become {to.replace('_', ' ')}",
                                     details={"from": cur.status, "to": to, "allowed": list(MOVES[cur.status])})
    n = execute(s, f"update case_study set status = :to{extra}, updated_at = now() where id = :id and status = :f",
                to=to, id=cur.id, f=cur.status, **params)
    if n != 1:
        raise StoreInvalidTransition("the study changed meanwhile; reload it", details={"from": cur.status})
    return get(s, cur.id)


def send_for_approval(s: TenantSession, study_id: UUID, *, contact_name: str, contact_email: Optional[str] = None,
                      now: Optional[datetime] = None) -> tuple[CaseStudy, str]:
    """Draft -> sent for approval. Returns the study and the signed link's token (shown once, stored hashed). The API
    checks the words first (rules.case_study: numbers backed by a shown metric, no plant name when anonymized)."""
    cur = get(s, study_id)
    if cur.status != "draft":
        return _move(s, cur, "sent_for_approval"), ""            # raises with the allowed moves
    name = _short("contact_name", contact_name, required=True)
    email = (contact_email or "").strip() or None
    if email is not None and (len(email) > 200 or not EMAIL.match(email)):
        raise _bad("contact_email", "contact email is not a valid address")
    if not cur.anonymized and not cur.plant_display_name:
        raise _bad("plant_display_name", "a named study needs the name the plant would be shown as")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = now or _now()
    st = _move(s, cur, "sent_for_approval", ", contact_name = :cn, contact_email = :ce, token_hash = :h, "
               "token_expires_at = :e, sent_at = :n, change_request = null",
               cn=name, ce=email, h=hash_token(token), e=now + TOKEN_TTL, n=now)
    return st, token


def by_token(s: Session, token: str, *, now: Optional[datetime] = None) -> CaseStudy:
    """The study a signed link points at (service session: the plant contact has no account). Unknown, used,
    expired or malformed links are all StoreNotFound."""
    if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX) or len(token) > 100:
        raise StoreNotFound("approval link not found")
    r = one_or_none(s, f"select {_COLS} from case_study where token_hash = :h and status = 'sent_for_approval' "
                       "and token_expires_at > :now", h=hash_token(token), now=now or _now())
    if r is None:
        raise StoreNotFound("this approval link is used, expired or withdrawn")
    return _study(r)


def approve_by_token(s: Session, token: str, *, approver_name: str, approver_role: str,
                     quote_text: Optional[str] = None, plant_name_approved: bool = False,
                     now: Optional[datetime] = None) -> CaseStudy:
    """The plant's approver approves on the signed link. A quote is their own words, saved with their name and the
    time. A named study needs their explicit approval to show the plant's name. The link is used up."""
    cur = by_token(s, token, now=now)
    name = _short("approver_name", approver_name, required=True)
    role = _short("approver_role", approver_role, required=True)
    quote = _text("quote_text", quote_text, MAX_QUOTE)
    if not cur.anonymized and plant_name_approved is not True:
        raise _bad("plant_name_approved", "the study shows the plant's name; approve showing it, or ask for changes")
    now = now or _now()
    approval = {"approver_name": name, "approver_role": role, "approved_at": now.isoformat(timespec="seconds"),
                "plant_name_approved": bool(plant_name_approved) and not cur.anonymized,
                "shown_as": cur.who, "quote_given": quote is not None, "rule_version": cur.rule_version,
                "metrics": [m.get("key") for m in cur.metrics], "via": "signed_link"}
    return _move(s, cur, "approved", ", approval = cast(:ap as jsonb), approved_at = :n, token_hash = null, "
                 "quote_text = :q, quote_approver_name = :qn, quote_approver_role = :qr, quote_approved_at = :qa",
                 ap=json.dumps(approval), n=now, q=quote, qn=name if quote else None, qr=role if quote else None,
                 qa=now if quote else None)


def request_changes_by_token(s: Session, token: str, *, approver_name: str, note: str,
                             now: Optional[datetime] = None) -> CaseStudy:
    """The plant asks for changes: back to draft with their note; the link is used up."""
    cur = by_token(s, token, now=now)
    name = _short("approver_name", approver_name, required=True)
    note = _text("note", note, MAX_NOTE, required=True)
    return _move(s, cur, "draft", ", token_hash = null, token_expires_at = null, change_request = :cr",
                 cr=f"{name}: {note}")


def publish(s: TenantSession, study_id: UUID) -> CaseStudy:
    """Approved -> published (the references library and the landing customers page read published rows)."""
    cur = get(s, study_id)
    if cur.demo_data or is_demo(s):
        raise StoreInvalidTransition("a study from demo data cannot be published", details={"demo_data": True})
    if cur.status == "approved" and (cur.approval is None or not cur.metrics):
        raise StoreInvalidTransition("no approval record from the plant", details={"status": cur.status})
    return _move(s, cur, "published", ", published_at = now()")


def withdraw(s: TenantSession, study_id: UUID) -> CaseStudy:
    """Withdrawn at any time: it disappears from the site at once and an open approval link stops working."""
    return _move(s, get(s, study_id), "withdrawn", ", withdrawn_at = now(), token_hash = null")


# ---- public (read-only, service role) --------------------------------------------------------------

def _public_metric(m: dict[str, Any]) -> dict[str, Any]:
    keep = ("key", "label", "value", "unit", "before", "after", "window", "before_window", "note")
    return {k: m.get(k) for k in keep if m.get(k) is not None}


def to_public(st: CaseStudy) -> PublicCaseStudy:
    return PublicCaseStudy(id=st.id, who=st.who, title=st.title, summary=st.summary,
                           metrics=[_public_metric(m) for m in st.metrics], quote=st.quote_text, quote_by=st.quote_by,
                           published_on=(st.published_at or st.updated_at).date())


def public_studies(s: Session, *, limit: int = MAX_PUBLIC) -> list[PublicCaseStudy]:
    """Published studies, newest first (use store.public_lookup.public_session). Never a demo study."""
    got = rows(s, f"select {_COLS} from case_study where status = 'published' and not demo_data "
                  "order by published_at desc, id desc limit :n", n=max(1, min(int(limit), MAX_PUBLIC)))
    return [to_public(_study(r)) for r in got]


__all__ = ["CaseStudy", "DEFAULT_LABEL", "PilotFacts", "MOVES", "PublicCaseStudy", "STATUSES",
           "TOKEN_PREFIX", "TOKEN_TTL", "approve_by_token", "by_token", "create", "get", "hash_token",
           "is_demo", "list_studies", "pilot_facts", "plant_names", "public_studies", "publish",
           "request_changes_by_token", "send_for_approval", "to_public", "update", "withdraw"]
