"""data/taxonomy/equipment.yml and the category CHECK constraints in migration 0015 list the same values.

Parsed with pglast (not regex) so a reformatted migration still compares correctly. No database needed.
"""
from pathlib import Path

import pglast
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db" / "migrations" / "0015_all_equipment.sql"
TAXONOMY = ROOT / "data" / "taxonomy" / "equipment.yml"


def _strings(node) -> set[str]:
    """String constants anywhere under a pglast node (A_Const values only, not operator names)."""
    if isinstance(node, (list, tuple)):
        return set().union(*(_strings(n) for n in node)) if node else set()
    if type(node).__name__ == "A_Const":
        return {node.val.sval} if type(node.val).__name__ == "String" else set()
    found: set[str] = set()
    for k in getattr(node, "__slots__", ()):
        child = getattr(node, k, None)
        if child is not None and not isinstance(child, (str, int, float, bool)):
            found |= _strings(child)
    return found


def _check_constraints() -> dict[str, set[str]]:
    """{table: values} for every `alter table T add constraint ... check (category in (...))`."""
    out: dict[str, set[str]] = {}
    for raw in pglast.parse_sql(MIGRATION.read_text(encoding="utf-8")):
        stmt = raw.stmt
        if type(stmt).__name__ != "AlterTableStmt":
            continue
        for cmd in stmt.cmds:
            con = cmd.def_
            if type(con).__name__ == "Constraint" and con.raw_expr is not None:
                out[stmt.relation.relname] = _strings(con.raw_expr)
    return out


@pytest.fixture(scope="module")
def taxonomy():
    return yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))


def test_migration_has_all_three_constraints():
    assert set(_check_constraints()) == {"machine", "machine_profile", "catalog_part"}


@pytest.mark.parametrize("table,key", [
    ("machine", "machine_categories"), ("machine_profile", "machine_categories"), ("catalog_part", "part_categories"),
])
def test_taxonomy_matches_check_constraint(taxonomy, table, key):
    assert _check_constraints()[table] == set(taxonomy[key])


def test_taxonomy_version_named_in_migration(taxonomy):
    assert f"equipment.yml v{taxonomy['version']}" in MIGRATION.read_text(encoding="utf-8")
