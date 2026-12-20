"""Pilot scorecard and sign-off (brief 278). Synthetic data only."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules.impact import ImpactStop
from rules.pilot_scorecard import (
    BaselineLock, LineInput, OtherDownDay, SignOffError, SignOff, approved_snapshots, build_scorecard, complete_weeks,
    confidence, record, score_line, verify_audit,
)

GO_LIVE = date(2027, 2, 1)           # a Monday
UTC = timezone.utc


def at(d: date, h: int = 8) -> datetime:
    return datetime(d.year, d.month, d.day, h, tzinfo=UTC)


def lock(**kw) -> BaselineLock:
    base = dict(start=date(2027, 1, 4), end=date(2027, 1, 31), locked_at=at(date(2027, 1, 31)), locked_by="Pat Example")
    base.update(kw)
    return BaselineLock(**base)


def stops(first: date, n: int, minutes: float, every_days: float = 2.0) -> list[ImpactStop]:
    out = []
    for i in range(n):
        s = at(first) + timedelta(days=i * every_days)
        out.append(ImpactStop(start=s, end=s + timedelta(minutes=minutes), machine="M1", fault_code=f"F{i % 3}", ref=f"s{i}"))
    return out


def line(**kw) -> LineInput:
    # baseline: 14 stops x 30 min over 28 days = 420 min = 105 min per week. Pilot: 3 stops x 20 min per week.
    base_stops = stops(date(2027, 1, 4), 14, 30)
    pilot_stops = [s for w in range(6) for s in stops(GO_LIVE + timedelta(days=7 * w), 3, 20, 2)]
    base = dict(line_id="L1", name="Line 1", stops=base_stops + pilot_stops)
    base.update(kw)
    return LineInput(**base)


AS_OF = GO_LIVE + timedelta(days=7 * 6 - 1)     # six complete weeks


def test_weekly_recovered_minutes_arithmetic():
    c = score_line(line(), lock(), GO_LIVE, AS_OF)
    assert c.status == "ok"
    assert c.baseline_weekly_minutes == 105.0
    assert [w.minutes for w in c.weeks] == [60.0] * 6
    assert [w.recovered_minutes for w in c.weeks] == [45.0] * 6
    assert c.recovered_minutes == 270.0 and c.clean_weeks == 6 and c.flagged_weeks == 0
    assert any("105" in e for e in c.explanation)


def test_only_complete_weeks_are_scored():
    assert complete_weeks(GO_LIVE, GO_LIVE + timedelta(days=5)) == 0
    assert complete_weeks(GO_LIVE, GO_LIVE + timedelta(days=6)) == 1
    c = score_line(line(), lock(), GO_LIVE, GO_LIVE + timedelta(days=6))
    assert c.status == "too_few_clean_weeks" and len(c.weeks) == 1 and c.recovered_minutes is None


def test_no_week_yet_says_so():
    c = score_line(line(), lock(), GO_LIVE, GO_LIVE + timedelta(days=2))
    assert c.status == "no_complete_week" and c.confidence == "none"


def test_baseline_locked_after_go_live_gives_no_comparison():
    c = score_line(line(), lock(locked_at=at(GO_LIVE + timedelta(days=3))), GO_LIVE, AS_OF)
    assert c.status == "baseline_not_locked" and c.recovered_minutes is None and c.confidence == "none"
    assert "before go-live" in c.message


def test_baseline_reaching_into_pilot_is_refused():
    c = score_line(line(), lock(end=GO_LIVE), GO_LIVE, AS_OF)
    assert c.status == "baseline_not_locked"


def test_short_baseline_and_too_few_stops():
    assert score_line(line(), lock(start=date(2027, 1, 20)), GO_LIVE, AS_OF).status == "baseline_too_short"
    few = line(stops=stops(date(2027, 1, 4), 4, 30))
    assert score_line(few, lock(), GO_LIVE, AS_OF).status == "too_few_baseline_stops"


def test_volume_change_flags_the_week_and_it_leaves_the_headline():
    vol = {GO_LIVE + timedelta(days=d): 100.0 for d in range(42)}
    for d in range(7, 14):                         # week 2 runs 50% above baseline
        vol[GO_LIVE + timedelta(days=d)] = 150.0
    c = score_line(line(baseline_volume=100.0 * 28, volume_by_day=vol), lock(), GO_LIVE, AS_OF)
    assert [w.week for w in c.weeks if not w.clean] == [2]
    assert c.weeks[1].flags[0].key == "volume" and "+50%" in c.weeks[1].flags[0].message
    assert c.recovered_minutes == 225.0 and c.recovered_minutes_all_weeks == 270.0
    assert c.flagged_weeks == 1


def test_line_down_for_other_reasons_is_flagged():
    other = [OtherDownDay(GO_LIVE + timedelta(days=15), "planned shutdown"), OtherDownDay(GO_LIVE + timedelta(days=16), "planned shutdown")]
    c = score_line(line(other_down=other), lock(), GO_LIVE, AS_OF)
    wk = c.weeks[2]
    assert not wk.clean and wk.flags[0].key == "other_down" and "2 days" in wk.flags[0].message
    assert c.clean_weeks == 5


def test_stop_without_end_is_left_out_and_flagged():
    bad = ImpactStop(start=at(GO_LIVE + timedelta(days=1)), end=None, machine="M1", fault_code="F9")
    c = score_line(line(stops=line().stops + [bad]), lock(), GO_LIVE, AS_OF)
    assert c.weeks[0].flags[0].key == "missing_end" and c.weeks[0].stops == 3


def test_downtime_going_up_is_reported_as_lost():
    worse = line(stops=stops(date(2027, 1, 4), 14, 30) + [s for w in range(6) for s in stops(GO_LIVE + timedelta(days=7 * w), 4, 60, 1.5)])
    c = score_line(worse, lock(), GO_LIVE, AS_OF)
    assert c.recovered_minutes < 0 and "lost" in c.message


def test_confidence_levels_are_fixed_by_the_rule():
    assert confidence("ok", 14, 2, 6, 0)[0] == "low"
    assert confidence("ok", 14, 4, 12, 0)[0] == "moderate"
    assert confidence("ok", 20, 6, 18, 1)[0] == "good"
    assert confidence("ok", 20, 6, 18, 4)[0] == "moderate"        # a quarter or more flagged is not "good"
    assert confidence("baseline_not_locked", 20, 6, 18, 0)[0] == "none"
    assert "first read" in confidence("ok", 14, 2, 6, 0)[1]


def test_scorecard_is_deterministic():
    a = build_scorecard([line()], lock(), GO_LIVE, AS_OF).model_dump_json()
    assert a == build_scorecard([line()], lock(), GO_LIVE, AS_OF).model_dump_json()


# ---- sign-off ---------------------------------------------------------------------------------------

def card():
    return score_line(line(), lock(), GO_LIVE, AS_OF)


NOW = at(AS_OF + timedelta(days=1))


def test_approve_locks_numbers_with_a_verified_audit_trail():
    c = card()
    s = record(SignOff(), c, "comment", by="Jo Manager", role="Plant manager", at=NOW, comment="Checked against our log")
    s = record(s, c, "approve", by="Jo Manager", role="Plant manager", at=NOW, seen_digest=c.digest)
    assert s.states["L1"] == "approved" and s.snapshots["L1"].recovered_minutes == 270.0
    assert len(s.audit) == 2 and verify_audit(s.audit)
    assert [x.line_id for x in approved_snapshots(s)] == ["L1"]
    with pytest.raises(SignOffError) as e:
        record(s, c, "dispute", by="Jo", role="Manager", at=NOW, comment="no")
    assert e.value.code == "SIGNOFF_LOCKED"


def test_tampering_breaks_the_audit_chain():
    c = card()
    s = record(SignOff(), c, "approve", by="Jo", role="Plant manager", at=NOW, seen_digest=c.digest)
    forged = [s.audit[0].model_copy(update={"by": "Someone else"})]
    assert not verify_audit(forged)


def test_stale_digest_is_refused():
    with pytest.raises(SignOffError) as e:
        record(SignOff(), card(), "approve", by="Jo", role="PM", at=NOW, seen_digest="old")
    assert e.value.code == "SIGNOFF_STALE"


def test_dispute_needs_a_comment_and_keeps_the_line_out_of_approved():
    c = card()
    with pytest.raises(SignOffError) as e:
        record(SignOff(), c, "dispute", by="Jo", role="PM", at=NOW)
    assert e.value.code == "SIGNOFF_DISPUTE_NEEDS_COMMENT"
    s = record(SignOff(), c, "dispute", by="Jo", role="PM", at=NOW, comment="Week 3 had a rebuild")
    assert s.states["L1"] == "disputed" and approved_snapshots(s) == []


def test_cannot_approve_a_line_with_no_comparison_or_without_a_name():
    bad = score_line(line(), lock(locked_at=at(GO_LIVE + timedelta(days=2))), GO_LIVE, AS_OF)
    with pytest.raises(SignOffError) as e:
        record(SignOff(), bad, "approve", by="Jo", role="PM", at=NOW, seen_digest=bad.digest)
    assert e.value.code == "SIGNOFF_NOT_READY"
    with pytest.raises(SignOffError) as e2:
        record(SignOff(), card(), "comment", by=" ", role="PM", at=NOW, comment="x")
    assert e2.value.code == "SIGNOFF_WHO"
