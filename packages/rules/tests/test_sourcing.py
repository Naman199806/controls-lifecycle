"""rules.sourcing (brief 98): fixed rules that compare supplier quotes for one RFQ line: cheapest acceptable,
fastest acceptable, and risk flags (no warranty, unknown source for safety parts, grey market, catalog number
mismatch, price far below the others). Deterministic: no LLM, no clock, no I/O. Synthetic data only."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from rules import sourcing as sr

TODAY = date(2026, 12, 8)


def need(**kw):
    d = dict(catalog_number="1756-L61/B", manufacturer="Rockwell Automation", quantity=2, need_by=date(2026, 12, 22),
             conditions_allowed=["new", "refurbished", "surplus"], safety_part=False, currency="USD")
    d.update(kw)
    return sr.Requirement(**d)


def quote(qid="q1", **kw):
    d = dict(id=qid, supplier_id=f"s-{qid}", supplier_name=f"Supplier {qid}", supplier_kind="authorized",
             supplier_authorized_for=["Rockwell Automation"], catalog_number="1756-L61/B", condition="new",
             unit_price=Decimal("1200.00"), currency="USD", quantity_available=2, lead_time_days=5,
             warranty_months=12, traceable=True, valid_until=date(2026, 12, 31), confirmed=True)
    d.update(kw)
    return sr.Quote(**d)


def flags(res, qid):
    return {f.code: f for f in next(r for r in res.quotes if r.quote_id == qid).flags}


def row(res, qid):
    return next(r for r in res.quotes if r.quote_id == qid)


def test_cheapest_and_fastest_acceptable():
    res = sr.compare_quotes(need(), [
        quote("dist", unit_price=Decimal("1400"), lead_time_days=2),
        quote("refurb", supplier_kind="refurbisher", supplier_authorized_for=[], condition="refurbished",
              unit_price=Decimal("900"), lead_time_days=4, warranty_months=24),
        quote("broker", supplier_kind="surplus", supplier_authorized_for=[], condition="surplus",
              unit_price=Decimal("850"), lead_time_days=10, warranty_months=3, traceable=False),
    ], today=TODAY)
    assert res.cheapest_acceptable == "broker"
    assert res.fastest_acceptable == "dist"
    assert row(res, "refurb").total_price == Decimal("1800.00")
    assert row(res, "dist").arrives_on == date(2026, 12, 10) and row(res, "dist").meets_need_by
    assert all(r.acceptable for r in res.quotes)
    # grey market (not authorized, not traceable) is a warning on a non-safety part, with a cited source
    gm = flags(res, "broker")["grey_market"]
    assert gm.severity == "warn" and "AS6081" in gm.source
    assert res.policy_version == sr.POLICY_VERSION and "purchase" in res.notice.lower()


def test_safety_part_from_unknown_source_is_not_acceptable():
    res = sr.compare_quotes(need(safety_part=True, catalog_number="440R-S12R2"), [
        quote("dist", catalog_number="440R-S12R2", unit_price=Decimal("400")),
        quote("broker", catalog_number="440R-S12R2", supplier_kind="surplus", supplier_authorized_for=[],
              condition="surplus", unit_price=Decimal("150"), traceable=None, warranty_months=None),
    ], today=TODAY)
    f = flags(res, "broker")
    assert f["unknown_source_safety"].severity == "block"
    assert f["no_warranty"].severity == "block"           # no warranty on a safety part blocks
    assert "13849" in f["unknown_source_safety"].source
    assert not row(res, "broker").acceptable
    assert res.cheapest_acceptable == "dist" and res.fastest_acceptable == "dist"


def test_safety_part_refurbished_with_traceability_and_warranty_is_acceptable():
    res = sr.compare_quotes(need(safety_part=True), [
        quote("refurb", supplier_kind="refurbisher", supplier_authorized_for=[], condition="refurbished",
              traceable=True, warranty_months=12)], today=TODAY)
    assert row(res, "refurb").acceptable
    assert "unknown_source_safety" not in flags(res, "refurb")


def test_authorized_only_for_listed_brands():
    # an authorized Siemens distributor selling Rockwell parts is not authorized for this part
    res = sr.compare_quotes(need(), [quote("x", supplier_authorized_for=["Siemens"], traceable=None)], today=TODAY)
    assert "grey_market" in flags(res, "x")
    assert sr.is_authorized("authorized", [], "Rockwell Automation")   # empty list = every brand
    assert not sr.is_authorized("surplus", [], "Rockwell Automation")


def test_no_warranty_warns_on_normal_part():
    res = sr.compare_quotes(need(), [quote("a", warranty_months=0)], today=TODAY)
    assert flags(res, "a")["no_warranty"].severity == "warn" and row(res, "a").acceptable


def test_catalog_mismatch_blocks_and_series_difference_warns():
    res = sr.compare_quotes(need(), [quote("other", catalog_number="1756-L62"),
                                     quote("series", catalog_number="1756-L61 Series A")], today=TODAY)
    assert flags(res, "other")["catalog_mismatch"].severity == "block" and not row(res, "other").acceptable
    s = flags(res, "series")["series_differs"]
    assert s.severity == "warn" and "rule verdict" in s.message.lower()


def test_condition_not_allowed_blocks():
    res = sr.compare_quotes(need(conditions_allowed=["new"]), [quote("r", condition="refurbished")], today=TODAY)
    assert flags(res, "r")["condition_not_allowed"].severity == "block"
    assert res.cheapest_acceptable is None and res.fastest_acceptable is None


def test_unconfirmed_and_unpriced_quotes_are_not_compared():
    res = sr.compare_quotes(need(), [quote("u", confirmed=False), quote("p", unit_price=None)], today=TODAY)
    assert flags(res, "u")["not_confirmed"].severity == "block"
    assert flags(res, "p")["no_price"].severity == "block"
    assert res.cheapest_acceptable is None


def test_late_short_expired_and_unknown_lead_time():
    res = sr.compare_quotes(need(), [
        quote("late", lead_time_days=30),
        quote("short", quantity_available=1),
        quote("old", valid_until=date(2026, 12, 1)),
        quote("unk", lead_time_days=None),
    ], today=TODAY)
    assert flags(res, "late")["late"].severity == "warn" and not row(res, "late").meets_need_by
    assert flags(res, "short")["short_quantity"].severity == "warn"
    assert flags(res, "old")["expired"].severity == "warn"
    assert "lead_time_unknown" in flags(res, "unk") and row(res, "unk").arrives_on is None
    # fastest considers only known lead times
    assert res.fastest_acceptable in {"short", "old"}


def test_picks_prefer_quotes_that_meet_need_by():
    res = sr.compare_quotes(need(), [quote("cheap_late", unit_price=Decimal("500"), lead_time_days=40),
                                     quote("ontime", unit_price=Decimal("700"), lead_time_days=5)], today=TODAY)
    assert res.cheapest_acceptable == "ontime"
    assert not any("need-by" in n for n in res.notes)
    res2 = sr.compare_quotes(need(), [quote("a", unit_price=Decimal("500"), lead_time_days=40),
                                      quote("b", unit_price=Decimal("700"), lead_time_days=50)], today=TODAY)
    assert res2.cheapest_acceptable == "a"
    assert any("need-by" in n for n in res2.notes)


def test_other_currency_is_flagged_and_not_picked():
    res = sr.compare_quotes(need(), [quote("eur", currency="EUR", unit_price=Decimal("100")),
                                     quote("usd", unit_price=Decimal("1000"))], today=TODAY)
    assert flags(res, "eur")["currency_differs"].severity == "warn"
    assert res.cheapest_acceptable == "usd"


def test_price_far_below_the_others_is_a_counterfeit_flag():
    res = sr.compare_quotes(need(), [quote("a", unit_price=Decimal("1200")), quote("b", unit_price=Decimal("1300")),
                                     quote("c", unit_price=Decimal("1250")),
                                     quote("cheap", unit_price=Decimal("300"))], today=TODAY)
    f = flags(res, "cheap")["price_far_below"]
    assert f.severity == "warn" and "AS6081" in f.source
    assert "price_far_below" not in flags(res, "a")


def test_decide_refuses_a_blocked_quote():
    res = sr.compare_quotes(need(conditions_allowed=["new"]), [quote("r", condition="refurbished"),
                                                              quote("n")], today=TODAY)
    with pytest.raises(sr.SourcingInputError) as e:
        sr.check_decision(res, "r")
    assert "condition" in e.value.message.lower()
    assert sr.check_decision(res, "n").quote_id == "n"
    with pytest.raises(sr.SourcingInputError):
        sr.check_decision(res, "missing")


def test_input_validation():
    with pytest.raises(ValidationError):
        need(quantity=0)
    with pytest.raises(ValidationError):
        quote(condition="stolen")
    with pytest.raises(ValidationError):
        quote(unit_price=Decimal("-1"))
    with pytest.raises(ValidationError):
        need(conditions_allowed=[])


def test_policy_is_listed_with_sources():
    p = sr.policy()
    assert p.conditions == list(sr.CONDITIONS) and p.supplier_kinds == list(sr.SUPPLIER_KINDS)
    assert {r.code for r in p.rules} >= {"grey_market", "unknown_source_safety", "no_warranty", "catalog_mismatch"}
    assert all(r.source for r in p.rules)
