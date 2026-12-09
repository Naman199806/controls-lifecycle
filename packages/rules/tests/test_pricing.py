"""rules.pricing (brief 115): plans, quotes, pilot criteria and budget-year start dates. Synthetic inputs only."""
from __future__ import annotations

from datetime import date

import pytest

from rules.pricing import (
    CALCULATOR_VERSION, CRITERIA, PRICE_BOOK, PriceBook, PricingInputError, budget_year_start, build_quote,
    check_criteria, line_price, messaging, pilot_dates, pilot_summary, plan_price, recommend_plan, suggest_met,
    term_end,
)


# ---- price book ---------------------------------------------------------------------------------

def test_price_book_starts_where_the_brief_says_and_is_marked_to_test():
    b = PRICE_BOOK
    assert (b.first_line, b.extra_line, b.plant_cap, b.pilot_days, b.quote_valid_days) == (6000, 3000, 12000, 30, 60)
    assert b.currency == "USD"
    assert "to test with design partners" in b.status_note


def test_price_book_rejects_nonsense():
    with pytest.raises(PricingInputError):
        PriceBook(first_line=-1)
    with pytest.raises(PricingInputError):
        PriceBook(first_line=6000, extra_line=7000)      # an extra line is never dearer than the first
    with pytest.raises(PricingInputError):
        PriceBook(first_line=6000, plant_cap=5000)       # the cap is at least one line
    with pytest.raises(PricingInputError):
        PriceBook(pilot_days=0)


# ---- plan prices ---------------------------------------------------------------------------------

@pytest.mark.parametrize("lines,total", [(1, 6000), (2, 9000), (3, 12000), (4, 15000), (10, 33000)])
def test_line_plan_first_line_then_cheaper_extra_lines(lines, total):
    assert line_price(lines) == total
    p = plan_price("line", lines)
    assert p.amount == total and p.cap_applied is False
    assert [(i.label, i.quantity, i.unit_price, i.amount) for i in p.items][0] == ("First line", 1, 6000, 6000)
    if lines > 1:
        assert p.items[1].quantity == lines - 1 and p.items[1].unit_price == 3000


@pytest.mark.parametrize("lines,total,capped", [(1, 6000, False), (2, 9000, False), (3, 12000, False),
                                                (4, 12000, True), (25, 12000, True)])
def test_plant_plan_is_all_lines_capped(lines, total, capped):
    p = plan_price("plant", lines)
    assert (p.amount, p.cap_applied) == (total, capped)
    if capped:
        assert p.list_amount == line_price(lines) and p.items[-1].amount == 12000 - line_price(lines)


def test_pilot_is_one_line_free():
    p = plan_price("pilot", 1)
    assert p.amount == 0 and p.items[0].label.startswith("Pilot")
    with pytest.raises(PricingInputError):
        plan_price("pilot", 2)


@pytest.mark.parametrize("bad", [0, -1, 201])
def test_line_count_bounds(bad):
    with pytest.raises(PricingInputError):
        plan_price("line", bad)


def test_unknown_plan_kind():
    with pytest.raises(PricingInputError):
        plan_price("enterprise", 1)  # type: ignore[arg-type]


def test_recommend_cheapest_paid_plan():
    assert recommend_plan(1) == "line"
    assert recommend_plan(3) == "line"          # equal to the cap: per line is as cheap and simpler
    assert recommend_plan(4) == "plant"


def test_custom_price_book_is_used_everywhere():
    b = PriceBook(first_line=5000, extra_line=2500, plant_cap=9000)
    assert plan_price("line", 3, book=b).amount == 10000
    assert plan_price("plant", 3, book=b).amount == 9000


# ---- dates ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("today,fy_month,expected", [
    (date(2026, 12, 8), 1, date(2027, 1, 1)),
    (date(2027, 1, 1), 1, date(2028, 1, 1)),     # today is the start: next year's budget is the next one
    (date(2026, 12, 8), 7, date(2027, 7, 1)),
    (date(2026, 6, 30), 7, date(2026, 7, 1)),
    (date(2026, 7, 1), 7, date(2027, 7, 1)),
    (date(2026, 9, 15), 10, date(2026, 10, 1)),
    (date(2028, 2, 29), 3, date(2028, 3, 1)),
])
def test_budget_year_start(today, fy_month, expected):
    assert budget_year_start(today, fy_month) == expected


@pytest.mark.parametrize("bad", [0, 13])
def test_budget_year_month_bounds(bad):
    with pytest.raises(PricingInputError):
        budget_year_start(date(2026, 1, 1), bad)


@pytest.mark.parametrize("start,end", [(date(2027, 1, 1), date(2027, 12, 31)), (date(2027, 7, 1), date(2028, 6, 30)),
                                       (date(2028, 2, 29), date(2029, 2, 28)), (date(2027, 3, 15), date(2028, 3, 14))])
def test_term_end_is_one_year_less_a_day(start, end):
    assert term_end(start) == end


def test_pilot_dates_day_25_results():
    d = pilot_dates(date(2027, 1, 4))
    assert (d.start, d.end, d.results_due) == (date(2027, 1, 4), date(2027, 2, 2), date(2027, 1, 28))
    assert (d.end - d.start).days + 1 == 30


# ---- criteria ------------------------------------------------------------------------------------

