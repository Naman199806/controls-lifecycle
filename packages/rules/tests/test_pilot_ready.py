"""rules.pilot_ready (brief 243): each starter template against its fixture, and each checklist rule.
Fixtures are synthetic (tests/fixtures/pilot_ready); every expectation is counted by hand from them."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from parser.tables import read_tables
from rules import pilot_ready as pr
from rules import table_mapping as tm

FIX = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "pilot_ready"
LINE3 = ["Filler 1", "Capper 2", "Labeler 3", "Case Packer 4"]
TODAY = date(2026, 12, 1)


def _convert(key: str):
    t = pr.BY_KEY[key]
    table = read_tables((FIX / t.sample).read_bytes(), t.sample).sheet(None)
    assert pr.match_template(table.headers) is t, "the file's headers pick this template"
    mapping = pr.mapping_for(t, table.headers)
    checked = tm.check_mapping(table.headers, mapping, t.target)
    assert tm.missing_for(t.target, set(mapping.values())) == []
    return table, tm.convert(table, t.target, checked, locale="en-US", line_name="Line 3", source_name=t.source_name)


@pytest.mark.parametrize("key", ["maintainx", "fiix", "upkeep", "limble", "sap_pm"])
def test_cmms_templates_import_every_work_order(key):
    _, conv = _convert(key)
    assert conv.skipped == [] and len(conv.work_orders) == 4
    assert [w.asset_ref for w in conv.work_orders] == LINE3 and all(w.closed_at for w in conv.work_orders)


@pytest.mark.parametrize("key", ["mes_csv", "mes_excel", "sql_view"])
def test_mes_templates_import_every_stop(key):
    _, conv = _convert(key)
    assert conv.skipped == [] and len(conv.stops) == 4
    assert [s.machine for s in conv.stops] == LINE3 and conv.stops[0].minutes == 30 and conv.stops[1].minutes == 90


def test_downtime_hours_are_read_in_hours():
    _, conv = _convert("fiix")
    assert [w.downtime_minutes for w in conv.work_orders] == [60, 30, 0, 60]
    _, conv = _convert("limble")
    assert [w.downtime_minutes for w in conv.work_orders] == [90, 45, 0, 120]


def test_template_planned_flag_and_unknown_columns_kept_as_notes():
    _, conv = _convert("mes_csv")
    assert [s.planned for s in conv.stops] == [False, False, True, False]
    t = pr.BY_KEY["maintainx"]
    m = pr.mapping_for(t, list(t.mapping) + ["Vendor"])
    assert m["Vendor"] == "notes" and m["Asset"] == "machine"        # an extra column is kept, not dropped


def test_a_template_needs_all_of_its_headers():
    t = pr.BY_KEY["fiix"]
    assert pr.match_template([h for h in t.mapping if h != "Asset"]) is None
    assert pr.match_template(["Foo", "Bar"]) is None
    assert pr.match_template([h.upper() for h in t.mapping]) is t     # header case does not matter


def test_every_template_has_its_fixture_and_a_distinct_key():
    assert len({t.key for t in pr.TEMPLATES}) == len(pr.TEMPLATES) == 8
    assert {t.key for t in pr.TEMPLATES if t.group == "cmms"} == {"maintainx", "fiix", "upkeep", "limble", "sap_pm"}
    assert all((FIX / t.sample).is_file() for t in pr.TEMPLATES)


def _ready(**kw):
    base = dict(today=TODAY, stop_count=100, first_stop=date(2026, 11, 1), last_stop=date(2026, 11, 14),
                stops_with_reason=80, owners=("Dana Ruiz",), kpis_trusted=3, kpis_total=4, shift_count=3,
                baseline_locked_on=date(2026, 11, 20))
    return pr.check(pr.PilotReadyInput(**{**base, **kw}))


def _item(r, key):
    return next(i for i in r.items if i.key == key)


def test_all_six_pass_at_the_thresholds():
    r = _ready()
    assert r.ready and r.passed == r.total == 6 and all(i.fix is None for i in r.items)
    assert _item(r, "stop_days").number == "14 days of stops"


def test_stop_days_rule():
    assert not _item(_ready(last_stop=date(2026, 11, 13)), "stop_days").passed         # 13 days
    r = _ready(last_stop=date(2026, 11, 13))
    assert "1 more day" in _item(r, "stop_days").fix and not r.ready
    n = _item(_ready(stop_count=0, first_stop=None, last_stop=None), "stop_days")
    assert not n.passed and n.number == "no stops yet"


def test_reason_coverage_rule_is_floored():
    assert _item(_ready(stops_with_reason=80), "reason_coverage").passed
    assert not _item(_ready(stop_count=1000, stops_with_reason=799), "reason_coverage").passed   # 79.9% is not 80%
    assert _item(_ready(stop_count=1000, stops_with_reason=799), "reason_coverage").number == "79% of 1000 stops have a reason"
    assert not _item(_ready(stop_count=0, stops_with_reason=0), "reason_coverage").passed


def test_owner_rule():
    assert not _item(_ready(owners=()), "owner").passed
    assert _item(_ready(owners=("A", "B")), "owner").number == "A, B"


def test_data_trust_rule():
    assert _item(_ready(kpis_trusted=3, kpis_total=4), "data_trust").passed           # 75%
    r = _item(_ready(kpis_trusted=2, kpis_total=4), "data_trust")
    assert not r.passed and r.number == "50% (2 of 4 KPIs trusted)" and "data-quality" in r.fix_to
    assert not _item(_ready(kpis_trusted=0, kpis_total=0), "data_trust").passed       # nothing to trust yet


def test_shift_calendar_and_baseline_rules():
    assert not _item(_ready(shift_count=0), "shift_calendar").passed
    r = _item(_ready(baseline_locked_on=None), "baseline")
    assert not r.passed and r.number == "not locked" and "Lock the baseline" in r.fix


def test_status_and_days_since_first_data():
    assert pr.days_since_first_data(date(2026, 11, 20), TODAY) == 11
    assert pr.days_since_first_data(None, TODAY) is None
    assert pr.line_status(_ready(), has_data=True) == "ready"
    assert pr.line_status(_ready(owners=()), has_data=True) == "in_progress"
    assert pr.line_status(pr.check(pr.PilotReadyInput(today=TODAY)), has_data=False) == "no_data"
    assert pr.check(pr.PilotReadyInput(today=TODAY)).passed == 0
