"""STEP / IGES to light GLB (brief 314). Synthetic models only, built in the test."""
from __future__ import annotations

import importlib
import json
import struct
import sys
from array import array
from pathlib import Path

import pytest

import cad
from cad.mesh import cluster, glb_size, write_glb
from cad.model_child import Stop, levels
from cad.model_convert import kernel_name

STEP_HEAD = b"ISO-10303-21;\nHEADER;\nENDSEC;\n"
needs_kernel = pytest.mark.skipif(not cad.kernel_available(), reason="needs the build extra (Open CASCADE)")


def grid(n: int, size: float = 2.0) -> tuple[array, array]:
    """A flat n x n grid of quads as loose triangles (every corner repeated), like per-face meshes."""
    vertices, step = array("d"), size / n
    for i in range(n):
        for j in range(n):
            x, z = i * step, j * step
            for dx, dz in ((0, 0), (1, 1), (1, 0), (0, 0), (0, 1), (1, 1)):
                vertices.extend((x + dx * step, 0.0, z + dz * step))
    return vertices, array("I", range(len(vertices) // 3))


def parse_glb(data: bytes) -> tuple[dict, bytes]:
    magic, version, total = struct.unpack_from("<4sII", data)
    assert (magic, version, total) == (b"glTF", 2, len(data))
    n = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20:20 + n]), data[28 + n:]


def test_welding_merges_shared_corners_and_keeps_the_triangles():
    vertices, triangles = cluster(*grid(10), 1e-6)
    assert len(vertices) // 3 == 121 and len(triangles) // 3 == 200


def test_clustering_decimates_and_drops_collapsed_triangles():
    vertices, triangles = cluster(*grid(100), 0.2)
    assert 0 < len(triangles) // 3 < 20000 / 50
    assert max(triangles) == len(vertices) // 3 - 1


def test_glb_is_readable_and_has_its_bounds():
    vertices, triangles = cluster(*grid(4), 1e-6)
    data = write_glb(vertices, triangles)
    document, binary = parse_glb(data)
    positions, indices = document["accessors"]
    assert positions["min"] == [0, 0, 0] and positions["max"] == [2, 0, 2]
    assert indices["count"] == len(triangles) and indices["componentType"] == 5123
    assert document["buffers"][0]["byteLength"] == len(binary)
    assert len(data) <= glb_size(vertices, triangles)


def test_a_large_mesh_uses_wide_indices():
    vertices = array("d", (float(v) for i in range(70_000) for v in (i, 0, 0)))
    triangles = array("I", (0, 1, 69_999))
    assert parse_glb(write_glb(vertices, triangles))[0]["accessors"][1]["componentType"] == 5125


def test_every_level_fits_its_budget_and_gets_lighter():
    budgets = [200_000, 60_000, 15_000]
    made = levels(*grid(300), 2.8, budgets)
    sizes = [len(write_glb(*m)) for m in made]
    assert all(size <= budget for size, budget in zip(sizes, budgets))
    assert sizes == sorted(sizes, reverse=True)


def test_a_budget_nothing_fits_in_is_refused():
    with pytest.raises(Stop):
        levels(*grid(20), 2.8, [100, 100, 100])


def test_the_three_levels_together_are_under_5_mb():
    assert len(cad.LOD_BUDGETS) == 3 and sum(cad.LOD_BUDGETS) <= 5_000_000


@pytest.mark.parametrize("name,data", [
    ("model.stl", b"solid x"),
    ("model.step", b"PK\x03\x04 not a step file"),
    ("model.igs", b"ISO-10303-21;\n"),
])
def test_other_files_are_refused(name, data):
    with pytest.raises(cad.CadModelUnsupported):
        cad.check_model_source(name, data)


def test_the_first_line_decides_the_format():
    assert cad.check_model_source("M.STP", STEP_HEAD) == "step"
    iges = b"sample".ljust(72) + b"S      1\r\n"
    assert cad.check_model_source("m.iges", iges) == "iges"


