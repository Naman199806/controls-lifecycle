"""Sourcing repository (brief 98) against a real Postgres with RLS. Skipped without a database.
Synthetic suppliers and parts only."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import sourcing as sc
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def setup(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"SRC plant {tag}")
    ln = lines.create(s, p.id, "Pack line 4")
    m = machines.create(s, ln.id, f"Palletizer {tag}")
    dist = sc.create_supplier(s, sc.SupplierIn(name=f"Northline Automation {tag}", kind="authorized",
                                               authorized_for=["Rockwell Automation"], email="rfq@northline.example"))
    broker = sc.create_supplier(s, sc.SupplierIn(name=f"Second Life Surplus {tag}", kind="surplus",
                                                 conditions=["surplus", "used"], email="sales@secondlife.example"))
    return p, ln, m, dist, broker


def rfq_in(ln, m, sups, **kw):
    d = dict(line_id=ln.id, machine_id=m.id, title="Spare ControlLogix CPU", supplier_ids=[x.id for x in sups],
             lines=[sc.RfqLineIn(catalog_number=" 1756-l61 / b ", quantity=2, need_by=date(2026, 12, 22),
                                 conditions_allowed=["new", "refurbished", "surplus"],
                                 manufacturer="Rockwell Automation"),
                    sc.RfqLineIn(catalog_number="440R-S12R2", quantity=1, safety_part=True)],
             source="spares", source_ref="1756-L61")
    d.update(kw)
    return sc.RfqIn(**d)


def test_suppliers(a):
    with a() as s:
        _, _, _, dist, broker = setup(s)
        assert dist.kind == "authorized" and dist.authorized_for == ["Rockwell Automation"] and dist.conditions == ["new"]
        assert broker.conditions == ["surplus", "used"]
        with pytest.raises(StoreInvalidInput):
            sc.create_supplier(s, sc.SupplierIn(name=dist.name.upper(), kind="authorized"))   # unique name
        with pytest.raises(StoreInvalidInput):
            sc.create_supplier(s, sc.SupplierIn(name="X", kind="pirate"))
        with pytest.raises(StoreInvalidInput):
            sc.create_supplier(s, sc.SupplierIn(name="X", kind="other", email="not an email"))
        off = sc.update_supplier(s, broker.id, sc.SupplierIn(name=broker.name, kind="surplus", conditions=["used"]),
                                 active=False)
        assert not off.active and off.conditions == ["used"]
        names = [x.name for x in sc.list_suppliers(s, active_only=True)]
        assert dist.name in names and broker.name not in names


def test_rfq_send_quote_decide_on_order(a):
    with a() as s:
        _, ln, m, dist, broker = setup(s)
        r = sc.create_rfq(s, rfq_in(ln, m, [dist, broker]))
        assert (r.status, r.line_name, r.machine_name, r.currency) == ("draft", "Pack line 4", m.name, "USD")
        l1, l2 = sc.list_lines(s, r.id)
        assert l1.catalog_number == "1756-L61/B" and l2.safety_part and l1.conditions_allowed[0] == "new"
        rec = sc.mark_sent(s, r.id, dist.id, channel="email")
        assert rec.sent_at is not None and rec.channel == "email"
        assert sc.get_rfq(s, r.id).status == "sent"
        assert [x.sent_at is None for x in sc.list_recipients(s, r.id)].count(True) == 1
        q1 = sc.add_quote(s, r.id, sc.QuoteIn(rfq_line_id=l1.id, supplier_id=broker.id, condition="surplus",
                                              unit_price=Decimal("850"), currency="usd", lead_time_days=10,
                                              source_text="Surplus 1756-L61/B $850", extraction={"model": "fake"}))
        assert q1.status == "extracted" and q1.confirmed_at is None and q1.currency == "USD"
        assert sc.get_rfq(s, r.id).status == "quoting"
        with pytest.raises(StoreInvalidTransition):     # extracted quotes cannot be chosen
            sc.decide(s, r.id, sc.DecisionIn(rfq_line_id=l1.id, quote_id=q1.id, reason="cheapest",
                                             comparison={}, policy_version="sourcing-1.0"))
        q1 = sc.confirm_quote(s, q1.id, {"condition": "surplus", "unit_price": "840.50", "currency": "USD",
                                         "lead_time_days": 10, "warranty_months": 3, "traceable": False})
        assert q1.status == "confirmed" and q1.unit_price == Decimal("840.5") and q1.confirmed_by is not None
        q2 = sc.add_quote(s, r.id, sc.QuoteIn(rfq_line_id=l2.id, supplier_id=dist.id, status="confirmed",
                                              condition="new", unit_price=Decimal("400"), lead_time_days=3))
        assert q2.confirmed_at is not None
        d1 = sc.decide(s, r.id, sc.DecisionIn(rfq_line_id=l1.id, quote_id=q1.id, reason="Cheapest, in time",
                                              comparison={"cheapest_acceptable": str(q1.id)},
                                              policy_version="sourcing-1.0", expected_on=date(2026, 12, 18),
                                              work_order_ref="WO-4471"))
        assert d1.status == "on_order" and d1.decided_by is not None and d1.work_order_ref == "WO-4471"
        assert sc.get_rfq(s, r.id).status == "quoting"          # line 2 still open
        with pytest.raises(StoreInvalidInput):
            sc.decide(s, r.id, sc.DecisionIn(rfq_line_id=l1.id, quote_id=q1.id, reason="again", comparison={},
                                             policy_version="x"))
        with pytest.raises(StoreInvalidTransition):
            sc.confirm_quote(s, q1.id, {"unit_price": 1})       # chosen quotes are frozen
        sc.decide(s, r.id, sc.DecisionIn(rfq_line_id=l2.id, quote_id=q2.id, reason="Only authorized source",
                                         comparison={}, policy_version="sourcing-1.0"))
        assert sc.get_rfq(s, r.id).status == "decided"
        oo = sc.on_order(s, ["1756-L61", "440R-S12R2", "9999-X"])
        assert {(o.catalog_number, o.quantity) for o in oo} == {("1756-L61/B", 2), ("440R-S12R2", 1)}
        assert next(o for o in oo if o.catalog_number == "1756-L61/B").supplier_name == broker.name
        assert sc.on_order(s, ["1756-L61/B"], line_id=uuid.uuid4()) == []
        assert {o.catalog_number for o in sc.on_order(s, None, line_id=ln.id)} == {"1756-L61/B", "440R-S12R2"}
        assert [o.catalog_number for o in sc.on_order(s, ["1756-L61/A"])] == ["1756-L61/B"]   # any series
        with pytest.raises(StoreInvalidInput):
            sc.on_order(s, None)
        with pytest.raises(StoreInvalidInput):
            sc.set_decision_status(s, d1.id, "cancelled")       # needs a reason
        back = sc.set_decision_status(s, d1.id, "cancelled", reason="Supplier sold it elsewhere")
        assert back.status == "cancelled" and back.status_reason == "Supplier sold it elsewhere"
        assert sc.get_rfq(s, r.id).status == "quoting"
        assert {o.catalog_number for o in sc.on_order(s, ["1756-L61/B", "440R-S12R2"])} == {"440R-S12R2"}
        with pytest.raises(StoreInvalidTransition):
            sc.set_decision_status(s, back.id, "received")
        assert [d.id for d in sc.list_decisions(s, r.id)][0] == d1.id
        assert len(sc.list_quotes(s, r.id)) == 2


def test_list_for_line_and_plant_rollup(a):
    with a() as s:
        p, ln, m, dist, broker = setup(s)
        r1 = sc.create_rfq(s, rfq_in(ln, m, [dist]))
        r2 = sc.create_rfq(s, rfq_in(ln, m, [broker], title="Second"))
        sc.cancel_rfq(s, r2.id)
        with pytest.raises(StoreInvalidTransition):
            sc.cancel_rfq(s, r2.id)
        assert [x.id for x in sc.list_for_line(s, ln.id).items] == [r1.id, r2.id]
        assert [x.id for x in sc.list_for_line(s, ln.id, status="cancelled").items] == [r2.id]
        page = sc.list_for_line(s, ln.id, limit=1)
        assert len(page.items) == 1 and page.next_cursor
        other = lines.create(s, p.id, "Pack line 5")
        roll = {x.line_name: x for x in sc.plant_rollup(s, p.id)}
        assert roll["Pack line 4"].counts["draft"] == 1 and roll["Pack line 4"].counts["cancelled"] == 1
        assert roll["Pack line 5"].counts["draft"] == 0 and roll["Pack line 5"].line_id == other.id
        rec = sc.add_recipient(s, r1.id, broker.id)
        assert rec.sent_at is None and len(sc.list_recipients(s, r1.id)) == 2


def test_validation(a):
    with a() as s:
        p, ln, m, dist, broker = setup(s)
        other_line = lines.create(s, p.id, "Other line")
        with pytest.raises(StoreInvalidInput):
            sc.create_rfq(s, rfq_in(other_line, m, [dist]))              # machine not on that line
        with pytest.raises(StoreInvalidInput):
            sc.create_rfq(s, rfq_in(ln, m, []))
        with pytest.raises(StoreInvalidInput):
            sc.create_rfq(s, rfq_in(ln, m, [dist], lines=[sc.RfqLineIn(catalog_number="X", quantity=0)]))
        with pytest.raises(StoreInvalidInput):
            sc.create_rfq(s, rfq_in(ln, m, [dist], lines=[sc.RfqLineIn(catalog_number="X", quantity=1,
                                                                       conditions_allowed=["stolen"])]))
        with pytest.raises(StoreInvalidInput):
            sc.create_rfq(s, rfq_in(ln, m, [dist], currency="dollars"))
        with pytest.raises(StoreNotFound):
            sc.create_rfq(s, rfq_in(ln, m, [dist], line_id=uuid.uuid4()))
        r = sc.create_rfq(s, rfq_in(ln, m, [dist]))
        l1 = sc.list_lines(s, r.id)[0]
        with pytest.raises(StoreInvalidInput):                           # not a recipient
            sc.add_quote(s, r.id, sc.QuoteIn(rfq_line_id=l1.id, supplier_id=broker.id))
        with pytest.raises(StoreNotFound):
            sc.mark_sent(s, r.id, broker.id)
        with pytest.raises(StoreInvalidInput):
            sc.add_quote(s, r.id, sc.QuoteIn(rfq_line_id=l1.id, supplier_id=dist.id, condition="mint"))
        with pytest.raises(StoreInvalidInput):
            sc.add_quote(s, r.id, sc.QuoteIn(rfq_line_id=l1.id, supplier_id=dist.id, lead_time_days=-1))


def test_rls_hides_other_tenant(a, b):
    with a() as s:
        _, ln, m, dist, _ = setup(s)
        r = sc.create_rfq(s, rfq_in(ln, m, [dist]))
        l1 = sc.list_lines(s, r.id)[0]
        q = sc.add_quote(s, r.id, sc.QuoteIn(rfq_line_id=l1.id, supplier_id=dist.id, status="confirmed",
                                             condition="new", unit_price=Decimal("1")))
        sc.decide(s, r.id, sc.DecisionIn(rfq_line_id=l1.id, quote_id=q.id, reason="ok", comparison={},
                                         policy_version="sourcing-1.0"))
    with b() as s:
        with pytest.raises(StoreNotFound):
            sc.get_rfq(s, r.id)
        with pytest.raises(StoreNotFound):
            sc.get_supplier(s, dist.id)
        with pytest.raises(StoreNotFound):
            sc.list_for_line(s, ln.id)
        assert sc.on_order(s, ["1756-L61/B"]) == []
        assert dist.name not in {x.name for x in sc.list_suppliers(s)}
        for t in ("rfq_line", "rfq_recipient", "quote", "sourcing_decision"):
            assert s.conn.execute(text(f"select count(*) from {t} where rfq_id = :r"), {"r": r.id}).scalar() == 0
        # another tenant's supplier cannot be put on this tenant's RFQ
        p2 = plants.create(s, "B plant")
        ln2 = lines.create(s, p2.id, "B line")
        with pytest.raises(StoreNotFound):
            sc.create_rfq(s, sc.RfqIn(line_id=ln2.id, title="x", supplier_ids=[dist.id],
                                      lines=[sc.RfqLineIn(catalog_number="1756-L61", quantity=1)]))
