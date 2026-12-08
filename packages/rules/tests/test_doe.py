"""rules.doe (brief 106): two-level factorial designs and their analysis, checked against textbook examples.

Montgomery, Design and Analysis of Experiments (8th ed.):
* Example 6.1, 2^2 with three replicates (chemical yield): effects, sums of squares, F and p.
* Example 6.2, 2^4 unreplicated (filtration rate): effects; A, C, D, AC and AD are the active ones.
* Example 8.1, 2^(4-1) with D = ABC on the same process: effects and alias chains, resolution IV.
"""
from __future__ import annotations

import pytest

from rules import doe

FILTRATION = [45, 71, 48, 65, 68, 60, 80, 65, 43, 100, 45, 104, 75, 86, 70, 96]   # standard order (1), a, b, ab ...


def four_factors():
    return [doe.Factor(name="Temperature", low=20, high=40, unit="C"),
            doe.Factor(name="Pressure", low=1, high=2, unit="bar"),
            doe.Factor(name="Concentration", low=2, high=4, unit="%"),
            doe.Factor(name="Stir rate", low=10, high=15, unit="rpm")]


def test_full_factorial_standard_order_and_actual_levels():
    d = doe.make_design(four_factors()[:3], fraction=0, seed=7)
    assert d.runs_count == 8 and d.resolution is None and d.generators == []
    assert [r.coded for r in sorted(d.runs, key=lambda r: r.std_order)][:4] == [
        [-1, -1, -1], [1, -1, -1], [-1, 1, -1], [1, 1, -1]]
    first = min(d.runs, key=lambda r: r.std_order)
    assert first.actual == {"Temperature": 20, "Pressure": 1, "Concentration": 2}
    assert sorted(r.run_order for r in d.runs) == list(range(1, 9))


def test_run_order_is_randomised_but_repeatable_with_the_seed():
    a = doe.make_design(four_factors(), fraction=0, seed=42)
    b = doe.make_design(four_factors(), fraction=0, seed=42)
    c = doe.make_design(four_factors(), fraction=0, seed=43)
    order = lambda d: [r.std_order for r in sorted(d.runs, key=lambda r: r.run_order)]  # noqa: E731
    assert order(a) == order(b)
    assert order(a) != order(c)
    assert order(a) != list(range(1, 17))


@pytest.mark.parametrize("k,p,res,runs", [
    (3, 1, 3, 4), (4, 1, 4, 8), (5, 1, 5, 16), (5, 2, 3, 8), (6, 1, 6, 32), (6, 2, 4, 16), (6, 3, 3, 8),
    (7, 1, 7, 64), (7, 2, 4, 32), (7, 3, 4, 16), (7, 4, 3, 8),
])
def test_fractional_designs_have_the_textbook_resolution(k, p, res, runs):
    fs = [doe.Factor(name=f"F{i}", low=0, high=1) for i in range(k)]
    d = doe.make_design(fs, fraction=p, seed=1)
    assert (d.resolution, d.runs_count) == (res, runs)
    assert len(d.generators) == p
    # every column is balanced and the main effects are mutually orthogonal
    cols = list(zip(*[r.coded for r in d.runs]))
    assert all(sum(c) == 0 for c in cols)
    assert all(sum(x * y for x, y in zip(cols[i], cols[j])) == 0 for i in range(k) for j in range(i + 1, k))


def test_limits():
    with pytest.raises(doe.DoeInputError):
        doe.make_design([doe.Factor(name=f"F{i}", low=0, high=1) for i in range(8)], fraction=0, seed=1)
    with pytest.raises(doe.DoeInputError):
        doe.make_design(four_factors(), fraction=2, seed=1)            # no 2^(4-2) in the table
    with pytest.raises(doe.DoeInputError):
        doe.make_design([doe.Factor(name="A", low=0, high=1), doe.Factor(name="a", low=0, high=1)], fraction=0, seed=1)
    with pytest.raises(ValueError):
        doe.Factor(name="A", low=1, high=1)


def test_unreplicated_2_4_filtration_effects_and_lenth():
    d = doe.make_design(four_factors(), fraction=0, seed=3)
    results = {r.std_order: [FILTRATION[r.std_order - 1]] for r in d.runs}
    a = doe.analyse(d, results, goal="maximize")
    eff = {e.term: e.effect for e in a.effects}
    assert eff["A"] == pytest.approx(21.625) and eff["B"] == pytest.approx(3.125)
    assert eff["C"] == pytest.approx(9.875) and eff["D"] == pytest.approx(14.625)
    assert eff["A:C"] == pytest.approx(-18.125) and eff["A:D"] == pytest.approx(16.625)
    assert eff["A:B"] == pytest.approx(0.125) and eff["C:D"] == pytest.approx(-1.125)
    assert a.method == "lenth" and a.grand_mean == pytest.approx(70.0625)
    active = {e.term for e in a.effects if e.significant}
    assert active == {"A", "C", "D", "A:C", "A:D"}
    pareto = [e.term for e in a.pareto]
    assert pareto[:3] == ["A", "A:C", "A:D"] and a.pareto[-1].cumulative_pct == pytest.approx(100.0)
    # recommended: A high; C low and D high (A:C negative, A:D positive); textbook best is about 100
    rec = a.recommended
    assert rec.coded["Temperature"] == 1 and rec.coded["Concentration"] == -1 and rec.coded["Stir rate"] == 1
    assert rec.actual["Temperature"] == 40 and rec.predicted == pytest.approx(100.0, abs=3)
    assert "B" not in rec.terms_used and "A:C" in rec.terms_used


