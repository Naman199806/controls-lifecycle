"""Parts sourcing: request quotes from distributors, refurbishers and surplus dealers, human approved (brief 98).

GET  /sourcing/policy                        conditions, supplier kinds and the fixed comparison rules with sources
GET  /sourcing/suppliers                     the tenant's own supplier list
POST /sourcing/suppliers                     add a supplier
PUT  /sourcing/suppliers/{id}                edit (or deactivate) a supplier
POST /sourcing/rfqs                          a draft RFQ for one line: parts, need-by, allowed conditions, suppliers
GET  /lines/{id}/sourcing                    the line's RFQs (paged), counts by status and what is on order
GET  /plants/{id}/sourcing                   the plant view: a roll-up of its lines
GET  /sourcing/rfqs/{id}                     one RFQ: parts with quotes, the rules' comparison and decisions
GET  /sourcing/rfqs/{id}/messages            the RFQ text per supplier (subject, body, mailto) for the buyer to send
POST /sourcing/rfqs/{id}/recipients          add a supplier from the list
POST /sourcing/rfqs/{id}/sent                the buyer sent it to a supplier: the date is recorded
POST /sourcing/rfqs/{id}/cancel              cancel an open RFQ
POST /sourcing/rfqs/{id}/quotes/extract      AI reads a pasted reply into quote fields, each with the quoted words
POST /sourcing/rfqs/{id}/quotes              a quote typed by the buyer (confirmed)
POST /sourcing/quotes/{id}/confirm           the buyer checks / corrects the fields; only confirmed quotes compare
POST /sourcing/quotes/{id}/withdraw          the supplier withdrew it, or it was pasted twice
POST /sourcing/rfqs/{id}/decisions           who chose which quote and why (rules must call it acceptable)
POST /sourcing/decisions/{id}/status         received | cancelled (why)
POST /sourcing/on-order                      what is on order for these catalog numbers (spares / lifecycle views)

The AI only extracts and cites. rules.sourcing compares and says which quotes may be chosen; a person
confirms quotes and decides. Racklore sends no e-mail (the buyer sends from their own mail), places no
orders and takes no payments. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import importlib
import logging
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal, Optional
from urllib.parse import quote as urlquote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules.sourcing import (
    NOTICE, POLICY_VERSION, Comparison, Policy, Quote as RuleQuote, Requirement, SourcingInputError, check_decision,
    compare_quotes, policy,
)

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["sourcing"])
log = logging.getLogger("api.sourcing")

Condition = Literal["new", "surplus", "refurbished", "used"]
SupplierKind = Literal["authorized", "refurbisher", "surplus", "other"]
RfqStatus = Literal["draft", "sent", "quoting", "decided", "cancelled"]
QuoteStatus = Literal["extracted", "confirmed", "withdrawn"]
DecisionStatus = Literal["on_order", "received", "cancelled"]
Channel = Literal["email", "copy", "phone", "portal"]
Source = Literal["spares", "lifecycle", "device", "selection", "troubleshoot", "retrofit", "cad", "proposal", "manual",
                 "work_order", "other"]
MAILTO_MAX = 1900          # longer links are cut by some mail clients: the buyer copies the text instead
MAX_ON_ORDER = 200


# ---- schemas ------------------------------------------------------------------------------

class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: SupplierKind
    authorized_for: list[str] = Field(default_factory=list, max_length=50,
                                      description="Manufacturers (full names) it is an authorized distributor for")
    conditions: list[Condition] = Field(default_factory=lambda: ["new"], min_length=1, max_length=4)
    email: Optional[str] = Field(default=None, max_length=320)
    phone: Optional[str] = Field(default=None, max_length=50)
    contact_name: Optional[str] = Field(default=None, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=2000)
    active: Optional[bool] = None


class SupplierOut(BaseModel):
    id: UUID
    name: str
    kind: SupplierKind
    authorized_for: list[str]
    conditions: list[Condition]
    email: Optional[str]
    phone: Optional[str]
    contact_name: Optional[str]
    notes: Optional[str]
    active: bool


class SupplierList(BaseModel):
    items: list[SupplierOut]


class RfqLineIn(BaseModel):
    catalog_number: str = Field(min_length=1, max_length=100)
    quantity: int = Field(ge=1, le=100_000)
    need_by: Optional[date] = None
    conditions_allowed: list[Condition] = Field(default_factory=lambda: ["new"], min_length=1, max_length=4)
    safety_part: bool = False
    manufacturer: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=500)
    device_id: Optional[UUID] = None


class RfqCreate(BaseModel):
    line_id: UUID = Field(description="Every RFQ belongs to one line")
    machine_id: Optional[UUID] = None
    title: Optional[str] = Field(default=None, max_length=300)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    note: Optional[str] = Field(default=None, max_length=2000)
    source: Optional[Source] = Field(default=None, description="Where 'Get quotes' was clicked")
    source_ref: Optional[str] = Field(default=None, max_length=200)
    lines: list[RfqLineIn] = Field(min_length=1, max_length=50)
    supplier_ids: list[UUID] = Field(min_length=1, max_length=30)


class RecipientOut(BaseModel):
    supplier_id: UUID
    supplier_name: str
    supplier_email: Optional[str]
    sent_at: Optional[datetime]
    channel: Optional[Channel]


class CitedFieldOut(BaseModel):
    value: Any
    quote: str


class QuoteOut(BaseModel):
    id: UUID
    rfq_line_id: UUID
    supplier_id: UUID
    supplier_name: str
    status: QuoteStatus
    catalog_number: Optional[str]
    condition: Optional[Condition]
    unit_price: Optional[Decimal]
    currency: Optional[str]
    quantity_available: Optional[int]
    lead_time_days: Optional[int]
    warranty_months: Optional[int]
    traceable: Optional[bool]
    valid_until: Optional[date]
    cited: dict[str, CitedFieldOut] = Field(default_factory=dict,
                                            description="AI extraction: per field, the reply's exact words")
    ai_label: Optional[str] = None
    source_text: Optional[str] = None
    confirmed_at: Optional[datetime]


class DecisionOut(BaseModel):
    id: UUID
    rfq_line_id: UUID
    quote_id: UUID
    reason: str
    status: DecisionStatus
    expected_on: Optional[date]
    work_order_id: Optional[UUID]
    work_order_ref: Optional[str]
    proposal_id: Optional[UUID]
    decided_by: Optional[UUID]
    decided_at: datetime
    status_reason: Optional[str]
    policy_version: str


class RfqLineOut(BaseModel):
    id: UUID
    catalog_number: str
    manufacturer: Optional[str]
    description: Optional[str]
    quantity: int
    need_by: Optional[date]
    conditions_allowed: list[Condition]
    safety_part: bool
    device_id: Optional[UUID]
    quotes: list[QuoteOut]
    comparison: Comparison = Field(description="rules.sourcing.compare_quotes over the confirmed quotes")
    decision: Optional[DecisionOut]


class RfqSummary(BaseModel):
    id: UUID
    ref: str
    line_id: UUID
    line_name: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    title: str
    status: RfqStatus
    currency: str
    source: Optional[Source]
    source_ref: Optional[str]
    created_at: datetime
    updated_at: datetime


class RfqOut(RfqSummary):
    note: Optional[str]
    lines: list[RfqLineOut]
    recipients: list[RecipientOut]
    notice: str = NOTICE


class MessageOut(BaseModel):
    supplier_id: UUID
    supplier_name: str
    to: Optional[str]
    subject: str
    body: str
    mailto: Optional[str] = Field(description="Opens the buyer's own mail; null without an address or when too long")
    sent_at: Optional[datetime]


class MessagesOut(BaseModel):
    items: list[MessageOut]
    notice: str = "Send these from your own mail. Racklore does not send e-mail, place orders or take payments."


class SentIn(BaseModel):
    supplier_id: UUID
    channel: Channel = "email"


class RecipientIn(BaseModel):
    supplier_id: UUID


class OnOrderOut(BaseModel):
    catalog_number: str
    quantity: int
    condition: Optional[Condition]
    supplier_name: str
    expected_on: Optional[date]
    decided_at: datetime
    decision_id: UUID
    rfq_id: UUID
    rfq_title: str
    line_id: UUID
    href: str
    label: str


class LineSourcingOut(BaseModel):
    line_id: UUID
    line_name: str
    items: list[RfqSummary]
    next_cursor: Optional[str]
    counts: dict[str, int] = Field(description="RFQs on this page by status")
    on_order: list[OnOrderOut]
    notice: str = NOTICE


class LineRollupOut(BaseModel):
    line_id: UUID
    line_name: str
    counts: dict[str, int]
    on_order: int
    href: str


class PlantSourcingOut(BaseModel):
    plant_id: UUID
    lines: list[LineRollupOut]
    totals: dict[str, int]


class QuoteFields(BaseModel):
    catalog_number: Optional[str] = Field(default=None, max_length=100)
    condition: Optional[Condition] = None
    unit_price: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=4)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    quantity_available: Optional[int] = Field(default=None, ge=0, le=1_000_000)
    lead_time_days: Optional[int] = Field(default=None, ge=0, le=3650)
    warranty_months: Optional[int] = Field(default=None, ge=0, le=240)
    traceable: Optional[bool] = None
    valid_until: Optional[date] = None


class QuoteCreate(QuoteFields):
    rfq_line_id: UUID
    supplier_id: UUID


class SourcingConfirmIn(QuoteFields):
    rfq_line_id: Optional[UUID] = Field(default=None, description="Move the quote to another line of the RFQ")


class SourcingExtractIn(BaseModel):
    supplier_id: UUID
    text: str = Field(min_length=1, max_length=60_000, description="The supplier's reply, pasted or from a file")


class SourcingDroppedOut(BaseModel):
    field: str
    value: str
    reason: str


class ExtractOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_evidence"]
    message: Optional[str]
    model: Optional[str]
    label: str
    truncated: bool
    quotes: list[QuoteOut] = Field(description="Saved as 'extracted': the buyer confirms each before it compares")
    unmatched: int = Field(description="Quoted parts that match no line of this RFQ (not saved)")
    dropped: list[SourcingDroppedOut]


class SourcingDecisionIn(BaseModel):
    rfq_line_id: UUID
    quote_id: UUID
    reason: str = Field(min_length=1, max_length=2000)
    expected_on: Optional[date] = Field(default=None, description="Defaults to the quote's arrival date")
    work_order_id: Optional[UUID] = None
    work_order_ref: Optional[str] = Field(default=None, max_length=100, description="CMMS work order number")
    proposal_id: Optional[UUID] = None


class DecisionStatusIn(BaseModel):
    status: Literal["received", "cancelled"]
    reason: Optional[str] = Field(default=None, max_length=1000)


class OnOrderIn(BaseModel):
    catalog_numbers: list[str] = Field(min_length=1, max_length=MAX_ON_ORDER)
    line_id: Optional[UUID] = None


class OnOrderPart(BaseModel):
    catalog_number: str
    quantity: int
    items: list[OnOrderOut]


class OnOrderList(BaseModel):
    parts: list[OnOrderPart]


# ---- dependencies -------------------------------------------------------------------------

def _repo():
    import store

    mod = getattr(store, "sourcing", None)
    if mod is None:   # not re-exported by store/__init__ yet (see PR integration notes)
        mod = importlib.import_module("store.sourcing")
    return mod


def get_sourcing_llm():
    """The provider, or None when none is configured (the buyer types the quote fields then)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.rfq_parse import FEATURE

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


