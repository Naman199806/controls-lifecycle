"""Design-partner letters of intent (brief 135): the founder's table, platform admins only.

Every function takes a ``ServiceSession`` (the API's admin routes and the plant's signed link). There is no tenant:
RLS on ``design_partner_loi`` has no policy, so a plant user's tenant session sees nothing.

Status: draft -> sent -> signed | declined | expired. A draft can also be declined; an expired letter can be sent
again. Content changes only while it is a draft (what was sent is what the plant read); notes change any time.
``mark_sent`` makes a fresh link nonce (the API signs the link with it), so re-sending or ``new_link`` makes older
links fail. Nothing here sends email: the founder sends the prepared text and PDF by hand.

Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Optional
from uuid import UUID

from ._sql import one_or_none, paged_by_id, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import ServiceSession
from .walkdowns import uuid7

STATUSES = ("draft", "sent", "signed", "declined", "expired")
#: Success criteria a plant picks from, with the largest target each allows (reports.LOI_CRITERIA has the words).
CRITERIA_MAX: dict[str, float] = {"time_to_fix": 100, "repeat_stops": 100, "discontinued_parts": 10000,
                                  "oee_change": 100}
CRITERIA_KEYS = tuple(CRITERIA_MAX)
REMIND_AFTER_DAYS = 7
LINK_DAYS = 60
MAX_TEXT, MAX_EMAIL, MAX_NOTES, MAX_REF = 200, 320, 4000, 500
MAX_PRICE = 10_000_000
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_FROM = {"sent": ("draft", "sent", "expired"), "signed": ("sent", "expired"),
         "declined": ("draft", "sent", "expired"), "expired": ("sent",)}

__all__ = [
    "CRITERIA_KEYS", "CRITERIA_MAX", "LINK_DAYS", "Loi", "LoiCriterionIn", "LoiIn", "LoiSummary", "REMIND_AFTER_DAYS",
    "STATUSES", "clean", "create", "days_since_sent", "deck_line", "get", "link_target", "list_lois", "mark_declined",
    "mark_expired", "mark_sent", "mark_signed", "needs_reminder", "new_link", "set_notes", "stop_link", "summary",
    "update", "uuid7",
]


def _bad(name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name})


@dataclass(frozen=True)
class LoiCriterionIn:
    key: str
    target: float


@dataclass(frozen=True)
class LoiIn:
    plant_name: str
    contact_name: str
    contact_email: str
    line_name: str
    pilot_start: date
    price_after_pilot: int
    contact_title: Optional[str] = None
    success_criteria: tuple[LoiCriterionIn, ...] = ()
    pilot_days: int = 30
    currency: str = "USD"
    notes: Optional[str] = None


@dataclass(frozen=True)
class Loi:
    id: UUID
    plant_name: str
    contact_name: str
    contact_title: Optional[str]
    contact_email: str
    line_name: str
    pilot_start: date
    pilot_days: int
    success_criteria: tuple[LoiCriterionIn, ...]
    price_after_pilot: int
    currency: str
    status: str
    sent_at: Optional[datetime]
    signed_on: Optional[date]
    decided_at: Optional[datetime]
    signed_file_ref: Optional[str]
    notes: Optional[str]
    link_nonce: Optional[str]
    link_expires_at: Optional[datetime]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class LoiSummary:
    counts: dict[str, int]
    signed: int
    deck_line: str
    reminders: list[Loi]


def _text(v: Any, name: str, max_len: int) -> str:
    t = (v or "").strip() if isinstance(v, str) or v is None else None
    if not t or len(t) > max_len:
        raise _bad(name, f"{name.replace('_', ' ')} is required (max {max_len} characters)")
    return t


def _opt(v: Any, name: str, max_len: int) -> Optional[str]:
    t = (v or "").strip()
    if len(t) > max_len:
        raise _bad(name, f"{name.replace('_', ' ')} is at most {max_len} characters")
    return t or None


def clean(x: LoiIn) -> LoiIn:
    """Check and normalize before SQL (the database checks the same limits)."""
    email = _text(x.contact_email, "contact_email", MAX_EMAIL).lower()
    if not _EMAIL.match(email):
        raise _bad("contact_email", "contact email is not a valid address")
    if not isinstance(x.price_after_pilot, int) or not 0 <= x.price_after_pilot <= MAX_PRICE:
        raise _bad("price_after_pilot", f"price after the pilot is a whole number from 0 to {MAX_PRICE:,}")
    if not 1 <= int(x.pilot_days) <= 90:
        raise _bad("pilot_days", "a pilot runs 1 to 90 days")
    if not re.fullmatch(r"[A-Z]{3}", x.currency or ""):
        raise _bad("currency", "currency is a three-letter code such as USD")
    seen: set[str] = set()
    crit: list[LoiCriterionIn] = []
    for c in x.success_criteria:
        if c.key not in CRITERIA_MAX:
            raise _bad("success_criteria", f"unknown success criterion: {c.key}")
        if c.key in seen:
            raise _bad("success_criteria", f"success criterion listed twice: {c.key}")
        seen.add(c.key)
        t = float(c.target)
        if not 0 < t <= CRITERIA_MAX[c.key]:
            raise _bad("success_criteria", f"{c.key}: target must be above 0 and at most {CRITERIA_MAX[c.key]:g}")
        crit.append(LoiCriterionIn(c.key, t))
    return replace(
        x, plant_name=_text(x.plant_name, "plant_name", MAX_TEXT), contact_name=_text(x.contact_name, "contact_name",
                                                                                      MAX_TEXT),
        contact_title=_opt(x.contact_title, "contact_title", MAX_TEXT), contact_email=email,
        line_name=_text(x.line_name, "line_name", MAX_TEXT), success_criteria=tuple(crit),
        notes=_opt(x.notes, "notes", MAX_NOTES),
    )


def _crit_json(cs: tuple[LoiCriterionIn, ...]) -> str:
    return json.dumps([{"key": c.key, "target": c.target} for c in cs])


def _row(r: Any) -> Loi:
    crit = r.success_criteria if isinstance(r.success_criteria, list) else json.loads(r.success_criteria or "[]")
    return Loi(
        id=r.id, plant_name=r.plant_name, contact_name=r.contact_name, contact_title=r.contact_title,
        contact_email=r.contact_email, line_name=r.line_name, pilot_start=r.pilot_start, pilot_days=r.pilot_days,
        success_criteria=tuple(LoiCriterionIn(c["key"], float(c["target"])) for c in crit),
        price_after_pilot=r.price_after_pilot, currency=r.currency, status=r.status, sent_at=r.sent_at,
        signed_on=r.signed_on, decided_at=r.decided_at, signed_file_ref=r.signed_file_ref, notes=r.notes,
        link_nonce=r.link_nonce, link_expires_at=r.link_expires_at, created_by=r.created_by, created_at=r.created_at,
        updated_at=r.updated_at,
    )


_COLS = ("id, plant_name, contact_name, contact_title, contact_email, line_name, pilot_start, pilot_days, "
         "success_criteria, price_after_pilot, currency, status, sent_at, signed_on, decided_at, signed_file_ref, "
         "notes, link_nonce, link_expires_at, created_by, created_at, updated_at")


def create(s: ServiceSession, x: LoiIn, *, created_by: Optional[UUID] = None) -> Loi:
    c = clean(x)
    r = one_or_none(
        s,
        "insert into design_partner_loi (id, plant_name, contact_name, contact_title, contact_email, line_name, "
        "pilot_start, pilot_days, success_criteria, price_after_pilot, currency, notes, created_by) values (:id, :p, "
        ":cn, :ct, :ce, :l, :ps, :pd, cast(:sc as jsonb), :price, :cur, :notes, :by) "
        f"returning {_COLS}",
        id=uuid7(), p=c.plant_name, cn=c.contact_name, ct=c.contact_title, ce=c.contact_email, l=c.line_name,
        ps=c.pilot_start, pd=c.pilot_days, sc=_crit_json(c.success_criteria), price=c.price_after_pilot,
        cur=c.currency, notes=c.notes, by=created_by,
    )
    return _row(r)


def get(s: ServiceSession, loi_id: UUID) -> Loi:
    r = one_or_none(s, f"select {_COLS} from design_partner_loi where id = :id", id=loi_id)
    if r is None:
        raise StoreNotFound(f"letter of intent {loi_id} not found",
                            details={"table": "design_partner_loi", "id": str(loi_id)})
    return _row(r)


def link_target(s: ServiceSession, loi_id: UUID) -> Optional[Loi]:
    """The row a signed link names, or None (the API answers 403 either way, so ids are not probed)."""
    r = one_or_none(s, f"select {_COLS} from design_partner_loi where id = :id", id=loi_id)
    return _row(r) if r is not None else None


def list_lois(s: ServiceSession, *, status: Optional[str] = None, cursor: Optional[str] = None,
              limit: Optional[int] = None) -> Page[Loi]:
    if status is not None and status not in STATUSES:
        raise _bad("status", f"status is one of {', '.join(STATUSES)}")
    where, params = (["status = :st"], {"st": status}) if status else ([], {})
    return paged_by_id(s, f"loi:{status or 'all'}", f"select {_COLS} from design_partner_loi", where, params, cursor,
                       limit, _row)


def _set(s: ServiceSession, loi_id: UUID, sets: str, **params: Any) -> Loi:
    r = one_or_none(s, f"update design_partner_loi set {sets}, updated_at = now() where id = :id returning {_COLS}",
                    id=loi_id, **params)
    if r is None:
        raise StoreNotFound(f"letter of intent {loi_id} not found",
                            details={"table": "design_partner_loi", "id": str(loi_id)})
    return _row(r)


def _move(s: ServiceSession, loi_id: UUID, to: str) -> Loi:
    cur = get(s, loi_id)
    if cur.status not in _FROM[to]:
        raise StoreInvalidTransition(f"a letter that is {cur.status} cannot become {to}",
                                     details={"from": cur.status, "to": to})
    return cur


def update(s: ServiceSession, loi_id: UUID, x: LoiIn) -> Loi:
    """Change the letter's content. Drafts only: once sent, what the plant read stays as it was."""
    cur = get(s, loi_id)
    if cur.status != "draft":
        raise StoreInvalidTransition("only a draft letter can be edited; notes can always change",
                                     details={"from": cur.status, "to": "draft"})
    c = clean(x)
    return _set(s, loi_id, "plant_name = :p, contact_name = :cn, contact_title = :ct, contact_email = :ce, "
                "line_name = :l, pilot_start = :ps, pilot_days = :pd, success_criteria = cast(:sc as jsonb), "
                "price_after_pilot = :price, currency = :cur, notes = coalesce(:notes, notes)",
                p=c.plant_name, cn=c.contact_name, ct=c.contact_title, ce=c.contact_email, l=c.line_name,
                ps=c.pilot_start, pd=c.pilot_days, sc=_crit_json(c.success_criteria), price=c.price_after_pilot,
                cur=c.currency, notes=c.notes)


