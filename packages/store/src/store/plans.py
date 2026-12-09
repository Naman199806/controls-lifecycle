"""Plans repository (brief 115): plans, pilot success criteria, quotes and integrator referrals.

Prices, dates and "is this criterion met" are ``rules.pricing``'s job: the caller computes and passes the results
in; this module stores them. A criterion is confirmed (met yes / no) by a person; who and when are kept. A quote
is a document a person signs; no payment is taken or stored here. Nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

PLAN_KINDS = ("pilot", "line", "plant")
PLAN_STATUSES = ("proposed", "active", "ended", "cancelled")
PLAN_MOVES = {"proposed": ("active", "cancelled"), "active": ("ended", "cancelled"), "ended": (), "cancelled": ()}
QUOTE_STATUSES = ("issued", "signed", "declined", "withdrawn")
REFERRAL_STATUSES = ("referred", "pilot", "customer", "closed")
MAX_CRITERIA = 3
MAX_EVIDENCE = 50
MAX_TEXT = 500
CODE = re.compile(r"^[A-Za-z0-9-]{3,40}$")
KEY = re.compile(r"^[a-z_]{3,40}$")
SHA = re.compile(r"^sha256:[0-9a-f]{64}$")
CURRENCY = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True)
class Plan:
    id: UUID
    plant_id: UUID
    line_id: Optional[UUID]
    kind: str
    lines: int
    start_date: date
    end_date: date
    status: str
    amount: int
    currency: str
    calculator_version: str
    fiscal_year_start_month: int
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CriterionRow:
    plan_id: UUID
    position: int
    criterion: str
    target: float
    observed: Optional[float]
    met: Optional[bool]
    evidence: list[dict[str, Any]]
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]
    updated_at: datetime


@dataclass(frozen=True)
class QuoteRow:
    id: UUID
    plant_id: UUID
    plan_id: Optional[UUID]
    number: str
    kind: str
    lines: int
    amount: int
    currency: str
    issued_on: date
    start_date: date
    end_date: date
    valid_until: date
    body: dict[str, Any]
    calculator_version: str
    pdf_ref: Optional[str]
    status: str
    signed_by_name: Optional[str]
    signed_on: Optional[date]
    created_by: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class Referral:
    id: UUID
    plant_id: UUID
    integrator: str
    code: Optional[str]
    status: str
    created_at: datetime
    updated_at: datetime


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


# ---- plans ---------------------------------------------------------------------------------------

_PLAN = ("id, plant_id, line_id, kind, lines, start_date, end_date, status, amount, currency, calculator_version, "
         "fiscal_year_start_month, created_by, created_at, updated_at")


def _plan(r: Any) -> Plan:
    return Plan(id=r.id, plant_id=r.plant_id, line_id=r.line_id, kind=r.kind, lines=r.lines, start_date=r.start_date,
                end_date=r.end_date, status=r.status, amount=r.amount, currency=r.currency,
                calculator_version=r.calculator_version, fiscal_year_start_month=r.fiscal_year_start_month,
                created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def create_plan(s: TenantSession, *, plant_id: UUID, line_id: Optional[UUID], kind: str, lines: int, start_date: date,
                end_date: date, amount: int, currency: str, calculator_version: str,
                fiscal_year_start_month: int = 1) -> Plan:
    if kind not in PLAN_KINDS:
        raise _bad("kind", f"kind must be one of {', '.join(PLAN_KINDS)}")
    if not 1 <= int(lines) <= 200:
        raise _bad("lines", "lines must be 1 to 200")
    if kind == "pilot" and (lines != 1 or amount != 0 or line_id is None):
        raise _bad("kind", "a pilot is one named line, free")
    if amount < 0 or end_date < start_date or not CURRENCY.match(currency or ""):
        raise _bad("amount", "amount 0 or more, end on or after start, a 3-letter currency")
    if not calculator_version or len(calculator_version) > 40:
        raise _bad("calculator_version", "calculator version is required")
    if not 1 <= fiscal_year_start_month <= 12:
        raise _bad("fiscal_year_start_month", "budget year start month must be 1 to 12")
    require_visible(s, "plant", plant_id)
    if line_id is not None:
        r = one_or_none(s, "select plant_id from line where id = :id", id=line_id)
        if r is None:
            raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
        if r.plant_id != plant_id:
            raise _bad("line_id", "the line belongs to another plant")
    pid = uuid7()
    execute(s, "insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, amount, currency, "
               "calculator_version, fiscal_year_start_month, created_by) values (:id, :t, :p, :l, :k, :n, :sd, :ed, "
               ":a, :c, :v, :fy, :u)",
            id=pid, t=s.tenant_id, p=plant_id, l=line_id, k=kind, n=lines, sd=start_date, ed=end_date, a=amount,
            c=currency, v=calculator_version, fy=fiscal_year_start_month, u=s.user_id)
    return get_plan(s, pid)


def get_plan(s: TenantSession, plan_id: UUID) -> Plan:
    r = one_or_none(s, f"select {_PLAN} from plan where id = :id", id=plan_id)
    if r is None:
        raise StoreNotFound(f"plan {plan_id} not found", details={"table": "plan", "id": str(plan_id)})
    return _plan(r)


def list_plans(s: TenantSession, *, plant_id: Optional[UUID] = None, cursor: Optional[str] = None,
               limit: Optional[int] = None) -> Page[Plan]:
    where, params = ([], {}) if plant_id is None else (["plant_id = :p"], {"p": plant_id})
    return paged_by_id(s, "plan", f"select {_PLAN} from plan", where, params, cursor, limit, _plan)


def set_status(s: TenantSession, plan_id: UUID, status: str) -> Plan:
    if status not in PLAN_STATUSES:
        raise _bad("status", f"status must be one of {', '.join(PLAN_STATUSES)}")
    cur = get_plan(s, plan_id)
    if status not in PLAN_MOVES[cur.status]:
        raise StoreInvalidTransition(f"a {cur.status} plan cannot become {status}",
                                     details={"from": cur.status, "to": status, "allowed": list(PLAN_MOVES[cur.status])})
    n = execute(s, "update plan set status = :to, updated_at = now() where id = :id and status = :f",
                to=status, id=plan_id, f=cur.status)
    if n != 1:
        raise StoreInvalidTransition("the plan changed meanwhile; reload it", details={"from": cur.status})
    return get_plan(s, plan_id)


# ---- the pilot clock (brief 116) -----------------------------------------------------------------

def hold_clock(s: TenantSession, plan_id: UUID) -> Plan:
    """A pilot waits for its IT review: an active pilot goes back to proposed (only here, and only before any
    criterion is confirmed). No clock runs until the review is approved; a proposed pilot is returned as is."""
    plan = get_plan(s, plan_id)
    if plan.kind != "pilot":
        raise _bad("plan", "only a pilot waits for an IT review")
    if plan.status == "proposed":
        return plan
    if plan.status != "active":
        raise StoreInvalidTransition(f"a {plan.status} pilot cannot wait for an IT review",
                                     details={"from": plan.status, "to": "proposed"})
    if any(c.confirmed_at is not None for c in criteria(s, plan_id)):
        raise StoreInvalidTransition("results are already confirmed on this pilot; its clock cannot be held",
                                     details={"plan_id": str(plan_id)})
    n = execute(s, "update plan set status = 'proposed', updated_at = now() where id = :id and status = 'active'",
                id=plan_id)
    if n != 1:
        raise StoreInvalidTransition("the plan changed meanwhile; reload it", details={"from": plan.status})
    return get_plan(s, plan_id)


def start_clock(s: Any, *, tenant_id: UUID, plan_id: UUID, start: date, end: date) -> None:
    """Start a pilot's clock: day 1 and the last day (rules.pricing.pilot_dates), status active. Works in a tenant
    session or the service session the public IT review link uses (the tenant is always named)."""
    if end < start:
        raise _bad("end", "the pilot ends on or after its first day")
    r = one_or_none(s, "select kind, status from plan where id = :id and tenant_id = :t", id=plan_id, t=tenant_id)
    if r is None:
        raise StoreNotFound(f"plan {plan_id} not found", details={"table": "plan", "id": str(plan_id)})
    if r.kind != "pilot" or r.status != "proposed":
        raise StoreInvalidTransition(f"a {r.status} {r.kind} plan cannot start a pilot clock",
                                     details={"from": r.status, "to": "active"})
    n = execute(s, "update plan set start_date = :sd, end_date = :ed, status = 'active', updated_at = now() "
                   "where id = :id and tenant_id = :t and status = 'proposed'", sd=start, ed=end, id=plan_id,
                t=tenant_id)
    if n != 1:
        raise StoreInvalidTransition("the plan changed meanwhile; reload it", details={"plan_id": str(plan_id)})


# ---- pilot criteria ------------------------------------------------------------------------------

_CRIT = "plan_id, position, criterion, target, observed, met, evidence, confirmed_by, confirmed_at, updated_at"


def _crit(r: Any) -> CriterionRow:
    return CriterionRow(plan_id=r.plan_id, position=r.position, criterion=r.criterion, target=float(r.target),
                        observed=None if r.observed is None else float(r.observed), met=r.met,
                        evidence=_json(r.evidence, []), confirmed_by=r.confirmed_by, confirmed_at=r.confirmed_at,
                        updated_at=r.updated_at)


def criteria(s: TenantSession, plan_id: UUID) -> list[CriterionRow]:
    return [_crit(r) for r in rows(s, f"select {_CRIT} from pilot_criteria where plan_id = :p order by position "
                                      "limit :n", p=plan_id, n=MAX_CRITERIA * 3)]


def set_criteria(s: TenantSession, plan_id: UUID, picked: Sequence[tuple[str, float]]) -> list[CriterionRow]:
    """Replace a pilot's agreed criteria (keys and targets checked by rules.pricing first). Not once one is confirmed."""
    plan = get_plan(s, plan_id)
    if plan.kind != "pilot":
        raise _bad("plan", "only a pilot has success criteria")
    if not 1 <= len(picked) <= MAX_CRITERIA or len({k for k, _ in picked}) != len(picked):
        raise _bad("criteria", f"1 to {MAX_CRITERIA} different criteria")
    for k, t in picked:
        if not KEY.match(k or "") or not t > 0:
            raise _bad("criteria", "a criterion key and a target above 0")
    if any(c.confirmed_at is not None for c in criteria(s, plan_id)):
        raise StoreInvalidTransition("a criterion is already confirmed; the agreed criteria cannot change",
                                     details={"plan_id": str(plan_id)})
    execute(s, "delete from pilot_criteria where plan_id = :p", p=plan_id)
    for i, (k, t) in enumerate(picked):
        execute(s, "insert into pilot_criteria (id, tenant_id, plan_id, position, criterion, target) "
                   "values (:id, :t, :p, :i, :k, :tg)", id=uuid7(), t=s.tenant_id, p=plan_id, i=i, k=k, tg=float(t))
    execute(s, "update plan set updated_at = now() where id = :id", id=plan_id)
    return criteria(s, plan_id)