# ---- mapping ------------------------------------------------------------------------------

def rfq_ref(rfq_id: UUID) -> str:
    """A short reference for the e-mail subject (the random tail of the UUIDv7)."""
    return "RFQ-" + rfq_id.hex[-8:].upper()


def _supplier_out(x: Any) -> SupplierOut:
    return SupplierOut(id=x.id, name=x.name, kind=x.kind, authorized_for=list(x.authorized_for),
                       conditions=list(x.conditions), email=x.email, phone=x.phone, contact_name=x.contact_name,
                       notes=x.notes, active=x.active)


def _summary(r: Any) -> dict[str, Any]:
    return dict(id=r.id, ref=rfq_ref(r.id), line_id=r.line_id, line_name=r.line_name, machine_id=r.machine_id,
                machine_name=r.machine_name, title=r.title, status=r.status, currency=r.currency, source=r.source,
                source_ref=r.source_ref, created_at=r.created_at, updated_at=r.updated_at)


def _quote_out(q: Any, *, with_text: bool = False) -> QuoteOut:
    ex = q.extraction or {}
    cited = {k: CitedFieldOut(value=v.get("value"), quote=v.get("quote", ""))
             for k, v in (ex.get("fields") or {}).items() if isinstance(v, dict)}
    return QuoteOut(id=q.id, rfq_line_id=q.rfq_line_id, supplier_id=q.supplier_id, supplier_name=q.supplier_name,
                    status=q.status, catalog_number=q.catalog_number, condition=q.condition, unit_price=q.unit_price,
                    currency=q.currency, quantity_available=q.quantity_available, lead_time_days=q.lead_time_days,
                    warranty_months=q.warranty_months, traceable=q.traceable, valid_until=q.valid_until, cited=cited,
                    ai_label=ex.get("label"), source_text=q.source_text if with_text else None,
                    confirmed_at=q.confirmed_at)


