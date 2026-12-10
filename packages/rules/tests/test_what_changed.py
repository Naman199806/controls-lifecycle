"""What changed this week, and why (brief 157). Synthetic line, no database, no LLM.

The scenario: a filling line whose week ends Thursday Dec 10, 2026. In each of the 4 baseline weeks the Filler
stops twice on E-101 (30 min each) and the Capper four times on S-02 (38 min each): 212 min a week. This week the
Filler stops six times on E-101 and the Capper three times (113 min): 293 min. A PLC change on the Filler on Dec 3
touched rung 14, imported by J. Diaz.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import what_changed as wc
from rules.impact import ImpactStop

AS_OF = date(2026, 12, 10)
WEEK_START = datetime(2026, 12, 4, tzinfo=timezone.utc)
BASE_START = datetime(2026, 11, 6, tzinfo=timezone.utc)


def stop(at: datetime, minutes, machine="Filler", fault="E-101", ref=None) -> ImpactStop:
    end = None if minutes is None else at + timedelta(minutes=minutes)
    return ImpactStop(start=at, end=end, machine=machine, fault_code=fault,
                      ref=ref or f"stop:{machine}:{fault}:{at:%m%d%H%M}")


def baseline_weeks(per_week: int, minutes: float, machine: str, fault: str, hour: int) -> list[ImpactStop]:
    out = []
    for wk in range(4):
        for i in range(per_week):
            out.append(stop(BASE_START + timedelta(days=7 * wk + i % 7, hours=hour + 2 * (i // 7)), minutes, machine, fault))
    return out


def this_week(n: int, minutes, machine: str, fault: str, hour: int, first_day: int = 0) -> list[ImpactStop]:
    mins = minutes if isinstance(minutes, list) else [minutes] * n
    return [stop(WEEK_START + timedelta(days=first_day + i % 7, hours=hour + 2 * (i // 7)), mins[i], machine, fault)
            for i in range(n)]


def scenario() -> list[ImpactStop]:
    return (baseline_weeks(2, 30, "Filler", "E-101", 8) + baseline_weeks(4, 38, "Capper", "S-02", 14)
            + this_week(6, 30, "Filler", "E-101", 8) + this_week(3, [38, 38, 37], "Capper", "S-02", 14))


PLC = wc.WhatChangedPlcChange(ref="plc_change:p1", machine="Filler", at=datetime(2026, 12, 3, 15, tzinfo=timezone.utc),
                              rungs=(14,), citations=("MainProgram/Faults rung 14",), by="J. Diaz")


def by_key(r: wc.WhatChangedResult) -> dict[str, wc.WhatChangedChange]:
    return {c.key: c for c in r.changes}


# ---- the card in the brief ---------------------------------------------------------------------------

def test_the_brief_card_downtime_up_with_a_fault_and_a_plc_change():
    r = wc.compute(as_of=AS_OF, stops=scenario(), plc_changes=[PLC], line="Line 2")
    assert r.week.start == date(2026, 12, 4) and r.week.end == AS_OF and r.baseline.start == date(2026, 11, 6)
    assert r.baseline.days == 28 and r.stops_week == 9 and r.stops_baseline == 24
    assert r.card.text == ("Downtime up 38% (212 to 293 min): Filler E-101 tripled after a PLC change on Dec 3 "
                           "(rung 14, by J. Diaz).")
    assert r.card.change_key == "line|downtime"
    assert r.card.driver_refs == ["stop:Filler:E-101:12040800", "plc_change:p1"]
    d = by_key(r)["line|downtime"]
    assert (d.before, d.after, d.pct, d.direction) == (212.0, 293.0, 38.2, "up")
    assert [x.kind for x in d.drivers] == ["fault_code", "plc_change"]
    assert d.no_driver is None and len(d.refs) == 9


def test_only_the_changes_that_pass_are_listed():
    r = wc.compute(as_of=AS_OF, stops=scenario(), plc_changes=[PLC])
    # MTTR 35.3 -> 32.6 (-7.7%), repeat stops 5.5 -> 7 (+27%), Capper 4 -> 3 (-25%): none passes
    assert list(by_key(r)) == ["line|downtime", "machine|FILLER", "fault|FILLER|E-101"]
    f = by_key(r)["fault|FILLER|E-101"]
    assert (f.before, f.after, f.stops_after, f.headline) == (2.0, 6.0, 6, "E-101 on Filler tripled (2 to 6 stops a week)")
    assert f.drivers[0].kind == "plc_change" and f.drivers[0].rungs == [14] and f.drivers[0].by == "J. Diaz"


# ---- thresholds ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("kw, ok", [
    (dict(stops_before=2, stops_after=2, before=100, after=200, minutes=True), False),     # too few stops
    (dict(stops_before=2, stops_after=3, before=2, after=3, minutes=False), True),          # +50%, 3 stops
    (dict(stops_before=10, stops_after=13, before=10, after=13, minutes=False), True),      # exactly 30%
    (dict(stops_before=10, stops_after=12.9, before=10, after=12.9, minutes=False), False),  # 29%
    (dict(stops_before=10, stops_after=10, before=400, after=460, minutes=True), True),     # +15%, +60 min
    (dict(stops_before=10, stops_after=10, before=400, after=459, minutes=True), False),    # +59 min
    (dict(stops_before=10, stops_after=10, before=10, after=12, minutes=False), False),     # counts: no 60-min rule
    (dict(stops_before=0, stops_after=3, before=0, after=3, minutes=False), True),          # up from none
    (dict(stops_before=5, stops_after=5, before=5, after=5, minutes=False), False),         # no change
])
def test_threshold(kw, ok):
    assert wc.threshold(**kw)[0] is ok


def test_a_fault_that_doubled_on_two_stops_is_not_a_change():
    stops = baseline_weeks(1, 30, "Filler", "E-7", 8) + this_week(2, 30, "Filler", "E-7", 8)
    r = wc.compute(as_of=AS_OF, stops=stops)
    assert r.changes == [] and r.card.text == wc.NO_CHANGE and r.card.change_key is None


def test_sixty_minutes_counts_for_downtime_under_thirty_percent():
    # 10 stops a week of 40 min (400) -> 10 stops of 46 min (460): +15%, +60 min
    stops = baseline_weeks(10, 40, "Labeler", "L-1", 1) + this_week(10, 46, "Labeler", "L-1", 1)
    r = wc.compute(as_of=AS_OF, stops=stops)
    keys = list(by_key(r))
    assert "line|downtime" in keys and "line|mttr" not in keys       # MTTR +6 min, +15%: no
    assert by_key(r)["line|downtime"].headline == "Downtime up 15% (400 to 460 min)"


def test_a_fall_is_a_change_too():
    stops = baseline_weeks(6, 30, "Filler", "E-101", 8) + this_week(2, 30, "Filler", "E-101", 8)
    r = wc.compute(as_of=AS_OF, stops=stops)
    d = by_key(r)["line|downtime"]
    assert d.direction == "down" and d.headline == "Downtime down 67% (180 to 60 min)"
    assert by_key(r)["fault|FILLER|E-101"].headline == "E-101 on Filler down 67% (6 to 2 stops a week)"


def test_stops_with_no_end_are_left_out():
    stops = scenario() + [stop(WEEK_START + timedelta(days=2, hours=20), None, ref="stop:open")]
    r = wc.compute(as_of=AS_OF, stops=stops)
    assert r.excluded_missing_end == 1 and r.stops_week == 9
    assert "stop:open" not in by_key(r)["line|downtime"].refs


# ---- drivers -------------------------------------------------------------------------------------------

def _plc(days_before_rise: float, machine="Filler", ref="plc_change:x"):
    rise = WEEK_START + timedelta(hours=8)                # first E-101 stop of the week
    return wc.WhatChangedPlcChange(ref=ref, machine=machine, at=rise - timedelta(days=days_before_rise), rungs=(3, 14))


@pytest.mark.parametrize("change, linked", [
    (_plc(1), True), (_plc(7), True), (_plc(7.01), False), (_plc(-0.5), False),   # 7 days before, never after
    (_plc(1, machine="Capper"), False),                                           # another machine
])
def test_plc_change_driver_window(change, linked):
    r = wc.compute(as_of=AS_OF, stops=scenario(), plc_changes=[change])
    f = by_key(r)["fault|FILLER|E-101"]
    assert any(d.kind == "plc_change" for d in f.drivers) is linked
    if not linked:
        assert f.no_driver == wc.NO_DRIVER


def test_plc_driver_text_with_two_rungs_and_no_name():
    r = wc.compute(as_of=AS_OF, stops=scenario(), plc_changes=[_plc(2)])
    d = by_key(r)["fault|FILLER|E-101"].drivers[0]
    assert d.text == "PLC change on Filler on Dec 2 (rungs 3 and 14)" and d.by is None
    assert r.card.text == "Downtime up 38% (212 to 293 min): Filler E-101 tripled after a PLC change on Dec 2 (rungs 3 and 14)."


def test_part_swap_driver():
    swap = wc.WhatChangedPartSwap(ref="work_order:w9", machine="Filler", at=datetime(2026, 12, 2, 10, tzinfo=timezone.utc),
                                  part="1756-IB16", work_order="WO-1042")
    old = wc.WhatChangedPartSwap(ref="work_order:w1", machine="Filler", at=datetime(2026, 11, 20, tzinfo=timezone.utc),
                                 part="1756-OB16")
    r = wc.compute(as_of=AS_OF, stops=scenario(), part_swaps=[swap, old])
    f = by_key(r)["fault|FILLER|E-101"]
    assert [(d.kind, d.ref, d.part) for d in f.drivers] == [("part_swap", "work_order:w9", "1756-IB16")]
    assert f.drivers[0].text == "Part swap on Filler on Dec 2 (1756-IB16, work order WO-1042)"
    assert r.card.text.endswith("Filler E-101 tripled after a part swap on Dec 2 (1756-IB16).")


def test_fault_code_driver_on_the_line_and_machine_changes():
    r = wc.compute(as_of=AS_OF, stops=scenario())
    fd = by_key(r)["machine|FILLER"].drivers[0]
    assert fd.kind == "fault_code" and fd.fault_code == "E-101" and fd.machine == "Filler"
    assert fd.ref == "stop:Filler:E-101:12040800" and fd.day == date(2026, 12, 4)
    assert fd.text == "E-101 on Filler: 6 stops this week, 2 in an average baseline week"
    assert r.card.text == "Downtime up 38% (212 to 293 min): Filler E-101 tripled."


def test_new_shift_driver_only_when_the_baseline_has_shifts():
    runs = [wc.WhatChangedRun(ref=f"run:b{i}", start=BASE_START + timedelta(days=i), shift="Early") for i in range(20)]
    runs += [wc.WhatChangedRun(ref="run:w1", start=WEEK_START + timedelta(days=1, hours=22), shift="Night"),
             wc.WhatChangedRun(ref="run:w2", start=WEEK_START + timedelta(days=2, hours=22), shift="Night")]
    stops = baseline_weeks(2, 30, "Capper", "S-02", 14) + this_week(6, 30, "Capper", "S-02", 23, first_day=1)
    r = wc.compute(as_of=AS_OF, stops=stops, runs=runs)
    f = by_key(r)["fault|CAPPER|S-02"]
    assert [(d.kind, d.ref, d.text) for d in f.drivers] == [("new_shift", "run:w1", "New shift (Night) from Dec 5")]
    assert r.card.text == "Downtime up 200% (60 to 180 min): Capper S-02 tripled."
    no_shift = [wc.WhatChangedRun(ref=x.ref, start=x.start) for x in runs[:20]] + runs[20:]
    r2 = wc.compute(as_of=AS_OF, stops=stops, runs=no_shift)
    assert all(d.kind != "new_shift" for c in r2.changes for d in c.drivers)


def test_new_product_driver():
    runs = [wc.WhatChangedRun(ref="run:b", start=BASE_START, product="Cola 500 ml"),
            wc.WhatChangedRun(ref="run:w", start=WEEK_START + timedelta(days=3), product="Cola 1 l")]
    stops = scenario()
    r = wc.compute(as_of=AS_OF, stops=stops, runs=runs)
    d = by_key(r)["line|downtime"]
    assert ("new_product", "run:w") in [(x.kind, x.ref) for x in d.drivers]


def test_no_driver_found_in_the_records():
    stops = baseline_weeks(2, 30, "Filler", None, 8) + this_week(6, 30, "Filler", None, 8)
    r = wc.compute(as_of=AS_OF, stops=stops)
    d = by_key(r)["line|downtime"]
    assert d.drivers == [] and d.no_driver == "No driver found in the records."
    assert r.card.text == "Downtime up 200% (60 to 180 min). No driver found in the records."


def test_plc_change_alone_explains_a_machine_change_and_names_the_machine_on_the_line():
    stops = baseline_weeks(2, 30, "Filler", None, 8) + this_week(6, 30, "Filler", None, 8)
    r = wc.compute(as_of=AS_OF, stops=stops, plc_changes=[PLC])
    assert r.card.text == ("Downtime up 200% (60 to 180 min): After a PLC change on Filler on Dec 3 "
                           "(rung 14, by J. Diaz).")


# ---- brief 154 adapter ---------------------------------------------------------------------------------

def test_suggestion_cites_records_and_dedupes_by_week():
    r = wc.compute(as_of=AS_OF, stops=scenario(), plc_changes=[PLC], line="Line 2")
    s = wc.suggestion(r, line_href="/lines/abc")
    assert s is not None and s.kind == "what_changed" and s.title == r.card.text
    assert s.dedupe_key == "what_changed|LINE 2|line|downtime|2026-12-10" and s.action_href == "/lines/abc"
    assert "plc_change:p1" in s.cites and "stop:Filler:E-101:12040800" in s.cites
    assert s.why.startswith("A fixed rule (what-changed-1): ")
    assert wc.suggestion(wc.compute(as_of=AS_OF, stops=[]), line_href="/x") is None


def test_result_is_deterministic():
    a = wc.compute(as_of=AS_OF, stops=scenario(), plc_changes=[PLC])
    b = wc.compute(as_of=AS_OF, stops=list(reversed(scenario())), plc_changes=[PLC])
    assert a.model_dump() == b.model_dump()
