"""rules.taxonomy: the equipment taxonomy YAML, kept in step with migration 0015."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from rules.loader import RuleDataError
from rules.taxonomy import (
    TAXONOMY_FILE, Taxonomy, default_taxonomy, load_taxonomy, require_machine_category, require_part_category,
)

REPO = Path(__file__).resolve().parents[3]
MIGRATION = REPO / "db" / "migrations" / "0015_all_equipment.sql"


def _check_values(table: str) -> set[str]:
    sql = MIGRATION.read_text(encoding="utf-8")
    m = re.search(rf"alter table {table} add constraint {table}_category_check check \(category in \((.*?)\)\);",
                  sql, re.S)
    assert m, f"no category CHECK for {table} in 0015"
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


def test_default_file_is_the_repo_taxonomy():
    assert TAXONOMY_FILE == REPO / "data" / "taxonomy" / "equipment.yml"
    t = default_taxonomy()
    assert isinstance(t, Taxonomy) and t.version == 1


@pytest.mark.parametrize("table", ["machine", "machine_profile"])
def test_machine_categories_match_migration_0015(table):
    assert set(default_taxonomy().machine_categories) == _check_values(table)


def test_part_categories_match_migration_0015():
    assert set(default_taxonomy().part_categories) == _check_values("catalog_part")


def test_covers_whole_plant_not_only_controls():
    t = default_taxonomy()
    for c in ("plc_cell", "robot_cell", "compressor", "cnc_machine", "power_tools", "test_measurement"):
        assert c in t.machine_categories
    assert "equipment" in t.part_categories
    assert t.machine_label("compressor") == "Air compressor or dryer"
    assert t.part_label("equipment") == "Whole machine or unit"


def test_require_category_normalizes_and_rejects_unknown():
    assert require_machine_category(" Compressor ") == "compressor"
    assert require_part_category("EQUIPMENT") == "equipment"
    with pytest.raises(ValueError, match="unknown machine category"):
        require_machine_category("spaceship")
    with pytest.raises(ValueError, match="unknown part category"):
        require_part_category("plc_cell")


def test_unknown_label_raises():
    with pytest.raises(KeyError):
        default_taxonomy().machine_label("nope")


@pytest.mark.parametrize("body", [
    "version: 1\nmachine_categories: {}\npart_categories: {other: Other}\n",           # empty machine list
    "version: 1\nmachine_categories: {Bad-Key: x, other: Other}\npart_categories: {other: Other}\n",
    "version: 1\nmachine_categories: {plc_cell: ''}\npart_categories: {other: Other}\n",  # empty label
    "machine_categories: {other: Other}\npart_categories: {other: Other}\n",            # no version
    "version: 1\nmachine_categories: {other: Other}\npart_categories: {other: Other}\nextra: 1\n",
    ": not yaml : [",
])
def test_invalid_files_raise_rule_data_error(tmp_path, body):
    p = tmp_path / "equipment.yml"
    p.write_text(body, encoding="utf-8")
    with pytest.raises(RuleDataError):
        load_taxonomy(p)


def test_missing_file_raises_rule_data_error(tmp_path):
    with pytest.raises(RuleDataError):
        load_taxonomy(tmp_path / "nope.yml")
