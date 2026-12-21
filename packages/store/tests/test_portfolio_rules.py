"""Portfolio comparison without a database (brief 301): three SAMPLE plants, like-for-like marks, ranks, plant figures, CSV.
Every figure is synthetic."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from store import portfolio as P

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
CUR = "kpi-library-2026.1"


def parts(planned, run, ideal, good, total):
    return {"planned_production_minutes": planned, "run_minutes": run, "ideal_minutes": ideal, "good_count": good,
            "total_count": total}


def line(lid, plant, oee_parts, *, name=None, plant_name=None, trust=(), definition=None, last=NOW - timedelta(hours=2),
         top=("Equipment failure", 120.0), critical=0, has_data=True, n=13):
    wp = tuple(oee_parts for _ in range(n))
    value = P._parts_oee([oee_parts])
    return P.LineIn(line_id=lid, line_name=name or lid, plant_id=plant, plant_name=plant_name or plant, sample=True,
                    has_data=has_data, trust_reasons=tuple(trust), oee=value, weeks=tuple(value for _ in range(n)),
                    week_parts=wp, top_loss=top, critical_open=critical, last_data_at=last, definition_id=definition)


A = parts(1000, 900, 810, 790, 800)         # 0.9 * 0.9 * 0.9875
B = parts(1000, 800, 640, 630, 640)         # 0.8 * 0.8 * 0.984375
C = parts(1000, 700, 490, 480, 490)

SAMPLE = [
    line("a1", "akron", A, name="Filler 1", plant_name="Akron", critical=2),
    line("a2", "akron", B, name="Packer 2", plant_name="Akron", top=("Minor stops", 60.0)),
    line("d1", "dayton", C, name="Extruder 1", plant_name="Dayton"),
    line("d2", "dayton", A, name="Extruder 2", plant_name="Dayton", definition="kpi-library-2025.4"),   # other definition
    line("t1", "toledo", B, name="Blow moulder", plant_name="Toledo", last=NOW - timedelta(days=5)),    # stale
    line("t2", "toledo", A, name="Capper", plant_name="Toledo", trust=("No data on 2 weekdays",)),      # untrusted
]


def run(lines=SAMPLE, weeks=13):
    return P.compare(lines, current_definition=CUR, now=NOW, weeks=weeks)


def test_only_like_for_like_lines_are_ranked_and_the_rest_are_marked_with_a_reason():
    _, out = run()
    by = {x.base.line_id: x for x in out}
    assert {k: v.rank for k, v in by.items()} == {"a1": 1, "a2": 2, "d1": 3, "d2": None, "t1": None, "t2": None}
    assert [m.kind for m in by["d2"].marks] == ["definition"] and "kpi-library-2025.4" in by["d2"].marks[0].reason
    assert [m.kind for m in by["t1"].marks] == ["stale"] and "5 days ago" in by["t1"].marks[0].reason
    assert [m.kind for m in by["t2"].marks] == ["untrusted"] and "No data on 2 weekdays" in by["t2"].marks[0].reason
    assert by["t1"].freshness == "stale" and by["a1"].freshness == "fresh"


def test_a_line_can_carry_several_marks_and_no_data_is_marked_not_ranked():
    f = replace(line("x", "akron", A, plant_name="Akron", definition="old", last=None, has_data=False), oee=None)
    marks = P.line_marks(f, current_definition=CUR, now=NOW)
    assert [m.kind for m in marks] == ["no_data", "definition"]
    stale_unknown = line("y", "akron", A, last=None)
    assert [m.kind for m in P.line_marks(stale_unknown, current_definition=CUR, now=NOW)] == ["stale"]


def test_plants_use_comparable_lines_only_and_are_ranked_by_the_summed_parts_not_an_average_of_percentages():
    plants, _ = run()
    by = {p.plant_name: p for p in plants}
    assert [p.plant_name for p in plants] == ["Akron", "Dayton", "Toledo"]
    both = P._parts_oee([A, B])
    assert by["Akron"].oee == both and both != round((P._parts_oee([A]) + P._parts_oee([B])) / 2, 6)
    assert by["Dayton"].oee == P._parts_oee([C])           # Extruder 2 is on another definition: left out
    assert by["Toledo"].oee is None and by["Toledo"].rank is None           # no comparable line at all
    assert by["Toledo"].marks[0].kind == "no_comparable"
    assert (by["Akron"].rank, by["Dayton"].rank) == (1, 2)
    assert by["Dayton"].marks[0].kind == "partial" and "1 of 2" in by["Dayton"].marks[0].reason


def test_plant_figures_top_loss_critical_work_and_freshness():
    plants, _ = run()
    akron = next(p for p in plants if p.plant_name == "Akron")
    assert akron.top_loss == ("Equipment failure", 120.0)       # Packer's 60 min of minor stops is smaller
    assert akron.critical_open == 2 and akron.ranked_lines == 2
    toledo = next(p for p in plants if p.plant_name == "Toledo")
    assert toledo.last_data_at == NOW - timedelta(hours=2)      # newest of its lines


def test_trend_windows_are_the_last_4_and_13_weeks_oldest_first():
    plants4, _ = run(weeks=4)
    plants13, _ = run(weeks=13)
    assert len(plants4[0].weeks) == 4 and len(plants13[0].weeks) == 13
    shifting = replace(SAMPLE[0], weeks=(0.5,) * 9 + (0.6, 0.7, 0.8, 0.9), week_parts=((parts(1000, 500, 250, 250, 250),) * 9
                                                                                         + (A,) * 4))
    got, _ = P.compare([shifting], current_definition=CUR, now=NOW, weeks=13)
    assert got[0].weeks[-4:] == (P._parts_oee([A]),) * 4 and got[0].weeks[0] is not None
    assert P.change_points([0.5, 0.6, 0.7, 0.9], 4) == 40.0
    assert P.change_points([0.5, None, 0.7, 0.9], 3) is None
    assert P.change_points([0.9], 4) is None


def test_ties_share_a_rank_and_missing_values_are_not_ranked():
    assert P._rank([("a", 0.8), ("b", 0.8), ("c", 0.7), ("d", None)]) == {"a": 1, "b": 1, "c": 3}


def test_the_comparison_never_carries_a_person():
    plants, lines = run()
    fields = {f for x in lines for f in vars(x.base)} | {f for p in plants for f in vars(p)}
    assert not {f for f in fields if "user" in f or "person" in f or "owner" in f or "assignee" in f}


def test_csv_cells_are_quoted_and_formulas_are_defused():
    assert P.csv_cell('Line "A", one') == '"Line ""A"", one"'
    assert P.csv_cell("=HYPERLINK(1)") == "\"'=HYPERLINK(1)\""
    assert P.csv_cell("-1+2") == "\"'-1+2\""
    assert P.csv_cell(None) == '""'
