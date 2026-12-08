"""All-equipment catalog (brief 65): machine categories, whole machines as catalog parts.

Unit checks run without a database; the rest use the Postgres fixtures from conftest.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest

import store.catalog as catalog
import store.machines as machines
from store import lines, plants
from store.errors import StoreInvalidInput, StoreNotFound

ROOT = Path(__file__).resolve().parents[3]
TAXONOMY = ROOT / "data" / "taxonomy" / "equipment.yml"
URL = "https://vendor.example.com/lifecycle/ga37"
URL2 = "https://vendor.example.com/lifecycle/ga37plus"


class NoDb:
    """A session that fails if any SQL runs: validation must happen first."""

    @property
    def conn(self):
        raise AssertionError("SQL ran before validation")


def _yaml_keys(section: str) -> set[str]:
    """Keys of a top-level mapping in equipment.yml (plain parse: store does not depend on pyyaml)."""
    text = TAXONOMY.read_text(encoding="utf-8")
    body = re.search(rf"^{section}:\n((?:[ \t]+.*\n?)+)", text, re.M).group(1)
    return set(re.findall(r"^[ \t]+([a-z_]+):", body, re.M))


def test_store_category_sets_match_taxonomy_yaml():
    assert machines.MACHINE_CATEGORIES == _yaml_keys("machine_categories")
    assert catalog.PART_CATEGORIES == _yaml_keys("part_categories")
    assert {"compressor", "robot_cell", "cnc_machine", "power_tools", "test_measurement"} <= machines.MACHINE_CATEGORIES
    assert "equipment" in catalog.PART_CATEGORIES


def test_create_machine_rejects_unknown_category_before_sql():
    with pytest.raises(StoreInvalidInput) as e:
        machines.create(NoDb(), uuid.uuid4(), "Spaceship", category="spaceship")
    assert e.value.details["field"] == "category"


def test_set_category_and_list_filter_validate_before_sql():
    with pytest.raises(StoreInvalidInput):
        machines.set_category(NoDb(), uuid.uuid4(), "nope")
    with pytest.raises(StoreInvalidInput):
        machines.list(NoDb(), category="nope")


def test_normalize_machine_category():
    assert machines.normalize_category(" Compressor ") == "compressor"


def test_ensure_part_rejects_unknown_part_category():
    with pytest.raises(StoreInvalidInput):
        catalog.ensure_part(NoDb(), "Atlas Copco", "GA37", category="plc_cell")


def test_equipment_lifecycle_requires_source_and_status_before_sql():
    with pytest.raises(StoreInvalidInput):
        catalog.record_equipment_lifecycle(NoDb(), manufacturer="Atlas Copco", model="GA37",
                                           status="active_mature", source_url="")
    with pytest.raises(StoreInvalidInput):
        catalog.record_equipment_lifecycle(NoDb(), manufacturer="Atlas Copco", model="GA37",
                                           status="obsolete", source_url=URL)
    with pytest.raises(StoreInvalidInput):
        catalog.equipment_lifecycle(NoDb(), " ", "GA37")


# --------------------------------------------------------------------------- database


@pytest.fixture
def line_a(a):
    with a() as s:
        p = plants.create(s, f"Plant {uuid.uuid4().hex[:6]}")
        return lines.create(s, p.id, "Utilities").id


def test_machine_category_round_trip_and_filter(a, b, line_a):
    with a() as s:
        comp = machines.create(s, line_a, "Main air compressor", category="compressor", criticality=4)
        robot = machines.create(s, line_a, "Palletizer robot", category="ROBOT_CELL")
        plain = machines.create(s, line_a, "Old cell")
        assert machines.category_of(s, comp.id) == "compressor"
        assert machines.category_of(s, robot.id) == "robot_cell"
        assert machines.category_of(s, plain.id) == "other"  # column default
        assert machines.set_category(s, plain.id, "plc_cell") == "plc_cell"
        assert [m.id for m in machines.list(s, line_a, category="compressor").items] == [comp.id]
        counts = machines.category_counts(s, line_a)
        assert counts == {"compressor": 1, "plc_cell": 1, "robot_cell": 1}
    with b() as s:  # RLS: tenant B sees none of it
        assert machines.category_counts(s, line_a) == {}
        with pytest.raises(StoreNotFound):
            machines.category_of(s, comp.id)
        with pytest.raises(StoreNotFound):
            machines.set_category(s, comp.id, "pump")


def test_whole_machine_is_a_catalog_part_with_lifecycle_and_successor(svc, a):
    with svc() as s:
        old = catalog.record_equipment_lifecycle(s, manufacturer="Atlas Copco", model="GA37",
                                                 status="active_mature", source_url=URL)
        new_part = catalog.ensure_equipment(s, "Atlas Copco", "GA37+", description="Oil-injected screw compressor")
        catalog.link_successor(s, from_part_id=old.catalog_part_id, to_part_id=new_part,
                               kind="needs_rewire", source_url=URL2)
        assert catalog.part_category(s, old.catalog_part_id) == "equipment"
        # a module stays a module: ensure_part without category leaves it alone
        mod = catalog.ensure_part(s, "Rockwell Automation", "1756-L61/B", category="cpu")
        assert catalog.ensure_part(s, "Rockwell Automation", "1756-L61/B") == mod
        assert catalog.part_category(s, mod) == "cpu"
    with a() as s:  # tenant read of the shared catalog
        eq = catalog.equipment_lifecycle(s, "Atlas Copco", "ga37")
        assert eq is not None
        assert eq.model == "GA37" and eq.category == "equipment"
        assert eq.latest is not None and eq.latest.status == "active_mature" and eq.latest.source_url == URL
        assert [(x.to_part_id, x.kind, x.source_url) for x in eq.successors] == [(new_part, "needs_rewire", URL2)]
        assert catalog.equipment_lifecycle(s, "Atlas Copco", "GA99") is None
        assert catalog.find_part(s, "Atlas Copco", "GA37+") == new_part
        fresh = catalog.equipment_lifecycle(s, "Atlas Copco", "GA37+")
        assert fresh is not None and fresh.latest is None and fresh.successors == []


def test_tenants_cannot_write_equipment(a):
    with pytest.raises(Exception):
        with a() as s:
            catalog.ensure_equipment(s, "FANUC", "R-2000iC")
