"""Parse a source file with the importer that will import it, then dry-run and reconcile it. Nothing is written.

The dry run predicts what the import step does because it runs the same parser: the same rows are
rejected for the same reasons. On top it reports duplicates (by external id, name or serial, inside the
file and against what the tenant has) and machine references no machine matches (the same matchers
the importers use). Reconciliation compares a re-synced file with what Racklore holds, by the same
natural keys the importers upsert on, so a re-sync never duplicates and never deletes.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from parser.assets import import_assets
from parser.assets.model import AssetParseError
from parser.core.errors import AppError
from parser.mes import LineRef, MachineRef, MesMatcher, MesParseError, import_mes
from parser.process import ProcessParseError, import_process_csv
from parser.workorders import WorkOrderParseError, import_work_orders_csv
from parser.workorders.matching import MachineCandidate, WorkOrderMatcher

from .model import DryRunReport, Existing, MigrationParseError, Parsed, Reconciliation
from .sources import ENTITIES

MAX_LISTED = 200                       # rows listed per problem kind in a report


def _spec_missing(entity: str, column_map: dict[str, str]) -> list[list[str]]:
    return [list(g) for g in ENTITIES[entity].required if not any(column_map.get(f) for f in g)]


def parse_source(entity: str, data: bytes, *, format: str = "generic",  # noqa: A002  (API field name)
                 column_map: Optional[dict[str, str]] = None) -> Parsed:
    """Parse with the entity's own importer. Raises MigrationParseError with `missing` fields on a bad mapping."""
    if entity not in ENTITIES:
        raise MigrationParseError(f"unknown entity {entity!r}", details={"allowed": sorted(ENTITIES)})
    cmap = {k: v for k, v in (column_map or {}).items() if v}
    try:
        if entity == "assets":
            r = import_assets(data, format=format, column_map=cmap or None)
            return Parsed(entity, r.format, dict(r.column_map), r.total_rows, list(r.assets),
                          [(x.row_number, x.reason) for x in r.rejected])
        if entity == "work_orders":
            w = import_work_orders_csv(data, format=format, column_map=cmap or None)
            return Parsed(entity, w.format, dict(w.column_map), w.total_rows, list(w.orders),
                          [(x.row_number, x.reason) for x in w.rejected])
        if entity in ("downtime", "production"):
            m = import_mes(data, kind=entity, column_map=cmap or None)
            items = m.events if entity == "downtime" else m.runs
            return Parsed(entity, "generic", dict(m.column_map), m.total_rows, list(items),
                          [(x.row_number, x.reason) for x in m.rejected])
        p = import_process_csv(data, timestamp_column=cmap.get("timestamp"), tag_column=cmap.get("tag"),
                               value_column=cmap.get("value"), unit_column=cmap.get("unit"))
        return Parsed(entity, "generic", {"timestamp": p.timestamp_column, **{k: v for k, v in cmap.items()
                                                                              if k != "timestamp"}},
                      p.total_rows, list(p.parameters.values()),
                      [(x.row_number, f"{x.column}: {x.reason}") for x in p.rejected],
                      counts={"parameters": len(p.parameters), "samples": p.sample_count})
    except (AssetParseError, WorkOrderParseError, MesParseError, ProcessParseError) as e:
        details = dict(e.details)
        details.setdefault("missing", _spec_missing(entity, cmap) if not details.get("missing") else details["missing"])
        details["importer_code"] = e.code
        raise MigrationParseError(e.message, details=details) from e
    except AppError:
        raise


def natural_keys(parsed: Parsed) -> list[str]:
    """The keys the importer upserts on, one per record, in record order (empty for process data)."""
    e = parsed.entity
    if e in ("assets", "work_orders"):
        return [r.external_id for r in parsed.records]
    if e == "downtime":
        return [f"{r.machine_ref or ''}|{r.line_ref or ''}|{r.start.isoformat()}" for r in parsed.records]
    if e == "production":
        return [f"{r.line_ref or ''}|{r.machine_ref or ''}|{r.start.isoformat()}" for r in parsed.records]
    return []


def _row(r: Any) -> int:
    return int(getattr(r, "source_row", 0) or 0)


def _fold(text: Optional[str]) -> str:
    return " ".join((text or "").lower().split())


def _asset_checks(parsed: Parsed, existing: Existing, plant_id: Optional[str],
                  rejected: list[dict[str, Any]], duplicates: list[dict[str, Any]]) -> tuple[list[Any], int]:
    same_format = {m.external_id: m for m in existing.machines
                   if m.external_id and m.source_format == parsed.format}
    kept, updates = [], 0
    for a in parsed.records:
        prior = same_format.get(a.external_id)
        if prior is not None and plant_id and prior.plant_id and prior.plant_id != plant_id:
            rejected.append({"row": a.source_row, "reason": f"asset id {a.external_id!r} is already imported into "
                                                            f"another plant; import this file into that plant"})
            continue
        kept.append(a)
        updates += a.external_id in existing.known_keys
    by_name = {_fold(m.name): m for m in existing.machines if _fold(m.name)}
    by_serial = {_fold(m.serial): m for m in existing.machines if _fold(m.serial)}
    seen: dict[tuple[str, str], int] = {}
    for a in kept:
        for by, value, index in (("name", _fold(a.description), by_name), ("serial", _fold(a.serial), by_serial)):
            if not value:
                continue
            if (by, value) in seen:
                duplicates.append({"row": a.source_row, "by": by, "value": value, "against": "file",
                                   "other_row": seen[(by, value)]})
            else:
                seen[(by, value)] = a.source_row
            m = index.get(value)
            if m is not None and not (m.external_id == a.external_id and m.source_format == parsed.format):
                duplicates.append({"row": a.source_row, "by": by, "value": value, "against": "existing",
                                   "machine_id": m.id})
    return kept, updates


