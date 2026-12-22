"""Brief 316 on a real Postgres: the plant plan, its places, line drawings and row-level security. Synthetic data."""
from __future__ import annotations

import uuid

import pytest

from store import layout, lines, machines, plant_map, plants
from store.errors import StoreInvalidInput, StoreNotFound

BOX = [[0, 0], [4000, 0], [4000, 2000], [0, 2000]]


@pytest.fixture
def world(a):
    with a() as s:
        plant = plants.create(s, f"Map plant {uuid.uuid4().hex[:6]}").id
        one, two = lines.create(s, plant, "Line 1").id, lines.create(s, plant, "Line 2").id
        m = machines.create(s, one, "Filler").id
    return plant, one, two, m


def test_save_replace_and_read(a, world):
    plant, one, two, _ = world
    with a() as s:
        assert plant_map.get(s, plant) is None
        got = plant_map.save(s, plant, width_mm=50000, depth_mm=30000, background_svg="<svg/>", source_name="p.dxf",
                             places={one: BOX, two: BOX})
        assert (got.width_mm, got.background_svg, got.source_name) == (50000, "<svg/>", "p.dxf")
        assert set(got.places) == {str(one), str(two)}
    with a() as s:
        plant_map.save(s, plant, width_mm=60000, depth_mm=30000, background_svg="", source_name="q.dxf",
                       places={two: BOX})
        got = plant_map.get(s, plant)
        assert got.width_mm == 60000 and set(got.places) == {str(two)}


def test_only_this_plants_lines_and_only_this_company(a, b, world):
    plant, one, _, _ = world
    with a() as s:
        other = plants.create(s, f"Other plant {uuid.uuid4().hex[:6]}").id
        with pytest.raises(StoreInvalidInput):
            plant_map.save(s, other, width_mm=1000, depth_mm=1000, background_svg="", source_name="", places={one: BOX})
        plant_map.save(s, plant, width_mm=50000, depth_mm=30000, background_svg="", source_name="", places={one: BOX})
    with b() as s:
        with pytest.raises(StoreNotFound):
            plant_map.get(s, plant)
        with pytest.raises(StoreNotFound):
            plant_map.save(s, plant, width_mm=1, depth_mm=1, background_svg="", source_name="", places={})


def test_line_drawings_are_the_published_machines_and_conveyors(a, world):
    plant, one, two, m = world
    items = [layout.Item(uuid.uuid4(), "machine", BOX, machine_id=m), layout.Item(uuid.uuid4(), "wall", BOX)]
    with a() as s:
        layout.save_draft(s, one, layout.Drawing(width_mm=10000, depth_mm=5000, items=items))
        assert plant_map.line_drawings(s, [one, two]) == {}            # a draft is not drawn
        layout.publish(s, one, 1)
        got = plant_map.line_drawings(s, [one, two])
        assert set(got) == {str(one)} and [x.kind for x in got[str(one)].shapes] == ["machine"]
        assert plant_map.machines_by_line(s, [one, two]) == {str(one): [m]}
