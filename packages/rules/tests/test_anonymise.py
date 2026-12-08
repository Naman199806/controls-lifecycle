"""rules.anonymise (brief 100): OEM field stats are aggregates over at least 3 plants, never a plant's own row.

Synthetic contributions only. A "plant" here is one opaque key per contributing company (tenant)."""
from __future__ import annotations

import dataclasses

import pytest

from rules import anonymise
from rules.anonymise import K_MIN_PLANTS, PlantContribution, aggregate, fault_key


def plant(key, model="FX-200", **kw) -> PlantContribution:
    return PlantContribution(plant_key=key, model=model, **kw)


def test_threshold_is_three_and_cannot_be_lowered():
    assert K_MIN_PLANTS == 3
    with pytest.raises(ValueError):
        aggregate([], k=2)
    assert "k-anonymity" in anonymise.ANONYMISE_SOURCE


def test_fault_code_shown_only_when_three_plants_report_it():
    out = aggregate([
        plant("p1", fault_counts={"E-101": 4, "E-7": 1}),
        plant("p2", fault_counts={"e 101": 2, "E-7": 9}),
        plant("p3", fault_counts={"E101": 1}),
    ])
    codes = {s.key: s for s in out.stats if s.kind == "fault_code"}
    assert set(codes) == {"E101"}                         # E-7: only 2 plants -> suppressed
    assert codes["E101"].plant_count == 3 and codes["E101"].count == 7
    assert out.suppressed >= 1 and out.plants == 3


def test_model_with_fewer_than_three_plants_shows_nothing():
    out = aggregate([
        plant("p1", fault_counts={"E1": 5}, failures=3, operating_days=300),
        plant("p2", fault_counts={"E1": 5}, failures=3, operating_days=300),
    ])
    assert out.stats == () and out.plants == 2


def test_models_are_counted_separately():
    out = aggregate([
        plant("p1", model="FX-200", fault_counts={"E1": 1}),
        plant("p2", model="FX-200", fault_counts={"E1": 1}),
        plant("p3", model="FX-300", fault_counts={"E1": 1}),
        plant("p4", model="FX-300", fault_counts={"E1": 1}),
    ])
    assert out.stats == ()


def test_same_plant_twice_counts_once():
    out = aggregate([
        plant("p1", fault_counts={"E1": 1}),
        plant("p1", fault_counts={"E1": 3}),
        plant("p2", fault_counts={"E1": 1}),
    ])
    assert out.stats == ()                               # still only 2 distinct plants
    out = aggregate([plant("p1", fault_counts={"E1": 1}), plant("p1", fault_counts={"E1": 3}),
                     plant("p2", fault_counts={"E1": 1}), plant("p3", fault_counts={"E1": 1})])
    assert out.stats[0].count == 6 and out.stats[0].plant_count == 3


def test_free_text_never_survives():
    out = aggregate([
        plant(f"p{i}", fault_counts={"Operator Jim dropped a wrench on the conveyor": 1, "E1": 1},
              part_intervals_days={"replaced the thing near Bob's desk": [10.0], "1756-IF8 /B": [100.0]},
              fix_categories={"E1": {"jim was tired": 1, "Machine": 1}})
        for i in range(3)
    ])
    keys = {(s.kind, s.key, s.category) for s in out.stats}
    assert ("fault_code", "E1", None) in keys
    assert ("part_interval", "1756-IF8", None) in keys    # normalized base catalog number
    assert ("common_fix", "E1", "machine") in keys
    for s in out.stats:
        assert "jim" not in f"{s.key} {s.category}".lower() and "bob" not in s.key.lower()
        assert " " not in s.key


def test_output_never_carries_plant_keys():
    out = aggregate([plant(f"tenant-secret-{i}", fault_counts={"E1": 1}, failures=2, operating_days=100)
                     for i in range(4)])
    blob = repr(out)
    assert "tenant-secret" not in blob
    fields = {f.name for f in dataclasses.fields(anonymise.FieldStat)}
    assert "plant_key" not in fields and "plants" not in fields


def test_part_interval_is_median_of_plant_medians():
    out = aggregate([
        plant("p1", part_intervals_days={"42EF-D2MPAK-F4": [100, 120, 140]}),   # median 120
        plant("p2", part_intervals_days={"42EF-D2MPAK-F4": [200]}),             # 200
        plant("p3", part_intervals_days={"42EF-D2MPAK-F4": [10, 30]}),          # 20
        plant("p4", part_intervals_days={"OTHER-1": [5]}),
    ])
    (s,) = [s for s in out.stats if s.kind == "part_interval"]
    assert s.key == "42EF-D2MPAK-F4" and s.plant_count == 3 and s.count == 6 and s.value == 120.0


def test_mtbf_median_over_plants_with_failures():
    out = aggregate([
        plant("p1", failures=2, operating_days=200),     # 100 d
        plant("p2", failures=4, operating_days=200),     # 50 d
        plant("p3", failures=1, operating_days=300),     # 300 d
        plant("p4", failures=0, operating_days=300),     # no failures: no MTBF from this plant
    ])
    (s,) = [s for s in out.stats if s.kind == "mtbf"]
    assert s.value == 100.0 and s.plant_count == 3 and s.count == 7 and s.key == ""


def test_common_fix_categories_need_three_plants_each():
    out = aggregate([
        plant("p1", fix_categories={"E1": {"machine": 2, "method": 1}}),
        plant("p2", fix_categories={"E1": {"machine": 1}}),
        plant("p3", fix_categories={"E1": {"MACHINE": 1, "material": 1}}),
    ])
    fixes = [s for s in out.stats if s.kind == "common_fix"]
    assert [(s.key, s.category, s.count, s.plant_count) for s in fixes] == [("E1", "machine", 4, 3)]


def test_bad_numbers_are_ignored():
    out = aggregate([
        plant(f"p{i}", fault_counts={"E1": -3, "E2": 1}, part_intervals_days={"X-1": [-1, float("nan"), 5]},
              failures=-1, operating_days=10)
        for i in range(3)
    ])
    keys = {(s.kind, s.key) for s in out.stats}
    assert ("fault_code", "E1") not in keys and ("fault_code", "E2") in keys
    assert ("part_interval", "X-1") in keys and not any(k == "mtbf" for k, _ in keys)


def test_deterministic_order_top_faults_first():
    rows = [plant(f"p{i}", fault_counts={"E1": 1, "E2": 5, "E3": 2}) for i in range(3)]
    a, b = aggregate(rows), aggregate(list(reversed(rows)))
    assert a == b
    assert [s.key for s in a.stats if s.kind == "fault_code"] == ["E2", "E3", "E1"]


def test_fault_key_matches_the_fault_code_library():
    assert fault_key("E-101") == fault_key("e 101") == "E101"
    assert fault_key("AL.016") == "AL16"
    assert fault_key("a sentence with words that is long") is None
    assert fault_key("") is None


def test_stats_with_plant_count_below_three_cannot_be_built():
    with pytest.raises(ValueError):
        anonymise.FieldStat(kind="fault_code", model="FX-200", key="E1", category=None, plant_count=2, count=5,
                            value=None)
