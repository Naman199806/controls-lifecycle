"""Detect which entity a file holds and which column feeds which field. Deterministic: same headers, same answer.

Order of evidence, per field: the importer's own profile (when the file fits a native format such as a
Maximo ASSET export), then the source's own header words, then generic synonyms. A saved mapping
template (per tenant, per source and entity) wins over all of them for the headers the file has. A
header feeds one field only. Required fields with no column are listed, never guessed.
"""
from __future__ import annotations

import re
from typing import Mapping, Optional

from parser.assets import formats as asset_formats
from parser.assets.formats import suggest_mapping as suggest_asset_mapping
from parser.assets.model import AssetParseError
from parser.assets.reader import iter_rows
from parser.mes.formats import SYNONYMS as MES_SYNONYMS
from parser.mes.formats import detect_kind
from parser.workorders import formats as wo_formats

from .model import DetectedMapping, MatchedBy, MigrationParseError
from .sources import ENTITIES, PROCESS_SYNONYMS, SOURCES, WORK_ORDER_SYNONYMS

_WORK_ORDER_KEYS = {"workorderid", "workorder", "workordernumber", "wonumber", "wono", "wonum", "woid", "taskid",
                    "workordercode"}
_NATIVE = {"assets": asset_formats, "work_orders": wo_formats}


def header_key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (header or "").lower())


def read_headers(data: bytes) -> list[str]:
    """The header row of a CSV or XLSX file."""
    try:
        headers, _, _ = iter_rows(data)
    except AssetParseError as e:
        raise MigrationParseError(e.message, details=e.details) from e
    return headers


def _source(key: str):
    if key not in SOURCES:
        raise MigrationParseError(f"unknown source {key!r}", details={"allowed": sorted(SOURCES)})
    return SOURCES[key]


def detect_entity(source_key: str, headers: list[str]) -> Optional[str]:
    """Which of the source's entities this file most likely holds, or None (then the user picks)."""
    src = _source(source_key)
    options = [e for e in src.entities if e in ENTITIES]
    if len(options) <= 1:
        return options[0] if options else None
    keys = {header_key(h) for h in headers if h}
    if "work_orders" in options and (keys & _WORK_ORDER_KEYS or wo_formats.detect_format(headers)):
        return "work_orders"
    kind = detect_kind(headers)
    if kind in options:
        return kind
    if "assets" in options:
        return "assets"
    return None


def _synonyms(entity: str, headers: list[str]) -> dict[str, tuple[str, ...]]:
    if entity == "assets":
        return {f: (header_key(h),) for f, h in suggest_asset_mapping(headers).items()}
    if entity == "work_orders":
        return WORK_ORDER_SYNONYMS
    if entity in MES_SYNONYMS:
        return MES_SYNONYMS[entity]
    return PROCESS_SYNONYMS


def detect_mapping(source_key: str, entity: str, headers: list[str],
                   template: Optional[Mapping[str, str]] = None) -> DetectedMapping:
    src = _source(source_key)
    if entity not in src.entities or entity not in ENTITIES:
        raise MigrationParseError(f"{src.label} does not provide {entity!r}",
                                  details={"allowed": [e for e in src.entities if e in ENTITIES]})
    spec = ENTITIES[entity]
    by_key: dict[str, str] = {}
    for h in headers:
        if h and header_key(h) and header_key(h) not in by_key:
            by_key[header_key(h)] = h
    chosen: dict[str, str] = {}
    how: dict[str, MatchedBy] = {}

    def take(fld: str, keys: tuple[str, ...], why: MatchedBy) -> None:
        if fld in chosen or fld not in spec.fields:
            return
        for k in keys:
            h = by_key.get(k)
            if h is not None and h not in chosen.values():
                chosen[fld], how[fld] = h, why
                return

    profile = src.profiles.get(entity)
    fmt = "generic"
    native = _NATIVE.get(entity)
    if profile and profile.importer_format != "generic" and native and native.fits(profile.importer_format, headers):
        fmt = profile.importer_format
        for fld, keys in native.PROFILES[fmt].columns.items():
            take(fld, keys, "importer_profile")
    if profile:
        for fld, keys in profile.columns.items():
            take(fld, keys, "source_profile")
    for fld, keys in _synonyms(entity, headers).items():
        take(fld, keys, "synonym")

    for fld, header in (template or {}).items():
        if fld not in spec.fields:
            continue
        if not header:
            chosen.pop(fld, None)
            how.pop(fld, None)
            continue
        match = header if header in headers else by_key.get(header_key(header))
        if match is None:
            continue                                   # a saved template header this file does not have
        for other, h in list(chosen.items()):
            if h == match and other != fld:
                chosen.pop(other)
                how.pop(other)
        chosen[fld], how[fld] = match, "template"

    ordered = {f: chosen[f] for f in spec.fields if f in chosen}
    missing = [list(group) for group in spec.required if not any(f in ordered for f in group)]
    used = set(ordered.values())
    return DetectedMapping(source=src.key, entity=entity, importer_format=fmt, headers=tuple(headers),
                           fields=spec.fields, column_map=ordered, matched_by={f: how[f] for f in ordered},
                           missing=missing, unmapped_headers=[h for h in headers if h and h not in used])


__all__ = ["detect_entity", "detect_mapping", "header_key", "read_headers"]
