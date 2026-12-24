"""Asset registers (Maximo ASSET, SAP PM IE05/IH08, Fiix, generic CSV/XLSX): parse and plan machines.

Read-only toward the CMMS. Mapping to machines is deterministic (mapping.py); messy rows are only
offered to AI normalisation, whose proposals a person confirms.
"""
from .csv_import import MAX_ROWS, import_assets, parse_criticality, parse_year, preview_assets
from .devices import DeviceRow, device_rows
from .formats import GENERIC_FIELDS, PROFILES, REQUIRED_FIELDS, detect_format, suggest_mapping
from .mapping import MACHINE_CATEGORIES, AssetPlan, canonical_manufacturer, categorize, plan_assets
from .model import AssetLimitError, AssetParseError, AssetResult, AssetRow, RejectedRow

__all__ = [
    "GENERIC_FIELDS", "MACHINE_CATEGORIES", "MAX_ROWS", "PROFILES", "REQUIRED_FIELDS", "AssetLimitError",
    "AssetParseError", "AssetPlan", "AssetResult", "AssetRow", "DeviceRow", "RejectedRow", "canonical_manufacturer",
    "categorize", "detect_format", "device_rows", "import_assets", "parse_criticality", "parse_year", "plan_assets",
    "preview_assets", "suggest_mapping",
]
