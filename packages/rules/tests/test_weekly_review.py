"""The weekly line review maths (brief 212): plant-time weeks and DST, the Monday 06:00 snapshot rule, KPIs against last
week and the 4-week average, Pareto, recovered minutes, trust flags, changed-since-snapshot. Synthetic data only."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import kpi
from rules import weekly_review as wr

UTC = timezone.utc
TZ = "America/Chicago"


def utc(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=UTC)


# ---- weeks ------------------------------------------------------------------------------------------------

def test_week_is_monday_to_monday_in_plant_time():
    w = wr.week_of(utc(2026, 12, 9, 15), TZ)               # a Wednesday
    assert w.monday == date(2026, 12, 7)
    assert w.start == utc(2026, 12, 7, 6)                  # CST is UTC-6
    assert w.end == utc(2026, 12, 14, 6)
    assert w.label == "2026-W50" and w.hours == 168


def test_utc_instant_belongs_to_the_local_week():
    # Monday 03:00 UTC is still Sunday night in Chicago: the previous week
    assert wr.week_of(utc(2026, 12, 14, 3), TZ).monday == date(2026, 12, 7)
    assert wr.week_of(utc(2026, 12, 14, 7), TZ).monday == date(2026, 12, 14)


def test_week_across_spring_forward_is_167_hours():
    w = wr.week_for_monday(date(2027, 3, 8), TZ)           # clocks go forward Sun 2027-03-14
    assert w.hours == 167
    assert w.start == utc(2027, 3, 8, 6) and w.end == utc(2027, 3, 15, 5)


def test_week_across_fall_back_is_169_hours():
    w = wr.week_for_monday(date(2026, 10, 26), TZ)         # clocks go back Sun 2026-11-01
    assert w.hours == 169


def test_a_week_must_start_on_monday():
    with pytest.raises(ValueError):
        wr.week_for_monday(date(2026, 12, 9), TZ)


def test_unknown_zone_falls_back_to_utc():
    assert wr.week_of(date(2026, 12, 9), "Nowhere/Land").start == utc(2026, 12, 7)


def test_shifted_weeks_keep_dst_correct():
    w = wr.shifted(wr.week_for_monday(date(2027, 3, 15), TZ), -1)
    assert w.monday == date(2027, 3, 8) and w.hours == 167


# ---- the snapshot rule ------------------------------------------------------------------------------------

def test_snapshot_not_due_before_monday_0600_plant_time():
    # Monday 2026-12-14 05:59 Chicago = 11:59 UTC: the week before last (already frozen last Monday)
    assert wr.snapshot_week(utc(2026, 12, 14, 11, 59), TZ).monday == date(2026, 11, 30)


def test_snapshot_due_at_monday_0600_plant_time():
    w = wr.snapshot_week(utc(2026, 12, 14, 12, 0), TZ)
    assert w.monday == date(2026, 12, 7)
    assert wr.snapshot_instant(w) == utc(2026, 12, 14, 12, 0)


def test_snapshot_midweek_is_still_last_week():
    assert wr.snapshot_week(utc(2026, 12, 17, 9), TZ).monday == date(2026, 12, 7)


def test_snapshot_on_dst_monday_uses_the_new_offset():
    # Monday 2027-03-15, CDT (UTC-5): 06:00 local = 11:00 UTC
    assert wr.snapshot_week(utc(2027, 3, 15, 10, 59), TZ).monday == date(2027, 3, 1)
    assert wr.snapshot_week(utc(2027, 3, 15, 11, 0), TZ).monday == date(2027, 3, 8)


# ---- fixtures ---------------------------------------------------------------------------------------------

def period(day: datetime, good=900, scrap=100, line="L"):
    return kpi.Period(line_id=line, machine_id=None, shift="A", start=day, end=day + timedelta(hours=8), good=good,
                      scrap=scrap, ideal_cycle_seconds=20.0, ref="mes.csv row 1")


def stop(start: datetime, minutes: float, reason="E-STOP", machine="m1", planned=False, text=None):
    return kpi.Stop(line_id="L", machine_id=machine, start=start, end=start + timedelta(minutes=minutes), planned=planned,
                    reason_code=reason, reason_text=text, ref="stops.csv row 2")


WEEK = wr.week_for_monday(date(2026, 12, 7), TZ)


def full_week(week=WEEK, *, scrap=100):
    return [period(week.start + timedelta(days=i, hours=1), scrap=scrap) for i in range(5)]


# ---- KPIs and trailing weeks --------------------------------------------------------------------------------

def test_kpis_compare_with_last_week_and_the_four_week_average():
    periods, stops = [], []
    for i in range(0, 5):                                   # this week and the 4 before it
        w = wr.shifted(WEEK, -i)
        periods += full_week(w, scrap=100 if i == 0 else 50)
    rows = {r["key"]: r for r in wr.kpi_rows(wr.week_kpis(periods, stops, WEEK),
                                              [wr.week_kpis(periods, stops, wr.shifted(WEEK, -i)) for i in range(1, 5)],
                                              rows=25, href="/x")}
    q = rows["quality"]
    assert q["value"] == pytest.approx(0.9) and q["last_week"] == pytest.approx(900 / 950) and q["avg_4w"] == pytest.approx(900 / 950)
    assert q["vs_last_points"] == pytest.approx(-4.74, abs=0.01) and q["vs_avg_points"] == pytest.approx(-4.74, abs=0.01)
    assert q["avg_weeks"] == 4 and q["unit"] == "%" and q["source"]["rows"] == 25 and "ISO 22400" in q["reference"]


def test_kpi_without_history_has_no_comparison():
    cur = wr.week_kpis(full_week(), [], WEEK)
    row = {r["key"]: r for r in wr.kpi_rows(cur, [wr.week_kpis([], [], wr.shifted(WEEK, -1))], rows=5, href="/x")}["oee"]
    assert row["last_week"] is None and row["vs_last_points"] is None and row["avg_weeks"] == 0


# ---- Pareto --------------------------------------------------------------------------------------------------

def test_top_five_losses_by_minutes_with_rest_and_rows():
    stops = [stop(WEEK.start + timedelta(hours=i), m, reason=f"R{i}") for i, m in enumerate([50, 40, 30, 20, 10, 5, 3])]
    stops.append(stop(WEEK.start + timedelta(hours=20), 99, reason="PLAN", planned=True))   # planned never counts
    stops.append(stop(WEEK.end + timedelta(hours=1), 500, reason="NEXT"))                   # next week never counts
    p = wr.top_losses(stops, WEEK, line_href="/lines/L/data")
    assert [x["key"] for x in p["items"]] == ["R0", "R1", "R2", "R3", "R4"]
    assert p["total_minutes"] == 158 and p["others_minutes"] == 8
    assert p["items"][0]["minutes"] == 50 and p["items"][0]["share"] == pytest.approx(50 / 158, abs=1e-3)
    assert p["items"][0]["rows"] == ["stops.csv row 2"] and p["items"][0]["source"]["rows"] == 1


def test_stop_missing_reason_is_labelled_not_hidden():
    p = wr.top_losses([stop(WEEK.start, 30, reason=None)], WEEK, line_href="/x")
    assert p["items"][0]["no_reason"] is True and p["items"][0]["label"] == "No reason given"


def test_no_stops_gives_an_empty_pareto():
    p = wr.top_losses([], WEEK, line_href="/x")
    assert p["items"] == [] and p["total_minutes"] == 0 and wr.reason_share([], WEEK) is None


def test_reason_share():
    stops = [stop(WEEK.start, 60), stop(WEEK.start + timedelta(hours=3), 20, reason=None)]
    assert wr.reason_share(stops, WEEK) == pytest.approx(0.75)


# ---- fixes -------------------------------------------------------------------------------------------------

DONE = utc(2026, 11, 20, 18)


def fix():
    return wr.FixIn(ticket_id="t1", number=1042, title="Replace jam sensor", machine_id="m1", fault="JAM", done_at=DONE)


def before_stops(n=14, minutes=10):
    return [stop(DONE - timedelta(days=d), minutes, reason="JAM") for d in range(1, n + 1)]      # 140 minutes in 14 days


def test_saved_minutes_are_rate_times_days_less_what_was_lost():
    stops = before_stops() + [stop(DONE + timedelta(days=2), 20, reason="JAM")]
    r = wr.saved_until(fix(), stops, DONE + timedelta(days=10), TZ)
    assert r["before_minutes"] == 140 and r["before_stops"] == 14 and r["elapsed_days"] == 10
    assert r["after_minutes"] == 20 and r["saved"] == 80            # 10/day x 10 days - 20


def test_saved_never_below_zero_and_capped_at_14_days():
    worse = before_stops(2) + [stop(DONE + timedelta(days=1), 300, reason="JAM")]
    assert wr.saved_until(fix(), worse, DONE + timedelta(days=5), TZ)["saved"] == 0
    r = wr.saved_until(fix(), before_stops(), DONE + timedelta(days=40), TZ)
    assert r["elapsed_days"] == 14 and r["saved"] == 140


def test_no_baseline_means_nothing_saved():
    r = wr.saved_until(fix(), [stop(DONE + timedelta(days=1), 5, reason="JAM")], DONE + timedelta(days=7), TZ)
    assert r["no_baseline"] is True and r["saved"] == 0


def test_other_machine_or_fault_does_not_count():
    other = [stop(DONE - timedelta(days=d), 10, reason="JAM", machine="m2") for d in range(1, 5)]
    other += [stop(DONE - timedelta(days=d), 10, reason="OTHER") for d in range(1, 5)]
    assert wr.saved_until(fix(), other, DONE + timedelta(days=7), TZ)["no_baseline"] is True


def test_fault_matches_reason_text_case_insensitively():
    texts = [stop(DONE - timedelta(days=d), 10, reason=None, text="jam") for d in range(1, 4)]
    assert wr.saved_until(fix(), texts, DONE + timedelta(days=7), TZ)["before_stops"] == 3


def test_week_and_month_to_date_figures():
    week = wr.week_for_monday(date(2026, 11, 30), TZ)
    month = wr._local_midnight(date(2026, 12, 1), TZ)               # noqa: SLF001
    out = wr.fix_rows([fix()], before_stops(), week, month, href="/tickets")
    # saved by Dec 7 (17 days since done, capped 14) = 140; by Nov 30 (10 days) = 100; by Dec 1 = 110
    assert out["week_minutes"] == 40 and out["month_minutes"] == 30 and out["count"] == 1
    assert out["items"][0]["number"] == "#1042" and out["reference"].startswith("Fix check")


def test_fix_verified_after_the_week_is_left_out():
    late = wr.FixIn("t2", 1043, "Late", "m1", "JAM", WEEK.end + timedelta(hours=1))
    assert wr.fix_rows([late], before_stops(), WEEK, WEEK.start, href="/t")["count"] == 0


# ---- trust ------------------------------------------------------------------------------------------------

def test_trusted_week():
    t = wr.trust(has_counts=True, gaps=[], coverage=0.95, badges=[], sample=False)
    assert t["state"] == "trusted" and t["reasons"] == [] and t["coverage"]["state"] == "ok"


def test_not_trusted_for_each_reason():
    assert "Sample data" in wr.trust(has_counts=True, gaps=[], coverage=None, badges=None, sample=True)["reasons"][0]
    assert wr.trust(has_counts=False, gaps=[], coverage=None, badges=None, sample=False)["state"] == "not_yet_trusted"
    g = wr.trust(has_counts=True, gaps=["2026-12-09"], coverage=None, badges=None, sample=False)
    assert g["state"] == "not_yet_trusted" and "2026-12-09" in g["reasons"][0]
    low = wr.trust(has_counts=True, gaps=[], coverage=0.79, badges=None, sample=False)
    assert low["state"] == "not_yet_trusted" and "79%" in low["reasons"][0]
    assert wr.trust(has_counts=True, gaps=[], coverage=0.8, badges=None, sample=False)["state"] == "trusted"


def test_missing_211_and_214_inputs_read_coming_soon_and_do_not_decide():
    t = wr.trust(has_counts=True, gaps=[], coverage=None, badges=None, sample=False)
    assert t["state"] == "trusted" and t["coverage"]["state"] == "coming_soon" and t["badges"]["state"] == "coming_soon"


def test_gap_days_are_weekdays_with_no_rows():
    periods = [period(WEEK.start + timedelta(days=i, hours=1)) for i in (0, 1, 3, 4)]
    assert wr.gap_days(periods, [], WEEK) == ["2026-12-09"]
    # a stop alone counts as data for that day
    assert wr.gap_days(periods, [stop(WEEK.start + timedelta(days=2, hours=2), 5)], WEEK) == []


# ---- small summaries ---------------------------------------------------------------------------------------

def test_team_tickets_sorted_overdue_first_and_unnamed_team_labelled():
    rows = [{"team": "Controls", "opened": 3, "closed": 1, "overdue": 0}, {"team": "", "opened": 1, "closed": 0, "overdue": 2}]
    assert [r["team"] for r in wr.team_tickets(rows)] == ["No team", "Controls"]


def test_project_risk_rule():
    end = date(2026, 12, 14)
    assert wr.project_risk("in_progress", date(2026, 12, 1), date(2026, 12, 13), end) == "Past its due date (2026-12-01)"
    assert "no update" in wr.project_risk("planned", date(2026, 12, 20), None, end)
    assert wr.project_risk("planned", date(2026, 12, 20), date(2026, 12, 10), end) is None
    assert wr.project_risk("done", date(2026, 1, 1), None, end) is None
    assert wr.project_risk("in_progress", None, None, end) is None
    assert wr.project_risk("idea", date(2026, 1, 1), None, end) is None


# ---- the whole report and changes --------------------------------------------------------------------------

def report(**over):
    periods = []
    for i in range(0, 5):
        periods += full_week(wr.shifted(WEEK, -i))
    base = dict(line_id="L", line_name="Line 1", week=WEEK, periods=periods, stops=[stop(WEEK.start + timedelta(hours=2), 30)],
                fixes=[], teams=[{"team": "Controls", "opened": 2, "closed": 1, "overdue": 0}], projects=[], book_changes=[],
                sample=False, generated_at=utc(2026, 12, 14, 12))
    return wr.build(**{**base, **over})


def test_build_has_every_section_and_links():
    r = report()
    assert r["week"]["label"] == "2026-W50" and r["line_name"] == "Line 1" and r["sample"] is False
    assert [k["key"] for k in r["kpis"]] == ["availability", "performance", "quality", "oee"]
    assert r["kpis"][0]["source"]["href"].startswith("/lines/L/kpis") and r["losses"]["items"][0]["key"] == "E-STOP"
    assert r["trust"]["state"] == "trusted" and r["unplanned_minutes"] == 30
    assert r["tickets"]["teams"][0]["team"] == "Controls" and r["fixes"]["count"] == 0
    assert r["reference"].startswith("ISO 22400")


def test_build_with_no_data_is_not_trusted_and_does_not_fail():
    r = report(periods=[], stops=[])
    assert r["has_counts"] is False and r["trust"]["state"] == "not_yet_trusted"
    assert all(k["value"] is None for k in r["kpis"])


def test_build_marks_sample_and_gaps():
    r = report(sample=True, periods=full_week()[:3])
    assert r["sample"] is True and r["trust"]["state"] == "not_yet_trusted" and len(r["trust"]["gap_days"]) == 2


def test_changed_since_snapshot_lists_what_moved():
    frozen = report()
    later = report(stops=[stop(WEEK.start + timedelta(hours=2), 75)])        # a late import corrected the stop
    ch = {c["key"]: c for c in wr.changed_since_snapshot(frozen, later)}
    assert ch["downtime.minutes"]["was"] == 30 and ch["downtime.minutes"]["now"] == 75
    assert "loss.E-STOP" in ch and wr.changed_since_snapshot(frozen, frozen) == []


def test_changed_since_snapshot_sees_new_and_removed_figures():
    frozen = report(teams=[])
    later = report()
    keys = {c["key"] for c in wr.changed_since_snapshot(frozen, later)}
    assert "tickets.Controls.opened" in keys