def _one_crit(s: TenantSession, plan_id: UUID, criterion: str) -> CriterionRow:
    get_plan(s, plan_id)
    r = one_or_none(s, f"select {_CRIT} from pilot_criteria where plan_id = :p and criterion = :c",
                    p=plan_id, c=criterion)
    if r is None:
        raise StoreNotFound(f"criterion {criterion} not agreed for plan {plan_id}",
                            details={"table": "pilot_criteria", "criterion": criterion})
    return _crit(r)


def add_evidence(s: TenantSession, plan_id: UUID, criterion: str, *, text: str, value: Optional[float] = None,
                 ref: Optional[str] = None) -> CriterionRow:
    """Append evidence; a value becomes the criterion's observed value (the latest wins)."""
    text = (text or "").strip()
    if not text or len(text) > MAX_TEXT:
        raise _bad("text", f"evidence text must be 1 to {MAX_TEXT} characters")
    if ref is not None and (len(ref) > 200 or not ref.strip()):
        raise _bad("ref", "ref must be 1 to 200 characters")
    if value is not None and (value != value or value in (float("inf"), float("-inf"))):
        raise _bad("value", "value must be a finite number")
    cur = _one_crit(s, plan_id, criterion)
    if len(cur.evidence) >= MAX_EVIDENCE:
        raise _bad("evidence", f"at most {MAX_EVIDENCE} pieces of evidence per criterion")
    item = {"text": text, "value": value, "ref": ref, "added_by": str(s.user_id) if s.user_id else None,
            "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    execute(s, "update pilot_criteria set evidence = evidence || cast(:e as jsonb), "
               "observed = coalesce(:v, observed), updated_at = now() where plan_id = :p and criterion = :c",
            e=json.dumps([item]), v=value, p=plan_id, c=criterion)
    return _one_crit(s, plan_id, criterion)


