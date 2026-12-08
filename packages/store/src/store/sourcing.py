"""Parts sourcing repository (brief 98): the tenant's suppliers, RFQs owned by a line, the suppliers each RFQ
goes to (and when the buyer sent it), quotes (AI-extracted, then confirmed by a person) and decisions.

This module stores and never judges: ``rules.sourcing`` compares quotes and decides whether one may be
chosen; the caller passes the comparison in with the decision. RFQ status moves draft -> sent (a supplier
was sent the RFQ) -> quoting (a quote came in) -> decided (every line has a decision); any open RFQ may be
cancelled. A decision is "on order" until received or cancelled; ``on_order`` feeds the spares and
lifecycle views. No e-mail is sent, no order placed and no payment taken from here.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable, Optional, Sequence
from uuid import UUID

from parser.core import normalize_catalog_number
from sqlalchemy.exc import IntegrityError

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

SUPPLIER_KINDS = ("authorized", "refurbisher", "surplus", "other")
CONDITIONS = ("new", "surplus", "refurbished", "used")
RFQ_STATUSES = ("draft", "sent", "quoting", "decided", "cancelled")
SOURCES = ("spares", "lifecycle", "device", "selection", "troubleshoot", "retrofit", "cad", "proposal", "manual",
           "work_order", "other")
CHANNELS = ("email", "copy", "phone", "portal")
QUOTE_STATUSES = ("extracted", "confirmed", "withdrawn")
DECISION_STATUSES = ("on_order", "received", "cancelled")
DECISION_TRANSITIONS: dict[str, frozenset[str]] = {
    "on_order": frozenset({"received", "cancelled"}), "received": frozenset(), "cancelled": frozenset()}
QUOTE_FIELDS = ("catalog_number", "condition", "unit_price", "currency", "quantity_available", "lead_time_days",
                "warranty_months", "traceable", "valid_until")
MAX_LINES = 50
MAX_RECIPIENTS = 30
MAX_SUPPLIERS = 500
MAX_QUOTES = 500
MAX_ON_ORDER_PARTS = 200
MAX_SOURCE_TEXT = 20_000


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _text(name: str, v: Optional[str], limit: int, *, required: bool = False) -> Optional[str]:
    t = (v or "").strip()
    if required and not t:
        raise _bad(name, f"{name.replace('_', ' ')} is required")
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} is longer than {limit} characters")
    return t or None


def catalog_key(raw: str) -> str:
    """The stored form of a catalog number: normalized base, '/series' when there is one."""
    base, series = normalize_catalog_number(raw or "")
    if not base:
        raise _bad("catalog_number", "catalog number is required")
    return f"{base}/{series}" if series else base


def _conditions(name: str, v: Iterable[str]) -> list[str]:
    got = [c for c in dict.fromkeys(v or ())]
    if not got or any(c not in CONDITIONS for c in got):
        raise _bad(name, f"{name.replace('_', ' ')} must be one or more of {list(CONDITIONS)}",
                   allowed=list(CONDITIONS))
    return got


# ---- shapes --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SupplierIn:
    name: str
    kind: str
    authorized_for: Sequence[str] = ()
    conditions: Sequence[str] = ("new",)
    email: Optional[str] = None
    phone: Optional[str] = None
    contact_name: Optional[str] = None
    notes: Optional[str] = None


@dataclass(frozen=True)
class Supplier:
    id: UUID
    name: str
    kind: str
    authorized_for: list[str]
    conditions: list[str]
    email: Optional[str]
    phone: Optional[str]
    contact_name: Optional[str]
    notes: Optional[str]
    active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class RfqLineIn:
    catalog_number: str
    quantity: int
    need_by: Optional[date] = None
    conditions_allowed: Sequence[str] = ("new",)
    safety_part: bool = False
    manufacturer: Optional[str] = None
    description: Optional[str] = None
    device_id: Optional[UUID] = None


@dataclass(frozen=True)
class RfqIn:
    line_id: UUID
    title: str
    lines: Sequence[RfqLineIn]
    supplier_ids: Sequence[UUID]
    machine_id: Optional[UUID] = None
    currency: str = "USD"
    note: Optional[str] = None
    source: Optional[str] = None
    source_ref: Optional[str] = None


@dataclass(frozen=True)
class Rfq:
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    title: str
    status: str
    currency: str
    note: Optional[str]
    source: Optional[str]
    source_ref: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class RfqLine:
    id: UUID
    rfq_id: UUID
    catalog_number: str
    manufacturer: Optional[str]
    description: Optional[str]
    quantity: int
    need_by: Optional[date]
    conditions_allowed: list[str]
    safety_part: bool
    device_id: Optional[UUID]
    position: int


@dataclass(frozen=True)
class Recipient:
    id: UUID
    rfq_id: UUID
    supplier_id: UUID
    supplier_name: str
    supplier_email: Optional[str]
    sent_at: Optional[datetime]
    sent_by: Optional[UUID]
    channel: Optional[str]


@dataclass(frozen=True)
class QuoteIn:
    rfq_line_id: UUID
    supplier_id: UUID
    status: str = "extracted"                       # extracted (AI, needs a person) | confirmed (a person typed it)
    catalog_number: Optional[str] = None
    condition: Optional[str] = None
    unit_price: Optional[Decimal] = None
    currency: Optional[str] = None
    quantity_available: Optional[int] = None
    lead_time_days: Optional[int] = None
    warranty_months: Optional[int] = None
    traceable: Optional[bool] = None
    valid_until: Optional[date] = None
    source_text: Optional[str] = None
    extraction: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Quote:
    id: UUID
    rfq_id: UUID
    rfq_line_id: UUID
    supplier_id: UUID
    supplier_name: str
    status: str
    catalog_number: Optional[str]
    condition: Optional[str]
    unit_price: Optional[Decimal]
    currency: Optional[str]
    quantity_available: Optional[int]
    lead_time_days: Optional[int]
    warranty_months: Optional[int]
    traceable: Optional[bool]
    valid_until: Optional[date]
    source_text: Optional[str]
    extraction: dict[str, Any]
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class DecisionIn:
    rfq_line_id: UUID
    quote_id: UUID
    reason: str
    comparison: dict[str, Any]
    policy_version: str
    expected_on: Optional[date] = None
    work_order_id: Optional[UUID] = None
    work_order_ref: Optional[str] = None
    proposal_id: Optional[UUID] = None


@dataclass(frozen=True)
class Decision:
    id: UUID
    rfq_id: UUID
    rfq_line_id: UUID
    quote_id: UUID
    reason: str
    comparison: dict[str, Any]
    policy_version: str
    status: str
    expected_on: Optional[date]
    work_order_id: Optional[UUID]
    work_order_ref: Optional[str]
    proposal_id: Optional[UUID]
    decided_by: Optional[UUID]
    decided_at: datetime
    status_changed_at: Optional[datetime]
    status_reason: Optional[str]


@dataclass(frozen=True)
class OnOrder:
    """A decided purchase not received yet, for the spares and lifecycle views."""
    catalog_number: str
    quantity: int
    condition: Optional[str]
    supplier_name: str
    expected_on: Optional[date]
    decided_at: datetime
    decision_id: UUID
    rfq_id: UUID
    rfq_title: str
    line_id: UUID


@dataclass(frozen=True)
class LineRollup:
    line_id: UUID
    line_name: str
    counts: dict[str, int]
    on_order: int


# ---- suppliers -----------------------------------------------------------------------------------

_SUP = ("id, name, kind, authorized_for, conditions, email, phone, contact_name, notes, active, created_at, "
        "updated_at")


def _supplier(r: Any) -> Supplier:
    return Supplier(id=r.id, name=r.name, kind=r.kind, authorized_for=list(r.authorized_for or []),
                    conditions=list(r.conditions or []), email=r.email, phone=r.phone, contact_name=r.contact_name,
                    notes=r.notes, active=r.active, created_at=r.created_at, updated_at=r.updated_at)


def _supplier_values(p: SupplierIn) -> dict[str, Any]:
    if p.kind not in SUPPLIER_KINDS:
        raise _bad("kind", f"supplier kind must be one of {list(SUPPLIER_KINDS)}", allowed=list(SUPPLIER_KINDS))
    brands = [b.strip()[:200] for b in (p.authorized_for or ()) if b and b.strip()][:50]
    email = _text("email", p.email, 320)
    if email and ("@" not in email or any(c in email for c in " \r\n<>,;")):
        raise _bad("email", "email address is not valid")
    return {"name": _text("name", p.name, 200, required=True), "kind": p.kind, "brands": brands,
            "conds": _conditions("conditions", p.conditions), "email": email, "phone": _text("phone", p.phone, 50),
            "contact": _text("contact_name", p.contact_name, 200), "notes": _text("notes", p.notes, 2000)}


def create_supplier(s: TenantSession, p: SupplierIn) -> Supplier:
    v = _supplier_values(p)
    sid = uuid7()
    try:
        with s.conn.begin_nested():   # a duplicate name must not abort the caller's transaction
            execute(s, "insert into supplier (id, tenant_id, name, kind, authorized_for, conditions, email, phone, "
                       "contact_name, notes, created_by) values (:id, :t, :name, :kind, cast(:brands as text[]), "
                       "cast(:conds as text[]), :email, :phone, :contact, :notes, :u)",
                    id=sid, t=s.tenant_id, u=s.user_id, **v)
    except IntegrityError as e:
        raise _bad("name", f"a supplier named {v['name']} already exists") from e
    return get_supplier(s, sid)


def update_supplier(s: TenantSession, supplier_id: UUID, p: SupplierIn, *, active: Optional[bool] = None) -> Supplier:
    cur = get_supplier(s, supplier_id)
    v = _supplier_values(p)
    try:
        with s.conn.begin_nested():
            execute(s, "update supplier set name = :name, kind = :kind, authorized_for = cast(:brands as text[]), "
                       "conditions = cast(:conds as text[]), email = :email, phone = :phone, contact_name = :contact, "
                       "notes = :notes, active = :active, updated_at = now() where id = :id",
                    id=supplier_id, active=cur.active if active is None else active, **v)
    except IntegrityError as e:
        raise _bad("name", f"a supplier named {v['name']} already exists") from e
    return get_supplier(s, supplier_id)


def get_supplier(s: TenantSession, supplier_id: UUID) -> Supplier:
    r = one_or_none(s, f"select {_SUP} from supplier where id = :id", id=supplier_id)
    if r is None:
        raise StoreNotFound(f"supplier {supplier_id} not found", details={"table": "supplier", "id": str(supplier_id)})
    return _supplier(r)


def list_suppliers(s: TenantSession, *, active_only: bool = False) -> list[Supplier]:
    """The tenant's supplier list, by name (bounded: a supplier list is short)."""
    where = "where active" if active_only else ""
    return [_supplier(r) for r in rows(s, f"select {_SUP} from supplier {where} order by lower(name), id limit :n",
                                       n=MAX_SUPPLIERS)]