def test_criteria_catalogue_has_the_brief_examples():
    keys = {c.key for c in CRITERIA}
    assert {"discontinued_no_spare", "mttr_repeat_faults", "cited_rungs_check_out"} <= keys
    for c in CRITERIA:
        assert c.label(c.default_target)  # every label renders with its default
        assert c.direction in ("at_least", "at_most")


def test_pick_two_or_three_criteria():
    ok = check_criteria([("discontinued_no_spare", 10), ("mttr_repeat_faults", None)])
    assert [(c.key, c.target) for c in ok] == [("discontinued_no_spare", 10), ("mttr_repeat_faults", 20)]
    with pytest.raises(PricingInputError, match="2 to 3"):
        check_criteria([("discontinued_no_spare", 10)])
    with pytest.raises(PricingInputError, match="2 to 3"):
        check_criteria([(k.key, None) for k in CRITERIA][:4])
    with pytest.raises(PricingInputError, match="twice"):
        check_criteria([("discontinued_no_spare", 10), ("discontinued_no_spare", 5)])
    with pytest.raises(PricingInputError, match="unknown"):
        check_criteria([("discontinued_no_spare", 10), ("make_coffee", 1)])
    with pytest.raises(PricingInputError):
        check_criteria([("discontinued_no_spare", -3), ("mttr_repeat_faults", 20)])
    with pytest.raises(PricingInputError):
        check_criteria([("mttr_repeat_faults", 120), ("discontinued_no_spare", 3)])   # percent above 100


@pytest.mark.parametrize("key,target,observed,expected", [
    ("discontinued_no_spare", 10, 14, True),
    ("discontinued_no_spare", 10, 10, True),
    ("discontinued_no_spare", 10, 9, False),
    ("mttr_repeat_faults", 20, 25, True),
    ("cited_rungs_check_out", 100, 98, False),
    ("line_live_hours", 8, 6, True),               # at_most
    ("line_live_hours", 8, 9, False),
    ("discontinued_no_spare", 10, None, None),     # no evidence yet: no suggestion
])
def test_suggest_met_is_a_fixed_comparison(key, target, observed, expected):
    assert suggest_met(key, target, observed) is expected


def test_pilot_summary_counts_only_confirmed():
    s = pilot_summary([
        {"criterion": "discontinued_no_spare", "target": 10, "observed": 14, "met": True, "confirmed": True},
        {"criterion": "mttr_repeat_faults", "target": 20, "observed": 25, "met": None, "confirmed": False},
        {"criterion": "cited_rungs_check_out", "target": 100, "observed": 90, "met": False, "confirmed": True},
    ])
    assert (s.total, s.confirmed, s.met, s.all_confirmed, s.all_met) == (3, 2, 1, False, False)
    assert s.headline == "1 of 3 success criteria met and confirmed; 1 still to confirm."
    done = pilot_summary([{"criterion": "discontinued_no_spare", "target": 10, "observed": 14, "met": True,
                           "confirmed": True},
                          {"criterion": "mttr_repeat_faults", "target": 20, "observed": 25, "met": True,
                           "confirmed": True}])
    assert done.all_met and done.headline == "All 2 success criteria met and confirmed."


# ---- quote ---------------------------------------------------------------------------------------

def test_quote_for_next_budget_year():
    q = build_quote("line", 2, issued_on=date(2026, 12, 8), fiscal_year_start_month=1)
    assert (q.kind, q.lines, q.amount, q.currency) == ("line", 2, 9000, "USD")
    assert (q.start, q.end, q.valid_until) == (date(2027, 1, 1), date(2027, 12, 31), date(2027, 2, 6))
    assert q.calculator_version == CALCULATOR_VERSION
    assert any("first line free for 30 days" in n.lower() for n in q.notes)
    assert any("no payment" in n.lower() for n in q.notes)


def test_quote_explicit_start_and_plant_cap():
    q = build_quote("plant", 6, issued_on=date(2026, 12, 8), start=date(2027, 4, 1))
    assert (q.amount, q.cap_applied, q.start, q.end) == (12000, True, date(2027, 4, 1), date(2028, 3, 31))


def test_quote_rejects_bad_dates_and_pilot():
    with pytest.raises(PricingInputError, match="before"):
        build_quote("line", 1, issued_on=date(2026, 12, 8), start=date(2026, 12, 1))
    with pytest.raises(PricingInputError, match="18 months"):
        build_quote("line", 1, issued_on=date(2026, 12, 8), start=date(2028, 7, 1))
    with pytest.raises(PricingInputError, match="pilot"):
        build_quote("pilot", 1, issued_on=date(2026, 12, 8))


def test_quote_is_deterministic():
    a = build_quote("line", 3, issued_on=date(2026, 12, 8))
    b = build_quote("line", 3, issued_on=date(2026, 12, 8))
    assert a == b and a.model_dump() == b.model_dump()


# ---- messaging -----------------------------------------------------------------------------------

def test_messaging_leads_with_the_free_pilot_and_mentions_the_cmms():
    m = messaging()
    assert m[0] == "First line free for 30 days."
    assert "first line $6,000 a year" in m[1] and "$3,000" in m[1] and "plant pricing after your pilot" in m[1]
    assert "$12,000" not in m[1]                     # brief 116: no public plant cap before a pilot
    assert "CMMS" in m[2]