def _decision_out(d: Any) -> DecisionOut:
    return DecisionOut(id=d.id, rfq_line_id=d.rfq_line_id, quote_id=d.quote_id, reason=d.reason, status=d.status,
                       expected_on=d.expected_on, work_order_id=d.work_order_id, work_order_ref=d.work_order_ref,
                       proposal_id=d.proposal_id, decided_by=d.decided_by, decided_at=d.decided_at,
                       status_reason=d.status_reason, policy_version=d.policy_version)


def _requirement(ln: Any, currency: str) -> Requirement:
    return Requirement(catalog_number=ln.catalog_number, manufacturer=ln.manufacturer, quantity=ln.quantity,
                       need_by=ln.need_by, conditions_allowed=list(ln.conditions_allowed), safety_part=ln.safety_part,
                       currency=currency)


def _compare(ln: Any, currency: str, quotes: list[Any], suppliers: dict[UUID, Any], today: date) -> Comparison:
    """Every non-withdrawn quote of the line; unconfirmed ones show with a blocking 'not_confirmed' flag."""
    rq = []
    for q in quotes:
        if q.rfq_line_id != ln.id or q.status == "withdrawn":
            continue
        sup = suppliers.get(q.supplier_id)
        rq.append(RuleQuote(
            id=str(q.id), supplier_id=str(q.supplier_id), supplier_name=q.supplier_name,
            supplier_kind=getattr(sup, "kind", "other"), supplier_authorized_for=list(getattr(sup, "authorized_for", [])),
            catalog_number=q.catalog_number, condition=q.condition, unit_price=q.unit_price, currency=q.currency,
            quantity_available=q.quantity_available, lead_time_days=q.lead_time_days,
            warranty_months=q.warranty_months, traceable=q.traceable, valid_until=q.valid_until,
            confirmed=q.status == "confirmed"))
    return compare_quotes(_requirement(ln, currency), rq, today=today)