def test_a_huge_model_is_refused_before_any_process_starts(monkeypatch):
    monkeypatch.setattr("subprocess.run", lambda *a, **k: pytest.fail("must not start a process"))
    with pytest.raises(cad.CadModelTooLarge):
        cad.convert_model("huge.step", STEP_HEAD + b" " * cad.MAX_MODEL_BYTES)


def child(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_a_conversion_that_hangs_is_stopped():
    with pytest.raises(cad.CadModelTimeout):
        cad.convert_model("m.step", STEP_HEAD, timeout_s=1, command=child("import time; time.sleep(60)"))


@pytest.mark.parametrize("exit_code,error", [
    (3, cad.CadBuildUnavailable), (4, cad.CadModelUnreadable), (5, cad.CadModelTooComplex), (1, cad.CadModelTooComplex),
])
def test_the_child_exit_code_names_the_problem(exit_code, error):
    with pytest.raises(error):
        cad.convert_model("m.step", STEP_HEAD, command=child(f"raise SystemExit({exit_code})"))


def test_the_child_gets_no_secrets(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    with pytest.raises(cad.CadModelUnreadable):  # exit 4 only when the variable did not reach the child
        cad.convert_model("m.step", STEP_HEAD,
                          command=child("import os; raise SystemExit(9 if 'DATABASE_URL' in os.environ else 4)"))


# ---- the real kernel (CI job `cad`) ----------------------------------------------------------------------

def step_bytes(tmp_path: Path) -> bytes:
    """A sample machine: a 2000 x 1000 x 500 mm body with a round tank standing on it."""
    from cad.templates.base import bd

    b = bd()
    body = b.Pos(1000, 500, 250) * b.Box(2000, 1000, 500)
    tank = b.Pos(500, 500, 900) * b.Cylinder(300, 800)
    path = tmp_path / "sample.step"
    b.export_step(b.Compound(children=[body, tank]), str(path))
    return path.read_bytes()


@needs_kernel
def test_a_synthetic_step_converts(tmp_path):
    made = cad.convert_model("sample.step", step_bytes(tmp_path))
    assert made.size_mm == pytest.approx((2000, 1300, 1000), abs=2)  # width, height (CAD Z), depth
    assert [lod.triangles > 0 for lod in made.lods] == [True, True, True]
    assert sum(len(lod.glb) for lod in made.lods) < 5_000_000
    assert parse_glb(made.lods[0].glb)[0]["accessors"][0]["max"][1] == pytest.approx(1.3, abs=0.01)


@needs_kernel
def test_a_synthetic_iges_converts(tmp_path):
    from cad.templates.base import bd

    IGESControl_Writer = importlib.import_module(f"{kernel_name()}.IGESControl").IGESControl_Writer
    writer = IGESControl_Writer()
    writer.AddShape(bd().Box(400, 300, 200).wrapped)
    path = tmp_path / "sample.igs"
    assert writer.Write(str(path))
    made = cad.convert_model("sample.igs", path.read_bytes())
    assert made.size_mm == pytest.approx((400, 200, 300), abs=2)


@needs_kernel
def test_a_model_with_too_many_faces_is_refused(tmp_path):
    with pytest.raises(cad.CadModelTooComplex):
        cad.convert_model("sample.step", step_bytes(tmp_path), max_faces=3)


@needs_kernel
def test_a_broken_step_is_unreadable():
    with pytest.raises(cad.CadModelUnreadable):
        cad.convert_model("broken.step", STEP_HEAD + b"DATA;\nnonsense\n")


@needs_kernel
def test_the_sample_plant_model_converts():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "sample_plant"))
    from model_step import sample_machine_step

    made = cad.convert_model("SAMPLE_filler.step", sample_machine_step())
    assert made.size_mm == pytest.approx((3000, 2600, 2000), abs=2)