def set_notes(s: ServiceSession, loi_id: UUID, notes: Optional[str]) -> Loi:
    return _set(s, loi_id, "notes = :n", n=_opt(notes, "notes", MAX_NOTES))


def mark_sent(s: ServiceSession, loi_id: UUID, now: datetime, *, link_days: int = LINK_DAYS) -> Loi:
    """The founder sent it (by hand). Starts the 'days since sent' clock and makes a fresh link."""
    _move(s, loi_id, "sent")
    return _set(s, loi_id, "status = 'sent', sent_at = :now, link_nonce = :n, link_expires_at = :exp",
                now=now, n=secrets.token_hex(16), exp=now + timedelta(days=link_days))


def new_link(s: ServiceSession, loi_id: UUID, now: datetime, *, link_days: int = LINK_DAYS) -> Loi:
    """A fresh link for a sent or signed letter; older links stop working."""
    cur = get(s, loi_id)
    if cur.status not in ("sent", "signed"):
        raise StoreInvalidTransition("a link is made when the letter is sent", details={"from": cur.status})
    return _set(s, loi_id, "link_nonce = :n, link_expires_at = :exp", n=secrets.token_hex(16),
                exp=now + timedelta(days=link_days))


def stop_link(s: ServiceSession, loi_id: UUID) -> Loi:
    return _set(s, loi_id, "link_nonce = null, link_expires_at = null")


