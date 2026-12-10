"""rules.suggestions (brief 154): each adapter on synthetic data, dedupe, expiry, and the quiet time after a reject.
Pure functions: no clock, no I/O, no LLM."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import suggestions as sg
from rules.kpi import Stop

UTC = timezone.utc
NOW = datetime(2027, 1, 11, 6, 0, tzinfo=UTC)          # Monday
LINE = "11111111-1111-1111-1111-111111111111"
FILLER, CAPPER = "aaaaaaaa-0000-0000-0000-000000000001", "aaaaaaaa-0000-0000-0000-000000000002"
NAMES = {FILLER: "Filler", CAPPER: "Capper"}


def stop(i: int, days_ago: float, machine=FILLER, code="E-101", minutes=20.0, planned=False, text=None) -> Stop:
    start = NOW - timedelta(days=days_ago)
    return Stop(line_id=LINE, machine_id=machine, start=start, end=start + timedelta(minutes=minutes), planned=planned,
                reason_code=code, reason_text=text, ref=f"downtime_event:{i}")


# ---- repeat stops worth a problem report ---------------------------------------------------------------------

def test_repeat_stops_suggest_a_problem_report_with_the_stops_cited():
    stops = [stop(1, 20), stop(2, 12), stop(3, 5),                     # E-101 on the filler: 2 repeats in 14 days
             stop(4, 25, CAPPER, "J-7"), stop(5, 2, CAPPER, "J-7"),    # 23 days apart: not a repeat
             stop(6, 3, FILLER, None)]                                  # no code: never a repeat
    got = sg.repeat_stop_suggestions(LINE, stops, NAMES, as_of=NOW)
    assert len(got) == 1
    d = got[0]
    assert d.kind == "repeat_stop" and d.line_id == LINE
    assert d.dedupe_key == f"repeat_stop:{FILLER}:E-101"
    assert d.title == "Open a problem report: E-101 on Filler"
    assert "3 times in the last 30 days" in d.why and "2 of them" in d.why
    assert [c.ref for c in d.citations] == ["downtime_event:1", "downtime_event:2", "downtime_event:3"]
    assert d.action.href == f"/incidents/new?machine={FILLER}&code=E-101&source=machine"
    assert "14 days" in d.rule


def test_one_repeat_is_not_enough_and_planned_or_old_stops_do_not_count():
    stops = [stop(1, 10), stop(2, 4),                                 # one repeat only
             stop(3, 40), stop(4, 35),                                 # before the 30-day window
             stop(5, 9, CAPPER, "J-7", planned=True), stop(6, 8, CAPPER, "J-7", planned=True),
             stop(7, 7, CAPPER, "J-7", planned=True)]
    assert sg.repeat_stop_suggestions(LINE, stops, NAMES, as_of=NOW) == []


def test_fault_code_typed_differently_is_one_fault_and_text_stands_in_for_a_missing_code():
    stops = [stop(1, 9, code="e-101"), stop(2, 6, code=" E-101 "), stop(3, 3, code="E-101"),
             stop(4, 9, CAPPER, None, text="Jam at star wheel"), stop(5, 6, CAPPER, None, text="jam at star wheel"),
             stop(6, 2, CAPPER, None, text="Jam at  star wheel")]
    got = {d.dedupe_key: d for d in sg.repeat_stop_suggestions(LINE, stops, NAMES, as_of=NOW)}
    assert set(got) == {f"repeat_stop:{FILLER}:E-101", f"repeat_stop:{CAPPER}:JAM AT STAR WHEEL"}


# ---- PMs to change -------------------------------------------------------------------------------------------

def pm(i: int, action="shorten", status="proposed", data_status="ok", **kw) -> sg.PmRec:
    base = dict(id=f"rec-{i}", machine_id=FILLER, machine="Filler", title="Lubricate star wheel bearings",
                action=action, current_interval_days=30, proposed_interval_days=21, data_status=data_status,
                rule_id="PM-R3", status=status,
                reasons=("Wear-out failures: B10 life is 22 days",),
                evidence=(("work_order:wo-1", "WO 1001: bearing seized"), ("work_order:wo-2", "WO 1002: bearing noise")))
    base.update(kw)
    return sg.PmRec(**base)


def test_open_pm_recommendations_with_enough_data_become_suggestions():
    recs = [pm(1), pm(2, action="keep"), pm(3, data_status="not_enough_data"), pm(4, status="accepted"),
            pm(5, action="add", title="Inspect filler valve seals", current_interval_days=None,
               proposed_interval_days=14, rule_id="PM-R6", reasons=("3 failures that no PM task covers",))]
    got = sg.pm_change_suggestions(LINE, recs)
    assert [d.dedupe_key for d in got] == ["pm_change:rec-1", "pm_change:rec-5"]
    d = got[0]
    assert d.title == "Shorten PM on Filler: Lubricate star wheel bearings (30 to 21 days)"
    assert d.why == "Wear-out failures: B10 life is 22 days."
    assert [c.ref for c in d.citations] == ["pm_recommendation:rec-1", "work_order:wo-1", "work_order:wo-2"]
    assert d.action.href == f"/machines/{FILLER}/pm?view=recommendations&rec=rec-1"
    assert got[1].title == "Add PM on Filler: Inspect filler valve seals (every 14 days)"


# ---- spares at risk ------------------------------------------------------------------------------------------

def spare(cat="1756-L61/B", priority="critical", shortfall=2, **kw) -> sg.SpareRisk:
    base = dict(catalog_number=cat, description="ControlLogix controller", priority=priority, shortfall=shortfall,
                target_qty=2, on_shelf=0, installed_qty=3, lifecycle_status="discontinued",
                action="Buy remaining stock or plan migration",
                reasons=("Discontinued: raises the target", "Installed on 3 machines"),
                devices=(("device:d1", "PLC-1 on Filler"), ("device:d2", "PLC-2 on Capper")))
    base.update(kw)
    return sg.SpareRisk(**base)


def test_spares_at_risk_only_critical_or_high_with_a_shortfall():
    items = [spare(), spare("2198-H025-ERS", "high", 1, on_shelf=1),
             spare("1734-IB8", "medium", 3), spare("22B-D010N104", "critical", 0)]
    got = sg.spare_suggestions(LINE, "plant-1", items)
    assert [d.dedupe_key for d in got] == ["spare_at_risk:1756-L61/B", "spare_at_risk:2198-H025-ERS"]
    d = got[0]
    assert d.title == "Buy 2 more 1756-L61/B (critical)"
    assert d.why == "0 on the shelf against a target of 2: Discontinued: raises the target."
    assert [c.ref for c in d.citations] == ["device:d1", "device:d2"]
    assert d.action.href == "/spares?plant=plant-1&catalog=1756-L61%2FB"


# ---- what changed this week ----------------------------------------------------------------------------------

def test_week_change_needs_three_stops_and_thirty_percent_or_sixty_minutes_and_cites_a_driver():
    stops = ([stop(i, 2 + i * 0.5, minutes=30) for i in range(1, 5)]             # this week: 4 x 30 = 120 min
             + [stop(10, 9, minutes=40)]                                         # previous week: 40 min
             + [stop(20 + i, 1 + i * 0.3, CAPPER, "J-7", minutes=50) for i in range(2)]  # 2 stops: too few
             + [stop(30, 10, CAPPER, "J-7", minutes=2)])
    changes = [sg.ChangeRec(ref="plc_change:p1", when=NOW - timedelta(days=8), title="PLC change: rung 14",
                            machine_id=FILLER),
               sg.ChangeRec(ref="plc_change:p0", when=NOW - timedelta(days=30), title="Too old", machine_id=FILLER),
               sg.ChangeRec(ref="plc_change:p2", when=NOW - timedelta(days=3), title="Other machine",
                            machine_id=CAPPER)]
    got = sg.week_change_suggestions(LINE, stops, NAMES, changes, as_of=NOW)
    assert len(got) == 1
    d = got[0]
    assert d.dedupe_key == f"week_change:{FILLER}|E-101:2027-01-04"
    assert d.title == "Downtime up on Filler: E-101 (40 to 120 min)"
    assert "4 stops this week" in d.why and "PLC change: rung 14 on Jan 3" in d.why
    refs = [c.ref for c in d.citations]
    assert refs[0] == "plc_change:p1" and set(refs[1:]) == {f"downtime_event:{i}" for i in range(1, 5)}
    assert d.action.href == f"/machines/{FILLER}/history"


def test_week_change_says_no_driver_when_none_is_on_record():
    stops = [stop(i, 1 + i, minutes=25) for i in range(1, 4)]                    # 75 min, nothing before
    got = sg.week_change_suggestions(LINE, stops, NAMES, [], as_of=NOW)
    assert len(got) == 1 and got[0].why.endswith("No driver found in the records.")


# ---- sync: dedupe, expiry, quiet after reject ----------------------------------------------------------------

def draft(key: str, kind="repeat_stop") -> sg.Draft:
    return sg.Draft(kind=kind, line_id=LINE, dedupe_key=key, title=f"T {key}", why="W.", citations=(),
                    action=sg.SuggestionAction(label="Open", href="/x"), rule="r")


def existing(i: int, key: str, status="open", *, kind="repeat_stop", expires_days=10, decided_days=None):
    return sg.Existing(id=f"s{i}", kind=kind, dedupe_key=key, status=status,
                       expires_at=NOW + timedelta(days=expires_days),
                       decided_at=NOW - timedelta(days=decided_days) if decided_days is not None else None)


def test_the_same_finding_is_not_suggested_twice_while_open():
    plan = sg.plan_sync([draft("a"), draft("a"), draft("b")], [existing(1, "a")], as_of=NOW,
                        kinds_run={"repeat_stop"})
    assert [d.dedupe_key for d in plan.create] == ["b"]
    assert [(i, d.dedupe_key) for i, d in plan.refresh] == [("s1", "a")]
    assert plan.expire == []
    assert plan.expires_at == NOW + timedelta(days=sg.EXPIRE_DAYS)


def test_a_finding_no_longer_in_the_records_expires_but_only_for_producers_that_ran():
    ex = [existing(1, "gone"), existing(2, "pm-gone", kind="pm_change")]
    plan = sg.plan_sync([], ex, as_of=NOW, kinds_run={"repeat_stop"})       # the PM producer failed this run
    assert plan.expire == [("s1", sg.EXPIRED_NOT_FOUND)]


def test_an_open_suggestion_nobody_refreshed_expires_after_its_date():
    plan = sg.plan_sync([], [existing(1, "a", kind="pm_change", expires_days=-1)], as_of=NOW, kinds_run=set())
    assert plan.expire == [("s1", sg.EXPIRED_STALE)]


def test_a_decided_finding_stays_quiet_then_may_come_back():
    recent = existing(1, "a", "rejected", decided_days=3)
    old = existing(2, "b", "rejected", decided_days=sg.QUIET_DAYS + 1)
    done = existing(3, "c", "accepted", decided_days=1)
    plan = sg.plan_sync([draft("a"), draft("b"), draft("c")], [recent, old, done], as_of=NOW,
                        kinds_run={"repeat_stop"})
    assert [d.dedupe_key for d in plan.create] == ["b"]                 # "a" rejected and "c" accepted lately


def test_drafts_are_bounded_per_kind():
    many = [draft(f"k{i}") for i in range(sg.MAX_PER_KIND + 5)]
    plan = sg.plan_sync(many, [], as_of=NOW, kinds_run={"repeat_stop"})
    assert len(plan.create) == sg.MAX_PER_KIND


def test_texts_fit_the_store_limits():
    d = sg.repeat_stop_suggestions(LINE, [stop(i, i, code="X" * 300) for i in range(1, 4)], NAMES, as_of=NOW)[0]
    assert len(d.title) <= sg.MAX_TITLE and len(d.why) <= sg.MAX_WHY and len(d.dedupe_key) <= sg.MAX_KEY


def test_week_start_is_the_monday_of_as_of_minus_seven_days():
    assert sg.week_start(NOW) == date(2027, 1, 4)


@pytest.mark.parametrize("kind", sg.KINDS)
def test_every_kind_has_a_label(kind):
    assert sg.KIND_LABEL[kind]
