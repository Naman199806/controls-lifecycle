"""Brief 219: the roll-up maths. Weighted by planned production time, untrusted data left out, fixed help rules."""
from __future__ import annotations

from api import rollup_rules as r


def line(name="L1", plant="p1", *, oee=0.6, ppt=1000.0, weeks=None, reasons=(), has_data=True, coverage=None,
         overdue=0, downtime=100.0, recovered=0, **kw) -> r.LineFacts:
    weeks = weeks if weeks is not None else [(oee, ppt)] * 5
    return r.LineFacts(
        line_id=name, line_name=name, plant_id=plant, plant_name=plant.upper(), week="2026-W50",
        availability=oee, performance=oee, quality=oee, oee=oee, ppt_minutes=ppt, weeks=tuple(weeks),
        downtime_minutes=downtime, with_reason_minutes=(coverage or 0) * downtime / 100, coverage_pct=coverage,
        recovered_minutes=recovered, trust_reasons=tuple(reasons), has_data=has_data, sample=False,
        open_tickets=overdue, overdue_tickets=overdue, projects_at_risk=0, **kw)


def test_totals_are_weighted_by_planned_time_not_averaged():
    got = r.totals([line("big", oee=0.8, ppt=9000), line("small", oee=0.2, ppt=1000)])
    assert got["oee"] == 0.74                       # (0.8*9000 + 0.2*1000) / 10000, not the plain average 0.5
    assert got["planned_minutes"] == 10000 and got["downtime_minutes"] == 200


def test_untrusted_lines_are_left_out_and_named():
    got = r.totals([line("good", oee=0.7), line("bad", oee=0.1, reasons=["Sample data: not from your plant"], downtime=999)])
    assert got["oee"] == 0.7 and got["downtime_minutes"] == 100 and got["lines_counted"] == 1
    assert got["excluded"] == [{"line_id": "bad", "name": "bad", "plant_name": "P1",
                                "reasons": ["Sample data: not from your plant"]}]


def test_line_without_any_data_is_listed_but_does_not_distrust_the_plant():
    lines = [line("good"), line("empty", has_data=False, oee=None, ppt=0, reasons=["No production counts for this week"])]
    assert r.line_status(lines[1]) == "no_data"
    assert r.plant_trust(lines) == (True, [])
    assert r.totals(lines)["no_data"] == ["empty"]


def test_company_excludes_a_whole_plant_with_any_untrusted_line():
    lines = [line("a", "p1", oee=0.8), line("b", "p2", oee=0.2), line("c", "p2", oee=0.4, reasons=["gap"])]
    out = r.company(lines)
    assert out["totals"]["oee"] == 0.8
    p2 = next(p for p in out["plants"] if p["plant_id"] == "p2")
    assert p2["trusted"] is False and p2["trust_reasons"] == ["c: gap"]
    assert p2["totals"]["oee"] == 0.3               # its own row still shows all its data, flagged
    assert [p["plant_id"] for p in out["excluded_plants"]] == ["p2"]


def test_no_trusted_data_gives_no_total_never_zero():
    got = r.totals([line("bad", reasons=["x"])])
    assert got["oee"] is None and got["planned_minutes"] == 0 and got["coverage_pct"] is None


def test_trend_is_weighted_per_week():
    a = line("a", weeks=[(0.5, 100), (0.8, 900), (None, 0), (0.6, 500), (0.6, 500)])
    b = line("b", weeks=[(0.5, 100), (0.2, 100), (None, 0), (0.6, 500), (0.6, 500)])
    assert r.totals([a, b])["trend"] == [0.74, None, 0.6, 0.6]        # the last four weeks, oldest first


def test_help_when_oee_fell_three_points_in_both_of_the_last_two_weeks():
    def flags(vals):
        return [f["kind"] for f in r.help_flags(line(weeks=[(v, 1000) for v in vals]))]

    assert "oee_fall" in flags([0.70, 0.70, 0.70, 0.67, 0.66])
    assert "oee_fall" not in flags([0.70, 0.70, 0.70, 0.71, 0.60])     # one bad week only
    assert "oee_fall" not in flags([0.70, 0.70, 0.70, 0.68, 0.68])     # 2 points
    assert "oee_fall" not in flags([0.70, 0.70, 0.70, None, 0.50])     # no data is not a fall
    assert "oee_fall" not in flags([None, None, None, 0.50, 0.50])     # nothing to compare with


def test_help_for_low_coverage_and_overdue_tickets_each_with_a_reason():
    got = r.help_flags(line(coverage=79.9, overdue=3))
    assert [f["kind"] for f in got] == ["coverage", "overdue"]
    assert "80%" in got[0]["reason"] and "3 overdue" in got[1]["reason"]
    assert r.help_flags(line(coverage=80.0, overdue=2)) == []
    assert r.help_flags(line(coverage=None, overdue=0)) == []          # no downtime: nothing to cover


def test_biggest_losses_sum_minutes_and_name_the_lines():
    a = line("a", losses={"equipment_failure": 30.0, "setup_adjustment": 5.0}, reasons_minutes={"Jam": 30.0})
    b = line("b", "p2", losses={"equipment_failure": 50.0, "planned_stop": 400.0}, reasons_minutes={"Jam": 10.0, "No film": 40.0})
    got = r.biggest_losses([a, b])
    assert [x["key"] for x in got["big_losses"]] == ["equipment_failure", "setup_adjustment"]   # planned stops are no loss
    top = got["big_losses"][0]
    assert top["minutes"] == 80 and [(l["line_name"], l["minutes"]) for l in top["lines"]] == [("b", 50), ("a", 30)]
    assert [(x["label"], x["minutes"]) for x in got["reasons"]] == [("Jam", 40), ("No film", 40)]
    assert got["total_minutes"] == 85


def test_access_rules():
    assert r.visible_plants(["p1", "p2"], is_admin=True, is_operations=False, role=None, team_plants=set()) == ["p1", "p2"]
    assert r.visible_plants(["p1", "p2"], is_admin=False, is_operations=True, role=None, team_plants=set()) == ["p1", "p2"]
    assert r.visible_plants(["p1", "p2"], is_admin=False, is_operations=False, role="manager", team_plants={"p2"}) == ["p2"]
    assert r.visible_plants(["p1", "p2"], is_admin=False, is_operations=False, role="maintenance", team_plants={"p2"}) == []
    assert r.company_allowed(is_admin=False, is_operations=True) and r.company_allowed(is_admin=True, is_operations=False)
    assert not r.company_allowed(is_admin=False, is_operations=False)


def test_totals_are_the_formula_over_summed_parts_not_a_weighted_mean_of_percentages():
    """Brief 273: a long line with a poor run rate and a short one with a good rate. Performance is ideal time over run
    time summed, so the line that ran longer counts more than its planned time says."""
    big = line("big", oee=0.5, ppt=1000, parts=dict(planned_production_minutes=1000, run_minutes=900, ideal_minutes=360,
                                                   good_count=900, total_count=1000))
    small = line("small", oee=0.9, ppt=500, parts=dict(planned_production_minutes=500, run_minutes=250, ideal_minutes=240,
                                                      good_count=480, total_count=500))
    got = r.totals([big, small])
    assert got["availability"] == round(1150 / 1500, 6)
    assert got["performance"] == round(600 / 1150, 6)            # not (0.4*1000 + 0.96*500) / 1500
    assert got["quality"] == round(1380 / 1500, 6)
    assert got["oee"] == round(1150 / 1500 * 600 / 1150 * 1380 / 1500, 6)
