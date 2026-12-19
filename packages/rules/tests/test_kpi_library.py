"""Brief 224: every KPI formula against a worked example of its definition, weighted roll-ups and no-data handling.
The numbers below are arithmetic on the cited definitions; they are not copied from the standards' text."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from rules import kpi_library as lib

UTC = timezone.utc
MON = datetime(2026, 11, 2, tzinfo=UTC)          # a Monday
DAY = timedelta(days=1)


def approx(x):
    return pytest.approx(x, rel=1e-3)


# ---- catalog ------------------------------------------------------------------------------------

STARTER = {
    "production": {"oee", "availability", "performance", "quality_rate", "schedule_attainment", "units_per_labour_hour"},
    "maintenance": {"mttr", "mtbf", "pm_compliance", "planned_work_pct", "backlog_weeks", "repeat_faults"},
    "quality": {"first_pass_yield", "scrap_pct", "defect_ppm", "open_holds", "customer_complaints", "cost_of_poor_quality"},
    "controls": {"data_trust", "plc_changes_reviewed", "alarms_per_operator_hour"},
    "process_engineering": {"cpk", "ppk", "cycle_time_vs_standard", "open_eng_changes"},
    "continuous_improvement": {"verified_minutes", "verified_savings", "projects_on_time"},
    "npi": {"gates_on_time", "weeks_to_rate", "ppap_status"},
    "plant_leadership": {"cost_of_downtime", "goals_on_track"},
}


def test_the_starter_set_per_department_and_no_others():
    got = {}
    for d in lib.DEFS:
        got.setdefault(d.department_key, set()).add(d.key)
    assert got == STARTER
    assert set(lib.DEPARTMENTS) == set(STARTER)


def test_every_definition_is_complete_and_no_attendance_kpi():
    for d in lib.DEFS:
        assert d.formula_text and d.source and d.data_needed and d.module and d.feed_hint, d.key
        assert d.direction in ("up", "down") and d.grain in ("day", "week")
        assert d.owner_kind in d.owner_kinds
        assert not any(w in (d.name + d.formula_text).lower() for w in ("absence", "attendance"))


# ---- formulas -----------------------------------------------------------------------------------

def value(key, **parts):
    return lib.evaluate(key, parts)


def test_oee_worked_example():
    # 420 min planned, 47 min down, 1.0 s ideal cycle, 19271 parts, 423 rejected
    p = dict(planned_production_minutes=420, run_minutes=373, ideal_minutes=19271 / 60, good_count=18848,
             total_count=19271)
    assert value("availability", **p) == approx(88.81)
    assert value("performance", **p) == approx(86.11)
    assert value("quality_rate", **p) == approx(97.80)
    assert value("oee", **p) == approx(74.79)


@pytest.mark.parametrize("key,parts,want", [
    ("schedule_attainment", dict(good_count=950, scheduled_count=1000), 95.0),
    ("units_per_labour_hour", dict(good_count=4800, labour_hours=40), 120.0),
    ("mtbf", dict(up_minutes=60000, failures=4), 250.0),            # 1000 h / 4 failures, in hours
    ("mttr", dict(repair_minutes=360, failures=4), 90.0),
    ("pm_compliance", dict(pm_on_time=18, pm_due=20), 90.0),
    ("planned_work_pct", dict(planned_hours=160, total_hours=200), 80.0),
    ("backlog_weeks", dict(backlog_hours=640, weekly_crew_hours=160), 4.0),
    ("repeat_faults", dict(repeat_groups=3), 3.0),
    ("first_pass_yield", dict(first_pass_good=930, units_started=1000), 93.0),
    ("scrap_pct", dict(scrap_count=25, total_count=1000), 2.5),
    ("defect_ppm", dict(scrap_count=3, total_count=12000), 250.0),
    ("open_holds", dict(open_count=4), 4.0),
    ("customer_complaints", dict(complaint_count=2), 2.0),
    ("cost_of_poor_quality", dict(failure_cost=1500.0), 1500.0),
    ("data_trust", dict(trusted=3, rated=4), 75.0),
    ("plc_changes_reviewed", dict(reviewed=7, changes=8), 87.5),
    ("alarms_per_operator_hour", dict(alarms=144, operator_hours=24), 6.0),   # ISA-18.2: about 6 per hour
    ("cycle_time_vs_standard", dict(run_minutes=440, ideal_minutes=400), 110.0),
    ("open_eng_changes", dict(open_count=5), 5.0),
    ("verified_minutes", dict(minutes=320), 320.0),
    ("verified_savings", dict(savings=2400.0), 2400.0),
    ("projects_on_time", dict(on_time=3, closed_with_due=4), 75.0),
    ("gates_on_time", dict(on_time=5, gates_due=5), 100.0),
    ("weeks_to_rate", dict(weeks=6, launches=2), 3.0),
    ("ppap_status", dict(open_count=2), 2.0),
    ("cost_of_downtime", dict(downtime_cost=1800.0), 1800.0),     # 90 min x 20 per minute
    ("goals_on_track", dict(goals_on_track=6, goals=8), 75.0),
])
def test_formula(key, parts, want):
    assert value(key, **parts) == approx(want)


def test_capability_of_one_parameter_uses_spc_rules():
    xs = [210, 214] * 10                     # mean 212, moving range 4 -> sigma within 4 / 1.128
    cap = lib.parameter_capability(xs, lsl=200, usl=220)
    assert cap.cpk == approx((220 - 212) / (3 * (4 / 1.128)))
    assert lib.parameter_capability(xs[:5], lsl=200, usl=220) is None       # too few samples: no number
    assert lib.parameter_capability(xs, lsl=None, usl=None) is None


def test_no_data_never_a_guess():
    for d in lib.DEFS:
        assert lib.evaluate(d.key, {}) is None, d.key
    assert value("mtbf", up_minutes=100, failures=0) is None                 # no failures is not infinite
    assert value("scrap_pct", scrap_count=0, total_count=0) is None


# ---- weighting ----------------------------------------------------------------------------------

def test_rollup_weights_by_inputs_never_a_mean_of_percentages():
    big = dict(scrap_count=10, total_count=10000)
    small = dict(scrap_count=5, total_count=10)
    assert lib.rollup("scrap_pct", [big, small]) == approx(15 / 10010 * 100)
    short = dict(planned_production_minutes=60, run_minutes=30)
    long = dict(planned_production_minutes=480, run_minutes=456)
    assert lib.rollup("availability", [short, long]) == approx(486 / 540 * 100)    # time weighted


def test_rollup_over_time_takes_the_last_snapshot_but_adds_across_owners():
    days = [dict(open_count=3), dict(open_count=1)]
    assert lib.rollup("open_holds", days, over="time") == 1
    assert lib.rollup("open_holds", days, over="owners") == 4
    assert lib.rollup("cpk", [dict(cpk=1.6), dict(cpk=0.9)]) == 0.9               # the weakest stands
    assert lib.rollup("scrap_pct", [{}]) is None


# ---- compute from data --------------------------------------------------------------------------

def run(day, line="L1", machine=None, good=900, scrap=100, ideal=20.0, hours=8):
    start = day + timedelta(hours=6)
    return NS(line_id=line, machine_id=machine, shift="A", started_at=start, ended_at=start + timedelta(hours=hours),
              good=good, scrap=scrap, ideal_cycle_seconds=ideal)


def stop(day, minutes, line="L1", machine="M1", planned=False, at=8):
    start = day + timedelta(hours=at)
    return NS(line_id=line, machine_id=machine, started_at=start, ended_at=start + timedelta(minutes=minutes),
              planned=planned, reason_code="J", reason_text="Jam", oee_loss=None)


def data(**kw):
    base = dict(plants=[NS(id="P", name="North")], lines=[NS(id="L1", name="Line 1", plant_id="P")],
                machines=[NS(id="M1", name="Filler", line_id="L1", cost_per_hour=1200.0)])
    return lib.Data(**{**base, **kw})


def compute(d, now=MON + 9 * DAY, days=14, weeks=3, **kw):
    return lib.compute_all(d, now=now, days=days, weeks=weeks, tenant_id="T", **kw)


def week_of(values, start=MON.date()):
    return {(v.kpi_key, v.owner_kind, v.plant_id): v for v in values if v.grain == "week" and v.period_start == start}


def test_line_values_per_day_and_week_are_weighted():
    d = data(runs=[run(MON, good=1000, scrap=0), run(MON + DAY, good=100, scrap=100, hours=4)],
             stops=[stop(MON, 48)])
    got = compute(d)
    day = [v for v in got if (v.kpi_key, v.owner_kind, v.grain, v.period_start)
           == ("availability", "line", "day", MON.date())][0]
    assert day.value == approx((480 - 48) / 480 * 100) and day.status == "live" and day.coverage_pct == 100
    week = week_of(got)
    assert week["availability", "line", "P"].value == approx((720 - 48) / 720 * 100)
    assert week["scrap_pct", "line", "P"].value == approx(100 / 1200 * 100)


def test_a_day_with_stops_but_no_counts_is_partial():
    d = data(runs=[run(MON)], stops=[stop(MON, 10), stop(MON + DAY, 10)])
    v = week_of(compute(d))["oee", "line", "P"]
    assert v.status == "partial" and v.coverage_pct == 50 and "Line data" in v.feed_hint


def test_no_data_names_the_module_and_shows_no_number():
    got = week_of(compute(data()))
    v = got["oee", "line", "P"]
    assert (v.value, v.status, v.coverage_pct) == (None, "no_data", 0)
    assert "Line data" in v.feed_hint
    assert got["units_per_labour_hour", "line", "P"].status == "no_data"


def test_maintenance_and_downtime_cost():
    d = data(runs=[run(MON)], stops=[stop(MON, 30), stop(MON, 60, at=10), stop(MON, 15, at=12, planned=True)])
    got = week_of(compute(d))
    assert got["mttr", "machine", "P"].value == approx(45)
    assert got["mtbf", "machine", "P"].value == approx((480 - 15 - 90) / 2 / 60)
    assert got["cost_of_downtime", "department", "P"].value == approx(90 * 20)


def test_downtime_cost_is_partial_when_a_line_has_no_cost():
    d = data(lines=[NS(id="L1", name="a", plant_id="P"), NS(id="L2", name="b", plant_id="P")],
             stops=[stop(MON, 30), stop(MON, 30, line="L2", machine=None)])
    v = week_of(compute(d))["cost_of_downtime", "department", "P"]
    assert v.value == approx(600) and v.status == "partial" and v.coverage_pct == 50


def test_tickets_projects_milestones_plc_and_providers():
    closed = MON + 2 * DAY

    def ticket(kind, labels, closed_on, machine="M1"):
        return NS(kind=kind, labels=labels, line_id="L1", machine_id=machine, due_on=closed.date(),
                  created_at=MON, closed_on=closed_on)

    d = data(
        tickets=[ticket("work_order", ["PM"], closed.date()), ticket("work_order", ["PM"], None),
                 ticket("quality_hold", [], None, None)],
        plc_changes=[NS(machine_id="M1", created_at=MON, reviewed=True),
                     NS(machine_id="M1", created_at=MON, reviewed=False)],
        projects=[NS(id="x", kind="improvement", line_id="L1", machine_ids=["M1"], status="done",
                     due_date=closed.date(), completed_on=closed.date(),
                     result={"label": "improved", "delta_points": 5.0,
                             "after": {"planned_production_minutes": 4000}})],
        milestones=[NS(project_kind="npi", line_id="L1", due_date=closed.date(), done_on=closed.date())])
    got = week_of(compute(d, now=MON + 4 * DAY,
                          goals=lambda dept, plant: ["on_track", "off_track", "proposed", "on_track"],
                          work_counts=lambda dept, plant, since: {"eng_change": {"open": 3}, "ppap_item": 2}))
    assert got["pm_compliance", "machine", "P"].value == 50
    assert got["open_holds", "line", "P"].value == 1
    assert got["plc_changes_reviewed", "machine", "P"].value == 50
    assert got["projects_on_time", "department", "P"].value == 100
    assert got["verified_minutes", "department", "P"].value == approx(200)
    assert got["verified_savings", "department", "P"].value == approx(200 * 20)
    assert got["gates_on_time", "department", "P"].value == 100
    assert got["open_eng_changes", "department", "P"].value == 3
    assert got["ppap_status", "department", "P"].value == 2
    assert got["goals_on_track", "department", "P"].value == approx(2 / 3 * 100)


def test_without_goals_or_department_work_they_say_no_data():
    got = week_of(compute(data()), date(2026, 11, 9))
    for k in ("goals_on_track", "open_eng_changes", "ppap_status"):
        v = got[k, "department", "P"]
        assert v.status == "no_data" and v.value is None


def test_department_owner_ids_are_stable_per_plant():
    a, b = lib.department_owner_id("T", "quality", "P"), lib.department_owner_id("T", "quality", None)
    assert a != b and a == lib.department_owner_id("T", "quality", "P")


# ---- custom KPIs --------------------------------------------------------------------------------

def spec(**kw):
    base = dict(key="custom_x", name="Scrap per good unit", definition="Scrapped units for each good unit.",
                department_key="quality", unit="units", direction="down", owner_kind="line", op="ratio",
                measures=("scrap_count", "good_count"))
    return lib.CustomSpec(**{**base, **kw})


def test_custom_ratio_sum_average_and_per_unit():
    days = [{"scrap_count": 10, "good_count": 1000}, {"scrap_count": 30, "good_count": 100}, {}]
    assert lib.custom_value(spec(), days) == approx(40 / 1100)
    assert lib.custom_value(spec(op="sum", measures=("scrap_count", "good_count")), days) == 1140
    assert lib.custom_value(spec(op="average", measures=("scrap_count",)), days) == 20       # per day with data
    assert lib.custom_value(spec(op="per_unit", measures=("scrap_count",)), days) == approx(40 / 1100)
    assert lib.custom_value(spec(), [{}]) is None


@pytest.mark.parametrize("bad", [dict(definition="  "), dict(measures=("scrap_count",)), dict(op="median"),
                                 dict(measures=("attendance", "good_count")), dict(department_key="hr"),
                                 dict(owner_kind="person")])
def test_custom_needs_a_written_definition_and_known_measures(bad):
    with pytest.raises(lib.KpiSpecError):
        lib.validate_custom(spec(**bad))


def test_custom_preview_is_last_month_and_computed_alongside():
    d = data(runs=[run(MON), run(MON + DAY, good=100, scrap=0)])
    out = lib.preview_custom(spec(), d, now=datetime(2026, 12, 10, tzinfo=UTC))
    assert out.month_start == date(2026, 11, 1)
    assert out.owners[0].value == approx(100 / 1000) and "100" in out.owners[0].formula
    mine = week_of(compute(d, custom=[spec()]))["custom_x", "line", "P"]
    assert mine.value == approx(0.1)


def test_data_trust_and_plant_tickets_without_a_line():
    hold = NS(kind="quality_hold", labels=[], line_id=None, machine_id=None, plant_id="P", due_on=None,
              created_at=MON, closed_on=None)
    trust = [NS(line_id="L1", day=MON.date(), trusted=3, rated=3, kpis=4),
             NS(line_id="L1", day=(MON + DAY).date(), trusted=0, rated=1, kpis=4)]
    got = week_of(compute(data(tickets=[hold], trust=trust)))
    assert got["open_holds", "department", "P"].value == 1
    v = got["data_trust", "line", "P"]
    assert v.value == 75 and v.status == "partial" and v.coverage_pct == 50


def test_the_web_demo_shows_the_same_catalog():
    """apps/web/features/kpi-library/catalog.json is a copy for the offline demo: it must not drift."""
    import json
    from dataclasses import asdict
    from pathlib import Path

    got = json.loads((Path(__file__).resolve().parents[3] / "apps/web/features/kpi-library/catalog.json")
                     .read_text(encoding="utf-8"))
    want = [{**asdict(d), "owner_kinds": list(d.owner_kinds), "module_name": lib.MODULES[d.module][0],
             "module_href": lib.MODULES[d.module][1]} for d in lib.DEFS]
    assert got["kpis"] == want and got["measures"] == lib.MEASURES
    assert got["departments"] == [{"key": k, "name": n} for k, n in lib.DEPARTMENTS.items()]


# ---- brief 273: periods are plant-local --------------------------------------------------------------------

def _la(day, hour):
    from zoneinfo import ZoneInfo

    return datetime.combine(day, datetime.min.time()).replace(tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(UTC) \
        + timedelta(hours=hour)


def test_a_plant_west_of_utc_has_its_evening_shift_in_its_own_day_and_week():
    # Sunday 22:00 Portland is Monday 06:00 UTC: it belongs to the week and day that just ended in the plant
    sunday, monday = date(2026, 11, 8), date(2026, 11, 9)
    night = NS(line_id="L1", machine_id=None, shift="B", started_at=_la(sunday, 16), ended_at=_la(sunday, 24),
               good=400, scrap=0, ideal_cycle_seconds=60)
    d = data(runs=[night], line_tz={"L1": "America/Los_Angeles"})
    got = compute(d, now=_la(monday, 12))
    by_week = {v.period_start: v for v in got if v.grain == "week" and (v.kpi_key, v.owner_kind) == ("oee", "line")}
    assert by_week[date(2026, 11, 2)].value is not None, "Sunday evening is in the week of Nov 2"
    assert by_week[date(2026, 11, 9)].value is None, "...and not in the week of Nov 9 that UTC would put it in"
    by_day = {v.period_start: v for v in got if v.grain == "day" and (v.kpi_key, v.owner_kind) == ("oee", "line")}
    assert by_day[sunday].value is not None and by_day[monday].value is None


def test_without_a_calendar_the_periods_stay_utc_days():
    sunday = date(2026, 11, 8)
    run_ = NS(line_id="L1", machine_id=None, shift="A", started_at=datetime(2026, 11, 9, 6, tzinfo=UTC),
              ended_at=datetime(2026, 11, 9, 14, tzinfo=UTC), good=400, scrap=0, ideal_cycle_seconds=60)
    got = compute(data(runs=[run_]), now=datetime(2026, 11, 10, 12, tzinfo=UTC))
    days = {v.period_start: v for v in got if v.grain == "day" and (v.kpi_key, v.owner_kind) == ("oee", "line")}
    assert days[date(2026, 11, 9)].value is not None and days[sunday].value is None


def test_the_current_period_is_the_plants_today_not_utc_today():
    # 18:00 Portland on Sunday Nov 8 is already Monday Nov 9 in UTC
    got = compute(data(runs=[run(MON)], line_tz={"L1": "America/Los_Angeles"}), now=_la(date(2026, 11, 8), 18))
    cur = {v.period_start for v in got if v.grain == "week" and v.kpi_key == "oee" and v.owner_kind == "line"}
    assert max(cur) == date(2026, 11, 2), "the newest week is the plant's week"
