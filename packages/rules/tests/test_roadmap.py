"""rules.roadmap (brief 99): migration packages, cost, risk before/after, budget-constrained plan, roll-up.

Synthetic parts only. Successor verdicts come from the synthetic seed rules (rules.evaluate_replacement).
"""
from __future__ import annotations

import pytest
from parser import Device

from rules import FailureHistory, load_rules
from rules.loader import DATA_DIR
from rules.payback import Range
from rules.roadmap import (
    CALCULATOR_VERSION, CUTOVER_HOURS, PackageEstimate, PartIn, PriceFact, RoadmapInputError, ScenarioIn,
    SuccessorOption, build_packages, compare, plan, rollup,
)

RULES = load_rules([DATA_DIR / "seed_v0.synthetic.yaml"], include_synthetic=True)
RA = "Rockwell Automation"


def dev(name, cat, *, parent="Local", slot=None, ctrl=False, fw="20.11"):
    return Device(name=name, catalog_number=cat, series=None, raw_catalog_number=cat, vendor=RA, firmware=fw,
                  parent=parent, slot=slot, address=None, keying=None, is_controller=ctrl)


def part(name, cat, status="discontinued", *, machine="m1", machine_name="Filler PLC cell", price=None,
         successor=None, failures=0, minutes=0, cites=(), **kw):
    return PartIn(
        device_id=f"d-{name}", machine_id=machine, machine_name=machine_name, device=dev(name, cat, **kw),
        lifecycle_status=status, lifecycle_source="https://example.test/lifecycle" if status != "unknown" else None,
        successor=successor, successor_price=PriceFact(amount=price, source="Storeroom unit cost (MAIN)") if price else None,
        criticality=4, downtime_cost_per_hour=1200,
        failure_history=FailureHistory(failures=failures, downtime_minutes=minutes, citations=list(cites)))


def l83(kind="needs_migration"):
    return SuccessorOption(catalog_number="1756-L83E", vendor=RA, kind=kind, source="https://example.test/l83e")


def line_parts():
    return [
        part("PLC", "1756-L61", ctrl=True, slot=0, successor=l83(), price=9000, failures=3, minutes=600,
             cites=["wo.csv row 4 (WO-11)", "wo.csv row 9 (WO-19)", "wo.csv row 12 (WO-22)"]),
        part("ENBT", "1756-ENBT", slot=1, price=1500),                  # successor from the seed rule: 1756-EN2T
        part("IO1", "1756-IB16", status="active", slot=2),               # active: stays, not in a package
        part("Press PLC", "1769-L32E", machine="m2", machine_name="Cap press", ctrl=True,
             successor=SuccessorOption(catalog_number="5069-L306ER", vendor=RA, kind="needs_program_change",
                                       source="https://example.test/l306"), price=4000),
        part("Robot ctl", "XR-900", machine="m3", machine_name="Palletizer", status="end_of_life"),  # no successor, no price
    ]


def test_groups_at_risk_parts_by_machine_rack_and_family_with_rule_successors():
    pk = build_packages(line_parts(), rules=RULES)
    by_machine = {p.machine_name: p for p in pk.packages}
    assert set(by_machine) == {"Filler PLC cell", "Cap press", "Palletizer"}
    filler = by_machine["Filler PLC cell"]
    assert [x.device_name for x in filler.parts] == ["PLC", "ENBT"]       # active IB16 is left alone
    assert filler.family == "1756" and filler.rack == "Local"
    assert "1756-L61" in filler.label and "1756-L83E" in filler.label
    enbt = filler.parts[1]
    assert enbt.successor.catalog_number == "1756-EN2T"
    assert enbt.successor.source.startswith("https://www.rockwellautomation.com")
    assert enbt.verdict is not None and "ra-1756-enbt-successor" in enbt.verdict.rule_ids
    assert enbt.verdict.citations and enbt.verdict.label == "Rule verdict"        # every verdict is cited
    assert len({p.key for p in pk.packages}) == 3 and all(p.key.startswith("pkg-") for p in pk.packages)
    assert pk.packages == build_packages(list(reversed(line_parts())), rules=RULES).packages   # order-free