def _load(s: Any, rfq_id: UUID):
    repo = _repo()
    r = repo.get_rfq(s, rfq_id)
    lines = repo.list_lines(s, rfq_id)
    quotes = repo.list_quotes(s, rfq_id)
    decisions = repo.list_decisions(s, rfq_id)
    recipients = repo.list_recipients(s, rfq_id)
    suppliers = {x.id: x for x in repo.list_suppliers(s)}
    return r, lines, quotes, decisions, recipients, suppliers


def rfq_out(r: Any, lines: list[Any], quotes: list[Any], decisions: list[Any], recipients: list[Any],
            suppliers: dict[UUID, Any], today: date) -> RfqOut:
    live = {d.rfq_line_id: d for d in decisions if d.status != "cancelled"}
    out_lines = [RfqLineOut(
        id=ln.id, catalog_number=ln.catalog_number, manufacturer=ln.manufacturer, description=ln.description,
        quantity=ln.quantity, need_by=ln.need_by, conditions_allowed=list(ln.conditions_allowed),
        safety_part=ln.safety_part, device_id=ln.device_id,
        quotes=[_quote_out(q, with_text=True) for q in quotes if q.rfq_line_id == ln.id],
        comparison=_compare(ln, r.currency, quotes, suppliers, today),
        decision=_decision_out(live[ln.id]) if ln.id in live else None) for ln in lines]
    return RfqOut(**_summary(r), note=r.note, lines=out_lines,
                  recipients=[RecipientOut(supplier_id=x.supplier_id, supplier_name=x.supplier_name,
                                           supplier_email=x.supplier_email, sent_at=x.sent_at, channel=x.channel)
                              for x in recipients])


