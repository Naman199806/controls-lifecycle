"""Shared types of the migration center: entities, sources, detected mappings, dry-run reports.

Read-only toward every source system: these types describe what we copy, never what we write back.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional

from parser.core.errors import AppError

Method = Literal["file_export", "read_only_api", "read_only_sql", "folder"]
Group = Literal["cmms", "spreadsheet", "sql", "mes", "historian", "projects", "manuals"]
MatchedBy = Literal["importer_profile", "source_profile", "synonym", "template"]


class MigrationParseError(AppError, ValueError):
    """A source file or mapping the migration center cannot use. Maps to 422 (PARSER_ prefix)."""
    code = "PARSER_MIGRATION_INVALID"


@dataclass(frozen=True)
class EntitySpec:
    key: str
    label: str
    fields: tuple[str, ...]                     # importer field names a column can map to
    required: tuple[tuple[str, ...], ...]       # every group needs one mapped field
    importable: bool = True                     # False: dry run here, import on the existing per-machine page


@dataclass(frozen=True)
class SourceProfile:
    """How one source's export of one entity looks: the importer format to use, and its own header words."""
    importer_format: str = "generic"            # a native importer profile (maximo, sap_pm, fiix) or generic
    columns: dict[str, tuple[str, ...]] = field(default_factory=dict)   # field -> header keys, priority order


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    group: Group
    entities: tuple[str, ...]
    methods: tuple[Method, ...]
    takes: str                                  # what we take, in plain words
    how: str                                    # how we take it
    never: str                                  # what we never do
    doc: str                                    # docs/migration/<page>.md
    profiles: dict[str, SourceProfile] = field(default_factory=dict)
    api_sync: Optional[str] = None              # an existing read-only CMMS integration kind (Settings > Integrations)
    handoff: Optional[str] = None               # web path of the existing importer for non-tabular sources

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "group": self.group, "entities": list(self.entities),
                "methods": list(self.methods), "takes": self.takes, "how": self.how, "never": self.never,
                "doc": self.doc, "api_sync": self.api_sync, "handoff": self.handoff}


@dataclass(frozen=True)
class DetectedMapping:
    source: str
    entity: str
    importer_format: str
    headers: tuple[str, ...]
    fields: tuple[str, ...]
    column_map: dict[str, str]                  # field -> header
    matched_by: dict[str, MatchedBy]            # field -> how it was found
    missing: list[list[str]]                    # required groups with no mapped field
    unmapped_headers: list[str]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["headers"] = list(self.headers)
        d["fields"] = list(self.fields)
        return d


@dataclass(frozen=True)
class ExistingMachine:
    id: str
    name: str
    external_id: Optional[str]
    source_format: Optional[str]
    serial: Optional[str]
    line_id: str
    plant_id: Optional[str]


@dataclass(frozen=True)
class Existing:
    """What the tenant already has, for duplicate and match checks (passed in by the caller)."""
    machines: tuple[ExistingMachine, ...] = ()
    lines: tuple[tuple[str, str], ...] = ()     # (id, name)
    known_keys: frozenset[str] = frozenset()    # natural keys of this file already stored


@dataclass
class Parsed:
    entity: str
    format: str
    column_map: dict[str, str]
    total_rows: int
    records: list[Any]                          # importer rows (AssetRow, WorkOrder, DowntimeEvent, ...)
    rejected: list[tuple[int, str]]             # (file row, reason)
    counts: dict[str, int] = field(default_factory=dict)


@dataclass
class DryRunReport:
    entity: str
    format: str
    column_map: dict[str, str]
    total_rows: int
    valid_rows: int
    will_create: int
    will_update: int
    rejected: list[dict[str, Any]]
    duplicates: list[dict[str, Any]]
    unmatched: list[dict[str, Any]]
    counts: dict[str, int]
    importable: bool = True
    written: bool = False                       # a dry run never writes
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Reconciliation:
    entity: str
    source_count: int
    ours_count: Optional[int]
    matched: int
    missing: list[dict[str, Any]]               # in the source, not in Racklore
    recent_missing: list[dict[str, Any]]        # of those, the recent ones (last `recent_days`)
    only_in_ours: Optional[int]                 # in Racklore (same source format), not in this file
    recent_days: int = 30

    @property
    def in_sync(self) -> bool:
        return not self.missing

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["in_sync"] = self.in_sync
        return d
