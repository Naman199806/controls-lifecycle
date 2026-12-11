"""Improvement plan (brief 165): notes -> problems -> ranked plan -> scored against the after log, traps caught.

Synthetic stop logs only (Greek-style notes like the public brick-plant files, invented values). Numbers are chosen
so a person can check them by hand: 20 working days before, 10 after.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

import pytest

from rules import improvement_plan as ip

T0 = datetime(2025, 10, 1, 8, 0)
A0 = datetime(2026, 2, 2, 8, 0)
BRICKS, SLIP, WIRE, BENT = ("ΣΠΑΣΜΕΝΑ ΤΟΥΒΛΑ", "ΠΑΤΙΝΑΡΕΙ Ο ΜΕΤΑΦ. ΕΞΟΔΟΥ ΣΤΗ ΓΡΑΜΜΗ 5-6", "WIRE FAILURE",
                            "ΣΤΡΑΒΟ ΤΕΛΑΡΟ")


def stop(ref, where, name, day, minutes, note="", *, t0=T0, planned=False, hour=0):
    return ip.LogStop(ref=ref, location=where, stop=name, start=t0 + timedelta(days=day, hours=hour),
                      minutes=minutes, note=note, planned=planned)


def before_log():
    out = []
    for d in range(10):                                   # broken bricks, every day for 10 days, 10 min
        out.append(stop(f"b{d}", "HACKING STATION", "MANUAL BRICK HANDLING", d, 10, BRICKS))
    for d in range(6):                                    # dryer exit transfer car slipping, 5 min
        out.append(stop(f"s{d}", "DRYER", "AUTOMATION FAILURE", 2 * d, 5, SLIP, hour=1))
    for d in range(5):                                    # cutter wire, logged as a mechanical failure, 6 min
        out.append(stop(f"w{d}", "CUTTER", "MECHANICAL FAILURE", 3 * d, 6, WIRE, hour=2))
    for d in range(4):                                    # bent racks at the elevator, 5 min
        out.append(stop(f"r{d}", "HYDRAULIC ELEVATOR (UNLOADING)", "RACKS", 4 * d, 5, BENT, hour=3))
    out.append(stop("p0", "SILO", "AUTOMATION FAILURE", 5, 40, "ΔΕΝ ΕΚΚΙΝΟΥΣΑΝ ΤΑ ΕΜΒΟΛΑ", hour=4))  # once
    out.append(stop("c0", "EXTRUDER PRESS", "CLEANING", 1, 60, "-", planned=True, hour=5))
    return out


def after_log():
    out = []
    for d in range(3):                                    # operators stopped writing the note
        out.append(stop(f"B{d}", "HACKING STATION", "MANUAL BRICK HANDLING", d, 10, "-", t0=A0))
    for d in range(3):                                    # the wire problem has its own stop name now
        out.append(stop(f"W{d}", "CUTTER", "WIRE FAILURE", 2 * d, 6, "", t0=A0, hour=1))
    for d in range(4):                                    # bent racks, under a new name, note kept
        out.append(stop(f"R{d}", "HYDRAULIC ELEVATOR (UNLOADING)", "OTHER FAILURE", 2 * d, 5, BENT, t0=A0, hour=2))
    return out


@pytest.fixture
def plan():
    return ip.build_plan(before_log(), working_days=20)


# ---- notes -> words ------------------------------------------------------------------------------------------

def test_note_words_fold_accents_case_inflection_doubles_and_product_codes():
    assert ip.note_words("ΣΠΑΣΜΕΝΑ ΤΟΥΒΛΑ (9ΚΚ30)") == ip.note_words("σπασμένο τούβλο") == ("spasm", "toyvl")
    assert ip.note_words("ΤΕΛΛΑΡΟ") == ip.note_words("ΤΕΛΑΡΟ") == ip.note_words("τελάρου") == ("telar",)
    assert ip.note_words("ΣΤΡΑΒΟ ΤΕΛΑΡΟ") == ip.note_words("ΣΤΡΑΒΩΜΕΝΟ ΤΕΛΑΡΟ")
    assert ip.note_words(SLIP) == ("patin", "metaf", "exod", "gram", "5", "6")     # line numbers kept
    assert ip.note_words("ΔΕΝ ΞΕΚΙΝΟΥΣΑΝ ΤΑ ΕΜΒΟΛΑ") == ip.note_words("ΔΕΝ ΕΚΚΙΝΟΥΣΑΝ ΤΑ ΕΜΒΟΛΑ")
    assert ip.note_words("WIRE FAILURE") == ("wir", "failu")
    assert ip.note_words("") == ip.note_words("-") == ()


def test_a_stop_without_a_note_is_described_by_its_stop_name():
    s = stop("x", "CUTTER", "WIRE ROLL REPLACEMENT", 0, 3, "-")
    assert not s.has_note and ip.describe(s) == ("stop_name", ("wir", "rol", "repla"))


# ---- the plan --------------------------------------------------------------------------------------------------

def test_plan_groups_notes_per_location_and_ranks_by_recoverable_minutes(plan):
    keys = [p.key for p in plan.items]
    assert keys == ["HACKING STATION · spasm toyvl", "DRYER · patin metaf exod gram", "CUTTER · wir failu",
                    "HYDRAULIC ELEVATOR (UNLOADING) · strav telar"]
    bricks, slip, wire, bent = plan.items
    assert (bricks.stops, bricks.minutes, bricks.minutes_per_day) == (10, 100.0, 5.0)
    assert bricks.repeat_stops == 9 and bricks.recoverable_per_day == 4.5          # 9 repeats x 10 min / 20 days
    assert (slip.minutes_per_day, slip.recoverable_per_day) == (1.5, 1.25)
    assert (wire.minutes_per_day, wire.recoverable_per_day) == (1.5, 1.2)
    assert (bent.minutes_per_day, bent.recoverable_per_day) == (1.0, 0.75)
    assert plan.problems_found == 4                                                # the silo's one stop is not one
    assert bricks.notes == ((BRICKS, 10),) and bricks.main_category == "MANUAL BRICK HANDLING"
    assert bricks.evidence == tuple(f"b{d}" for d in range(10)) and bricks.first == "2025-10-01"
    assert all(p.basis == "note" for p in plan.items)
    assert "repeat" in plan.rules["recoverable"] and "14 days" in plan.rules["recoverable"]


def test_plan_carries_the_other_engines_view(plan):
    assert plan.items[0].pareto_rank == 1                                          # rules.kpi.pareto (machine, reason)
    assert plan.top_losses[0]["location"] == "HACKING STATION" and plan.top_losses[0]["minutes_per_day"] == 5.0
    assert plan.items[0].suggestion == "Open a problem report: MANUAL BRICK HANDLING on HACKING STATION"
    assert any(c["title"].endswith("on HACKING STATION") for c in plan.suggestions)


def test_planned_stops_never_count(plan):
    assert all("EXTRUDER PRESS" not in g.location for g in plan.groups)


def test_same_stops_in_any_order_give_the_same_plan(plan):
    shuffled = before_log()
    random.Random(7).shuffle(shuffled)
    assert ip.build_plan(shuffled, working_days=20) == plan


def test_bad_inputs_are_refused():
    with pytest.raises(ValueError):
        ip.build_plan(before_log(), working_days=0)
    with pytest.raises(ValueError):
        ip.build_plan([*before_log(), before_log()[0]], working_days=20)


# ---- traps -----------------------------------------------------------------------------------------------------

def test_traps_find_the_relabel_and_the_notes_operators_stopped_writing(plan):
    t = ip.traps(before_log(), after_log(), groups=plan.groups)
    assert [(x.location, x.stop) for x in t.thinned] == [("HACKING STATION", "MANUAL BRICK HANDLING")]
    assert t.thinned[0].before_note_rate == 1.0 and t.thinned[0].after_note_rate == 0.0
    (r,) = t.relabels                                     # OTHER FAILURE is new too, but its words say nothing
    assert (r.location, r.after_stop, r.after_stops, r.before_problems) == (
        "CUTTER", "WIRE FAILURE", 3, ("CUTTER · wir failu",))
    assert r.before_logged_as == (("MECHANICAL FAILURE", 5),) and r.before_minutes == 30.0


# ---- scoring -----------------------------------------------------------------------------------------------------

def test_score_against_the_after_log(plan):
    s = {x.key: x for x in ip.score(plan, before_log(), after_log(), after_days=10)}
    bricks = s["HACKING STATION · spasm toyvl"]
    assert bricks.measured_by == "stop category" and "100% of stops to 0%" in bricks.why
    assert (bricks.before_per_day, bricks.after_per_day, bricks.estimate_per_day) == (5.0, 3.0, 4.5)
    assert bricks.verdict == "overestimated" and bricks.naive_after_per_day == 0.0   # silent notes != fixed

    slip = s["DRYER · patin metaf exod gram"]
    assert (slip.measured_by, slip.before_per_day, slip.after_per_day, slip.verdict) == ("notes", 1.5, 0.0, "close")

    wire = s["CUTTER · wir failu"]
    assert wire.relabelled_after_stops == 3 and wire.after_per_day == 1.8 and wire.verdict == "still open"
    assert wire.naive_after_per_day == 0.0                                           # relabel != fixed
    assert wire.after_evidence == ("W0", "W1", "W2")

    bent = s["HYDRAULIC ELEVATOR (UNLOADING) · strav telar"]
    assert (bent.after_stops, bent.after_per_day, bent.verdict) == (4, 2.0, "still open")


@pytest.mark.parametrize("before,after,estimate,expected", [
    (5.0, 4.5, 4.0, "still open"),         # dropped 10%: under 20%
    (5.0, 6.0, 4.0, "still open"),         # got worse
    (5.0, 1.0, 4.2, "close"),              # 4.0 vs 4.2
    (5.0, 3.0, 4.5, "overestimated"),
    (5.0, 0.0, 2.0, "underestimated"),
    (1.0, 0.0, 0.6, "close"),              # within the 0.5 min/day floor
    (0.0, 0.0, 0.0, "still open"),
])
def test_verdict_rule(before, after, estimate, expected):
    assert ip.verdict(before, after, estimate) == expected


def test_items_sharing_a_thinned_category_are_compared_together():
    before = before_log() + [stop(f"h{d}", "HACKING STATION", "MANUAL BRICK HANDLING", d, 2, "", hour=6)
                             for d in range(2)]       # two silent stops in the same category before
    plan = ip.build_plan(before, working_days=20)
    s = {x.key: x for x in ip.score(plan, before, after_log(), after_days=10)}
    silent = s["HACKING STATION · manua brick handl"]
    assert silent.measured_by == "stop category"
    assert silent.compared_with == ("HACKING STATION · spasm toyvl",)
    assert silent.before_per_day == s["HACKING STATION · spasm toyvl"].before_per_day == 5.2