def confirm(s: TenantSession, plan_id: UUID, criterion: str, *, met: bool) -> CriterionRow:
    """A person confirms the criterion met (or not met). Who and when are kept."""
    _one_crit(s, plan_id, criterion)
    execute(s, "update pilot_criteria set met = :m, confirmed_by = :u, confirmed_at = now(), updated_at = now() "
               "where plan_id = :p and criterion = :c", m=bool(met), u=s.user_id, p=plan_id, c=criterion)
    return _one_crit(s, plan_id, criterion)


def unconfirm(s: TenantSession, plan_id: UUID, criterion: str) -> CriterionRow:
    _one_crit(s, plan_id, criterion)
    execute(s, "update pilot_criteria set met = null, confirmed_by = null, confirmed_at = null, updated_at = now() "
               "where plan_id = :p and criterion = :c", p=plan_id, c=criterion)
    return _one_crit(s, plan_id, criterion)


# ---- quotes --------------------------------------------------------------------------------------

_QUOTE = ("id, plant_id, plan_id, number, kind, lines, amount, currency, issued_on, start_date, end_date, valid_until, "
          "body, calculator_version, pdf_ref, status, signed_by_name, signed_on, created_by, created_at")


def _quote(r: Any) -> QuoteRow:
    return QuoteRow(id=r.id, plant_id=r.plant_id, plan_id=r.plan_id, number=r.number, kind=r.kind, lines=r.lines,
                    amount=r.amount, currency=r.currency, issued_on=r.issued_on, start_date=r.start_date,
                    end_date=r.end_date, valid_until=r.valid_until, body=_json(r.body, {}),
                    calculator_version=r.calculator_version, pdf_ref=r.pdf_ref, status=r.status,
                    signed_by_name=r.signed_by_name, signed_on=r.signed_on, created_by=r.created_by,
                    created_at=r.created_at)


