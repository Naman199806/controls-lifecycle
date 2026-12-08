"""rules.selection: deterministic spec matching for part and sensor selection (brief 79)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from rules import RuleDataError, selection
from rules.selection import (
    InstalledItem, Requirement, SelectionInputError, ShelfItem, SiteContext, default_spec_catalog,
    derive_max_response_ms, load_spec_catalog, match_parts,
)

FIX = Path(__file__).parent / "fixtures" / "selection_parts.yml"
REPO = Path(__file__).resolve().parents[3]

# "detect clear PET bottle, 2 m/s, 50 mm gap, washdown, 24 VDC PNP, M12"
BOTTLE = Requirement(clear_objects=True, object_speed_m_s=2, object_gap_mm=50, washdown=True,
                     supply_type="DC", supply_v=24, output="pnp", connector="m12")


@pytest.fixture(scope="module")
def cat():
    return load_spec_catalog(FIX)


def cats(cands):
    return [c.catalog_number for c in cands]


def hard(result_or_cand, field):
    return next(c for c in result_or_cand.checks if c.field == field and c.kind == "hard")


# ---- loading -------------------------------------------------------------------------------

def test_fixture_and_real_data_load():
    assert len(load_spec_catalog(FIX).parts) == 11
    real = default_spec_catalog()
    assert real.synthetic is True
    assert len(real.parts) >= 40
    assert all(p.catalog_number.startswith("SYN-") for p in real.parts)
    assert all(p.source.startswith("https://datasheets.example/") for p in real.parts)


def test_real_data_uses_full_manufacturer_names():
    names = {p.manufacturer for p in default_spec_catalog().parts}
    assert "SICK AG" in names and "Keyence Corporation" in names and "Rockwell Automation" in names
    assert not names & {"SICK", "Keyence", "AB", "Allen-Bradley", "P+F"}


def test_schema_and_model_agree_on_fields():
    schema = json.loads((REPO / "data" / "selection" / "schema.json").read_text(encoding="utf-8"))
    assert set(schema["$defs"]["part"]["properties"]) == set(selection.PartSpec.model_fields)
    assert set(schema["$defs"]["part"]["properties"]["principle"]["enum"]) == set(selection.PRINCIPLES)


def test_bad_file_is_a_rule_data_error(tmp_path):
    bad = tmp_path / "bad.yml"
    bad.write_text("version: x\nsynthetic: true\nparts:\n  - {catalog_number: A}\n", encoding="utf-8")
    with pytest.raises(RuleDataError):
        load_spec_catalog(bad)


def test_duplicate_catalog_numbers_rejected(tmp_path):
    text = FIX.read_text(encoding="utf-8")
    first = next(line for line in text.splitlines() if "T-IND-M18" in line)
    dup = tmp_path / "dup.yml"
    dup.write_text(text + first + "\n", encoding="utf-8")
    with pytest.raises(RuleDataError, match="duplicate"):
        load_spec_catalog(dup)


def test_inverted_range_rejected(tmp_path):
    text = FIX.read_text(encoding="utf-8").replace("range_mm: [0, 8]", "range_mm: [8, 0]")
    bad = tmp_path / "inv.yml"
    bad.write_text(text, encoding="utf-8")
    with pytest.raises(RuleDataError):
        load_spec_catalog(bad)


# ---- requirement ---------------------------------------------------------------------------

def test_empty_requirement_is_rejected(cat):
    with pytest.raises(SelectionInputError) as e:
        match_parts(Requirement(), cat)
    assert e.value.code == "RULES_SELECTION_INVALID"


def test_requirement_validates_values():
    with pytest.raises(ValidationError):
        Requirement(output="pnp_npn")
    with pytest.raises(ValidationError):
        Requirement(supply_v=-24)
    with pytest.raises(ValidationError):
        Requirement(ambient_min_c=50, ambient_max_c=10)
    assert Requirement(ip_rating="ip69k").ip_rating == "IP69K"
    assert Requirement(connector="M12").connector == "m12"


def test_derive_max_response_time():
    assert derive_max_response_ms(2, 50) == 12.5       # 50 mm at 2 m/s = 25 ms, half of it
    assert derive_max_response_ms(1, 10) == 5.0
    assert derive_max_response_ms(None, 50) is None
    assert derive_max_response_ms(2, None) is None


def test_derived_line_cites_the_rule(cat):
    r = match_parts(BOTTLE, cat)
    d = next(x for x in r.derived if x.field == "max_response_ms")
    assert d.value == 12.5
    assert "50 mm" in d.text and "2 m/s" in d.text
    assert r.policy_version in d.source


def test_explicit_response_wins_when_tighter(cat):
    r = match_parts(Requirement(clear_objects=True, max_response_ms=0.6, object_speed_m_s=2, object_gap_mm=50), cat)
    assert r.effective.max_response_ms == 0.6
    assert set(cats(r.best + r.others)) == {"T-CLEAR-A", "T-CLEAR-IP67"}


# ---- hard filters --------------------------------------------------------------------------

def test_bottle_requirement_best_three(cat):
    r = match_parts(BOTTLE, cat)
    assert cats(r.best) == ["T-CLEAR-B", "T-CLEAR-A", "T-CLEAR-C"]   # tie on points: shorter lead time first
    assert all(c.meets_spec for c in r.best)
    assert cats(r.others) == ["T-CLEAR-EOL"]


def test_each_hard_failure_is_explained_and_cited(cat):
    r = match_parts(BOTTLE, cat)
    ex = {e.catalog_number: e for e in r.excluded}
    assert hard(ex["T-CLEAR-IP67"], "ip").passed is False
    assert "IP69K" in hard(ex["T-CLEAR-IP67"], "ip").required
    assert hard(ex["T-CLEAR-NPN"], "output").passed is False
    assert hard(ex["T-CLEAR-SLOW"], "response_ms").passed is False
    assert "25" in hard(ex["T-CLEAR-SLOW"], "response_ms").actual
    assert hard(ex["T-DIFFUSE"], "clear_objects").passed is False
    assert hard(ex["T-RELAY"], "output").passed is False
    for e in r.excluded:
        for c in e.failed:
            assert c.source.startswith("https://datasheets.example/") or c.source.startswith("Plant lifecycle")
            assert c.spec_field


def test_discontinued_is_excluded_with_lifecycle_reason(cat):
    r = match_parts(BOTTLE, cat)
    ex = {e.catalog_number: e for e in r.excluded}
    lc = next(c for c in ex["T-CLEAR-DISC"].failed if c.field == "lifecycle")
    assert "Discontinued" in lc.actual
    assert "T-CLEAR-DISC" not in cats(r.best + r.others)


def test_voltage_range_and_ac_dc():
    cat = load_spec_catalog(FIX)
    r = match_parts(Requirement(supply_type="DC", supply_v=30, sensing="retroreflective_clear"), cat)
    names = cats(r.best + r.others)
    assert "T-CLEAR-B" not in names                      # 12..24 V only
    assert "T-CLEAR-A" in names
    r_ac = match_parts(Requirement(supply_type="AC", supply_v=120), cat)
    assert cats(r_ac.best) == ["T-RELAY"]


def test_sensing_range_must_fit(cat):
    r = match_parts(Requirement(sensing="inductive", sensing_range_mm=10), cat)
    assert r.best == []
    ind = next(e for e in r.excluded if e.catalog_number == "T-IND-M18")
    assert hard(ind, "range_mm").passed is False
    ok = match_parts(Requirement(sensing="inductive", sensing_range_mm=5), cat)
    assert cats(ok.best) == ["T-IND-M18"]


def test_category_or_principle_filter(cat):
    r = match_parts(Requirement(sensing="photoelectric", supply_v=24), cat)
    assert "T-IND-M18" not in cats(r.best + r.others)
    r2 = match_parts(Requirement(sensing="diffuse"), cat)
    assert cats(r2.best) == ["T-DIFFUSE"]


def test_temperature_window(cat):
    r = match_parts(Requirement(sensing="retroreflective_clear", ambient_min_c=-25, ambient_max_c=60), cat)
    assert cats(r.best + r.others) == ["T-CLEAR-C"]


def test_ip_ladder():
    cat = load_spec_catalog(FIX)
    r = match_parts(Requirement(sensing="retroreflective_clear", ip_rating="IP68"), cat)
    assert cats(r.best + r.others) == ["T-CLEAR-C"]       # only one rated IP68
    r67 = match_parts(Requirement(sensing="retroreflective_clear", ip_rating="IP67"), cat)
    assert "T-CLEAR-C" in cats(r67.best + r67.others)     # IP68 covers IP67


# ---- soft fit and our edge -----------------------------------------------------------------

def test_soft_lines_carry_points_and_sources(cat):
    r = match_parts(BOTTLE, cat)
    a = r.best[0]
    soft = [c for c in a.checks if c.kind == "soft"]
    assert {c.field for c in soft} >= {"connector", "lifecycle", "washdown_material", "response_margin"}
    assert sum(c.points for c in soft) == a.score
    assert a.score <= a.max_score
    assert all(c.source for c in a.checks)


def test_shelf_and_installed_base_win_ties():
    cat = load_spec_catalog(FIX)
    site = SiteContext(
        shelf=[ShelfItem(catalog_number="T-CLEAR-C", quantity=2, location="Main stores")],
        installed=[InstalledItem(catalog_number="t-clear-c", machine_name="Filler 2")],
    )
    r = match_parts(BOTTLE, cat, site)
    assert cats(r.best)[0] == "T-CLEAR-C"
    c = r.best[0]
    assert c.on_shelf_qty == 2 and c.shelf_locations == ["Main stores"]
    assert c.installed_on == ["Filler 2"]
    assert any("on the shelf" in w for w in c.why)
    assert r.on_shelf == ["T-CLEAR-C"]


def test_shelf_part_that_fails_is_not_on_shelf_list():
    cat = load_spec_catalog(FIX)
    site = SiteContext(shelf=[ShelfItem(catalog_number="T-CLEAR-NPN", quantity=5, location="Bin 4")])
    r = match_parts(BOTTLE, cat, site)
    assert r.on_shelf == []
    ex = next(e for e in r.excluded if e.catalog_number == "T-CLEAR-NPN")
    assert ex.on_shelf_qty == 5                      # still shown, so the engineer knows why it is not used


def test_plant_lifecycle_record_wins_over_datasheet():
    cat = load_spec_catalog(FIX)
    src = "https://vendor.example/notices/T-CLEAR-A"
    site = SiteContext(installed=[InstalledItem(catalog_number="T-CLEAR-A", machine_name="Capper",
                                                lifecycle_status="Discontinued", lifecycle_source_url=src)])
    r = match_parts(BOTTLE, cat, site)
    ex = next(e for e in r.excluded if e.catalog_number == "T-CLEAR-A")
    lc = next(c for c in ex.failed if c.field == "lifecycle")
    assert lc.source == src
    assert ex.lifecycle_from == "plant record"


def test_lifecycle_record_spellings_are_normalised():
    assert InstalledItem(catalog_number="X", machine_name="M", lifecycle_status="end_of_life").lifecycle_status == "End of life"
    assert InstalledItem(catalog_number="X", machine_name="M", lifecycle_status="discontinued").lifecycle_status == "Discontinued"
    assert InstalledItem(catalog_number="X", machine_name="M", lifecycle_status="active_mature").lifecycle_status == "Active Mature"
    assert InstalledItem(catalog_number="X", machine_name="M", lifecycle_status="").lifecycle_status is None


def test_end_of_life_is_flagged(cat):
    r = match_parts(BOTTLE, cat)
    eol = r.others[0]
    assert eol.lifecycle_status == "End of life"
    assert any("End of life" in f for f in eol.flags)


def test_lead_time_reported_and_unknown_flagged():
    cat = load_spec_catalog(FIX)
    r = match_parts(Requirement(sensing="inductive"), cat)
    c = r.best[0]
    assert c.lead_time_days is None
    assert any("Lead time not known" in f for f in c.flags)


def test_ranking_is_deterministic(cat):
    a = match_parts(BOTTLE, cat).model_dump()
    b = match_parts(BOTTLE, cat).model_dump()
    assert a == b


def test_limit_and_counts(cat):
    r = match_parts(BOTTLE, cat, limit=1)
    assert len(r.best) == 1 and len(r.others) == 3
    assert r.counts.checked == 11
    assert r.counts.meets_spec == 4
    assert r.counts.excluded == 7


def test_never_says_compatible_or_safe(cat):
    text = json.dumps(match_parts(BOTTLE, cat).model_dump(), default=str).lower()
    assert "compatible" not in text
    assert "safe to install" not in text
    assert "a person confirms" in match_parts(BOTTLE, cat).note.lower()


def test_real_catalog_bottle_demo():
    r = match_parts(BOTTLE, default_spec_catalog())
    assert len(r.best) == 3
    for c in r.best:
        assert c.meets_spec and c.lifecycle_status != "Discontinued"
        assert c.manufacturer
