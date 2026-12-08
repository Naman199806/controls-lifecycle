"""In-memory stand-in for store.sourcing (same statuses, transitions and errors). Shared by route and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_sourcing_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import store
from store import sourcing as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def _now():
    return datetime.now(timezone.utc)


class FakeSourcing:
    SupplierIn = real.SupplierIn
    RfqIn = real.RfqIn
    RfqLineIn = real.RfqLineIn
    QuoteIn = real.QuoteIn
    DecisionIn = real.DecisionIn
    status_counts = staticmethod(real.status_counts)

    def __init__(self, db):
        self.db = db
        self.suppliers: dict[UUID, tuple[str, real.Supplier]] = {}
        self.rfqs: dict[UUID, tuple[str, real.Rfq]] = {}
        self.lines: dict[UUID, real.RfqLine] = {}
        self.recipients: dict[UUID, list[dict]] = {}
        self.quotes: dict[UUID, real.Quote] = {}
        self.decisions: dict[UUID, real.Decision] = {}

    # suppliers
    def _sup(self, s, sid) -> real.Supplier:
        got = self.suppliers.get(UUID(str(sid)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"supplier {sid} not found")
        return got[1]

    def get_supplier(self, s, sid):
        return self._sup(s, sid)

    def list_suppliers(self, s, *, active_only=False):
        got = [x for t, x in self.suppliers.values() if t == s.tenant_id and (x.active or not active_only)]
        return sorted(got, key=lambda x: x.name.lower())

    def _sup_values(self, s, p, keep=None):
        if p.kind not in real.SUPPLIER_KINDS:
            raise StoreInvalidInput("bad kind")
        name = (p.name or "").strip()
        if not name:
            raise StoreInvalidInput("name is required")
        if any(x.name.lower() == name.lower() and x.id != keep for x in self.list_suppliers(s)):
            raise StoreInvalidInput(f"a supplier named {name} already exists")
        return dict(name=name, kind=p.kind, authorized_for=list(p.authorized_for), conditions=list(p.conditions),
                    email=p.email, phone=p.phone, contact_name=p.contact_name, notes=p.notes)

    def create_supplier(self, s, p):
        x = real.Supplier(id=uuid4(), active=True, created_at=_now(), updated_at=_now(), **self._sup_values(s, p))
        self.suppliers[x.id] = (s.tenant_id, x)
        return x

    def update_supplier(self, s, sid, p, *, active=None):
        cur = self._sup(s, sid)
        x = replace(cur, **self._sup_values(s, p, keep=cur.id), active=cur.active if active is None else active,
                    updated_at=_now())
        self.suppliers[x.id] = (s.tenant_id, x)
        return x

    # rfqs
    def _rfq(self, s, rid) -> real.Rfq:
        got = self.rfqs.get(UUID(str(rid)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"rfq {rid} not found")
        return got[1]

    def _set(self, s, r, **kw):
        new = replace(r, updated_at=_now(), **kw)
        self.rfqs[r.id] = (s.tenant_id, new)
        return new

    def get_rfq(self, s, rid):
        return self._rfq(s, rid)

    def create_rfq(self, s, p):
        line = self.db.get(s, "line", p.line_id)
        mname = None
        if p.machine_id is not None:
            m = self.db.get(s, "machine", p.machine_id)
            if str(m.line_id) != str(p.line_id):
                raise StoreInvalidInput("the machine is not on this line")
            mname = m.name
        if not p.supplier_ids:
            raise StoreInvalidInput("pick suppliers")
        for sid in p.supplier_ids:
            if not self._sup(s, sid).active:
                raise StoreInvalidInput("supplier is inactive")
        r = real.Rfq(id=uuid4(), line_id=p.line_id, line_name=line.name, machine_id=p.machine_id, machine_name=mname,
                     title=p.title, status="draft", currency=p.currency.upper(), note=p.note, source=p.source,
                     source_ref=p.source_ref, created_by=UUID(s.user_id), created_at=_now(), updated_at=_now())
        self.rfqs[r.id] = (s.tenant_id, r)
        for i, ln in enumerate(p.lines):
            x = real.RfqLine(id=uuid4(), rfq_id=r.id, catalog_number=real.catalog_key(ln.catalog_number),
                             manufacturer=ln.manufacturer, description=ln.description, quantity=ln.quantity,
                             need_by=ln.need_by, conditions_allowed=list(ln.conditions_allowed),
                             safety_part=ln.safety_part, device_id=ln.device_id, position=i)
            self.lines[x.id] = x
        self.recipients[r.id] = [{"id": uuid4(), "supplier_id": UUID(str(sid)), "sent_at": None, "sent_by": None,
                                  "channel": None} for sid in dict.fromkeys(p.supplier_ids)]
        return r

    def list_lines(self, s, rid):
        self._rfq(s, rid)
        return sorted([x for x in self.lines.values() if x.rfq_id == UUID(str(rid))], key=lambda x: x.position)

    def list_recipients(self, s, rid):
        self._rfq(s, rid)
        out = []
        for x in self.recipients.get(UUID(str(rid)), []):
            sup = self._sup(s, x["supplier_id"])
            out.append(real.Recipient(id=x["id"], rfq_id=UUID(str(rid)), supplier_id=sup.id, supplier_name=sup.name,
                                      supplier_email=sup.email, sent_at=x["sent_at"], sent_by=x["sent_by"],
                                      channel=x["channel"]))
        return sorted(out, key=lambda x: x.supplier_name.lower())

    def list_for_line(self, s, line_id, *, status=None, cursor=None, limit=None):
        self.db.get(s, "line", line_id)
        items = [r for t, r in self.rfqs.values() if t == s.tenant_id and str(r.line_id) == str(line_id)
                 and (status is None or r.status == status)]
        return self.db.page(sorted(items, key=lambda r: r.created_at), cursor, limit)

    def plant_rollup(self, s, plant_id):
        lines = [r for r in self.db.visible(s, "line") if str(r.plant_id) == str(plant_id)]
        out = []
        for ln in lines:
            mine = [r for t, r in self.rfqs.values() if t == s.tenant_id and str(r.line_id) == str(ln.id)]
            orders = len(self.on_order(s, None, line_id=ln.id))
            out.append(real.LineRollup(line_id=ln.id, line_name=ln.name, counts=real.status_counts(mine),
                                       on_order=orders))
        return out

    def add_recipient(self, s, rid, sid):
        r = self._rfq(s, rid)
        if r.status in ("decided", "cancelled"):
            raise StoreInvalidTransition("closed")
        self._sup(s, sid)
        rec = self.recipients.setdefault(r.id, [])
        if not any(x["supplier_id"] == UUID(str(sid)) for x in rec):
            rec.append({"id": uuid4(), "supplier_id": UUID(str(sid)), "sent_at": None, "sent_by": None,
                        "channel": None})
        return next(x for x in self.list_recipients(s, rid) if x.supplier_id == UUID(str(sid)))

    def mark_sent(self, s, rid, sid, *, channel="email"):
        r = self._rfq(s, rid)
        if r.status == "cancelled":
            raise StoreInvalidTransition("this RFQ is cancelled")
        for x in self.recipients.get(r.id, []):
            if x["supplier_id"] == UUID(str(sid)):
                x["sent_at"] = x["sent_at"] or _now()
                x["sent_by"] = x["sent_by"] or UUID(s.user_id)
                x["channel"] = x["channel"] or channel
                if r.status == "draft":
                    self._set(s, r, status="sent")
                return next(y for y in self.list_recipients(s, rid) if y.supplier_id == UUID(str(sid)))
        raise StoreNotFound("supplier is not on this rfq")

    def cancel_rfq(self, s, rid):
        r = self._rfq(s, rid)
        if r.status in ("decided", "cancelled"):
            raise StoreInvalidTransition(f"an RFQ {r.status} cannot be cancelled")
        return self._set(s, r, status="cancelled")

    # quotes
    def _quote(self, s, qid) -> real.Quote:
        q = self.quotes.get(UUID(str(qid)))
        if q is None:
            raise StoreNotFound(f"quote {qid} not found")
        self._rfq(s, q.rfq_id)
        return q

    def get_quote(self, s, qid):
        return self._quote(s, qid)

    def list_quotes(self, s, rid):
        self._rfq(s, rid)
        return sorted([q for q in self.quotes.values() if q.rfq_id == UUID(str(rid))], key=lambda q: q.created_at)

    @staticmethod
    def _values(v):
        out = {k: v.get(k) for k in real.QUOTE_FIELDS}
        if out["condition"] is not None and out["condition"] not in real.CONDITIONS:
            raise StoreInvalidInput("bad condition")
        if out["currency"]:
            out["currency"] = out["currency"].upper()
        if out["unit_price"] is not None:
            out["unit_price"] = Decimal(str(out["unit_price"]))
        return out

    def add_quote(self, s, rid, p):
        r = self._rfq(s, rid)
        if r.status == "cancelled":
            raise StoreInvalidTransition("this RFQ is cancelled")
        ln = self.lines.get(p.rfq_line_id)
        if ln is None or ln.rfq_id != r.id:
            raise StoreNotFound("line not on rfq")
        if not any(x["supplier_id"] == p.supplier_id for x in self.recipients.get(r.id, [])):
            raise StoreInvalidInput("this supplier is not on the RFQ; add it first")
        sup = self._sup(s, p.supplier_id)
        conf = p.status == "confirmed"
        q = real.Quote(id=uuid4(), rfq_id=r.id, rfq_line_id=p.rfq_line_id, supplier_id=sup.id, supplier_name=sup.name,
                       status=p.status, source_text=p.source_text, extraction=dict(p.extraction or {}),
                       confirmed_by=UUID(s.user_id) if conf else None, confirmed_at=_now() if conf else None,
                       created_at=_now(), updated_at=_now(),
                       **self._values({k: getattr(p, k) for k in real.QUOTE_FIELDS}))
        self.quotes[q.id] = q
        if r.status in ("draft", "sent"):
            self._set(s, r, status="quoting")
        return q

    def _chosen(self, qid):
        return any(d.quote_id == qid and d.status != "cancelled" for d in self.decisions.values())

    def confirm_quote(self, s, qid, values, *, rfq_line_id=None):
        q = self._quote(s, qid)
        if q.status == "withdrawn" or self._chosen(q.id):
            raise StoreInvalidTransition("cannot confirm this quote")
        line = q.rfq_line_id
        if rfq_line_id is not None:
            ln = self.lines.get(rfq_line_id)
            if ln is None or ln.rfq_id != q.rfq_id:
                raise StoreNotFound("line not on rfq")
            line = rfq_line_id
        new = replace(q, status="confirmed", rfq_line_id=line, confirmed_by=UUID(s.user_id), confirmed_at=_now(),
                      updated_at=_now(), **self._values(values))
        self.quotes[q.id] = new
        return new

    def withdraw_quote(self, s, qid):
        q = self._quote(s, qid)
        if self._chosen(q.id):
            raise StoreInvalidTransition("this quote was chosen")
        self.quotes[q.id] = replace(q, status="withdrawn")
        return self.quotes[q.id]

    # decisions
    def _sync(self, s, rid):
        r = self._rfq(s, rid)
        lines = self.list_lines(s, rid)
        live = {d.rfq_line_id for d in self.decisions.values() if d.rfq_id == r.id and d.status != "cancelled"}
        if all(ln.id in live for ln in lines):
            if r.status in ("draft", "sent", "quoting"):
                self._set(s, r, status="decided")
        elif r.status == "decided":
            self._set(s, r, status="quoting")

    def decide(self, s, rid, p):
        r = self._rfq(s, rid)
        if r.status == "cancelled":
            raise StoreInvalidTransition("this RFQ is cancelled")
        if not (p.reason or "").strip():
            raise StoreInvalidInput("reason is required")
        q = self._quote(s, p.quote_id)
        if q.rfq_id != r.id or q.rfq_line_id != p.rfq_line_id:
            raise StoreInvalidInput("that quote is not for this RFQ line")
        if q.status != "confirmed":
            raise StoreInvalidTransition("confirm the quote's fields before choosing it")
        if any(d.rfq_line_id == p.rfq_line_id and d.status != "cancelled" for d in self.decisions.values()):
            raise StoreInvalidInput("this line already has a decision; cancel it first")
        d = real.Decision(id=uuid4(), rfq_id=r.id, rfq_line_id=p.rfq_line_id, quote_id=q.id, reason=p.reason.strip(),
                          comparison=p.comparison, policy_version=p.policy_version, status="on_order",
                          expected_on=p.expected_on, work_order_id=p.work_order_id, work_order_ref=p.work_order_ref,
                          proposal_id=p.proposal_id, decided_by=UUID(s.user_id), decided_at=_now(),
                          status_changed_at=None, status_reason=None)
        self.decisions[d.id] = d
        self._sync(s, rid)
        return d

    def list_decisions(self, s, rid):
        self._rfq(s, rid)
        return sorted([d for d in self.decisions.values() if d.rfq_id == UUID(str(rid))], key=lambda d: d.decided_at)

    def set_decision_status(self, s, did, to, *, reason=None):
        d = self.decisions.get(UUID(str(did)))
        if d is None:
            raise StoreNotFound("decision not found")
        self._rfq(s, d.rfq_id)
        if to not in real.DECISION_TRANSITIONS[d.status]:
            raise StoreInvalidTransition(f"cannot move a decision {d.status} to {to}")
        if to == "cancelled" and not (reason or "").strip():
            raise StoreInvalidInput("reason is required")
        new = replace(d, status=to, status_changed_at=_now(), status_reason=(reason or "").strip() or None)
        self.decisions[d.id] = new
        if to == "cancelled":
            self._sync(s, d.rfq_id)
        return new

    def on_order(self, s, catalog_numbers, *, line_id=None):
        if catalog_numbers is None and line_id is None:
            raise StoreInvalidInput("give catalog numbers or a line")
        keys = None if catalog_numbers is None else {real.catalog_key(c) for c in catalog_numbers if c.strip()}
        bases = None if keys is None else {k.split("/")[0] for k in keys}
        out = []
        for d in sorted(self.decisions.values(), key=lambda d: d.decided_at, reverse=True):
            if d.status != "on_order":
                continue
            got = self.rfqs.get(d.rfq_id)
            if got is None or got[0] != s.tenant_id:
                continue
            r = got[1]
            ln = self.lines[d.rfq_line_id]
            if line_id is not None and str(r.line_id) != str(line_id):
                continue
            if keys is not None and ln.catalog_number not in keys and ln.catalog_number.split("/")[0] not in bases:
                continue
            q = self.quotes[d.quote_id]
            out.append(real.OnOrder(catalog_number=ln.catalog_number, quantity=ln.quantity, condition=q.condition,
                                    supplier_name=q.supplier_name, expected_on=d.expected_on, decided_at=d.decided_at,
                                    decision_id=d.id, rfq_id=r.id, rfq_title=r.title, line_id=r.line_id))
        return out
