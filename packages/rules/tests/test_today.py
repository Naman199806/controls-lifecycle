"""Today list ranking, line health state and loss dollars for the line owner cockpit (brief 123). Synthetic data."""
from __future__ import annotations

import random
from datetime import date

import pytest

from rules import today
from rules.today import Candidate

D = date(2026, 12, 8)


def c(kind, ref, **kw):
    return Candidate(kind=kind, ref=ref, title=kw.pop("title", f"{kind} {ref}"), href=kw.pop("href", f"/x/{ref}"), **kw)


def test_order_follows_the_fixed_kind_weights():
    got = today.rank_today([
        c("meeting_action", "m1", due_on=D),
        c("pm_due", "p1", due_on=D),
        c("obsolete_no_spare", "o1", status="discontinued", criticality=3),
        c("review_waiting", "r1", waiting_days=1),
        c("incident", "i1", severity=2),
        c("milestone_due", "ms1", due_on=D),
    ], as_of=D)
    assert [i.kind for i in got.items] == ["incident", "review_waiting", "obsolete_no_spare", "pm_due",
                                           "milestone_due", "meeting_action"]
    assert [i.rank for i in got.items] == [1, 2, 3, 4, 5, 6]
    assert got.total == 6 and got.hidden == 0


def test_every_item_says_why_and_cites_its_rule():
    got = today.rank_today([
        c("incident", "i1", severity=1, machine="Filler", since_days=2),
        c("review_waiting", "r1", safety=True, waiting_days=3),
        c("obsolete_no_spare", "o1", status="end_of_life", machine="Capper", criticality=5),
        c("pm_due", "p1", due_on=date(2026, 12, 1), machine="Labeler"),
        c("milestone_due", "ms1", due_on=D),
        c("meeting_action", "a1", due_on=date(2026, 12, 9), owner="Dana"),
    ], as_of=D)
    why = {i.kind: i.why for i in got.items}
    assert "severity 1" in why["incident"] and "2 days" in why["incident"]
    assert "safety" in why["review_waiting"].lower() and "3 days" in why["review_waiting"]
    assert "end-of-life" in why["obsolete_no_spare"] and "no spare" in why["obsolete_no_spare"]
    assert "7 days overdue" in why["pm_due"]
    assert "due today" in why["milestone_due"]
    assert "due tomorrow" in why["meeting_action"] and "Dana" in why["meeting_action"]
    assert all(i.why and i.rule for i in got.items)


def test_severity_safety_and_overdue_move_items_up_within_a_kind():
    got = today.rank_today([
        c("incident", "low", severity=3), c("incident", "high", severity=1), c("incident", "mid", severity=2),
        c("pm_due", "late", due_on=date(2026, 11, 20)), c("pm_due", "ontime", due_on=D),
        c("review_waiting", "plain", waiting_days=1), c("review_waiting", "safety", safety=True, waiting_days=1),
    ], as_of=D)
    refs = [i.ref for i in got.items]
    assert refs.index("high") < refs.index("mid") < refs.index("low")
    assert refs.index("late") < refs.index("ontime")
    assert refs.index("safety") < refs.index("plain")


def test_max_seven_and_hidden_count():
    items = [c("incident", f"i{n}", severity=2) for n in range(10)]
    got = today.rank_today(items, as_of=D)
    assert len(got.items) == 7 == today.MAX_ITEMS
    assert got.total == 10 and got.hidden == 3
    assert today.rank_today(items, as_of=D, limit=3).items[-1].rank == 3
    with pytest.raises(ValueError):
        today.rank_today(items, as_of=D, limit=8)


def test_ties_break_by_kind_then_due_then_ref_and_input_order_never_matters():
    items = [c("pm_due", "b", due_on=D), c("pm_due", "a", due_on=D), c("pm_due", "c", due_on=D),
             c("incident", "z", severity=2), c("incident", "y", severity=2)]
    want = [i.ref for i in today.rank_today(items, as_of=D).items]
    assert want == ["y", "z", "a", "b", "c"]
    for seed in range(5):
        shuffled = items[:]
        random.Random(seed).shuffle(shuffled)
        assert [i.ref for i in today.rank_today(shuffled, as_of=D).items] == want