def test_cost_from_catalog_prices_plus_entered_labour_or_entered_estimate():
    key = next(p.key for p in build_packages(line_parts(), rules=RULES).packages if p.machine_id == "m1")
    pk = build_packages(line_parts(), rules=RULES,
                        estimates=[PackageEstimate(key=key, extra_cost=Range(low=4000, high=6000))])
    filler = next(p for p in pk.packages if p.machine_id == "m1")
    assert filler.cost == Range(low=14500, high=16500)
    assert filler.cost_basis == "catalog"
    assert any("Storeroom unit cost" in s for s in filler.cost_sources)
    robot = next(p for p in pk.packages if p.machine_id == "m3")
    assert robot.cost is None and robot.cost_basis == "missing" and robot.cost_missing == ["XR-900"]
    # an entered estimate replaces the catalog sum
    pk2 = build_packages(line_parts(), rules=RULES,
                         estimates=[PackageEstimate(key=robot.key, cost=Range(low=20000, high=35000), note="OEM quote")])
    robot2 = next(p for p in pk2.packages if p.machine_id == "m3")
    assert robot2.cost == Range(low=20000, high=35000) and robot2.cost_basis == "entered"
    assert "OEM quote" in robot2.cost_sources[0]


def test_unknown_estimate_key_is_refused():
    with pytest.raises(RoadmapInputError):
        build_packages(line_parts(), rules=RULES, estimates=[PackageEstimate(key="pkg-nope", cost=Range(low=1, high=2))])


def test_risk_before_and_after_come_from_rules_risk_and_drop_after_migration():
    pk = build_packages(line_parts(), rules=RULES)
    for p in pk.packages:
        assert p.risk_before == sum(x.risk_before for x in p.parts)
        assert p.risk_after == sum(x.risk_after for x in p.parts)
        assert 0 <= p.risk_after < p.risk_before
        assert p.risk_reduction == p.risk_before - p.risk_after
    filler = next(p for p in pk.packages if p.machine_id == "m1")
    assert filler.failures == 3 and filler.failure_downtime_minutes == 600
    assert filler.prevents[:1] == ["wo.csv row 4 (WO-11)"]
    # active parts are line risk outside the packages
    assert pk.other_risk > 0 and pk.risk_now == sum(p.risk_before for p in pk.packages) + pk.other_risk


def test_cutover_downtime_defaults_per_successor_kind_or_entered():
    pk = build_packages(line_parts(), rules=RULES)
    press = next(p for p in pk.packages if p.machine_id == "m2")
    assert press.downtime_hours == CUTOVER_HOURS["needs_program_change"]
    assert press.downtime_basis == "default"
    filler = next(p for p in pk.packages if p.machine_id == "m1")
    assert filler.downtime_hours == CUTOVER_HOURS["needs_migration"]           # worst part in the rack
    pk2 = build_packages(line_parts(), rules=RULES,
                         estimates=[PackageEstimate(key=press.key, downtime_hours=Range(low=2, high=3))])
    press2 = next(p for p in pk2.packages if p.machine_id == "m2")
    assert press2.downtime_hours == Range(low=2, high=3) and press2.downtime_basis == "entered"


def _priced():
    pk = build_packages(line_parts(), rules=RULES)
    robot = next(p for p in pk.packages if p.machine_id == "m3")
    return build_packages(line_parts(), rules=RULES,
                          estimates=[PackageEstimate(key=robot.key, cost=Range(low=30000, high=40000))])


def test_plan_orders_by_risk_reduction_per_dollar_within_yearly_caps():
    pk = _priced()
    sc = ScenarioIn(name="Base", start_year=2027, years=3, budgets=[12000, 12000, 40000])
    out = plan(pk, sc)
    assert out.calculator_version == CALCULATOR_VERSION
    by_key = {s.key: s for s in out.scheduled}
    press = next(p for p in pk.packages if p.machine_id == "m2")
    filler = next(p for p in pk.packages if p.machine_id == "m1")
    robot = next(p for p in pk.packages if p.machine_id == "m3")
    ratio = {p.key: p.risk_reduction / p.cost.high for p in pk.packages}
    assert ratio[press.key] > ratio[filler.key]
    assert by_key[press.key].year == 2027                     # best value first
    assert by_key[filler.key].year == 2028                    # 10500 does not fit the 8000 left in 2027
    assert by_key[robot.key].year == 2029
    assert [y.year for y in out.years] == [2027, 2028, 2029]
    assert all(y.spend.high <= y.budget for y in out.years)
    assert out.risk_curve[0].label == "Now" and out.risk_curve[0].risk == pk.risk_now
    assert [p.risk for p in out.risk_curve] == sorted([p.risk for p in out.risk_curve], reverse=True)
    assert out.risk_end == pk.risk_now - sum(p.risk_reduction for p in pk.packages)
    assert out.total_spend.high == sum(p.cost.high for p in pk.packages)
    assert any("high end" in a for a in out.assumptions)