def create_quote(s: TenantSession, *, plant_id: UUID, plan_id: Optional[UUID], kind: str, lines: int, amount: int,
                 currency: str, issued_on: date, start_date: date, end_date: date, valid_until: date,
                 body: dict[str, Any], calculator_version: str) -> QuoteRow:
    """Store a quote rules.pricing built. Its number is Q-<issue date>-<6 hex>, unique per tenant."""
    if kind not in ("line", "plant"):
        raise _bad("kind", "a quote is for a line or plant plan")
    if not 1 <= int(lines) <= 200 or amount < 0 or not CURRENCY.match(currency or ""):
        raise _bad("lines", "lines 1 to 200, amount 0 or more, a 3-letter currency")
    if start_date < issued_on or end_date < start_date or valid_until < issued_on:
        raise _bad("start_date", "start on or after the quote date, end on or after start")
    if not calculator_version or len(calculator_version) > 40:
        raise _bad("calculator_version", "calculator version is required")
    require_visible(s, "plant", plant_id)
    if plan_id is not None and get_plan(s, plan_id).plant_id != plant_id:
        raise _bad("plan_id", "the plan belongs to another plant")
    qid = uuid7()
    for _ in range(5):
        number = f"Q-{issued_on:%Y%m%d}-{secrets.token_hex(3).upper()}"
        if one_or_none(s, "select 1 from plan_quote where number = :n", n=number) is None:
            break
    execute(s, "insert into plan_quote (id, tenant_id, plan_id, plant_id, number, kind, lines, amount, currency, issued_on, "
               "start_date, end_date, valid_until, body, calculator_version, created_by) values (:id, :t, :pl, :p, :no, "
               ":k, :n, :a, :c, :i, :sd, :ed, :vu, cast(:b as jsonb), :v, :u)",
            id=qid, t=s.tenant_id, pl=plan_id, p=plant_id, no=number, k=kind, n=lines, a=amount, c=currency,
            i=issued_on, sd=start_date, ed=end_date, vu=valid_until, b=json.dumps(body), v=calculator_version,
            u=s.user_id)
    return get_quote(s, qid)


def get_quote(s: TenantSession, quote_id: UUID) -> QuoteRow:
    r = one_or_none(s, f"select {_QUOTE} from plan_quote where id = :id", id=quote_id)
    if r is None:
        raise StoreNotFound(f"quote {quote_id} not found", details={"table": "plan_quote", "id": str(quote_id)})
    return _quote(r)


def list_quotes(s: TenantSession, *, plant_id: Optional[UUID] = None, cursor: Optional[str] = None,
                limit: Optional[int] = None) -> Page[QuoteRow]:
    where, params = ([], {}) if plant_id is None else (["plant_id = :p"], {"p": plant_id})
    return paged_by_id(s, "quote", f"select {_QUOTE} from plan_quote", where, params, cursor, limit, _quote)


def set_pdf_ref(s: TenantSession, quote_id: UUID, pdf_ref: str) -> QuoteRow:
    if not SHA.match(pdf_ref or ""):
        raise _bad("pdf_ref", "pdf_ref must be sha256:<64 hex>")
    get_quote(s, quote_id)
    execute(s, "update plan_quote set pdf_ref = :r, updated_at = now() where id = :id", r=pdf_ref, id=quote_id)
    return get_quote(s, quote_id)