# ---- RFQs ----------------------------------------------------------------------------------------

_RFQ = ("q.id, q.line_id, l.name as line_name, q.machine_id, m.name as machine_name, q.title, q.status, q.currency, "
        "q.note, q.source, q.source_ref, q.created_by, q.created_at, q.updated_at")
_RFQ_FROM = "from rfq q left join line l on l.id = q.line_id left join machine m on m.id = q.machine_id"


def _rfq(r: Any) -> Rfq:
    return Rfq(id=r.id, line_id=r.line_id, line_name=r.line_name, machine_id=r.machine_id, machine_name=r.machine_name,
               title=r.title, status=r.status, currency=r.currency, note=r.note, source=r.source,
               source_ref=r.source_ref, created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def _line_row(r: Any) -> RfqLine:
    return RfqLine(id=r.id, rfq_id=r.rfq_id, catalog_number=r.catalog_number, manufacturer=r.manufacturer,
                   description=r.description, quantity=r.quantity, need_by=r.need_by,
                   conditions_allowed=list(r.conditions_allowed or []), safety_part=r.safety_part,
                   device_id=r.device_id, position=r.position)


def create_rfq(s: TenantSession, p: RfqIn) -> Rfq:
    """A draft RFQ for one line, with its parts and the suppliers it goes to (active, from the tenant's list)."""
    title = _text("title", p.title, 300, required=True)
    currency = (p.currency or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise _bad("currency", "currency must be a 3-letter code such as USD")
    if not p.lines or len(p.lines) > MAX_LINES:
        raise _bad("lines", f"an RFQ has 1 to {MAX_LINES} parts")
    sup_ids = list(dict.fromkeys(p.supplier_ids or ()))
    if not sup_ids or len(sup_ids) > MAX_RECIPIENTS:
        raise _bad("supplier_ids", f"pick 1 to {MAX_RECIPIENTS} suppliers from your list")
    if p.source is not None and p.source not in SOURCES:
        raise _bad("source", f"source must be one of {list(SOURCES)}", allowed=list(SOURCES))
    require_visible(s, "line", p.line_id)
    if p.machine_id is not None:
        m = one_or_none(s, "select line_id from machine where id = :id", id=p.machine_id)
        if m is None:
            raise StoreNotFound(f"machine {p.machine_id} not found", details={"table": "machine", "id": str(p.machine_id)})
        if m.line_id != p.line_id:
            raise _bad("machine_id", "the machine is not on this line")
    lines = []
    for i, ln in enumerate(p.lines):
        if not isinstance(ln.quantity, int) or not 1 <= ln.quantity <= 100_000:
            raise _bad("quantity", "quantity must be 1 to 100000", position=i)
        if ln.device_id is not None:
            require_visible(s, "device", ln.device_id)
        lines.append((ln, catalog_key(ln.catalog_number), _conditions("conditions_allowed", ln.conditions_allowed)))
    for sid in sup_ids:
        sup = get_supplier(s, sid)
        if not sup.active:
            raise _bad("supplier_ids", f"supplier {sup.name} is inactive", supplier_id=str(sid))
    rid = uuid7()
    execute(s, "insert into rfq (id, tenant_id, line_id, machine_id, title, currency, note, source, source_ref, "
               "created_by) values (:id, :t, :l, :m, :title, :cur, :note, :src, :ref, :u)",
            id=rid, t=s.tenant_id, l=p.line_id, m=p.machine_id, title=title, cur=currency,
            note=_text("note", p.note, 2000), src=p.source, ref=_text("source_ref", p.source_ref, 200), u=s.user_id)
    for i, (ln, cat, conds) in enumerate(lines):
        execute(s, "insert into rfq_line (id, tenant_id, rfq_id, catalog_number, manufacturer, description, quantity, "
                   "need_by, conditions_allowed, safety_part, device_id, position) values (:id, :t, :r, :c, :mf, :d, "
                   ":q, :nb, cast(:conds as text[]), :sp, :dev, :pos)",
                id=uuid7(), t=s.tenant_id, r=rid, c=cat, mf=_text("manufacturer", ln.manufacturer, 200),
                d=_text("description", ln.description, 500), q=ln.quantity, nb=ln.need_by, conds=conds,
                sp=bool(ln.safety_part), dev=ln.device_id, pos=i)
    for sid in sup_ids:
        execute(s, "insert into rfq_recipient (id, tenant_id, rfq_id, supplier_id) values (:id, :t, :r, :sup)",
                id=uuid7(), t=s.tenant_id, r=rid, sup=sid)
    return get_rfq(s, rid)


def get_rfq(s: TenantSession, rfq_id: UUID) -> Rfq:
    r = one_or_none(s, f"select {_RFQ} {_RFQ_FROM} where q.id = :id", id=rfq_id)
    if r is None:
        raise StoreNotFound(f"rfq {rfq_id} not found", details={"table": "rfq", "id": str(rfq_id)})
    return _rfq(r)


def list_lines(s: TenantSession, rfq_id: UUID) -> list[RfqLine]:
    return [_line_row(r) for r in rows(s, "select id, rfq_id, catalog_number, manufacturer, description, quantity, "
                                          "need_by, conditions_allowed, safety_part, device_id, position from rfq_line "
                                          "where rfq_id = :r order by position, id limit :n", r=rfq_id, n=MAX_LINES)]


def list_recipients(s: TenantSession, rfq_id: UUID) -> list[Recipient]:
    got = rows(s, "select x.id, x.rfq_id, x.supplier_id, sp.name as supplier_name, sp.email as supplier_email, "
                  "x.sent_at, x.sent_by, x.channel from rfq_recipient x join supplier sp on sp.id = x.supplier_id "
                  "where x.rfq_id = :r order by lower(sp.name), x.id limit :n", r=rfq_id, n=MAX_RECIPIENTS)
    return [Recipient(id=r.id, rfq_id=r.rfq_id, supplier_id=r.supplier_id, supplier_name=r.supplier_name,
                      supplier_email=r.supplier_email, sent_at=r.sent_at, sent_by=r.sent_by, channel=r.channel)
            for r in got]


def list_for_line(s: TenantSession, line_id: UUID, *, status: Optional[str] = None, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[Rfq]:
    """RFQs of one line, oldest first (UUIDv7 ids sort by creation), keyset paged."""
    require_visible(s, "line", line_id)
    where, params = ["line_id = :l"], {"l": line_id}
    if status is not None:
        if status not in RFQ_STATUSES:
            raise _bad("status", f"status must be one of {list(RFQ_STATUSES)}", allowed=list(RFQ_STATUSES))
        where.append("status = :st")
        params["st"] = status
    ids = paged_by_id(s, "rfq", "select id from rfq", where, params, cursor, limit, lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _rfq(r) for r in rows(s, f"select {_RFQ} {_RFQ_FROM} where q.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


def plant_rollup(s: TenantSession, plant_id: UUID) -> list[LineRollup]:
    """The plant view is a roll-up of its lines: RFQ counts by status and open purchases per line."""
    require_visible(s, "plant", plant_id)
    got = rows(s, "select l.id, l.name, q.status, count(q.id) as n from line l left join rfq q on q.line_id = l.id "
                  "where l.plant_id = :p group by l.id, l.name, q.status order by l.name, l.id", p=plant_id)
    orders = {r.line_id: r.n for r in rows(
        s, "select q.line_id, count(*) as n from sourcing_decision d join rfq q on q.id = d.rfq_id "
           "join line l on l.id = q.line_id where l.plant_id = :p and d.status = 'on_order' group by q.line_id",
        p=plant_id)}
    out: dict[UUID, LineRollup] = {}
    for r in got:
        lr = out.setdefault(r.id, LineRollup(line_id=r.id, line_name=r.name, counts={k: 0 for k in RFQ_STATUSES},
                                             on_order=orders.get(r.id, 0)))
        if r.status is not None:
            lr.counts[r.status] = r.n
    return list(out.values())


def _touch(s: TenantSession, rfq_id: UUID, *, to: str, when: Sequence[str]) -> None:
    execute(s, "update rfq set status = :to, updated_at = now() where id = :id and status = any(:fr)",
            to=to, id=rfq_id, fr=list(when))


def mark_sent(s: TenantSession, rfq_id: UUID, supplier_id: UUID, *, channel: str = "email") -> Recipient:
    """The buyer sent the RFQ to this supplier from their own mail (or by phone / portal). First date kept."""
    if channel not in CHANNELS:
        raise _bad("channel", f"channel must be one of {list(CHANNELS)}", allowed=list(CHANNELS))
    q = get_rfq(s, rfq_id)
    if q.status == "cancelled":
        raise StoreInvalidTransition("this RFQ is cancelled", details={"status": q.status})
    n = execute(s, "update rfq_recipient set sent_at = coalesce(sent_at, now()), sent_by = coalesce(sent_by, :u), "
                   "channel = coalesce(channel, :ch) where rfq_id = :r and supplier_id = :sup",
                u=s.user_id, ch=channel, r=rfq_id, sup=supplier_id)
    if n != 1:
        raise StoreNotFound(f"supplier {supplier_id} is not on rfq {rfq_id}",
                            details={"table": "rfq_recipient", "id": str(supplier_id)})
    _touch(s, rfq_id, to="sent", when=["draft"])
    return next(x for x in list_recipients(s, rfq_id) if x.supplier_id == supplier_id)


def add_recipient(s: TenantSession, rfq_id: UUID, supplier_id: UUID) -> Recipient:
    q = get_rfq(s, rfq_id)
    if q.status in ("decided", "cancelled"):
        raise StoreInvalidTransition(f"an RFQ {q.status} takes no new suppliers", details={"status": q.status})
    sup = get_supplier(s, supplier_id)
    if not sup.active:
        raise _bad("supplier_id", f"supplier {sup.name} is inactive")
    if len(list_recipients(s, rfq_id)) >= MAX_RECIPIENTS:
        raise _bad("supplier_id", f"an RFQ goes to at most {MAX_RECIPIENTS} suppliers")
    execute(s, "insert into rfq_recipient (id, tenant_id, rfq_id, supplier_id) values (:id, :t, :r, :sup) "
               "on conflict (rfq_id, supplier_id) do nothing", id=uuid7(), t=s.tenant_id, r=rfq_id, sup=supplier_id)
    return next(x for x in list_recipients(s, rfq_id) if x.supplier_id == supplier_id)


def cancel_rfq(s: TenantSession, rfq_id: UUID) -> Rfq:
    q = get_rfq(s, rfq_id)
    if q.status in ("decided", "cancelled"):
        raise StoreInvalidTransition(f"an RFQ {q.status} cannot be cancelled; cancel its decisions instead"
                                     if q.status == "decided" else "this RFQ is already cancelled",
                                     details={"status": q.status})
    _touch(s, rfq_id, to="cancelled", when=["draft", "sent", "quoting"])
    return get_rfq(s, rfq_id)


# ---- quotes --------------------------------------------------------------------------------------

_QUOTE = ("x.id, x.rfq_id, x.rfq_line_id, x.supplier_id, sp.name as supplier_name, x.status, x.catalog_number, "
          "x.condition, x.unit_price, x.currency, x.quantity_available, x.lead_time_days, x.warranty_months, "
          "x.traceable, x.valid_until, x.source_text, x.extraction, x.confirmed_by, x.confirmed_at, x.created_at, "
          "x.updated_at")
_QUOTE_FROM = "from quote x join supplier sp on sp.id = x.supplier_id"


def _quote(r: Any) -> Quote:
    return Quote(id=r.id, rfq_id=r.rfq_id, rfq_line_id=r.rfq_line_id, supplier_id=r.supplier_id,
                 supplier_name=r.supplier_name, status=r.status, catalog_number=r.catalog_number,
                 condition=r.condition, unit_price=r.unit_price, currency=r.currency,
                 quantity_available=r.quantity_available, lead_time_days=r.lead_time_days,
                 warranty_months=r.warranty_months, traceable=r.traceable, valid_until=r.valid_until,
                 source_text=r.source_text, extraction=_json(r.extraction, {}), confirmed_by=r.confirmed_by,
                 confirmed_at=r.confirmed_at, created_at=r.created_at, updated_at=r.updated_at)


def _quote_values(v: dict[str, Any]) -> dict[str, Any]:
    out = {k: v.get(k) for k in QUOTE_FIELDS}
    if out["condition"] is not None and out["condition"] not in CONDITIONS:
        raise _bad("condition", f"condition must be one of {list(CONDITIONS)}", allowed=list(CONDITIONS))
    if out["currency"] is not None:
        cur = str(out["currency"]).strip().upper()
        if len(cur) != 3 or not cur.isalpha():
            raise _bad("currency", "currency must be a 3-letter code")
        out["currency"] = cur
    if out["catalog_number"] is not None:
        out["catalog_number"] = _text("catalog_number", out["catalog_number"], 100)
    if out["unit_price"] is not None:
        out["unit_price"] = Decimal(str(out["unit_price"]))
        if out["unit_price"] < 0 or out["unit_price"] >= Decimal("1e10"):
            raise _bad("unit_price", "unit price must be 0 or more")
    for k, hi in (("quantity_available", 1_000_000), ("lead_time_days", 3650), ("warranty_months", 240)):
        if out[k] is not None and not (isinstance(out[k], int) and 0 <= out[k] <= hi):
            raise _bad(k, f"{k.replace('_', ' ')} must be a whole number 0 to {hi}")
    return out


def add_quote(s: TenantSession, rfq_id: UUID, p: QuoteIn) -> Quote:
    """A supplier's answer for one line: 'extracted' (AI read it, a person must confirm) or 'confirmed' (typed)."""
    if p.status not in ("extracted", "confirmed"):
        raise _bad("status", "a new quote is extracted or confirmed")
    q = get_rfq(s, rfq_id)
    if q.status == "cancelled":
        raise StoreInvalidTransition("this RFQ is cancelled", details={"status": q.status})
    if one_or_none(s, "select 1 from rfq_line where id = :l and rfq_id = :r", l=p.rfq_line_id, r=rfq_id) is None:
        raise StoreNotFound(f"rfq line {p.rfq_line_id} is not on rfq {rfq_id}",
                            details={"table": "rfq_line", "id": str(p.rfq_line_id)})
    if one_or_none(s, "select 1 from rfq_recipient where rfq_id = :r and supplier_id = :sup",
                   r=rfq_id, sup=p.supplier_id) is None:
        raise _bad("supplier_id", "this supplier is not on the RFQ; add it first", supplier_id=str(p.supplier_id))
    v = _quote_values({k: getattr(p, k) for k in QUOTE_FIELDS})
    text = (p.source_text or "")[:MAX_SOURCE_TEXT] or None
    qid = uuid7()
    confirmed = p.status == "confirmed"
    execute(s, "insert into quote (id, tenant_id, rfq_id, rfq_line_id, supplier_id, status, catalog_number, condition, "
               "unit_price, currency, quantity_available, lead_time_days, warranty_months, traceable, valid_until, "
               "source_text, extraction, confirmed_by, confirmed_at, created_by) values (:id, :t, :r, :l, :sup, :st, "
               ":catalog_number, :condition, :unit_price, :currency, :quantity_available, :lead_time_days, "
               ":warranty_months, :traceable, :valid_until, :txt, cast(:ex as jsonb), :cb, "
               "case when :conf then now() end, :u)",
            id=qid, t=s.tenant_id, r=rfq_id, l=p.rfq_line_id, sup=p.supplier_id, st=p.status, txt=text,
            ex=json.dumps(p.extraction or {}, default=str), cb=s.user_id if confirmed else None, conf=confirmed,
            u=s.user_id, **v)
    _touch(s, rfq_id, to="quoting", when=["draft", "sent"])
    return get_quote(s, qid)


def get_quote(s: TenantSession, quote_id: UUID) -> Quote:
    r = one_or_none(s, f"select {_QUOTE} {_QUOTE_FROM} where x.id = :id", id=quote_id)
    if r is None:
        raise StoreNotFound(f"quote {quote_id} not found", details={"table": "quote", "id": str(quote_id)})
    return _quote(r)


def list_quotes(s: TenantSession, rfq_id: UUID) -> list[Quote]:
    return [_quote(r) for r in rows(s, f"select {_QUOTE} {_QUOTE_FROM} where x.rfq_id = :r order by x.id limit :n",
                                    r=rfq_id, n=MAX_QUOTES)]


def confirm_quote(s: TenantSession, quote_id: UUID, values: dict[str, Any], *,
                  rfq_line_id: Optional[UUID] = None) -> Quote:
    """A person checked (and maybe corrected) the fields: they replace the stored ones and the quote counts."""
    cur = get_quote(s, quote_id)
    if cur.status == "withdrawn":
        raise StoreInvalidTransition("a withdrawn quote cannot be confirmed", details={"status": cur.status})
    if one_or_none(s, "select 1 from sourcing_decision where quote_id = :q and status <> 'cancelled'",
                   q=quote_id) is not None:
        raise StoreInvalidTransition("this quote was chosen; cancel the decision before changing it",
                                     details={"status": cur.status})
    line_id = cur.rfq_line_id
    if rfq_line_id is not None and rfq_line_id != cur.rfq_line_id:
        if one_or_none(s, "select 1 from rfq_line where id = :l and rfq_id = :r", l=rfq_line_id,
                       r=cur.rfq_id) is None:
            raise StoreNotFound(f"rfq line {rfq_line_id} is not on this RFQ",
                                details={"table": "rfq_line", "id": str(rfq_line_id)})
        line_id = rfq_line_id
    v = _quote_values(values)
    execute(s, "update quote set status = 'confirmed', rfq_line_id = :l, catalog_number = :catalog_number, "
               "condition = :condition, unit_price = :unit_price, currency = :currency, "
               "quantity_available = :quantity_available, lead_time_days = :lead_time_days, "
               "warranty_months = :warranty_months, traceable = :traceable, valid_until = :valid_until, "
               "confirmed_by = :u, confirmed_at = now(), updated_at = now() where id = :id",
            l=line_id, u=s.user_id, id=quote_id, **v)
    return get_quote(s, quote_id)


def withdraw_quote(s: TenantSession, quote_id: UUID) -> Quote:
    cur = get_quote(s, quote_id)
    if one_or_none(s, "select 1 from sourcing_decision where quote_id = :q and status <> 'cancelled'",
                   q=quote_id) is not None:
        raise StoreInvalidTransition("this quote was chosen; cancel the decision first", details={"status": cur.status})
    execute(s, "update quote set status = 'withdrawn', updated_at = now() where id = :id", id=quote_id)
    return get_quote(s, quote_id)


# ---- decisions -----------------------------------------------------------------------------------

_DEC = ("id, rfq_id, rfq_line_id, quote_id, reason, comparison, policy_version, status, expected_on, work_order_id, "
        "work_order_ref, proposal_id, decided_by, decided_at, status_changed_at, status_reason")


def _decision(r: Any) -> Decision:
    return Decision(id=r.id, rfq_id=r.rfq_id, rfq_line_id=r.rfq_line_id, quote_id=r.quote_id, reason=r.reason,
                    comparison=_json(r.comparison, {}), policy_version=r.policy_version, status=r.status,
                    expected_on=r.expected_on, work_order_id=r.work_order_id, work_order_ref=r.work_order_ref,
                    proposal_id=r.proposal_id, decided_by=r.decided_by, decided_at=r.decided_at,
                    status_changed_at=r.status_changed_at, status_reason=r.status_reason)


def decide(s: TenantSession, rfq_id: UUID, p: DecisionIn) -> Decision:
    """Record who chose which confirmed quote for a line, and why. The caller ran rules.sourcing.check_decision
    and passes its comparison. When every line has a live decision the RFQ is 'decided'."""
    reason = _text("reason", p.reason, 2000, required=True)
    q = get_rfq(s, rfq_id)
    if q.status == "cancelled":
        raise StoreInvalidTransition("this RFQ is cancelled", details={"status": q.status})
    quote = get_quote(s, p.quote_id)
    if quote.rfq_id != rfq_id or quote.rfq_line_id != p.rfq_line_id:
        raise _bad("quote_id", "that quote is not for this RFQ line")
    if quote.status != "confirmed":
        raise StoreInvalidTransition("confirm the quote's fields before choosing it", details={"status": quote.status})
    if p.work_order_id is not None:
        require_visible(s, "work_order", p.work_order_id)
    if p.proposal_id is not None:
        require_visible(s, "improvement_proposal", p.proposal_id)
    did = uuid7()
    try:
        with s.conn.begin_nested():   # a concurrent decision on the same line
            execute(s, "insert into sourcing_decision (id, tenant_id, rfq_id, rfq_line_id, quote_id, reason, comparison, "
                       "policy_version, expected_on, work_order_id, work_order_ref, proposal_id, decided_by) values (:id, "
                       ":t, :r, :l, :q, :why, cast(:cmp as jsonb), :pv, :exp, :wo, :wor, :prop, :u)",
                    id=did, t=s.tenant_id, r=rfq_id, l=p.rfq_line_id, q=p.quote_id, why=reason,
                    cmp=json.dumps(p.comparison, default=str), pv=(p.policy_version or "")[:50], exp=p.expected_on,
                    wo=p.work_order_id, wor=_text("work_order_ref", p.work_order_ref, 100), prop=p.proposal_id,
                    u=s.user_id)
    except IntegrityError as e:
        raise _bad("rfq_line_id", "this line already has a decision; cancel it first") from e
    _sync_decided(s, rfq_id)
    return get_decision(s, did)


def _sync_decided(s: TenantSession, rfq_id: UUID) -> None:
    left = one_or_none(s, "select count(*) as n from rfq_line l where l.rfq_id = :r and not exists (select 1 from "
                          "sourcing_decision d where d.rfq_line_id = l.id and d.status <> 'cancelled')", r=rfq_id).n
    if left == 0:
        _touch(s, rfq_id, to="decided", when=["draft", "sent", "quoting"])
    else:
        _touch(s, rfq_id, to="quoting", when=["decided"])


def get_decision(s: TenantSession, decision_id: UUID) -> Decision:
    r = one_or_none(s, f"select {_DEC} from sourcing_decision where id = :id", id=decision_id)
    if r is None:
        raise StoreNotFound(f"decision {decision_id} not found",
                            details={"table": "sourcing_decision", "id": str(decision_id)})
    return _decision(r)


def list_decisions(s: TenantSession, rfq_id: UUID) -> list[Decision]:
    return [_decision(r) for r in rows(s, f"select {_DEC} from sourcing_decision where rfq_id = :r order by id "
                                          f"limit :n", r=rfq_id, n=MAX_QUOTES)]


def set_decision_status(s: TenantSession, decision_id: UUID, to: str, *, reason: Optional[str] = None) -> Decision:
    """on_order -> received (the part arrived) or cancelled (why required; the line is open for a new choice)."""
    if to not in DECISION_STATUSES:
        raise _bad("status", f"status must be one of {list(DECISION_STATUSES)}", allowed=list(DECISION_STATUSES))
    cur = get_decision(s, decision_id)
    if to not in DECISION_TRANSITIONS[cur.status]:
        raise StoreInvalidTransition(f"cannot move a decision {cur.status.replace('_', ' ')} to "
                                     f"{to.replace('_', ' ')}", details={"from": cur.status, "to": to})
    why = _text("reason", reason, 1000, required=(to == "cancelled"))
    n = execute(s, "update sourcing_decision set status = :to, status_changed_at = now(), status_reason = :why "
                   "where id = :id and status = :f", to=to, why=why, id=decision_id, f=cur.status)
    if n != 1:
        raise StoreInvalidTransition("the decision changed meanwhile; reload it", details={"from": cur.status})
    if to == "cancelled":
        _sync_decided(s, cur.rfq_id)
    return get_decision(s, decision_id)


def on_order(s: TenantSession, catalog_numbers: Optional[Sequence[str]], *,
             line_id: Optional[UUID] = None) -> list[OnOrder]:
    """Decided purchases not received yet for these parts (any series of the same base), newest first.
    ``catalog_numbers=None`` lists everything on order for ``line_id`` (required then)."""
    where = ["d.status = 'on_order'"]
    params: dict[str, Any] = {"n": MAX_QUOTES}
    if catalog_numbers is None:
        if line_id is None:
            raise _bad("line_id", "give catalog numbers or a line")
    else:
        keys = list(dict.fromkeys(catalog_key(c) for c in catalog_numbers if c and c.strip()))[:MAX_ON_ORDER_PARTS]
        if not keys:
            return []
        params["keys"] = keys
        params["bases"] = list(dict.fromkeys(normalize_catalog_number(k)[0] for k in keys))
        where.append("(l.catalog_number = any(:keys) or split_part(l.catalog_number, '/', 1) = any(:bases))")
    if line_id is not None:
        where.append("q.line_id = :line")
        params["line"] = line_id
    got = rows(s, "select l.catalog_number, l.quantity, x.condition, sp.name as supplier_name, d.expected_on, "
                  "d.decided_at, d.id as decision_id, q.id as rfq_id, q.title as rfq_title, q.line_id "
                  "from sourcing_decision d join rfq_line l on l.id = d.rfq_line_id join rfq q on q.id = d.rfq_id "
                  "join quote x on x.id = d.quote_id join supplier sp on sp.id = x.supplier_id "
                  f"where {' and '.join(where)} order by d.decided_at desc, d.id limit :n", **params)
    return [OnOrder(catalog_number=r.catalog_number, quantity=r.quantity, condition=r.condition,
                    supplier_name=r.supplier_name, expected_on=r.expected_on, decided_at=r.decided_at,
                    decision_id=r.decision_id, rfq_id=r.rfq_id, rfq_title=r.rfq_title, line_id=r.line_id)
            for r in got]


def status_counts(items: Iterable[Rfq]) -> dict[str, int]:
    c = Counter(r.status for r in items)
    return {k: c.get(k, 0) for k in RFQ_STATUSES}


__all__ = ["CHANNELS", "CONDITIONS", "DECISION_STATUSES", "QUOTE_FIELDS", "QUOTE_STATUSES", "RFQ_STATUSES", "SOURCES",
           "SUPPLIER_KINDS", "Decision", "DecisionIn", "LineRollup", "OnOrder", "Quote", "QuoteIn", "Recipient", "Rfq",
           "RfqIn", "RfqLine", "RfqLineIn", "Supplier", "SupplierIn", "add_quote", "add_recipient", "cancel_rfq",
           "catalog_key", "confirm_quote", "create_rfq", "create_supplier", "decide", "get_decision", "get_quote",
           "get_rfq", "get_supplier", "list_decisions", "list_for_line", "list_lines", "list_quotes",
           "list_recipients", "list_suppliers", "mark_sent", "on_order", "plant_rollup", "set_decision_status",
           "status_counts", "update_supplier", "withdraw_quote"]
