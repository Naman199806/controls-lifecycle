"""Brief 352: which size a machine starts at, and where it came from. Invented machines only."""
from __future__ import annotations

import uuid

from rules.draft_layout import SIZES, DraftMachine
from rules.machine_sizes import Model3D, Sheet, Sibling, start_size

FILLER = DraftMachine(uuid.uuid4(), "Filler")
MODEL = Model3D(size_mm=(3100.0, 2200.0, 1400.0), turn_deg=0, tip_x_deg=0, tip_z_deg=0)
SHEET = Sheet(width_mm=2800, depth_mm=1300, height_mm=None, clear_mm=800, page=4, quote="Footprint: 2.8 x 1.3 m")
SIBLING = Sibling(width_mm=2600, depth_mm=1500, height_mm=2100, machine_name="Filler", line_name="Line 2")


def test_the_uploaded_3d_model_comes_first():
    got = start_size(FILLER, model=MODEL, sheet=SHEET, sibling=SIBLING)
    assert (got.source, got.width_mm, got.depth_mm, got.height_mm) == ("model", 3100, 1400, 2200)
    assert "3D model" in got.note and got.clear_mm == 800          # the clearance still comes from the data sheet


def test_a_model_on_its_side_or_turned_swaps_what_lies_on_the_floor():
    turned = start_size(FILLER, model=Model3D((3100, 2200, 1400), 90, 0, 0))
    assert (turned.width_mm, turned.depth_mm) == (1400, 3100)
    tipped = start_size(FILLER, model=Model3D((3100, 2200, 1400), 0, 90, 0))
    assert (tipped.width_mm, tipped.depth_mm, tipped.height_mm) == (3100, 2200, 1400)
    on_end = start_size(FILLER, model=Model3D((3100, 2200, 1400), 0, 0, 90))
    assert (on_end.width_mm, on_end.depth_mm, on_end.height_mm) == (2200, 1400, 3100)


def test_then_the_data_sheet_with_the_page_and_the_usual_height():
    got = start_size(FILLER, sheet=SHEET, sibling=SIBLING)
    assert (got.source, got.width_mm, got.depth_mm) == ("data_sheet", 2800, 1300)
    assert got.height_mm == SIZES["filler"][2] and "page 4" in got.note and got.clear_mm == 800


def test_then_the_same_model_on_another_line():
    got = start_size(FILLER, sibling=SIBLING)
    assert (got.source, got.width_mm, got.depth_mm, got.height_mm) == ("same_model", 2600, 1500, 2100)
    assert "Filler on Line 2" in got.note and got.clear_mm is None


def test_else_the_usual_size_of_its_kind_marked_a_guess():
    got = start_size(FILLER, sheet=Sheet(None, None, None, 700, 1, "Service clearance 700 mm"))
    assert got.source == "guess" and (got.width_mm, got.depth_mm, got.height_mm) == SIZES["filler"]
    assert "not measured" in got.note and got.clear_mm == 700
    unknown = start_size(DraftMachine(uuid.uuid4(), "Thing"))
    assert unknown.source == "guess" and unknown.shape == "block"
    chosen = start_size(DraftMachine(uuid.uuid4(), "Thing", chosen_shape="tank"))
    assert chosen.shape == "tank" and chosen.width_mm == SIZES["tank"][0]


def test_a_model_that_is_not_a_machines_size_is_passed_over():
    assert start_size(FILLER, model=Model3D((0, 0, 0), 0, 0, 0)).source == "guess"
    assert start_size(FILLER, model=Model3D((5, 2000, 2000), 0, 0, 0)).source == "guess"
