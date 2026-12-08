"""Asset-register types and errors shared by the reader, the importer and the mapper."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

from parser.core.errors import AppError


class AssetParseError(AppError, ValueError):
    """The file cannot be read as an asset register at all (row problems go to `rejected`)."""
    code = "PARSER_ASSETS_INVALID"


class AssetLimitError(AssetParseError):
    """The file has more data rows than one import accepts (same code; details.max_rows says why)."""


@dataclass(frozen=True)
class AssetRow:
    """One equipment-master row, normalised. Read from a CMMS export; never written back."""
    external_id: str                  # ASSETNUM / Equipment / Code: the CMMS's own id
    description: Optional[str]
    manufacturer_raw: Optional[str]   # as written in the export; see mapping.canonical_manufacturer
    model_raw: Optional[str]
    serial: Optional[str]
    location: Optional[str]           # location / functional location / area
    parent: Optional[str]             # external id of the parent asset, if any
    criticality: Optional[int]        # 1 (low) .. 5 (high)
    install_year: Optional[int]
    category_raw: Optional[str]       # asset type / object type / category, as written
    source_row: int                   # 1-based line in the file (header is row 1): provenance

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class RejectedRow:
    row_number: int                   # 1-based line in the file; header is row 1
    reason: str
    raw: dict[str, str]


@dataclass
class AssetResult:
    format: str                                       # maximo | sap_pm | fiix | generic
    headers: list[str]
    column_map: dict[str, str]                        # field -> header used
    assets: list[AssetRow] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)
    raw_rows: list[tuple[int, dict[str, str]]] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        """Non-blank data rows read: always len(assets) + len(rejected)."""
        return len(self.raw_rows)

    def preview(self, n: int = 20) -> list[dict[str, str | int]]:
        return [{"row_number": row, **raw} for row, raw in self.raw_rows[:n]]
