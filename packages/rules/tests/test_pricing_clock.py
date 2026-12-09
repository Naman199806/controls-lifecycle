"""rules.pricing (brief 116): the pilot clock starts only when IT approves (or the plant says no review is needed),
the day-25 report date, the budget year after the pilot, and plant pricing shown only after a pilot."""
from __future__ import annotations

from datetime import date

import pytest

from rules.pricing import (
    PILOT_STAGES, PRICE_BOOK, PriceBook, PricingInputError, build_quote, messaging, pilot_clock, price_list,
)

APPROVED = date(2027, 1, 4)


def clock(today, *, plan_status="active", review="approved", start=APPROVED, fy=1, book=PRICE_BOOK):
    return pilot_clock(plan_status=plan_status, review_status=review, clock_start=start, today=today,
                       fiscal_year_start_month=fy, book=book)


# ---- no clock until approved ---------------------------------------------------------------------

@pytest.mark.parametrize("review,stage", [(None, "proposed"), ("not_started", "proposed"), ("pack_sent", "it_review"),
                                          ("questions", "it_review"), ("declined", "it_review")])
def test_no_clock_until_it_approves(review, stage):
    c = clock(date(2027, 3, 1), plan_status="proposed", review=review, start=None)
    assert c.stage == stage and not c.clock_started
    assert (c.start, c.end, c.results_due, c.day, c.days_left) == (None, None, None, None, None)
    assert "starts when" in c.message.lower() or "declined" in c.message.lower()


def test_approved_review_without_a_start_date_is_refused():
    with pytest.raises(PricingInputError, match="start"):
        clock(date(2027, 1, 4), review="approved", start=None)


def test_a_clock_start_needs_an_approved_review_or_a_pre_review_pilot():
    with pytest.raises(PricingInputError, match="approved"):
        clock(date(2027, 1, 4), review="pack_sent", start=APPROVED)
    # a pilot started before IT reviews existed (no review row) keeps its own dates
    assert clock(date(2027, 1, 4), review=None, start=APPROVED).stage == "active"


# ---- the clock once approved ---------------------------------------------------------------------

def test_day_one_is_the_approval_day_and_the_report_is_due_on_day_25():
    c = clock(APPROVED)
    assert c.stage == "active" and c.clock_started
    assert (c.start, c.end, c.results_due) == (date(2027, 1, 4), date(2027, 2, 2), date(2027, 1, 28))
    assert (c.day, c.days_left) == (1, 30)
    assert "30 days left" in c.message


@pytest.mark.parametrize("today,stage,day,left", [
    (date(2027, 1, 27), "active", 24, 7),
    (date(2027, 1, 28), "results", 25, 6),       # day 25: the results report is due
    (date(2027, 2, 2), "results", 30, 1),        # the last day
    (date(2027, 2, 3), "decision", None, 0),     # the pilot is over: decide
])
def test_stages_follow_the_calendar(today, stage, day, left):
    c = clock(today)
    assert (c.stage, c.day, c.days_left) == (stage, day, left)


def test_an_ended_plan_is_at_the_decision_and_a_cancelled_one_has_no_clock():
    assert clock(date(2027, 1, 10), plan_status="ended").stage == "decision"
    c = clock(date(2027, 1, 10), plan_status="cancelled")
    assert c.stage == "cancelled" and c.days_left is None


def test_budget_year_start_is_the_first_budget_year_after_the_pilot_ends():
    assert clock(APPROVED, fy=1).budget_year_start == date(2028, 1, 1)
    assert clock(APPROVED, fy=4).budget_year_start == date(2027, 4, 1)
    late = clock(date(2027, 3, 20), start=date(2027, 3, 20), fy=4)   # ends 18 Apr: April has started
    assert late.end == date(2027, 4, 18) and late.budget_year_start == date(2028, 4, 1)
    assert clock(date(2027, 3, 1), plan_status="proposed", review="pack_sent", start=None).budget_year_start is None


def test_clock_follows_the_price_book():
    short = PriceBook(pilot_days=14, pilot_results_day=10)
    c = clock(APPROVED, book=short)
    assert (c.end, c.results_due, c.days_left) == (date(2027, 1, 17), date(2027, 1, 13), 14)


def test_stages_are_the_brief_s_order():
    assert PILOT_STAGES[:5] == ("proposed", "it_review", "active", "results", "decision")


def test_clock_is_deterministic():
    assert clock(date(2027, 1, 20)) == clock(date(2027, 1, 20))


# ---- plant pricing after the pilot ---------------------------------------------------------------

def test_messaging_has_no_plant_cap_before_a_pilot():
    m = messaging()
    assert m[0] == "First line free for 30 days."
    assert "first line $6,000 a year, each extra line $3,000" in m[1].lower()
    assert "plant pricing after your pilot" in m[1].lower()
    assert "$12,000" not in " ".join(m) and "cap" not in " ".join(m).lower()
    assert "CMMS" in m[2]


def test_public_cap_is_a_config_value():
    m = messaging(book=PriceBook(plant_cap_public=True))
    assert "$12,000" in m[1]


def test_price_list_hides_the_plant_plan_until_the_pilot_is_over():
    before = price_list(5, pilot_over=False)
    assert [p.kind for p in before] == ["pilot", "line"]
    after = price_list(5, pilot_over=True)
    assert [(p.kind, p.amount) for p in after] == [("pilot", 0), ("line", 18000), ("plant", 12000)]
    assert [p.kind for p in price_list(5, pilot_over=False, book=PriceBook(plant_cap_public=True))][-1] == "plant"


def test_plant_quote_shows_what_the_plant_would_pay_per_line():
    q = build_quote("plant", 6, issued_on=date(2027, 2, 3))
    assert (q.amount, q.per_line_amount, q.plant_amount) == (12000, 21000, 12000)
    assert any("per line, these 6 lines would be $21,000 a year" in n.lower() for n in q.notes)


def test_line_quote_offers_the_plant_plan_when_it_is_cheaper():
    q = build_quote("line", 5, issued_on=date(2027, 2, 3))
    assert (q.amount, q.per_line_amount, q.plant_amount) == (18000, 18000, 12000)
    assert any("a plant plan for these 5 lines would be $12,000 a year" in n.lower() for n in q.notes)
    small = build_quote("line", 2, issued_on=date(2027, 2, 3))
    assert not any("plant plan" in n.lower() for n in small.notes)


def test_plant_cap_in_quotes_is_a_config_value():
    q = build_quote("plant", 6, issued_on=date(2027, 2, 3), book=PriceBook(plant_cap=15000))
    assert (q.amount, q.plant_amount) == (15000, 15000)
