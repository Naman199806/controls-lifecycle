"""The equipment taxonomy: which machine and catalog part categories Racklore knows.

Source of truth is ``data/taxonomy/equipment.yml`` at the repo root; it must match the CHECK
constraints in ``db/migrations/0015_all_equipment.sql`` (tests enforce both). Categories are labels
for grouping and display; nothing here decides whether a part is compatible or safe to install.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from .loader import RuleDataError

TAXONOMY_FILE = Path(__file__).resolve().parents[4] / "data" / "taxonomy" / "equipment.yml"
_KEY = re.compile(r"^[a-z][a-z0-9_]*$")


class Taxonomy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    machine_categories: dict[str, str]
    part_categories: dict[str, str]

    @field_validator("machine_categories", "part_categories")
    @classmethod
    def _keys_and_labels(cls, v: dict[str, str]) -> dict[str, str]:
        if not v:
            raise ValueError("must list at least one category")
        for key, label in v.items():
            if not _KEY.match(key):
                raise ValueError(f"category key {key!r} must be snake_case")
            if not isinstance(label, str) or not label.strip():
                raise ValueError(f"category {key!r} needs a label")
        return v

    def machine_label(self, category: str) -> str:
        return self.machine_categories[category]

    def part_label(self, category: str) -> str:
        return self.part_categories[category]


def load_taxonomy(path: Path = TAXONOMY_FILE) -> Taxonomy:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return Taxonomy.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise RuleDataError(f"invalid taxonomy file {Path(path).name}: {exc}") from exc


@lru_cache(maxsize=1)
def default_taxonomy() -> Taxonomy:
    return load_taxonomy()


def _norm(value: str) -> str:
    return (value or "").strip().lower()


def require_machine_category(category: str, taxonomy: Taxonomy | None = None) -> str:
    """The normalized machine category, or ValueError if the taxonomy does not list it."""
    t = taxonomy or default_taxonomy()
    c = _norm(category)
    if c not in t.machine_categories:
        raise ValueError(f"unknown machine category {category!r}; expected one of {sorted(t.machine_categories)}")
    return c


def require_part_category(category: str, taxonomy: Taxonomy | None = None) -> str:
    """The normalized catalog part category, or ValueError if the taxonomy does not list it."""
    t = taxonomy or default_taxonomy()
    c = _norm(category)
    if c not in t.part_categories:
        raise ValueError(f"unknown part category {category!r}; expected one of {sorted(t.part_categories)}")
    return c


__all__ = [
    "TAXONOMY_FILE", "Taxonomy", "default_taxonomy", "load_taxonomy",
    "require_machine_category", "require_part_category",
]