def mark_signed(s: ServiceSession, loi_id: UUID, *, signed_file_ref: str, signed_on: date, now: datetime) -> Loi:
    ref = _text(signed_file_ref, "signed_file_ref", MAX_REF)
    _move(s, loi_id, "signed")
    return _set(s, loi_id, "status = 'signed', signed_file_ref = :ref, signed_on = :on, decided_at = :now",
                ref=ref, on=signed_on, now=now)


def mark_declined(s: ServiceSession, loi_id: UUID, now: datetime) -> Loi:
    _move(s, loi_id, "declined")
    return _set(s, loi_id, "status = 'declined', decided_at = :now", now=now)


def mark_expired(s: ServiceSession, loi_id: UUID, now: datetime) -> Loi:
    _move(s, loi_id, "expired")
    return _set(s, loi_id, "status = 'expired', decided_at = :now", now=now)


# ---- the founder's view ---------------------------------------------------------------------------------------

def days_since_sent(x: Loi, now: datetime) -> Optional[int]:
    if x.sent_at is None or x.status == "draft":
        return None
    return max(0, (now - x.sent_at).days)


def needs_reminder(x: Loi, now: datetime) -> bool:
    """Still in 'sent' after 7 days: time to follow up (the founder does; nothing is sent automatically)."""
    d = days_since_sent(x, now)
    return x.status == "sent" and d is not None and d >= REMIND_AFTER_DAYS


def deck_line(signed: int) -> str:
    if signed <= 0:
        return "No signed LOIs yet"
    return f"{signed} signed LOI" + ("" if signed == 1 else "s")


def summary(s: ServiceSession, now: datetime, *, max_reminders: int = 50) -> LoiSummary:
    counts = {k: 0 for k in STATUSES}
    for r in rows(s, "select status, count(*) as n from design_partner_loi group by status"):
        counts[r.status] = int(r.n)
    due = rows(s, f"select {_COLS} from design_partner_loi where status = 'sent' and sent_at <= :cut "
               "order by sent_at, id limit :lim", cut=now - timedelta(days=REMIND_AFTER_DAYS), lim=max_reminders)
    return LoiSummary(counts=counts, signed=counts["signed"], deck_line=deck_line(counts["signed"]),
                      reminders=[_row(r) for r in due])