def _on_order_out(o: Any) -> OnOrderOut:
    when = f", expected {o.expected_on.isoformat()}" if o.expected_on else ""
    return OnOrderOut(catalog_number=o.catalog_number, quantity=o.quantity, condition=o.condition,
                      supplier_name=o.supplier_name, expected_on=o.expected_on, decided_at=o.decided_at,
                      decision_id=o.decision_id, rfq_id=o.rfq_id, rfq_title=o.rfq_title, line_id=o.line_id,
                      href=f"/sourcing/{o.rfq_id}", label=f"On order: {o.quantity} from {o.supplier_name}{when}")


# ---- the RFQ text (deterministic; the buyer sends it) -----------------------------------------------

def render_message(r: Any, lines: list[Any], recipient: Any, contact: Optional[str]) -> tuple[str, str]:
    ref = rfq_ref(r.id)
    subject = f"Request for quote {ref}: {r.title}"[:200]
    parts = []
    for i, ln in enumerate(lines, 1):
        head = f"{i}. {ln.catalog_number}" + (f" ({ln.manufacturer})" if ln.manufacturer else "") + \
            (f" - {ln.description}" if ln.description else "")
        rows = [head, f"   Quantity: {ln.quantity}"]
        if ln.need_by:
            rows.append(f"   Needed by: {ln.need_by.isoformat()}")
        rows.append(f"   Conditions accepted: {', '.join(ln.conditions_allowed)}")
        if ln.safety_part:
            rows.append("   Safety part: please confirm traceability to the manufacturer (certificate of "
                        "conformance) and the warranty.")
        parts.append("\n".join(rows))
    body = "\n".join([
        f"Hello {contact or recipient.supplier_name},", "",
        "Please quote the following parts:", "", "\n\n".join(parts), "",
        "For each part please state: unit price and currency, quantity available, condition (new, surplus, "
        "refurbished or used), lead time, warranty, traceability to the manufacturer, and how long the quote "
        "is valid.", "",
        f"Our reference: {ref}" + (f" ({r.line_name})" if r.line_name else ""),
        *( [f"Note: {r.note}"] if r.note else [] ),
        "This is a request for quote, not a purchase order.", "", "Thank you,"])
    return subject, body


def _mailto(to: Optional[str], subject: str, body: str) -> Optional[str]:
    if not to:
        return None
    link = f"mailto:{urlquote(to, safe='@')}?subject={urlquote(subject)}&body={urlquote(body)}"
    return link if len(link) <= MAILTO_MAX else None


# ---- routes: policy and suppliers ----------------------------------------------------------------

@router.get("/sourcing/policy", response_model=Policy)
def sourcing_policy(principal=Depends(require("plant:read"))) -> Policy:
    return policy()


@router.get("/sourcing/suppliers", response_model=SupplierList)
def list_suppliers(active_only: bool = Query(default=False), principal=Depends(require("plant:read"))) -> SupplierList:
    with tenant_db(principal) as s:
        got = _repo().list_suppliers(s, active_only=active_only)
    return SupplierList(items=[_supplier_out(x) for x in got])


def _supplier_in(body: SupplierIn):
    return _repo().SupplierIn(name=body.name, kind=body.kind, authorized_for=body.authorized_for,
                              conditions=body.conditions, email=body.email, phone=body.phone,
                              contact_name=body.contact_name, notes=body.notes)


@router.post("/sourcing/suppliers", response_model=SupplierOut, status_code=201)
def create_supplier(body: SupplierIn, principal=Depends(require("plant:write"))) -> SupplierOut:
    with tenant_db(principal) as s:
        x = _repo().create_supplier(s, _supplier_in(body))
    return _supplier_out(x)