def dry_run(parsed: Parsed, existing: Existing, *, plant_id: Optional[str] = None) -> DryRunReport:
    """What an import of this file would do, without writing anything."""
    rejected = [{"row": n, "reason": why} for n, why in parsed.rejected]
    duplicates: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    spec = ENTITIES[parsed.entity]
    records = parsed.records
    updates = 0
    counts: dict[str, int] = dict(parsed.counts)
    if parsed.entity == "assets":
        records, updates = _asset_checks(parsed, existing, plant_id, rejected, duplicates)
        counts = {"assets": len(records), "lines": len({_fold(a.location) or "-" for a in records})}
    elif parsed.entity == "work_orders":
        matcher = WorkOrderMatcher([MachineCandidate(id=m.id, name=m.name) for m in existing.machines], [])
        for o in records:
            if o.asset_ref and matcher.match(o).machine_id is None:
                unmatched.append({"row": o.source_row, "ref": o.asset_ref, "reason": "no machine matches this asset"})
        updates = sum(k in existing.known_keys for k in natural_keys(parsed))
        counts = {"work_orders": len(records)}
    elif parsed.entity in ("downtime", "production"):
        matcher = MesMatcher([MachineRef(id=m.id, name=m.name, external_id=m.external_id, line_id=m.line_id)
                              for m in existing.machines],
                             [LineRef(id=i, name=n) for i, n in existing.lines])
        for item in records:
            m = matcher.match(item.machine_ref, item.line_ref)
            if (item.machine_ref and m.machine_id is None) or (not item.machine_ref and m.line_id is None):
                unmatched.append({"row": item.source_row, "ref": item.machine_ref or item.line_ref,
                                  "reason": m.reason})
        keys = natural_keys(parsed)
        first: dict[str, int] = {}
        for item, k in zip(records, keys):
            if k in first:
                duplicates.append({"row": item.source_row, "by": "key", "value": k, "against": "file",
                                   "other_row": first[k]})
            else:
                first[k] = item.source_row
        updates = sum(k in existing.known_keys for k in set(keys))
        counts = {parsed.entity: len(first)}
    rejected.sort(key=lambda x: x["row"])
    valid = len(records) if spec.importable else parsed.total_rows - len({n for n, _ in parsed.rejected})
    distinct = len(set(natural_keys(parsed))) if parsed.entity in ("downtime", "production") else len(records)
    warnings = [] if spec.importable else [f"{spec.label}: check here, then import per machine (process data page)"]
    return DryRunReport(
        entity=parsed.entity, format=parsed.format, column_map=dict(parsed.column_map), total_rows=parsed.total_rows,
        valid_rows=valid, will_create=max(distinct - updates, 0) if spec.importable else 0,
        will_update=updates if spec.importable else 0, rejected=rejected[:MAX_LISTED],
        duplicates=duplicates[:MAX_LISTED], unmatched=unmatched[:MAX_LISTED], counts=counts,
        importable=spec.importable, warnings=warnings)


def _when(parsed: Parsed, r: Any) -> Optional[datetime]:
    if parsed.entity == "work_orders":
        return r.opened_at
    if parsed.entity in ("downtime", "production"):
        return r.start
    return None


def reconcile(parsed: Parsed, *, ours: Iterable[str], ours_count: Optional[int], now: datetime,
              recent_days: int = 30) -> Reconciliation:
    """Source file vs Racklore, by natural key: what is missing on our side, and what only we have."""
    have = set(ours)
    keys = natural_keys(parsed)
    cutoff = now - timedelta(days=recent_days)
    missing: list[dict[str, Any]] = []
    recent: list[dict[str, Any]] = []
    seen: set[str] = set()
    matched = 0
    for r, k in zip(parsed.records, keys):
        if k in seen:
            continue
        seen.add(k)
        if k in have:
            matched += 1
            continue
        item = {"key": k, "row": _row(r)}
        missing.append(item)
        when = _when(parsed, r)
        if when is not None and when >= cutoff:
            recent.append({**item, "at": when.isoformat()})
    return Reconciliation(entity=parsed.entity, source_count=len(seen), ours_count=ours_count, matched=matched,
                          missing=missing[:MAX_LISTED], recent_missing=recent[:MAX_LISTED],
                          only_in_ours=None if ours_count is None else max(ours_count - matched, 0),
                          recent_days=recent_days)


__all__ = ["MAX_LISTED", "dry_run", "natural_keys", "parse_source", "reconcile"]