def test_missing_data_is_tolerated_and_said():
    got = today.rank_today([
        c("pm_due", "p1"),                       # no due date
        c("incident", "i1"),                     # no severity, no age
        c("obsolete_no_spare", "o1"),            # no status, no criticality
        c("review_waiting", "r1"),               # no wait time
        c("meeting_action", "a1"),               # no due, no owner
    ], as_of=D)
    assert len(got.items) == 5
    by = {i.kind: i.why for i in got.items}
    assert "no due date" in by["pm_due"]
    assert "open incident" in by["incident"].lower()
    assert "no spare" in by["obsolete_no_spare"]
    assert "waiting for your review" in by["review_waiting"]
    assert "no due date" in by["meeting_action"]


def test_duplicates_and_unknown_kinds():
    got = today.rank_today([c("incident", "i1", severity=2), c("incident", "i1", severity=1)], as_of=D)
    assert len(got.items) == 1 and got.total == 1
    with pytest.raises(ValueError, match="kind"):
        today.rank_today([c("horoscope", "x")], as_of=D)
    assert today.rank_today([], as_of=D).items == ()


def test_scores_are_integers_and_descend():
    got = today.rank_today([c("incident", "i", severity=1), c("pm_due", "p", due_on=D), c("meeting_action", "m")], as_of=D)
    scores = [i.score for i in got.items]
    assert all(isinstance(s, int) for s in scores) and scores == sorted(scores, reverse=True)


# ---- health state ----------------------------------------------------------------------------

@pytest.mark.parametrize("oee,target,want", [
    (0.90, 0.85, "green"), (0.85, 0.85, "green"), (0.80, 0.85, "amber"), (0.75, 0.85, "amber"),
    (0.7499, 0.85, "red"), (0.30, 0.85, "red"), (None, 0.85, "unknown"), (0.80, 0.80, "green"),
])
def test_health_state_thresholds(oee, target, want):
    assert today.health_state(oee, target).state == want


def test_health_state_defaults_and_says_the_rule():
    h = today.health_state(0.78, None)
    assert h.state == "amber" and h.target == today.DEFAULT_TARGET
    assert "10 points" in h.rule and "target" in h.rule
    assert today.health_state(None, 0.85).label == "No OEE data"


# ---- money -------------------------------------------------------------------------------------

def test_loss_dollars_and_loss_rows():
    assert today.loss_dollars(90, 25000) == 37500
    assert today.loss_dollars(0, 25000) == 0
    assert today.loss_dollars(10, 0) == 0
    rows = today.top_losses([
        {"key": "a", "label": "Jam", "minutes": 30.0}, {"key": "b", "label": "Starved", "minutes": 120.0},
        {"key": "c", "label": "Fault", "minutes": 120.0}, {"key": "d", "label": "Other", "minutes": 5.0},
    ], cost_per_hour=12000)
    assert [r["key"] for r in rows] == ["b", "c", "a"]           # top 3, ties by key
    assert rows[0]["dollars"] == 24000 and rows[2]["dollars"] == 6000


# ---- digest ------------------------------------------------------------------------------------

def test_digest_is_short_links_back_and_has_no_ai_text():
    got = today.rank_today([c("incident", "i1", severity=1, title="Filler stopped"),
                            c("pm_due", "p1", due_on=D, title="Grease capper")], as_of=D)
    d = today.digest(line="Filler line 1", as_of=D, oee=0.78, target=0.85, items=got,
                     losses=[{"label": "Jam", "minutes": 90.0, "dollars": 37500}],
                     link="https://app.example/lines/abc")
    assert d.subject == "Filler line 1: OEE 78.0%, amber. 2 things to do today"
    assert "1. Filler stopped" in d.text and "2. Grease capper" in d.text
    assert "$37,500" in d.text and d.text.rstrip().endswith("https://app.example/lines/abc")
    assert len(d.text.splitlines()) <= 20
    empty = today.digest(line="L", as_of=D, oee=None, target=None, items=today.rank_today([], as_of=D),
                         losses=[], link="https://x")
    assert "Nothing needs you today" in empty.text and "OEE" in empty.subject