@router.put("/sourcing/suppliers/{supplier_id}", response_model=SupplierOut)
def update_supplier(supplier_id: UUID, body: SupplierIn, principal=Depends(require("plant:write"))) -> SupplierOut:
    with tenant_db(principal) as s:
        x = _repo().update_supplier(s, supplier_id, _supplier_in(body), active=body.active)
    return _supplier_out(x)


# ---- routes: RFQs ------------------------------------------------------------------------------------

@router.post("/sourcing/rfqs", response_model=RfqOut, status_code=201)
def create_rfq(body: RfqCreate, principal=Depends(require("plant:write"))) -> RfqOut:
    repo = _repo()
    title = (body.title or "").strip() or (
        f"Quotes for {body.lines[0].catalog_number.strip()}" + (f" and {len(body.lines) - 1} more"
                                                                if len(body.lines) > 1 else ""))
    with tenant_db(principal) as s:
        r = repo.create_rfq(s, repo.RfqIn(
            line_id=body.line_id, machine_id=body.machine_id, title=title[:300], currency=body.currency,
            note=body.note, source=body.source, source_ref=body.source_ref, supplier_ids=body.supplier_ids,
            lines=[repo.RfqLineIn(catalog_number=x.catalog_number, quantity=x.quantity, need_by=x.need_by,
                                  conditions_allowed=x.conditions_allowed, safety_part=x.safety_part,
                                  manufacturer=x.manufacturer, description=x.description, device_id=x.device_id)
                   for x in body.lines]))
        out = rfq_out(*_load(s, r.id), today=_today())
    log.info("rfq_created", extra={"event": "rfq_created", "code": body.source or "direct"})
    return out


@router.get("/lines/{line_id}/sourcing", response_model=LineSourcingOut)
def line_sourcing(line_id: UUID, status: Optional[RfqStatus] = Query(default=None),
                  cursor: Optional[str] = Query(default=None, max_length=500),
                  limit: int = Query(default=50, ge=1, le=200),
                  principal=Depends(require("plant:read"))) -> LineSourcingOut:
    import store

    repo = _repo()
    with tenant_db(principal) as s:
        line = store.lines.get(s, line_id)
        page = repo.list_for_line(s, line_id, status=status, cursor=cursor, limit=limit)
        orders = repo.on_order(s, None, line_id=line_id)
    return LineSourcingOut(line_id=line_id, line_name=line.name, items=[RfqSummary(**_summary(r)) for r in page.items],
                           next_cursor=page.next_cursor, counts=repo.status_counts(page.items),
                           on_order=[_on_order_out(o) for o in orders])


