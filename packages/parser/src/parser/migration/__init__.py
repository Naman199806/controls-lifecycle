"""Migration center (brief 105): source profiles, column detection, dry run and reconciliation. Read-only.

Every source a plant moves from (CMMS, spreadsheets, SQL behind Power BI, MES, historians, PLC/robot/HMI
projects, manuals) has a card saying what we take, how, and that we never write back. Tabular exports are
mapped to the existing importers' fields; the dry run and the import run the same parsers. No AI here.
"""
from .dryrun import MAX_LISTED, dry_run, natural_keys, parse_source, reconcile
from .mapping import detect_entity, detect_mapping, header_key, read_headers
from .model import (
    DetectedMapping, DryRunReport, EntitySpec, Existing, ExistingMachine, MigrationParseError, Parsed,
    Reconciliation, Source, SourceProfile,
)
from .sources import ENTITIES, IMPORTABLE, SOURCES, source_catalog

__all__ = [
    "ENTITIES", "IMPORTABLE", "MAX_LISTED", "SOURCES", "DetectedMapping", "DryRunReport", "EntitySpec", "Existing",
    "ExistingMachine", "MigrationParseError", "Parsed", "Reconciliation", "Source", "SourceProfile",
    "detect_entity", "detect_mapping", "dry_run", "header_key", "natural_keys", "parse_source", "read_headers",
    "reconcile", "source_catalog",
]
