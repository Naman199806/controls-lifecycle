"""Fault matching (brief 242): the order of the rules, the panel's limit, and the repeat rule. Pure, no clock."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules.fault_match import (
    MAX_PANEL, REPEAT_DAYS, FixRecord, Occurrence, Subject, match_fixes, normalise_alarm, normalise_code, repeat_faults,
)

T0 = datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc)


def fix(i: int, *, machine="m1", model="PowerFlex 755", code="F004", alarm="", days_ago=10, text="Replaced the fan", **kw) -> FixRecord:
    d = dict(id=f"f{i}", ticket_id=f"t{i}", machine_id=machine, model=model, fault_code=code, alarm_text=alarm,
             cause="Fan seized", fix_text=text, parts=("22-FAN1",), minutes=45, fixed_by="Ana",
             fixed_at=T0 - timedelta(days=days_ago), href=f"/tickets/t{i}")
    d.update(kw)
    return FixRecord(**d)


def test_codes_are_compared_by_letters_and_digits_only():
    assert normalise_code("SRVO-062") == normalise_code("srvo 062") == "SRVO062"
    assert normalise_code("  ") is None and normalise_code(None) is None


def test_alarm_text_is_normalised_and_too_short_text_never_matches():
    assert normalise_alarm("Low  Air-Pressure!!") == normalise_alarm("low air pressure") == "low air pressure"
    assert normalise_alarm("Fault") is None            # one short word says nothing
    assert normalise_alarm("") is None


def test_same_machine_and_code_comes_first_then_same_model_then_alarm_text():
    fixes = [
        fix(1, machine="m9", code="F999", alarm="Fan failure on drive", days_ago=1),        # alarm text only
        fix(2, machine="m2", code="F004", days_ago=5),                                       # same model + code
        fix(3, machine="m1", code="f-004", days_ago=50),                                     # same machine + code
    ]
    got = match_fixes(Subject(machine_id="m1", model="PowerFlex 755", fault_code="F004", alarm_text="fan  failure on drive"), fixes)
    assert [m.fix.id for m in got] == ["f3", "f2", "f1"]
    assert [m.rule for m in got] == ["machine_code", "model_code", "alarm_text"]
    assert "same machine" in got[0].why.lower() and "F004" in got[0].why
    assert "same model" in got[1].why.lower() and "PowerFlex 755" in got[1].why
    assert "alarm text" in got[2].why.lower()


def test_a_fix_gets_only_its_first_matching_rule_and_newest_wins_inside_a_rule():
    fixes = [fix(1, days_ago=30, alarm="fan failure on drive"), fix(2, days_ago=3, alarm="fan failure on drive")]
    got = match_fixes(Subject(machine_id="m1", model="PowerFlex 755", fault_code="F004", alarm_text="Fan failure on drive"), fixes)
    assert [(m.fix.id, m.rule) for m in got] == [("f2", "machine_code"), ("f1", "machine_code")]


def test_at_most_three_and_the_limit_can_only_be_lowered():
    fixes = [fix(i, days_ago=i) for i in range(1, 9)]
    s = Subject(machine_id="m1", model=None, fault_code="F004", alarm_text=None)
    assert MAX_PANEL == 3
    assert len(match_fixes(s, fixes)) == 3
    assert len(match_fixes(s, fixes, limit=1)) == 1
    assert len(match_fixes(s, fixes, limit=50)) == 3


def test_nothing_matches_without_a_code_model_or_alarm_to_go_on():
    fixes = [fix(1, code=None, model=None, alarm="")]
    assert match_fixes(Subject(machine_id="m1", model=None, fault_code=None, alarm_text=None), fixes) == []
    # same machine alone is not a match: it needs the fault code too
    assert match_fixes(Subject(machine_id="m1", model=None, fault_code="F004", alarm_text=None), [fix(1, code="F005")]) == []


def test_the_subjects_own_ticket_and_fixes_with_nothing_written_are_left_out():
    fixes = [fix(1), fix(2, text="", cause=""), fix(3)]
    got = match_fixes(Subject(machine_id="m1", model=None, fault_code="F004", alarm_text=None, ticket_id="t3"), fixes)
    assert [m.fix.id for m in got] == ["f1"]


def test_a_model_match_needs_the_same_model_not_just_any():
    got = match_fixes(Subject(machine_id="m1", model="PowerFlex 525", fault_code="F004", alarm_text=None),
                      [fix(1, machine="m2", model="PowerFlex 755")])
    assert got == []


# ---- the repeat rule ------------------------------------------------------------------------------------------------

def occ(i, *, machine="m1", code="F004", started=0, fixed=None, line="l1", alarm="") -> Occurrence:
    return Occurrence(id=f"o{i}", machine_id=machine, line_id=line, fault_code=code, alarm_text=alarm, label=f"#{1000 + i}",
                      occurred_at=T0 + timedelta(days=started), fixed_at=None if fixed is None else T0 + timedelta(days=fixed),
                      href=f"/tickets/o{i}")


NOW = T0 + timedelta(days=100)


def test_a_fault_that_came_back_within_30_days_of_its_fix_is_a_repeat_and_the_fix_did_not_hold():
    got = repeat_faults([occ(1, started=0, fixed=0.5), occ(2, started=10, fixed=10.5)], now=NOW, lookback_days=365)
    assert len(got) == 1
    r = got[0]
    assert (r.machine_id, r.fault_code, r.times, r.recurrences) == ("m1", "F004", 2, 1)
    assert r.days_between == [9.5]
    assert r.last_fix == "held"      # the second fix has been quiet for far more than 30 days


def test_last_fix_is_watching_inside_the_window_and_unfixed_without_a_fix():
    r = repeat_faults([occ(1, started=70, fixed=70.5), occ(2, started=80, fixed=80.5)], now=NOW, lookback_days=365)[0]
    assert r.last_fix == "watching"
    r = repeat_faults([occ(1, started=70, fixed=70.5), occ(2, started=80)], now=NOW, lookback_days=365)[0]
    assert r.last_fix == "unfixed"


def test_exactly_30_days_counts_and_31_does_not():
    assert REPEAT_DAYS == 30
    assert len(repeat_faults([occ(1, started=0, fixed=0), occ(2, started=30, fixed=30)], now=NOW, lookback_days=365)) == 1
    assert repeat_faults([occ(1, started=0, fixed=0), occ(2, started=31, fixed=31)], now=NOW, lookback_days=365) == []


def test_different_machines_or_codes_are_not_the_same_fault_and_one_occurrence_is_not_a_repeat():
    assert repeat_faults([occ(1, started=0, fixed=0), occ(2, machine="m2", started=5, fixed=5)], now=NOW, lookback_days=365) == []
    assert repeat_faults([occ(1, started=0, fixed=0), occ(2, code="F005", started=5, fixed=5)], now=NOW, lookback_days=365) == []
    assert repeat_faults([occ(1, started=0, fixed=0)], now=NOW, lookback_days=365) == []


def test_codes_compare_normalised_and_alarm_text_groups_when_there_is_no_code():
    assert len(repeat_faults([occ(1, code="F-004", started=0, fixed=0), occ(2, code="f004", started=5, fixed=5)], now=NOW, lookback_days=365)) == 1
    a = [occ(1, code=None, alarm="Low air pressure", started=0, fixed=0), occ(2, code=None, alarm="low  air-pressure", started=5, fixed=5)]
    assert len(repeat_faults(a, now=NOW, lookback_days=365)) == 1


def test_repeats_outside_the_lookback_are_not_listed_and_order_is_stable():
    old = [occ(1, started=-400, fixed=-400), occ(2, started=-395, fixed=-395)]
    assert repeat_faults(old, now=NOW, lookback_days=90) == []
    two = [occ(1, started=60, fixed=60), occ(2, started=65, fixed=65),
           occ(3, machine="m2", code="E1", started=70, fixed=70), occ(4, machine="m2", code="E1", started=71, fixed=71),
           occ(5, machine="m2", code="E1", started=72, fixed=72)]
    out = repeat_faults(two, now=NOW, lookback_days=365)
    assert [r.machine_id for r in out] == ["m2", "m1"]            # most recurrences first
    assert out == repeat_faults(list(reversed(two)), now=NOW, lookback_days=365)     # input order never matters
