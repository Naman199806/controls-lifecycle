"""Deterministic asset -> machine mapping (brief 64): vendor names, categories, lines, hierarchy."""
from __future__ import annotations

from pathlib import Path

import pytest

from parser.assets import (
    MACHINE_CATEGORIES, AssetRow, canonical_manufacturer, categorize, import_assets, plan_assets,
)

REPO = Path(__file__).resolve().parents[3]
FIX = Path(__file__).parent / "fixtures"


def row(ext, desc=None, mfr=None, model=None, loc=None, parent=None, cat=None, n=2) -> AssetRow:
    return AssetRow(external_id=ext, description=desc, manufacturer_raw=mfr, model_raw=model, serial=None,
                    location=loc, parent=parent, criticality=None, install_year=None, category_raw=cat,
                    source_row=n)


def test_categories_match_the_taxonomy_file():
    yaml = pytest.importorskip("yaml")
    tax = yaml.safe_load((REPO / "data" / "taxonomy" / "equipment.yml").read_text(encoding="utf-8"))
    assert set(MACHINE_CATEGORIES) == set(tax["machine_categories"])


@pytest.mark.parametrize("raw,full", [
    ("Atlas Copco", "Atlas Copco"), ("ATLAS COPCO AB", "Atlas Copco"), ("Allen-Bradley", "Rockwell Automation"),
    ("AB", "Rockwell Automation"), ("fanuc", "FANUC"), ("FANUC America Corp.", "FANUC"),
    ("KAESER KOMPRESSOREN SE", "Kaeser Kompressoren"), ("ENGEL AUSTRIA GMBH", "ENGEL"),
    ("Mitutoyo", "Mitutoyo"), ("keyence corporation", "Keyence"), ("Siemens AG", "Siemens"),
    ("Mitsubishi", "Mitsubishi Electric"),
])
def test_canonical_manufacturer_full_names(raw, full):
    assert canonical_manufacturer(raw) == full


@pytest.mark.parametrize("raw", [None, "", "ATLAS", "Unbekannt GmbH", "comp", "GA37"])
def test_unknown_manufacturer_is_not_guessed(raw):
    assert canonical_manufacturer(raw) is None


@pytest.mark.parametrize("cat,desc,mfr,expected", [
    ("Compressor", None, None, "compressor"),
    (None, "Air compressor 1", None, "compressor"),
    (None, "Weld robot cell 10", None, "robot_cell"),
    (None, "Ultrasonic welder 3", None, "ultrasonic_welder"),
    (None, "Hydraulic press 400t", None, "servo_press"),
    (None, "Conveyor drive motor", None, "conveyor"),
    (None, "Spritzgiessmaschine 3", None, "injection_molding"),
    (None, "Overhead crane 5t", None, "material_handling"),
    (None, "Bore gauge set", None, "test_measurement"),
    (None, "Something unusual", "Mitutoyo", "test_measurement"),
    (None, "Schraubenkompressor Halle 2", None, "compressor"),
])
def test_categorize_rules(cat, desc, mfr, expected):
    got, reason = categorize(cat, desc, mfr)
    assert got == expected and reason


def test_categorize_unknown_says_so():
    got, reason = categorize(None, "ATLAS GA37 COMP #2", None)
    assert got is None and "no category rule" in reason


def test_categorize_is_deterministic_and_never_comp_for_computer():
    assert categorize(None, "Office computer", None)[0] is None


def test_plan_maximo_clean_and_messy_rows():
    plans = {p.row.external_id: p for p in plan_assets(import_assets(FIX / "assets_maximo.csv").assets)}
    clean = plans["CMP-001"]
    assert clean.clean and clean.manufacturer == "Atlas Copco" and clean.model == "GA37"
    assert clean.category == "compressor" and clean.line_name == "UTIL-AIR" and clean.name == "Air compressor 1"
    messy = plans["CMP-002"]
    assert not messy.clean and messy.manufacturer is None and messy.category == "other"
    assert "ATLAS GA37 COMP #2" in messy.ai_text and messy.review_reasons
    ctrl = plans["RB-10-CTRL"]
    assert ctrl.parent_external_id == "RB-10" and ctrl.line_name == "BODY-L1"   # inherited from the parent
    assert ctrl.line_reason.startswith("location of parent")


def test_plan_unassigned_line_and_unknown_parent_and_cycles():
    plans = plan_assets([
        row("A", "Pump A", "Grundfos", "CR 10", parent="B"), row("B", "Pump B", "Grundfos", "CR 5", parent="A"),
        row("C", "Pump C", "Grundfos", "CR 3", parent="ZZZ"),
    ])
    by = {p.row.external_id: p for p in plans}
    assert by["C"].parent_external_id is None and "ZZZ" in " ".join(by["C"].warnings)
    assert by["A"].line_name is None and by["C"].line_name is None
    # a cycle is broken at the later row, deterministically
    assert by["A"].parent_external_id == "B" and by["B"].parent_external_id is None
    assert any("cycle" in w for w in by["B"].warnings)


def test_plan_name_falls_back_to_id_and_is_capped():
    p = plan_assets([row("ID-9", None, "Grundfos", "CR 1"), row("X", "y" * 500, "Grundfos", "CR 1")])
    assert p[0].name == "ID-9" and len(p[1].name) == 200


def test_plan_is_order_independent_for_lines():
    a = row("P", "Line pump", "Grundfos", "CR", loc="L1", n=3)
    b = row("Q", "Child", "Grundfos", "CR", parent="P", n=2)
    assert {p.row.external_id: p.line_name for p in plan_assets([b, a])} == {"P": "L1", "Q": "L1"}


def test_cycle_break_only_touches_rows_on_the_cycle():
    plans = plan_assets([row("C", "Tail", parent="A", n=9), row("A", "a", parent="B", n=2),
                         row("B", "b", parent="A", n=3)])
    by = {p.row.external_id: p for p in plans}
    assert by["C"].parent_external_id == "A" and not by["C"].warnings
    assert by["A"].parent_external_id == "B" and by["B"].parent_external_id is None