def sign_quote(s: TenantSession, quote_id: UUID, *, signed_by_name: str, signed_on: date) -> QuoteRow:
    """Record the signed order form (a person enters who signed and when). No payment is taken."""
    name = (signed_by_name or "").strip()
    if not 1 <= len(name) <= 120:
        raise _bad("signed_by_name", "the signer's name must be 1 to 120 characters")
    cur = get_quote(s, quote_id)
    if cur.status != "issued":
        raise StoreInvalidTransition(f"a {cur.status} quote cannot be signed", details={"status": cur.status})
    if signed_on < cur.issued_on:
        raise _bad("signed_on", "signed before the quote was issued")
    execute(s, "update plan_quote set status = 'signed', signed_by_name = :n, signed_on = :d, updated_at = now() "
               "where id = :id and status = 'issued'", n=name, d=signed_on, id=quote_id)
    return get_quote(s, quote_id)


def set_quote_status(s: TenantSession, quote_id: UUID, status: str) -> QuoteRow:
    if status not in ("declined", "withdrawn"):
        raise _bad("status", "status must be declined or withdrawn (signing records the signer)")
    cur = get_quote(s, quote_id)
    if cur.status != "issued":
        raise StoreInvalidTransition(f"a {cur.status} quote cannot be {status}", details={"status": cur.status})
    execute(s, "update plan_quote set status = :st, updated_at = now() where id = :id and status = 'issued'",
            st=status, id=quote_id)
    return get_quote(s, quote_id)


# ---- referrals -----------------------------------------------------------------------------------

_REF = "id, plant_id, integrator, code, status, created_at, updated_at"


def _ref(r: Any) -> Referral:
    return Referral(id=r.id, plant_id=r.plant_id, integrator=r.integrator, code=r.code, status=r.status,
                    created_at=r.created_at, updated_at=r.updated_at)


def get_referral(s: TenantSession, plant_id: UUID) -> Optional[Referral]:
    r = one_or_none(s, f"select {_REF} from referral where plant_id = :p", p=plant_id)
    return _ref(r) if r else None


def set_referral(s: TenantSession, plant_id: UUID, *, integrator: str, code: Optional[str] = None) -> Referral:
    """The plant's system integrator of record (one per plant; setting it again replaces it)."""
    name = " ".join((integrator or "").split())
    if not 1 <= len(name) <= 120:
        raise _bad("integrator", "integrator name must be 1 to 120 characters")
    code = (code or "").strip() or None
    if code is not None and not CODE.match(code):
        raise _bad("code", "a referral code is 3 to 40 letters, digits or dashes")
    require_visible(s, "plant", plant_id)
    r = one_or_none(s, f"insert into referral (id, tenant_id, plant_id, integrator, code, created_by) "
                       f"values (:id, :t, :p, :i, :c, :u) on conflict (tenant_id, plant_id) do update set "
                       f"integrator = excluded.integrator, code = excluded.code, updated_at = now() returning {_REF}",
                    id=uuid7(), t=s.tenant_id, p=plant_id, i=name, c=code, u=s.user_id)
    return _ref(r)


def set_referral_status(s: TenantSession, plant_id: UUID, status: str) -> Referral:
    if status not in REFERRAL_STATUSES:
        raise _bad("status", f"status must be one of {', '.join(REFERRAL_STATUSES)}")
    r = one_or_none(s, f"update referral set status = :st, updated_at = now() where plant_id = :p returning {_REF}",
                    st=status, p=plant_id)
    if r is None:
        raise StoreNotFound(f"no referral for plant {plant_id}", details={"table": "referral"})
    return _ref(r)


def clear_referral(s: TenantSession, plant_id: UUID) -> bool:
    return execute(s, "delete from referral where plant_id = :p", p=plant_id) > 0


__all__ = ["CriterionRow", "PLAN_KINDS", "PLAN_MOVES", "PLAN_STATUSES", "Plan", "QUOTE_STATUSES", "QuoteRow",
           "REFERRAL_STATUSES", "Referral", "add_evidence", "clear_referral", "confirm", "create_plan", "create_quote",
           "criteria", "get_plan", "get_quote", "get_referral", "hold_clock", "list_plans", "list_quotes", "set_criteria",
           "set_pdf_ref", "set_quote_status", "set_referral", "set_referral_status", "set_status", "sign_quote",
           "start_clock", "unconfirm"]
