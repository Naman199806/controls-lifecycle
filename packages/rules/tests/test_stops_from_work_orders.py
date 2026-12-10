"""Stops found in work orders (brief 149). Synthetic MaintainX-, Fiix- and Maximo-style exports only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from rules import stops_from_work_orders as sw

FIX = Path(__file__).parent / "fixtures" / "stops_from_wo"
LINE = ["Filler", "Capper", "Labeler", "Case packer"]


def t(day: int, hh: int, mm: int = 0) -> datetime:
    return datetime(2026, 11, day, hh, mm, tzinfo=timezone.utc)


def wo(id_="W1", **kw) -> sw.WorkOrderRecord:
    kw.setdefault("opened_at", t(2, 2, 14))
    kw.setdefault("asset", "Filler")
    return sw.WorkOrderRecord(id=id_, **kw)


def derive(name: str, **kw) -> sw.Derivation:
    read = sw.read_export((FIX / name).read_bytes())
    return sw.derive_stops(read.records, line_assets=LINE, **kw)


def rules_of(c: sw.Classification) -> set[str]:
    return {r.rule for r in c.reasons}


# ---- classification ---------------------------------------------------------------------------------

@pytest.mark.parametrize("type_text", ["CM", "EM", "Corrective", "Emergency", "Breakdown", "Correctivo", "Avería",
                                       "Unplanned", "Damage, Corrective"])
def test_breakdown_types(type_text):
    c = sw.classify(wo(type_text=type_text, title="Replace bolt"))
    assert c.is_breakdown and "type" in rules_of(c)


@pytest.mark.parametrize("priority", ["Emergency", "Urgente", "Critical", "Emergencia"])
def test_urgent_priority_is_a_signal(priority):
    c = sw.classify(wo(priority=priority, title="Look at the guard"))
    assert c.is_breakdown and rules_of(c) == {"priority"}


@pytest.mark.parametrize("title", ["Filler down", "Line stopped", "Star wheel jammed", "Servo fault",
                                   "Breaker tripped", "Won't start after changeover", "Capper not running"])
def test_english_stop_words(title):
    c = sw.classify(wo(title=title))
    assert c.is_breakdown
    assert any("English stop word" in r.text for r in c.reasons)


@pytest.mark.parametrize("title", ["Llenadora no arranca", "Máquina parada", "Atasco en la estrella",
                                   "Se disparó el térmico", "Avería en el variador", "Etiquetadora detenida"])
def test_spanish_stop_words_accents_ignored(title):
    c = sw.classify(wo(title=title))
    assert c.is_breakdown
    assert any("Spanish stop word" in r.text for r in c.reasons)


def test_words_are_whole_words():
    # "downstream", "jamb", "trip" inside "tripod" must not fire
    assert not sw.classify(wo(title="Move tripod for downstream camera jamb")).is_breakdown


def test_words_in_notes_count_and_name_where_they_were():
    c = sw.classify(wo(title="Call out", notes="Found the conveyor jammed"))
    assert c.is_breakdown
    assert any(r.text.startswith("notes says") for r in c.reasons)


@pytest.mark.parametrize("kw,rule", [
    ({"type_text": "PM"}, "type"), ({"type_text": "Preventive"}, "type"), ({"type_text": "Inspección"}, "type"),
    ({"pm_ref": "PM200"}, "pm_schedule"), ({"pm_ref": "Weekly"}, "pm_schedule"),
])
def test_planned_work_is_never_a_breakdown_even_with_stop_words(kw, rule):
    c = sw.classify(wo(title="Filler down for PM", **kw))
    assert not c.is_breakdown
    assert any(r.rule == rule and not r.for_breakdown for r in c.reasons)


@pytest.mark.parametrize("pm_ref", ["", "None", "n/a", "0", "-"])
def test_empty_pm_values_are_not_a_schedule(pm_ref):
    assert sw.classify(wo(title="Filler down", pm_ref=pm_ref)).is_breakdown


def test_asset_must_be_on_the_line_when_the_line_is_given():
    c = sw.classify(wo(asset="BOILER", title="Burner tripped"), line_assets=LINE)
    assert not c.is_breakdown and "asset_not_on_line" in rules_of(c)
    # spelled differently in the CMMS, same asset
    assert sw.classify(wo(asset="CASE-PACKER", title="jammed"), line_assets=LINE).is_breakdown
    # no line given: nothing to check against
    assert sw.classify(wo(asset="BOILER", title="Burner tripped")).is_breakdown


def test_no_asset_no_stop():
    c = sw.classify(wo(asset=None, title="Something jammed"))
    assert not c.is_breakdown and "no_asset" in rules_of(c)


def test_no_signal_says_so():
    c = sw.classify(wo(title="Clean sensor lens", type_text="Other", priority="Low"))
    assert not c.is_breakdown and rules_of(c) == {"no_signal"}


# ---- duration -------------------------------------------------------------------------------------

def test_downtime_field_is_trusted_first_and_counts_from_started():
    o = sw.time_order(wo(downtime_minutes=45, started_at=t(3, 10, 5), completed_at=t(3, 11, 30)))
    assert (o.method, o.start, o.end) == ("downtime_field", t(3, 10, 5), t(3, 10, 50))


def test_downtime_field_without_started_counts_from_opened():
    o = sw.time_order(wo(opened_at=t(3, 10), downtime_minutes=30))
    assert (o.method, o.start, o.end) == ("downtime_field", t(3, 10), t(3, 10, 30))


def test_zero_downtime_reads_as_not_filled_in():
    o = sw.time_order(wo(downtime_minutes=0, started_at=t(3, 10), completed_at=t(3, 10, 40)))
    assert o.method == "started_completed" and "downtime 0" in o.note


def test_started_completed_next():
    o = sw.time_order(wo(started_at=t(2, 2, 20), completed_at=t(2, 3, 5)))
    assert (o.method, o.start, o.end) == ("started_completed", t(2, 2, 20), t(2, 3, 5))


def test_opened_completed_capped_last():
    short = sw.time_order(wo(opened_at=t(11, 9), completed_at=t(11, 9, 50)))
    assert (short.method, short.end, short.capped) == ("opened_completed_capped", t(11, 9, 50), False)
    long = sw.time_order(wo(opened_at=t(10, 6), completed_at=t(10, 21)))
    assert (long.method, long.end, long.capped) == ("opened_completed_capped", t(10, 14), True)
    assert "900 min, capped at 480" in long.note
    assert sw.time_order(wo(opened_at=t(10, 6), completed_at=t(10, 21)), cap_minutes=60).end == t(10, 7)


def test_no_end_when_nothing_to_time_it():
    o = sw.time_order(wo(opened_at=t(5, 8)))
    assert (o.method, o.start, o.end) == ("no_end", t(5, 8), None)


def test_started_after_completed_falls_back():
    o = sw.time_order(wo(opened_at=t(3, 9), started_at=t(3, 12), completed_at=t(3, 10)))
    assert o.method == "opened_completed_capped" and o.end == t(3, 10)


# ---- merging ----------------------------------------------------------------------------------------

def test_overlapping_orders_on_one_machine_merge():
    a = wo("A", title="Filler down", started_at=t(2, 2, 20), completed_at=t(2, 3, 5), failure_code="JAM")
    b = wo("B", title="Filler stopped", opened_at=t(2, 2, 30), completed_at=t(2, 3, 40))
    d = sw.derive_stops([b, a])
    assert len(d.stops) == 1
    s = d.stops[0]
    assert (s.start, s.end, s.minutes, s.work_orders) == (t(2, 2, 20), t(2, 3, 40), 80.0, ("A", "B"))
    assert s.methods == ("started_completed", "opened_completed_capped")
    assert s.duration_method == "opened_completed_capped"   # the least trusted part
    assert s.fault_code == "JAM" and s.ref == "wo:A+B"


def test_touching_orders_and_other_machines_do_not_merge():
    a = wo("A", title="down", started_at=t(2, 2), completed_at=t(2, 3))
    b = wo("B", title="down", started_at=t(2, 3), completed_at=t(2, 4))
    c = wo("C", asset="Capper", title="down", started_at=t(2, 2, 30), completed_at=t(2, 3, 30))
    assert len(sw.derive_stops([a, b, c]).stops) == 3


def test_open_order_inside_a_stop_joins_it_else_stands_alone():
    a = wo("A", title="down", started_at=t(2, 2), completed_at=t(2, 3))
    inside = wo("B", title="jam", opened_at=t(2, 2, 30))
    later = wo("C", title="jam", opened_at=t(2, 5))
    d = sw.derive_stops([a, inside, later])
    assert [s.work_orders for s in d.stops] == [("A", "B"), ("C",)]
    assert d.stops[0].duration_method == "started_completed" and d.stops[0].end == t(2, 3)
    assert d.stops[1].duration_method == "no_end" and d.stops[1].end is None


def test_chain_of_overlaps_is_one_stop():
    orders = [wo(f"W{i}", title="jam", started_at=t(2, 2) + timedelta(minutes=20 * i),
                 completed_at=t(2, 2) + timedelta(minutes=20 * i + 30)) for i in range(4)]
    d = sw.derive_stops(orders)
    assert len(d.stops) == 1 and d.stops[0].minutes == 90.0


def test_bad_cap_rejected():
    with pytest.raises(ValueError):
        sw.derive_stops([], cap_minutes=0)


# ---- the three synthetic exports --------------------------------------------------------------------

def test_maximo_style_export():
    read = sw.read_export((FIX / "maximo_style.csv").read_bytes())
    assert read.format == "maximo" and read.rejected == [] and len(read.records) == 7
    wo1003 = next(r for r in read.records if r.id == "WO1003")
    assert (wo1003.downtime_minutes, wo1003.started_at, wo1003.priority) == (45.0, t(3, 10, 5), "2")
    assert next(r for r in read.records if r.id == "WO1002").pm_ref == "PM200"

    d = sw.derive_stops(read.records, line_assets=LINE)
    assert d.line_checked and d.breakdown_orders == 5
    out = {c.work_order_id: c for c in d.considered if not c.is_breakdown}
    assert set(out) == {"WO1002", "WO1005"}
    assert "pm_schedule" in rules_of(out["WO1002"]) and "asset_not_on_line" in rules_of(out["WO1005"])
    got = [(s.machine, s.work_orders, s.duration_method, s.minutes) for s in d.stops]
    assert got == [
        ("FILLER", ("WO1001", "WO1006"), "opened_completed_capped", 80.0),
        ("LABELER", ("WO1003",), "downtime_field", 45.0),
        ("CASEPACKER", ("WO1004",), "started_completed", 15.0),
        ("CAPPER", ("WO1007",), "no_end", None),
    ]


def test_fiix_style_export_with_spanish_notes():
    d = derive("fiix_style.csv")
    assert {c.work_order_id for c in d.considered if not c.is_breakdown} == {"F-3", "F-4"}
    got = {s.work_orders[0]: (s.duration_method, s.minutes, s.capped) for s in d.stops}
    assert got == {"F-1": ("opened_completed_capped", 480.0, True),
                   "F-2": ("opened_completed_capped", 50.0, False),
                   "F-5": ("started_completed", 38.0, False)}
    f1 = next(s for s in d.stops if s.ref == "wo:F-1")
    assert any("Spanish stop word" in r.text for r in f1.reasons)
    f2 = next(c for c in d.considered if c.work_order_id == "F-2")
    assert rules_of(f2) == {"priority", "words"}


def test_maintainx_style_export():
    read = sw.read_export((FIX / "maintainx_style.csv").read_bytes())
    assert read.format == "maintainx" and read.rejected == []
    d = sw.derive_stops(read.records, line_assets=LINE)
    assert {c.work_order_id for c in d.considered if not c.is_breakdown} == {"502"}
    got = [(s.work_orders, s.duration_method, s.minutes) for s in d.stops]
    assert got == [(("501",), "downtime_field", 40.0), (("503", "504"), "started_completed", 50.0),
                   (("505",), "no_end", None)]


def test_unknown_export_still_needs_a_mapping():
    from parser.workorders import WorkOrderParseError
    with pytest.raises(WorkOrderParseError):
        sw.read_export(b"foo,bar\n1,2\n")


# ---- review and the note the pilot report prints ----------------------------------------------------

def test_review_includes_all_but_excluded_and_needs_a_person():
    d = derive("maximo_style.csv")
    r = sw.review(d, ["wo:WO1004", "wo:NOPE"], reviewed_by="  Dana (planner) ")
    assert [s.ref for s in r.excluded] == ["wo:WO1004"]
    assert len(r.included) == 3 and r.unknown_refs == ["wo:NOPE"] and r.reviewed_by == "Dana (planner)"
    assert r.label == "Stops found in work orders"
    with pytest.raises(ValueError):
        sw.review(d, [], reviewed_by=" ")


def test_method_note_names_every_method_used():
    r = sw.review(derive("fiix_style.csv"), [], reviewed_by="Dana")
    assert r.method_note == ("Stops found in work orders (3 stops, not a stop log): 1 timed by work started to "
                             "work completed, 2 timed by opened to completed, capped at 8 hours; 1 capped at "
                             "8 hours.")
    assert sw.method_note([]) == "Stops found in work orders: none confirmed."
    every = sw.review(derive("maximo_style.csv"), [], reviewed_by="Dana").method_note
    assert every.endswith("opened to completed, capped at 8 hours, 1 with no end time, left out of the impact "
                          "numbers.")


def test_derived_stops_have_the_stop_log_shape():
    s = derive("maximo_style.csv").stops[0]
    for name in ("start", "end", "machine", "fault_code", "ref"):
        assert hasattr(s, name)


def test_deterministic():
    a = derive("maintainx_style.csv")
    b = derive("maintainx_style.csv")
    assert a.stops == b.stops and a.considered == b.considered
