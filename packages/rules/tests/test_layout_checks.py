"""Brief 307: the fixed layout rules (units, polygons, bounds, 5% machine overlap, links), on synthetic shapes."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from rules.layout_checks import SOURCE, check_layout, overlap_area, signed_area, triangulate


def box(x, y, w, d):
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


def item(id_, footprint=None, kind="machine", machine_id="auto", label=""):
    return NS(id=id_, kind=kind, footprint=footprint or box(0, 0, 1000, 1000), label=label,
              machine_id=f"m-{id_}" if machine_id == "auto" and kind == "machine" else
              (None if machine_id == "auto" else machine_id))


def link(id_="l", from_item="a", to_item="b", path=()):
    return NS(id=id_, from_item=from_item, to_item=to_item, path=list(path))


def check(items, links=(), units="mm", width=10000, depth=10000):
    return check_layout(units=units, width_mm=width, depth_mm=depth, items=items, links=list(links))


def codes(found):
    return [i.code for i in found]


def test_a_sound_layout_has_no_findings():
    items = [item("a"), item("b", box(1000, 0, 1000, 1000)), item("c", box(0, 0, 9000, 9000), kind="zone")]
    assert check(items, [link(path=[[500, 500], [1500, 500]])]) == []


def test_units_and_bounds_size():
    assert codes(check([], units="inch")) == ["units"]
    assert codes(check([], width=0)) == ["bounds_size"]
    assert codes(check([], depth=float("nan"))) == ["bounds_size"]


def test_overlap_is_measured_against_the_smaller_machine_and_5_percent_is_allowed():
    big = item("a", box(0, 0, 4000, 4000))
    assert check([big, item("b", box(3950, 0, 1000, 1000))]) == []                 # exactly 5%
    found = check([big, item("b", box(3940, 0, 1000, 1000))])                       # 6%
    assert codes(found) == ["overlap"] and found[0].item_ids == ("a", "b")
    assert not found[0].blocks_save and found[0].source == SOURCE and "6%" in found[0].message
    # free items may lie over machines
    assert check([big, item("z", box(0, 0, 4000, 4000), kind="conveyor")]) == []


def test_overlap_area_of_concave_and_rotated_shapes():
    ell = [(0, 0), (30, 0), (30, 10), (10, 10), (10, 30), (0, 30)]
    assert sum(abs(signed_area(t)) for t in triangulate(ell)) == pytest.approx(500)
    assert overlap_area(ell, [(10, 10), (30, 10), (30, 30), (10, 30)]) == 0          # sits in the notch
    assert overlap_area(ell, list(reversed(ell))) == pytest.approx(500)              # winding does not matter
    diamond = [(5, -5), (15, 5), (5, 15), (-5, 5)]
    assert overlap_area(diamond, [(0, 0), (10, 0), (10, 10), (0, 10)]) == pytest.approx(100)
    assert overlap_area([(0, 0), (1, 0), (1, 1)], [(5, 5), (6, 5), (6, 6)]) == 0
    # a corner in the middle of a straight edge changes nothing
    assert overlap_area([(0, 0), (5, 0), (10, 0), (10, 10), (0, 10)], diamond) == pytest.approx(100)


@pytest.mark.parametrize("footprint", [
    [[0, 0], [10, 0]],                                   # two corners
    [[0, 0], [10, 0], [20, 0]],                          # no area
    [[0, 0], [10, 10], [10, 0], [0, 10]],                # bow tie
    [[0, 0], [10, 0], [10, 10], [0, 0]],                 # repeated corner
    [[0, 0], [30, 0], [30, 30], [20, 0], [0, 30]],       # a corner touching an edge
    [[0, 0], [10, 0], [10, float("inf")]],
    [[0, 0], [10, 0], "xy"],
    [[0, 0], [10, 0], [10]],
])
def test_broken_footprints_block_the_save(footprint):
    found = check([item("a", footprint)])
    assert codes(found) == ["footprint"] and found[0].blocks_save


def test_footprints_and_paths_outside_the_drawing_block_publishing_only():
    found = check([item("a", box(9500, 0, 1000, 1000)), item("b", box(-1, 2000, 100, 100), kind="wall")],
                  [link(path=[[0, 0], [0, 20000]])])
    assert codes(found) == ["out_of_bounds"] * 3 and not any(i.blocks_save for i in found)


def test_links_join_two_items():
    items = [item("a"), item("b", box(2000, 0, 10, 10))]
    for bad in (link(to_item="nope"), link(to_item="a"), link(from_item="nope")):
        assert codes(check(items, [bad])) == ["link_ends"]
    assert codes(check(items, [link(), link()])) == ["duplicate_id"]
    assert codes(check(items, [link(path=[["x", 1]])])) == ["path"]


def test_ids_and_machines_are_unique_and_machine_items_name_one():
    assert "duplicate_id" in codes(check([item("a"), item("a", box(5000, 0, 10, 10), machine_id="other")]))
    assert codes(check([item("a", machine_id=None)])) == ["machine_missing"]
    assert codes(check([item("a", machine_id="m"), item("b", box(5000, 0, 10, 10), machine_id="m")])) == ["machine_twice"]


def test_findings_and_sizes_are_limited():
    stacked = [item(str(n)) for n in range(40)]
    assert len(check(stacked)) == 50
    assert codes(check([item(str(n), kind="zone") for n in range(1001)])) == ["too_large"]
    many_broken = [item(str(n), [[0, 0], [1, 1]]) for n in range(60)]
    assert len(check(many_broken)) == 50


# ---- brief 351: a link's belt ------------------------------------------------------------------------------------

def belted(item_id="c", corners=(), id_="l", from_item="a", to_item="b"):
    return NS(id=id_, from_item=from_item, to_item=to_item, path=[],
              belt=NS(item_id=item_id, width_mm=500, corners=list(corners)))


def test_a_belt_is_a_conveyor_on_this_layout_and_carries_one_link():
    items = [item("a"), item("b", box(3000, 0, 1000, 1000)),
             item("c", box(1000, 250, 2000, 500), kind="conveyor")]
    assert check(items, [belted()]) == []
    for bad in ("a", "nowhere"):
        found = check(items, [belted(item_id=bad)])
        assert codes(found) == ["belt_item"] and found[0].blocks_save and "brief 351" in found[0].source
    two = [belted(), belted(id_="m", from_item="b", to_item="a")]
    assert codes(check(items, two)) == ["belt_item"]


def test_a_kept_corner_outside_the_floor_stops_publishing_not_saving():
    items = [item("a"), item("b", box(3000, 0, 1000, 1000)), item("c", box(1000, 250, 2000, 500), kind="conveyor")]
    found = check(items, [belted(corners=[[-1, 500]])])
    assert codes(found) == ["out_of_bounds"] and not found[0].blocks_save
