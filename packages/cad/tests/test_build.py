"""Geometry and exports. Needs the build extra (build123d, reportlab); skipped where it is missing."""
import pytest

pytest.importorskip("build123d")
pytest.importorskip("reportlab")

import cad  # noqa: E402
from cad import TEMPLATES, build_outputs, evaluate  # noqa: E402


@pytest.mark.parametrize("key", sorted(TEMPLATES))
def test_every_template_exports_step_stl_glb_and_a_pdf_drawing(key):
    e = evaluate(key, {"quantity": 4})
    out = build_outputs(key, e.params, title=f"Test {key}", part_id="00000000-0000-0000-0000-000000000001")
    f = out.files
    assert set(f) == set(cad.FILE_KINDS)
    assert f["step"].startswith(b"ISO-10303-21")
    assert f["glb"][:4] == b"glTF"
    assert len(f["stl"]) > 84
    assert f["pdf"].startswith(b"%PDF")
    assert out.volume_mm3 > 0 and all(x > 0 for x in out.bbox_mm)
    assert set(out.sha256) == set(f)


def test_bracket_envelope_follows_the_parameters_and_holes_are_cut():
    p = evaluate("sensor_bracket", {"standoff": 50, "base_length": 60, "width": 45, "sensor_thread": "M12"}).params
    out = build_outputs("sensor_bracket", p)
    assert out.bbox_mm == (60, 45, 50 + 1.5 * 13.5)
    full = build_outputs("sensor_bracket", {**p, "slot_length": 0})
    assert full.volume_mm3 > out.volume_mm3     # the slot removes material


def test_drawing_carries_the_fixed_notes():
    out = build_outputs("guard_panel", evaluate("guard_panel", {}).params, title="Infeed guard")
    pdf = out.files["pdf"]
    assert b"DRAFT: verify before use" in pdf
    assert b"qualified person" in pdf
    assert b"Infeed guard" in pdf
    bracket = build_outputs("sensor_bracket", evaluate("sensor_bracket", {}).params).files["pdf"]
    assert b"qualified person" not in bracket and b"Not a safety-rated part" in bracket


def test_parameters_are_validated_before_building():
    with pytest.raises(cad.CadParamsInvalid):
        build_outputs("v_block", {"v_depth": -1})
