"""Seed lists: CSV files of public model / catalog numbers, one or more per vendor.

Columns: ``vendor,model_or_catalog_number,category,family`` where ``category`` is a part category
from ``data/taxonomy/equipment.yml``. The older ``vendor,catalog_number,family`` files (PLC
vendors) still load, with an empty category.
"""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from parser import normalize_catalog_number

REPO = Path(__file__).resolve().parents[2]
SEED_DIR = REPO / "data" / "catalog_seeds"
TAXONOMY_FILE = REPO / "data" / "taxonomy" / "equipment.yml"
# Full vendor names, as stored in the catalog. Order is the default run order.
VENDORS = (
    "Rockwell Automation", "Siemens", "Mitsubishi Electric",
    # compressors
    "Atlas Copco", "Kaeser Kompressoren", "Ingersoll Rand",
    # robots
    "FANUC", "ABB", "Yaskawa Electric", "KUKA",
    # sensors and vision
    "Keyence", "SICK", "Cognex",
    # pneumatics and hydraulics
    "Festo", "SMC", "Parker Hannifin",
    # drives
    "SEW-Eurodrive", "Danfoss",
    # measurement
    "Mitutoyo", "Fluke", "Zeiss",
    # fastening tools
    "Desoutter",
    # CNC machine tools
    "Haas Automation", "Yamazaki Mazak",
)
_EXTRA_SLUGS = {"rockwell": "Rockwell Automation",
                "mitsubishi": "Mitsubishi Electric", "mazak": "Yamazaki Mazak", "sew": "SEW-Eurodrive"}
LEGACY_COLUMNS = ("vendor", "catalog_number", "family")
COLUMNS = ("vendor", "model_or_catalog_number", "category", "family")


def _slugs() -> dict[str, str]:
    """Short names for --vendor: kebab-case full name and its first word (atlas-copco, atlas)."""
    out: dict[str, str] = {}
    for v in VENDORS:
        kebab = re.sub(r"[^a-z0-9]+", "-", v.lower()).strip("-")
        out[kebab] = v
        out.setdefault(kebab.split("-")[0], v)
    out.update(_EXTRA_SLUGS)
    return out


_SLUGS = _slugs()


class SeedError(ValueError):
    """A seed list, source config or vendor filter is invalid. The message says where."""


@dataclass(frozen=True)
class SeedPart:
    vendor: str
    catalog_number: str  # normalized base (parser.normalize_catalog_number)
    family: str
    category: str = ""  # taxonomy part category; empty for legacy PLC lists

    @property
    def key(self) -> str:
        return f"{self.vendor}|{self.catalog_number}"


def resolve_vendors(names: Optional[Iterable[str]]) -> list[str]:
    """Full vendor names for a filter of full names or slugs (rockwell, fanuc, atlas-copco, ...)."""
    if not names:
        return list(VENDORS)
    out: list[str] = []
    for raw in names:
        n = raw.strip()
        full = next((v for v in VENDORS if v.lower() == n.lower()), None) or _SLUGS.get(n.lower())
        if full is None:
            raise SeedError(f"unknown vendor {raw!r}; use one of {', '.join(VENDORS)} "
                            f"(or a short name such as rockwell, fanuc, atlas-copco)")
        if full not in out:
            out.append(full)
    return out


@lru_cache(maxsize=4)
def part_categories(path: Path = TAXONOMY_FILE) -> frozenset[str]:
    """Part category keys from the equipment taxonomy (the source of truth shared with the DB)."""
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return frozenset((data.get("part_categories") or {}).keys())


def load_seeds(seed_dir: Path = SEED_DIR, vendors: Optional[Iterable[str]] = None) -> list[SeedPart]:
    """Every *.csv in ``seed_dir`` (sorted), normalized and de-duplicated, in file order."""
    wanted = set(resolve_vendors(vendors))
    parts: list[SeedPart] = []
    seen: set[str] = set()
    for path in sorted(Path(seed_dir).glob("*.csv")):
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            columns = tuple(reader.fieldnames or ())
            if columns not in (COLUMNS, LEGACY_COLUMNS):
                raise SeedError(f"{path.name}: columns must be {','.join(COLUMNS)} "
                                f"(or the older {','.join(LEGACY_COLUMNS)})")
            legacy = columns == LEGACY_COLUMNS
            number_col = "catalog_number" if legacy else "model_or_catalog_number"
            for line, row in enumerate(reader, start=2):
                vendor = (row["vendor"] or "").strip()
                raw = (row[number_col] or "").strip()
                family = (row["family"] or "").strip()
                category = "" if legacy else (row["category"] or "").strip()
                if vendor not in VENDORS:
                    raise SeedError(f"{path.name}:{line}: vendor {vendor!r} is not a full vendor name")
                if not raw:
                    raise SeedError(f"{path.name}:{line}: {number_col} is empty")
                if not legacy and category not in part_categories():
                    raise SeedError(f"{path.name}:{line}: category {category!r} is not a part category in "
                                    f"data/taxonomy/equipment.yml")
                part = SeedPart(vendor, normalize_catalog_number(raw)[0], family, category)
                if part.vendor in wanted and part.key not in seen:
                    seen.add(part.key)
                    parts.append(part)
    return parts
