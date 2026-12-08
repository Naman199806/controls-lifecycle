"""Risk for whole machines (compressors, robots, CNC, tools, instruments), and the PLC regression."""
from __future__ import annotations

import json

import pytest
from risk_regression_cases import SNAPSHOT, cases, run

from rules.risk import (
    FailureHistory, KeyPart, RiskScore, default_risk_weights, load_risk_weights, score_equipment, score_machine,
)

SRC = "https://vendor.example.com/lifecycle/ga37"


def pts(s: RiskScore, name: str) -> int:
    return next(f.points for f in s.factors if f.name == name)


def reason(s: RiskScore, name: str) -> str:
    return next(f.reason for f in s.factors if f.name == name)


def part(cat="1613-6105-00", status="active", qty=1, src="https://vendor.example.com/parts/1613"):
    return KeyPart(catalog_number=cat, description="Air filter element", lifecycle_status=status,
                   lifecycle_source=src, qty_on_shelf=qty)


# ------------------------------------------------------------------ PLC regression (must not move)

def test_plc_module_scores_unchanged_from_snapshot():
    expected = {c["id"]: c for c in json.loads(SNAPSHOT.read_text(encoding="utf-8"))}
    got = [run(c) for c in cases()]
    assert len(got) == len(expected) > 200
    for g in got:
        assert g == expected[g["id"]], g["id"]


def test_weights_version_bumped_for_equipment():
    assert default_risk_weights().version == "risk-1.1.0"


# ------------------------------------------------------------------ machine lifecycle

@pytest.mark.parametrize("status,expected", [
    ("active", 0), ("active_mature", 10), ("end_of_life", 30), ("discontinued", 45), (None, 15),
])
def test_machine_lifecycle_factor_cites_source(status, expected):
    s = score_equipment("Main air compressor", "GA37", status, lifecycle_source=SRC)
    assert pts(s, "lifecycle") == expected
    assert s.device_name == "Main air compressor" and s.catalog_number == "GA37"
    if status:
        assert SRC in reason(s, "lifecycle")


def test_machine_lifecycle_without_source_says_so():
    s = score_equipment("Robot 1", "R-2000iC", "end_of_life")
    assert "no source recorded" in reason(s, "lifecycle")


def test_unknown_status_rejected():
    with pytest.raises(ValueError):
        score_equipment("X", "Y", "obsolete-ish")


# ------------------------------------------------------------------ key spare parts

def test_no_key_parts_gives_no_points_and_says_none_listed():
    s = score_equipment("CMM", "Crysta-Apex S", "active")
    assert pts(s, "key_parts") == 0
    assert "no key spare parts listed" in reason(s, "key_parts")


@pytest.mark.parametrize("status,qty,expected", [
    ("active", 2, 0),            # stocked and available
    ("active", 0, 5),            # nothing on the shelf
    ("discontinued", 1, 3),      # unavailable from vendor but one on the shelf
    ("end_of_life", 0, 10),      # unavailable and nothing on the shelf
    (None, 0, 5),                # status unknown counts as available, not stocked
])
def test_key_part_points(status, qty, expected):
    s = score_equipment("Compressor", "GA37", "active", key_parts=[part(status=status, qty=qty)])
    assert pts(s, "key_parts") == expected


def test_key_parts_sum_is_capped_and_reason_cites_worst_parts():
    parts = [part(cat=f"P-{i}", status="discontinued", qty=0, src=f"https://vendor.example.com/p{i}")
             for i in range(5)]
    s = score_equipment("Robot", "R-2000iC", "active", key_parts=parts)
    w = default_risk_weights().equipment
    assert pts(s, "key_parts") == w.key_parts_max == 30
    r = reason(s, "key_parts")
    assert "5 of 5 key spare part(s)" in r and "P-0" in r and "https://vendor.example.com/p0" in r


def test_key_parts_reason_cites_storeroom_when_no_lifecycle_source():
    s = score_equipment("Tool", "QE", "active", key_parts=[part(status=None, qty=0, src=None)])
    assert "storeroom count" in reason(s, "key_parts")


def test_key_part_rejects_negative_qty():
    with pytest.raises(ValueError):
        KeyPart(catalog_number="X", qty_on_shelf=-1)


def test_key_part_rejects_unknown_status():
    with pytest.raises(ValueError):
        score_equipment("X", "Y", "active", key_parts=[part(status="obsolete-ish")])


# ------------------------------------------------------------------ failure history, cost, criticality

def test_failure_history_and_criticality_like_devices():
    fh = FailureHistory(failures=4, downtime_minutes=600, citations=["cmms.csv row 3 (WO-77)"])
    s = score_equipment("Compressor", "GA37", "end_of_life", lifecycle_source=SRC,
                        key_parts=[part(status="discontinued", qty=0)], machine_criticality=5,
                        downtime_cost_per_hour=12000, failure_history=fh)
    # lifecycle 30 + key parts 10 + downtime 5 + failures 10 + failure downtime 5 = 60; x1.4 = 84
    assert [f.name for f in s.factors] == [
        "lifecycle", "key_parts", "downtime_cost", "failure_frequency", "failure_downtime", "criticality"]
    assert s.score == 84 and s.band == "critical"
    assert "cmms.csv row 3 (WO-77)" in reason(s, "failure_frequency")
    assert sum(f.points for f in s.factors) == s.score


def test_score_is_capped_at_100():
    fh = FailureHistory(failures=10, downtime_minutes=5000)
    s = score_equipment("Press", "X", "discontinued", key_parts=[part(status="discontinued", qty=0)] * 4,
                        machine_criticality=5, downtime_cost_per_hour=90000, failure_history=fh)
    assert s.score == 100 and pts(s, "cap") < 0


def test_same_input_same_output_and_rolls_up_with_devices():
    a = score_equipment("Robot", "R-2000iC", "active_mature", key_parts=[part(qty=0)])
    b = score_equipment("Robot", "R-2000iC", "active_mature", key_parts=[part(qty=0)])
    assert a == b
    m = score_machine([a])
    assert m.max_score == a.score and m.weights_version == "risk-1.1.0"
    assert {d.factor for d in m.top_drivers} == {"lifecycle", "key_parts"}


def test_criticality_out_of_range():
    with pytest.raises(ValueError):
        score_equipment("X", "Y", "active", machine_criticality=0)


def test_weights_file_without_equipment_section_uses_defaults(tmp_path):
    src = default_risk_weights()
    data = src.model_dump(exclude={"equipment"})
    import yaml
    p = tmp_path / "w.yml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    w = load_risk_weights(p)
    assert w.equipment == src.equipment