def test_replicated_2_2_anova_matches_montgomery_6_1():
    fs = [doe.Factor(name="Concentration", low=15, high=25, unit="%"), doe.Factor(name="Catalyst", low=1, high=2)]
    d = doe.make_design(fs, fraction=0, seed=11)
    data = {1: [28, 25, 27], 2: [36, 32, 32], 3: [18, 19, 23], 4: [31, 30, 29]}
    a = doe.analyse(d, data, goal="maximize")
    assert a.method == "anova" and a.error_df == 8
    by = {e.term: e for e in a.effects}
    assert by["A"].effect == pytest.approx(8.333, abs=1e-3) and by["B"].effect == pytest.approx(-5.0)
    assert by["A:B"].effect == pytest.approx(1.667, abs=1e-3)
    assert by["A"].sum_sq == pytest.approx(208.333, abs=1e-3) and by["B"].sum_sq == pytest.approx(75.0)
    assert a.error_ss == pytest.approx(31.333, abs=1e-3)
    assert by["A"].f_value == pytest.approx(53.19, abs=0.05) and by["A"].p_value < 0.001
    assert by["B"].f_value == pytest.approx(19.15, abs=0.05) and by["B"].p_value == pytest.approx(0.0024, abs=2e-4)
    assert by["A:B"].p_value == pytest.approx(0.183, abs=2e-3) and not by["A:B"].significant
    assert a.recommended.coded == {"Concentration": 1, "Catalyst": -1}


def test_fractional_2_4_1_effects_and_alias_chains():
    d = doe.make_design(four_factors(), fraction=1, seed=5)
    assert d.generators == ["D=ABC"] and d.resolution == 4
    # yields for the half fraction, by treatment combination (Montgomery Example 8.1)
    by_combo = {"": 45, "ad": 100, "bd": 45, "ab": 65, "cd": 75, "ac": 60, "bc": 80, "abcd": 96}
    results = {}
    for r in d.runs:
        name = "".join(ch for ch, c in zip("abcd", r.coded) if c == 1)
        results[r.std_order] = [by_combo[name]]
    a = doe.analyse(d, results, goal="maximize")
    eff = {e.term: e for e in a.effects}
    assert eff["A"].effect == pytest.approx(19.0) and eff["B"].effect == pytest.approx(1.5)
    assert eff["C"].effect == pytest.approx(14.0) and eff["D"].effect == pytest.approx(16.5)
    assert eff["A:B"].effect == pytest.approx(-1.0) and eff["A:B"].aliases == ["C:D"]
    assert eff["A:C"].effect == pytest.approx(-18.5) and eff["A:C"].aliases == ["B:D"]
    assert eff["A:D"].effect == pytest.approx(19.0) and eff["A:D"].aliases == ["B:C"]
    assert "C:D" not in eff                                     # aliased: estimated once, with its chain shown


def test_minimise_and_target_goals_and_missing_results():
    fs = [doe.Factor(name="Speed", low=1, high=2), doe.Factor(name="Feed", low=1, high=2)]
    d = doe.make_design(fs, fraction=0, seed=1)
    data = {1: [10.0, 10.2], 2: [20.0, 20.4], 3: [12.0, 11.8], 4: [22.0, 22.2]}
    lo = doe.analyse(d, data, goal="minimize")
    assert lo.recommended.coded == {"Speed": -1, "Feed": -1}
    tgt = doe.analyse(d, data, goal="target", target=21.0)
    assert tgt.recommended.coded["Speed"] == 1
    with pytest.raises(doe.DoeInputError):
        doe.analyse(d, {1: [1.0]}, goal="maximize")
    with pytest.raises(doe.DoeInputError):
        doe.analyse(d, data, goal="target")


def test_p_values_from_t_and_f():
    assert doe.f_sf(53.19, 1, 8) == pytest.approx(8.5e-5, rel=0.1)
    assert doe.t_two_sided_p(2.306, 8) == pytest.approx(0.05, abs=1e-3)
    assert doe.t_two_sided_p(0.0, 5) == pytest.approx(1.0)
