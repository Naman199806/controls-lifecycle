"""Seed lists: CSV files (vendor, catalog_number, family) of public catalog numbers."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from parser import normalize_catalog_number

REPO = Path(__file__).resolve().parents[2]
SEED_DIR = REPO / "data" / "catalog_seeds"
VENDORS = ("Rockwell Automation", "Siemens", "Mitsubishi Electric")
_SLUGS = {"rockwell": "Rockwell Automation", "siemens": "Siemens", "mitsubishi": "Mitsubishi Electric"}
COLUMNS = ("vendor", "catalog_number", "family")


class SeedError(ValueError):
    """A seed list, source config or vendor filter is invalid. The message says where."""


@dataclass(frozen=True)
class SeedPart:
    vendor: str
    catalog_number: str  # normalized base (parser.normalize_catalog_number)
    family: str

    @property
    def key(self) -> str:
        return f"{self.vendor}|{self.catalog_number}"


def resolve_vendors(names: Optional[Iterable[str]]) -> list[str]:
    """Full vendor names for a filter of full names or slugs (rockwell, siemens, mitsubishi)."""
    if not names:
        return list(VENDORS)
    out: list[str] = []
    for raw in names:
        n = raw.strip()
        full = next((v for v in VENDORS if v.lower() == n.lower()), None) or _SLUGS.get(n.lower())
        if full is None:
            raise SeedError(f"unknown vendor {raw!r}; use one of {', '.join(VENDORS)} "
                            f"(or {', '.join(_SLUGS)})")
        if full not in out:
            out.append(full)
    return out


def load_seeds(seed_dir: Path = SEED_DIR, vendors: Optional[Iterable[str]] = None) -> list[SeedPart]:
    """Every *.csv in ``seed_dir`` (sorted), normalized and de-duplicated, in file order."""
    wanted = set(resolve_vendors(vendors))
    parts: list[SeedPart] = []
    seen: set[str] = set()
    for path in sorted(Path(seed_dir).glob("*.csv")):
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if tuple(reader.fieldnames or ()) != COLUMNS:
                raise SeedError(f"{path.name}: columns must be {','.join(COLUMNS)}")
            for line, row in enumerate(reader, start=2):
                vendor = (row["vendor"] or "").strip()
                raw = (row["catalog_number"] or "").strip()
                family = (row["family"] or "").strip()
                if vendor not in VENDORS:
                    raise SeedError(f"{path.name}:{line}: vendor {vendor!r} is not a full vendor name")
                if not raw:
                    raise SeedError(f"{path.name}:{line}: catalog_number is empty")
                part = SeedPart(vendor, normalize_catalog_number(raw)[0], family)
                if part.vendor in wanted and part.key not in seen:
                    seen.add(part.key)
                    parts.append(part)
    return parts