@router.get("/plants/{plant_id}/sourcing", response_model=PlantSourcingOut)
def plant_sourcing(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantSourcingOut:
    with tenant_db(principal) as s:
        got = _repo().plant_rollup(s, plant_id)
    totals: dict[str, int] = {}
    for x in got:
        for k, n in x.counts.items():
            totals[k] = totals.get(k, 0) + n
        totals["on_order"] = totals.get("on_order", 0) + x.on_order
    return PlantSourcingOut(plant_id=plant_id, totals=totals, lines=[
        LineRollupOut(line_id=x.line_id, line_name=x.line_name, counts=x.counts, on_order=x.on_order,
                      href=f"/sourcing?line={x.line_id}") for x in got])


@router.get("/sourcing/rfqs/{rfq_id}", response_model=RfqOut)
def get_rfq(rfq_id: UUID, principal=Depends(require("plant:read"))) -> RfqOut:
    with tenant_db(principal) as s:
        return rfq_out(*_load(s, rfq_id), today=_today())


@router.get("/sourcing/rfqs/{rfq_id}/messages", response_model=MessagesOut)
def rfq_messages(rfq_id: UUID, principal=Depends(require("plant:read"))) -> MessagesOut:
    repo = _repo()
    with tenant_db(principal) as s:
        r = repo.get_rfq(s, rfq_id)
        lines = repo.list_lines(s, rfq_id)
        recipients = repo.list_recipients(s, rfq_id)
        contacts = {x.id: x.contact_name for x in repo.list_suppliers(s)}
    items = []
    for x in recipients:
        subject, body = render_message(r, lines, x, contacts.get(x.supplier_id))
        items.append(MessageOut(supplier_id=x.supplier_id, supplier_name=x.supplier_name, to=x.supplier_email,
                                subject=subject, body=body, mailto=_mailto(x.supplier_email, subject, body),
                                sent_at=x.sent_at))
    return MessagesOut(items=items)


@router.post("/sourcing/rfqs/{rfq_id}/recipients", response_model=RfqOut)
def add_recipient(rfq_id: UUID, body: RecipientIn, principal=Depends(require("plant:write"))) -> RfqOut:
    with tenant_db(principal) as s:
        _repo().add_recipient(s, rfq_id, body.supplier_id)
        return rfq_out(*_load(s, rfq_id), today=_today())


@router.post("/sourcing/rfqs/{rfq_id}/sent", response_model=RfqOut)
def mark_sent(rfq_id: UUID, body: SentIn, principal=Depends(require("plant:write"))) -> RfqOut:
    with tenant_db(principal) as s:
        _repo().mark_sent(s, rfq_id, body.supplier_id, channel=body.channel)
        out = rfq_out(*_load(s, rfq_id), today=_today())
    log.info("rfq_sent", extra={"event": "rfq_sent", "code": body.channel})
    return out


@router.post("/sourcing/rfqs/{rfq_id}/cancel", response_model=RfqOut)
def cancel_rfq(rfq_id: UUID, principal=Depends(require("plant:write"))) -> RfqOut:
    with tenant_db(principal) as s:
        _repo().cancel_rfq(s, rfq_id)
        return rfq_out(*_load(s, rfq_id), today=_today())


# ---- routes: quotes ------------------------------------------------------------------------------

def _fields(body: QuoteFields) -> dict[str, Any]:
    return {k: getattr(body, k) for k in QuoteFields.model_fields}


@router.post("/sourcing/rfqs/{rfq_id}/quotes/extract", response_model=ExtractOut, status_code=201)
def extract_quotes(rfq_id: UUID, body: SourcingExtractIn, principal=Depends(require("ai:use")),
                   llm=Depends(get_sourcing_llm)) -> ExtractOut:
    from ai.features.rfq_parse import AI_LABEL, RequestedLine, parse_quote

    if not principal.has_scope("plant:write"):
        raise HTTPException(403, "Missing scope: plant:write")
    repo = _repo()
    with tenant_db(principal) as s:
        repo.get_rfq(s, rfq_id)
        lines = repo.list_lines(s, rfq_id)
        if body.supplier_id not in {x.supplier_id for x in repo.list_recipients(s, rfq_id)}:
            raise HTTPException(422, "This supplier is not on the RFQ; add it first")
    started = time.monotonic()
    got = parse_quote(llm, body.text, [RequestedLine(id=str(ln.id), catalog_number=ln.catalog_number,
                                                     quantity=ln.quantity) for ln in lines])
    _log_usage(principal, got.model, got.usage, int((time.monotonic() - started) * 1000))
    saved: list[Any] = []
    unmatched = 0
    with tenant_db(principal) as s:
        for item in got.items:
            if item.line_id is None:
                unmatched += 1
                continue
            values = {k: v.value for k, v in item.fields.items()}
            meta = {"model": got.model, "label": AI_LABEL,
                    "fields": {k: {"value": str(v.value) if not isinstance(v.value, (bool, int)) else v.value,
                                   "quote": v.quote} for k, v in item.fields.items()}}
            saved.append(repo.add_quote(s, rfq_id, repo.QuoteIn(
                rfq_line_id=UUID(item.line_id), supplier_id=body.supplier_id, status="extracted",
                source_text=body.text, extraction=meta, **values)))
    log.info("rfq_quotes_extracted", extra={"event": "rfq_quotes_extracted", "code": got.ai_status})
    return ExtractOut(ai_status=got.ai_status, message=got.message, model=got.model, label=got.label,
                      truncated=got.truncated, quotes=[_quote_out(q, with_text=False) for q in saved],
                      unmatched=unmatched,
                      dropped=[SourcingDroppedOut(field=d.field, value=d.value, reason=d.reason) for d in got.dropped])


@router.post("/sourcing/rfqs/{rfq_id}/quotes", response_model=QuoteOut, status_code=201)
def add_quote(rfq_id: UUID, body: QuoteCreate, principal=Depends(require("plant:write"))) -> QuoteOut:
    repo = _repo()
    with tenant_db(principal) as s:
        q = repo.add_quote(s, rfq_id, repo.QuoteIn(rfq_line_id=body.rfq_line_id, supplier_id=body.supplier_id,
                                                   status="confirmed", **_fields(body)))
    return _quote_out(q)


@router.post("/sourcing/quotes/{quote_id}/confirm", response_model=QuoteOut)
def confirm_quote(quote_id: UUID, body: SourcingConfirmIn, principal=Depends(require("plant:write"))) -> QuoteOut:
    with tenant_db(principal) as s:
        q = _repo().confirm_quote(s, quote_id, _fields(body), rfq_line_id=body.rfq_line_id)
    return _quote_out(q, with_text=True)


@router.post("/sourcing/quotes/{quote_id}/withdraw", response_model=QuoteOut)
def withdraw_quote(quote_id: UUID, principal=Depends(require("plant:write"))) -> QuoteOut:
    with tenant_db(principal) as s:
        q = _repo().withdraw_quote(s, quote_id)
    return _quote_out(q)


# ---- routes: decisions and on order -------------------------------------------------------------------

@router.post("/sourcing/rfqs/{rfq_id}/decisions", response_model=RfqOut, status_code=201)
def decide(rfq_id: UUID, body: SourcingDecisionIn, principal=Depends(require("plant:write"))) -> RfqOut:
    repo = _repo()
    today = _today()
    with tenant_db(principal) as s:
        r, lines, quotes, decisions, recipients, suppliers = _load(s, rfq_id)
        ln = next((x for x in lines if x.id == body.rfq_line_id), None)
        if ln is None:
            raise HTTPException(404, "That line is not on this RFQ")
        cmp = _compare(ln, r.currency, quotes, suppliers, today)
        try:
            chosen = check_decision(cmp, str(body.quote_id))
        except SourcingInputError as e:
            raise HTTPException(422, e.message) from None
        repo.decide(s, rfq_id, repo.DecisionIn(
            rfq_line_id=ln.id, quote_id=body.quote_id, reason=body.reason, comparison=cmp.model_dump(mode="json"),
            policy_version=POLICY_VERSION, expected_on=body.expected_on or chosen.arrives_on,
            work_order_id=body.work_order_id, work_order_ref=body.work_order_ref, proposal_id=body.proposal_id))
        out = rfq_out(*_load(s, rfq_id), today=today)
    log.info("sourcing_decided", extra={"event": "sourcing_decided", "code": chosen.condition or "unknown"})
    return out


@router.post("/sourcing/decisions/{decision_id}/status", response_model=DecisionOut)
def set_decision_status(decision_id: UUID, body: DecisionStatusIn,
                        principal=Depends(require("plant:write"))) -> DecisionOut:
    with tenant_db(principal) as s:
        d = _repo().set_decision_status(s, decision_id, body.status, reason=body.reason)
    return _decision_out(d)


@router.post("/sourcing/on-order", response_model=OnOrderList)
def on_order(body: OnOrderIn, principal=Depends(require("plant:read"))) -> OnOrderList:
    """What is on order for these parts: the spares and lifecycle views show it next to the shelf count."""
    repo = _repo()
    with tenant_db(principal) as s:
        got = repo.on_order(s, body.catalog_numbers, line_id=body.line_id)
    by: dict[str, list[OnOrderOut]] = {}
    for o in got:
        by.setdefault(o.catalog_number, []).append(_on_order_out(o))
    return OnOrderList(parts=[OnOrderPart(catalog_number=k, quantity=sum(i.quantity for i in v), items=v)
                              for k, v in sorted(by.items())])


__all__ = ["get_sourcing_llm", "render_message", "rfq_out", "rfq_ref", "router"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
ConfirmIn = SourcingConfirmIn
DecisionIn = SourcingDecisionIn
DroppedOut = SourcingDroppedOut
ExtractIn = SourcingExtractIn
