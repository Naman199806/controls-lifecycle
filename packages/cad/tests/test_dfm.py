import pytest

from cad import CHECKS_VERSION, GUARD_NOTE, RULES, TEMPLATES, evaluate, passed


def fails(template, **params):
    e = evaluate(template, params)
    return {(c.rule_id, c.subject) for c in e.checks if c.status == "fail"}


@pytest.mark.parametrize("key", sorted(TEMPLATES))
def test_defaults_pass_and_every_check_cites_its_rule_and_source(key):
    e = evaluate(key, {})
    assert e.passed, [c for c in e.checks if c.status == "fail"]
    assert e.checks
    for c in e.checks:
        assert c.rule_id in RULES and c.source and c.title and c.message
    assert CHECKS_VERSION.startswith("cad-dfm-")


def test_sensor_bracket_rules():
    # M30 sensor in a 40 mm wide bracket: the hole is too close to the sides (EN 1993-1-8: 1.2 d0)
    assert ("CAD-HOLE-2", "Sensor hole") in fails("sensor_bracket", sensor_thread="M30", width=40, standoff=60)
    # the slot must cover the adjustment the person asked for
    assert fails("sensor_bracket", slot_length=5, adjustment_needed=10) == {("CAD-SLOT-1", "Mounting slot")}
    # aluminium 5754 needs R >= 1.5 T
    assert fails("sensor_bracket", material="aluminium_5754", thickness=3, bend_radius=3) == {("CAD-BEND-1", "Bend")}
    assert not fails("sensor_bracket", material="aluminium_5754", thickness=3, bend_radius=4.5)
    # PETG is printed, not bent
    assert ("CAD-MAT-1", "PETG by Laser cut + press-brake bend (sheet)") in fails("sensor_bracket", material="petg")
    # 1 mm printed wall is under 1.2 mm; sheet rules do not apply to a printed part
    got = fails("sensor_bracket", process="3d_print", material="petg", thickness=1)
    assert ("CAD-WALL-1", "Bracket thickness") in got
    assert not {r for r, _ in got} & {"CAD-BEND-1", "CAD-BEND-2", "CAD-HOLE-4", "CAD-SHEET-1"}
    # sensor hole too low: runs into the bend
    got = fails("sensor_bracket", standoff=14)
    assert ("CAD-HOLE-4", "Sensor hole") in got and ("CAD-FIT-1", "Sensor clears the base leg") in got


def test_sheet_guard_rules():
    assert ("CAD-BEND-2", "Mounting flange") in fails("guard_panel", thickness=2, bend_radius=2, flange=7)
    assert ("CAD-HOLE-4", "Fixing holes") in fails("guard_panel", thickness=3, bend_radius=3, flange=20, bolt="M8")
    assert ("CAD-HOLE-3", "Fixing holes") in fails("guard_panel", width=60, holes=6)
    assert ("CAD-BEND-1", "Flange bend") in fails("guard_panel", thickness=2, bend_radius=1)


def test_plate_rules():
    assert ("CAD-HOLE-3", "Bolt holes") in fails("mounting_plate", pitch_x=10)
    assert ("CAD-SHEET-1", "Sheet thickness") in fails("mounting_plate", thickness=10)
    assert not fails("mounting_plate", thickness=10, process="cnc", material="aluminium_6082")
    assert ("CAD-FIT-1", "Centre hole clears the bolt holes") in fails("mounting_plate", center_hole=100)
    assert ("CAD-HOLE-2", "Bolt holes") in fails("mounting_plate", pitch_x=115)
    assert not fails("mounting_plate", holes_x=1, holes_y=1, center_hole=0)


def test_clamp_and_v_block_rules():
    assert fails("sensor_clamp", slit_width=0.4) == {("CAD-SLIT-1", "Clamp slit")}
    assert ("CAD-SLIT-1", "Clamp slit") in fails("sensor_clamp", slit_width=0.8, process="cnc", material="pom")
    assert ("CAD-WALL-1", "Wall under the bore") in fails("sensor_clamp", bore_height=6.5)
    assert ("CAD-FIT-1", "Part seats on the V flanks") in fails("v_block", part_diameter=60, v_depth=5)
    assert ("CAD-FIT-1", "Part stands above the block") in fails("v_block", part_diameter=4, v_depth=20)
    assert ("CAD-WALL-1", "Floor under the V") in fails("v_block", height=20, v_depth=19.5, part_diameter=2)


def test_passed_reads_stored_dicts():
    e = evaluate("sensor_bracket", {"slot_length": 0})
    stored = [c.to_dict() for c in e.checks]
    assert passed(stored) is False and e.passed is False


def test_notes_never_rate_a_part_and_guards_get_the_fixed_note():
    for t in TEMPLATES.values():
        notes = " ".join(t.all_notes()).lower()
        assert "draft: verify before use" in notes and "not a safety-rated part" in notes
        assert (GUARD_NOTE in t.all_notes()) == (t.key == "guard_panel")
    assert "qualified person" in GUARD_NOTE and "risk assessment" in GUARD_NOTE