def test_must_do_goes_first_and_can_overrun_with_a_flag_and_unfunded_is_listed():
    pk = _priced()
    robot = next(p for p in pk.packages if p.machine_id == "m3")
    out = plan(pk, ScenarioIn(name="Robot first", start_year=2027, years=2, budgets=[20000, 5000],
                              must_do=[robot.key]))
    first = out.years[0]
    assert first.packages[0] == robot.key and first.over_budget
    assert any(u.key for u in out.unfunded)
    assert all("budget" in u.reason for u in out.unfunded)


def test_excluded_and_needs_estimate_are_not_scheduled():
    pk = build_packages(line_parts(), rules=RULES)        # robot has no price
    press = next(p for p in pk.packages if p.machine_id == "m2")
    out = plan(pk, ScenarioIn(name="x", start_year=2027, years=1, budgets=[1e6], excluded=[press.key]))
    robot = next(p for p in pk.packages if p.machine_id == "m3")
    assert [n.key for n in out.needs_estimate] == [robot.key]
    assert press.key in out.excluded
    assert press.key not in {s.key for s in out.scheduled}


def test_scenario_validation():
    pk = _priced()
    with pytest.raises(RoadmapInputError):
        plan(pk, ScenarioIn(name="bad", start_year=2027, years=2, budgets=[1]))
    with pytest.raises(RoadmapInputError):
        plan(pk, ScenarioIn(name="bad", start_year=2027, years=1, budgets=[-5]))
    with pytest.raises(RoadmapInputError):
        plan(pk, ScenarioIn(name="bad", start_year=2027, years=1, budgets=[5], must_do=["pkg-unknown"]))


def test_carry_over_lets_unspent_budget_roll_forward():
    pk = _priced()
    robot = next(p for p in pk.packages if p.machine_id == "m3")
    no = plan(pk, ScenarioIn(name="a", start_year=2027, years=2, budgets=[30000, 30000]))
    yes = plan(pk, ScenarioIn(name="b", start_year=2027, years=2, budgets=[30000, 30000], carry_over=True))
    assert robot.key in {u.key for u in no.unfunded}
    assert robot.key in {s.key for s in yes.scheduled}


def test_plan_is_deterministic_and_compare_lines_up_scenarios():
    pk = _priced()
    a = plan(pk, ScenarioIn(name="Lean", start_year=2027, years=3, budgets=[10000, 10000, 10000]))
    b = plan(pk, ScenarioIn(name="Full", start_year=2027, years=3, budgets=[60000, 0, 0]))
    assert a == plan(pk, ScenarioIn(name="Lean", start_year=2027, years=3, budgets=[10000, 10000, 10000]))
    rows = compare([a, b])
    assert [r.name for r in rows] == ["Lean", "Full"]
    full = rows[1]
    assert full.funded == 3 and full.risk_end < rows[0].risk_end
    assert full.risk_reduction == pk.risk_now - full.risk_end


def test_rollup_sums_lines_per_year():
    pk = _priced()
    a = plan(pk, ScenarioIn(name="L1", start_year=2027, years=2, budgets=[20000, 40000]))
    b = plan(pk, ScenarioIn(name="L2", start_year=2028, years=2, budgets=[60000, 0]))
    r = rollup([("line-1", "Filler line 1", a), ("line-2", "Line 2", b)])
    assert [y.year for y in r.years] == [2027, 2028, 2029]
    assert r.years[0].spend.high == a.years[0].spend.high
    assert r.years[1].spend.high == a.years[1].spend.high + b.years[0].spend.high
    assert r.risk_now == a.risk_curve[0].risk + b.risk_curve[0].risk
    assert r.risk_end == a.risk_end + b.risk_end
    assert len(r.lines) == 2 and r.top_packages[0].risk_reduction >= r.top_packages[-1].risk_reduction


def test_a_controller_without_a_parent_shares_its_local_chassis_package():
    ctrl = part("Filler_Line3", "1756-L61", ctrl=True, parent=None, successor=l83(), price=9000)
    enbt = part("ENET_1", "1756-ENBT", parent="Local", slot=1, price=1500)
    drive = part("VFD", "20G1ANC022", parent="ENET_1", status="end_of_life")
    pk = build_packages([ctrl, enbt, drive], rules=RULES)
    assert [[x.device_name for x in p.parts] for p in pk.packages] == [["Filler_Line3", "ENET_1"], ["VFD"]]
    assert pk.packages[0].rack == "Local" and pk.packages[1].rack == "ENET_1"
