"""Asset-register repository: equipment-master exports become plants, lines and machines.

Read-only toward the CMMS: rows are copies of an export. The mapping is the parser's deterministic
plan (parser.assets.plan_assets); this module only persists it with provenance:

* plant: the one given, else the tenant's "Asset register" plant (created once);
* line: one per location name inside that plant (found by name, else created);
* machine: matched by (source_format, external_id), else adopted when exactly one machine of the
  plant has the same normalised name and no external id, else created. A re-import updates
  deterministic fields and never clears a manufacturer, model or category a person accepted;
* parent: second pass, by external id inside the same import;
* names (brief 329): a location or a description a person said is one of this plant's lines or machines is that
  one, and the machine keeps the plant's name;
* PLC and drive rows a person put on a machine (`devices`) become devices of it, not machines.

Rows that did not map cleanly are returned as `needs_ai`. AI proposals for them are stored as
extractions (source_kind 'asset_register', target_table 'machine') with the row text as evidence,
and are applied only by `accept_proposal`, a person's action.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

from parser import Device, normalize_catalog_number
from parser.assets import MACHINE_CATEGORIES, AssetResult, AssetRow, canonical_manufacturer, plan_assets

from . import devices as device_repo
from . import extractions, known_names
from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .models import Extraction
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

DEFAULT_PLANT = "Asset register"
UNASSIGNED_LINE = "Unassigned assets"
SOURCE_KIND = "asset_register"
MAX_REJECTED_STORED = 500
AI_STATUSES = ("not_needed", "done", "partial", "skipped", "not_configured", "failed")


@dataclass(frozen=True)
class AssetImport:
    id: UUID
    filename: str
    format: str
    plant_id: UUID | None
    total_rows: int
    imported_rows: int
    rejected_rows: int
    machines_created: int
    machines_updated: int
    lines_created: int
    clean_rows: int
    needs_review_rows: int
    proposals: int
    ai_status: str
    rejected: list[dict[str, Any]] = field(default_factory=list)
    created_at: datetime | None = None


@dataclass(frozen=True)
class AssetMachine:
    id: UUID
    name: str
    line_id: UUID
    line_name: str | None
    external_id: str | None
    source_format: str | None
    source_row: int | None
    oem: str | None
    model: str | None
    serial_number: str | None
    category: str
    criticality: int | None
    commissioned_year: int | None
    location: str | None
    parent_machine_id: UUID | None
    import_id: UUID | None


@dataclass(frozen=True)
class NeedsReview:
    """A row the deterministic mapper could not resolve: offered to AI normalisation."""
    machine_id: UUID
    external_id: str
    source_row: int
    text: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class SavedAssets:
    import_: AssetImport
    needs_ai: list[NeedsReview]
    devices_added: int = 0


@dataclass(frozen=True)
class ProposalIn:
    machine_id: UUID
    external_id: str
    source_row: int
    payload: dict[str, Any]        # manufacturer, model, category, confidence, notes, warnings
    confidence: float
    evidence: str                  # the row text the proposal is based on


_IMPORT_COLS = ("id, filename, format, plant_id, total_rows, imported_rows, rejected_rows, machines_created, "
                "machines_updated, lines_created, clean_rows, needs_review_rows, proposals, ai_status, rejected, "
                "created_at")
_M_COLS = ("m.id, m.name, m.line_id, l.name as line_name, m.external_id, m.source_format, m.source_row, m.oem, "
           "m.model, m.serial_number, m.category, m.criticality, m.commissioned_year, m.location, "
           "m.parent_machine_id, m.asset_import_id")
# paged_by_id appends "where ... order by id": wrap the join so `id` is unambiguous.
_M_SELECT = f"select * from (select {_M_COLS} from machine m join line l on l.id = m.line_id) am"
_UNRESOLVED = "(oem is null or model is null or category = 'other')"


def _map_import(r) -> AssetImport:
    rej = r.rejected if isinstance(r.rejected, list) else json.loads(r.rejected or "[]")
    return AssetImport(
        id=r.id, filename=r.filename, format=r.format, plant_id=r.plant_id, total_rows=r.total_rows,
        imported_rows=r.imported_rows, rejected_rows=r.rejected_rows, machines_created=r.machines_created,
        machines_updated=r.machines_updated, lines_created=r.lines_created, clean_rows=r.clean_rows,
        needs_review_rows=r.needs_review_rows, proposals=r.proposals, ai_status=r.ai_status, rejected=rej,
        created_at=r.created_at)


def _map_machine(r) -> AssetMachine:
    return AssetMachine(
        id=r.id, name=r.name, line_id=r.line_id, line_name=r.line_name, external_id=r.external_id,
        source_format=r.source_format, source_row=r.source_row, oem=r.oem, model=r.model,
        serial_number=r.serial_number, category=r.category, criticality=r.criticality,
        commissioned_year=r.commissioned_year, location=r.location, parent_machine_id=r.parent_machine_id,
        import_id=r.asset_import_id)


def _norm_name(name: str) -> str:
    return "".join(str(int(t)) if t.isdigit() else t for t in re.findall(r"[a-z]+|\d+", name.lower()))


# ---- import -------------------------------------------------------------------------------

def _plant(s: TenantSession, plant_id: UUID | None) -> UUID:
    if plant_id is not None:
        require_visible(s, "plant", plant_id)
        return plant_id
    r = one_or_none(s, "select id from plant where name = :n order by id limit 1", n=DEFAULT_PLANT)
    if r is not None:
        return r.id
    return one_or_none(s, "insert into plant (tenant_id, name) values (:t, :n) returning id",
                       t=s.tenant_id, n=DEFAULT_PLANT).id


def save_import(s: TenantSession, filename: str, result: AssetResult, *, plant_id: UUID | None = None,
                document_id: UUID | None = None, devices: Optional[dict[str, str]] = None) -> SavedAssets:
    """Persist a parsed asset register as machines (with provenance). Returns rows needing review.

    ``devices``: asset id of a PLC or drive row -> the machine it is part of (an asset id of this file, or a
    machine id). Only rows a person listed; every other row is a machine."""
    if document_id is not None:
        require_visible(s, "document", document_id)
    pid = _plant(s, plant_id)
    # An asset id already imported into another plant is a bad row: we never move machines silently.
    existing: dict[str, UUID] = {}
    elsewhere: dict[str, str] = {}
    for r in rows(s, "select m.id, m.external_id, l.plant_id, p.name as plant_name from machine m "
                     "join line l on l.id = m.line_id join plant p on p.id = l.plant_id "
                     "where m.source_format = :f and m.external_id = any(:e)",
                  f=result.format, e=[a.external_id for a in result.assets]):
        if r.plant_id == pid:
            existing[r.external_id] = r.id
        else:
            elsewhere[r.external_id] = r.plant_name
    kept = [a for a in result.assets if a.external_id not in elsewhere]
    bad = sorted([(r.row_number, r.reason) for r in result.rejected]
                 + [(a.source_row, f"asset id {a.external_id!r} is already imported into plant "
                                   f"{elsewhere[a.external_id]!r}; import this file into that plant")
                    for a in result.assets if a.external_id in elsewhere])
    on = {a.external_id: devices[a.external_id] for a in kept if devices and devices.get(a.external_id)}
    parts = [a for a in kept if a.external_id in on]
    plans = plan_assets([a for a in kept if a.external_id not in on])
    rejected = [{"row": n, "reason": why} for n, why in bad[:MAX_REJECTED_STORED]]
    imp_id = uuid7()
    execute(s, "insert into asset_import (id, tenant_id, filename, format, plant_id, source_document_id, total_rows, "
               "imported_rows, rejected_rows, rejected, imported_by) values (:id, :t, :f, :fmt, :p, :doc, :tot, "
               ":imp, :rej, cast(:rejected as jsonb), :u)",
            id=imp_id, t=s.tenant_id, f=filename[:255], fmt=result.format, p=pid, doc=document_id,
            tot=result.total_rows, imp=len(kept), rej=len(bad), rejected=json.dumps(rejected),
            u=s.user_id)

    # lines of this plant, by name
    line_ids = {r.name: r.id for r in rows(s, "select id, name from line where plant_id = :p order by id", p=pid)}
    lines_created = 0
    known = known_names.aliases(s)
    plant_lines = [str(i) for i in line_ids.values()]

    def line_for(name: Optional[str]) -> UUID:
        nonlocal lines_created
        key = (name or UNASSIGNED_LINE)[:200]
        if key not in line_ids:
            answered = known.line(key, plant_lines) or next(
                (str(i) for n, i in line_ids.items() if known_names.is_exact(n, key)), None)
            if answered is not None:
                return UUID(answered)
            line_ids[key] = one_or_none(s, "insert into line (tenant_id, plant_id, name) values (:t, :p, :n) "
                                           "returning id", t=s.tenant_id, p=pid, n=key).id
            lines_created += 1
        return line_ids[key]

    by_name: dict[str, list[UUID]] = {}
    for r in rows(s, "select m.id, m.name from machine m join line l on l.id = m.line_id "
                     "where l.plant_id = :p and m.external_id is null order by m.id", p=pid):
        by_name.setdefault(_norm_name(r.name), []).append(r.id)

    created = updated = 0
    ids: dict[str, UUID] = {}
    for p in plans:
        r = p.row
        params = dict(n=p.name, l=line_for(p.line_name), oem=p.manufacturer, model=p.model, sn=r.serial,
                      cat=p.category, crit=r.criticality, yr=r.install_year, loc=r.location,
                      ext=r.external_id, fmt=result.format, row=r.source_row, imp=imp_id, txt=p.ai_text[:2000] or None)
        mid = existing.get(r.external_id)
        answered = known.machine(p.name, str(params["l"]))
        if mid is None:
            same = by_name.get(_norm_name(p.name), [])
            if len(same) == 1:
                mid = same.pop()
            elif answered is not None and UUID(answered) not in ids.values():
                mid = UUID(answered)
        if mid is not None and answered is not None and str(mid) == answered:
            params["n"] = one_or_none(s, "select name from machine where id = :id", id=mid).name
        if mid is None:
            mid = uuid7()
            execute(s, "insert into machine (id, tenant_id, line_id, name, oem, model, serial_number, category, "
                       "criticality, commissioned_year, location, external_id, source_format, source_row, "
                       "asset_import_id, source_text) values (:id, :t, :l, :n, :oem, :model, :sn, :cat, :crit, :yr, "
                       ":loc, :ext, :fmt, :row, :imp, :txt)", id=mid, t=s.tenant_id, **params)
            created += 1
        else:
            execute(s, "update machine set name = :n, line_id = :l, oem = coalesce(:oem, oem), "
                       "model = coalesce(:model, model), serial_number = coalesce(:sn, serial_number), "
                       "category = case when :cat <> 'other' then :cat else category end, "
                       "criticality = coalesce(:crit, criticality), "
                       "commissioned_year = coalesce(:yr, commissioned_year), location = :loc, external_id = :ext, "
                       "source_format = :fmt, source_row = :row, asset_import_id = :imp, source_text = :txt where id = :id",
                    id=mid, **params)
            updated += 1
        ids[r.external_id] = mid

    for p in plans:
        execute(s, "update machine set parent_machine_id = :pm where id = :id",
                pm=ids.get(p.parent_external_id) if p.parent_external_id else None, id=ids[p.row.external_id])

    added, orphans = _add_devices(s, parts, on, ids, document_id)
    if orphans:
        bad += orphans
        rejected = [{"row": n, "reason": why} for n, why in sorted(bad)[:MAX_REJECTED_STORED]]
        execute(s, "update asset_import set imported_rows = :imp, rejected_rows = :rej, "
                   "rejected = cast(:rejected as jsonb) where id = :id",
                imp=len(kept) - len(orphans), rej=len(bad), rejected=json.dumps(rejected), id=imp_id)

    unresolved = rows(s, f"select count(*) as n from machine where id = any(:ids) and {_UNRESOLVED}",
                      ids=list(ids.values()))[0].n
    needs_ai = needs_review(s, imp_id)
    execute(s, "update asset_import set machines_created = :c, machines_updated = :u, lines_created = :lc, "
               "clean_rows = :clean, needs_review_rows = :nr, ai_status = :ai where id = :id",
            c=created, u=updated, lc=lines_created, clean=sum(p.clean for p in plans), nr=unresolved,
            ai="not_needed" if not needs_ai else "skipped", id=imp_id)
    return SavedAssets(import_=get_import(s, imp_id), needs_ai=needs_ai, devices_added=added)


def _add_devices(s: TenantSession, parts: list[AssetRow], on: dict[str, str], ids: dict[str, UUID],
                 document_id: UUID | None) -> tuple[int, list[tuple[int, str]]]:
    """Each PLC or drive row on the machine a person chose; (devices added, rows with no such machine)."""
    by_machine: dict[UUID, list[Device]] = {}
    orphans: list[tuple[int, str]] = []
    for a in parts:
        target = on[a.external_id]
        mid = ids.get(target)
        if mid is None:
            try:
                mid = UUID(target)
            except ValueError:
                orphans.append((a.source_row, f"{target!r} is not a machine of this file"))
                continue
        raw = a.model_raw or ""
        base, series = normalize_catalog_number(raw)
        by_machine.setdefault(mid, []).append(Device(
            name=a.external_id, catalog_number=base, series=series, raw_catalog_number=raw,
            vendor=canonical_manufacturer(a.manufacturer_raw) or a.manufacturer_raw or "", firmware=None, parent=None, slot=None, address=None, keying=None,
            is_controller="plc" in (a.description or "").lower()))
    for mid, got in by_machine.items():
        device_repo.upsert_from_ingest(s, mid, document_id, got, source="manual")     # 404 for a machine not ours
    return sum(map(len, by_machine.values())), orphans


def needs_review(s: TenantSession, import_id: UUID, limit: int = 50_000) -> list[NeedsReview]:
    """Machines of an import that are still unresolved and have no asset proposal waiting or rejected
    (a person already said no). In file order. These are what AI normalisation may look at."""
    got = rows(s, f"""select m.id, m.external_id, m.source_row, m.source_text from machine m
        where m.asset_import_id = :i and {_UNRESOLVED} and m.source_text is not null
          and not exists (select 1 from extraction x where x.source_kind = :k
                          and x.status in ('proposed', 'rejected') and x.payload->>'machine_id' = m.id::text)
        order by m.source_row, m.id limit :n""", i=import_id, k=SOURCE_KIND, n=limit)
    return [NeedsReview(machine_id=r.id, external_id=r.external_id, source_row=r.source_row, text=r.source_text,
                        reasons=()) for r in got]


def record_proposals(s: TenantSession, import_id: UUID, proposals: Iterable[ProposalIn], *, model: str | None,
                     ai_status: str) -> int:
    """Store AI proposals in the review queue (one extraction + text evidence each). Applies nothing."""
    if ai_status not in AI_STATUSES:
        raise StoreInvalidInput(f"unknown ai_status {ai_status!r}", details={"allowed": list(AI_STATUSES)})
    imp = get_import(s, import_id)
    n = 0
    for p in proposals:
        require_visible(s, "machine", p.machine_id)
        payload = dict(p.payload, kind="asset_normalize", machine_id=str(p.machine_id), import_id=str(import_id),
                       external_id=p.external_id, status="proposed")
        # Inserted here (not extractions.propose) until store.extractions.SOURCE_KINDS lists
        # 'asset_register' (lead-owned; see the PR's integration notes). Same columns and checks.
        x = one_or_none(
            s, "insert into extraction (id, tenant_id, source_kind, target_table, payload, confidence, model) "
               "values (:id, :t, :sk, 'machine', cast(:p as jsonb), :c, :m) returning id",
            id=uuid7(), t=s.tenant_id, sk=SOURCE_KIND, p=json.dumps(payload),
            c=Decimal(str(round(min(1.0, max(0.0, p.confidence)), 3))), m=model)
        execute(s, "insert into evidence (tenant_id, extraction_id, kind, locator, excerpt) "
                   "values (:t, :x, 'text_span', cast(:l as jsonb), :e)",
                t=s.tenant_id, x=x.id, e=p.evidence[:1000],
                l=json.dumps({"file": imp.filename, "row": p.source_row, "external_id": p.external_id,
                              "import_id": str(import_id)}))
        n += 1
    execute(s, "update asset_import set proposals = proposals + :n, ai_status = :ai where id = :id",
            n=n, ai=ai_status, id=import_id)
    return n


def set_ai_status(s: TenantSession, import_id: UUID, ai_status: str) -> None:
    if ai_status not in AI_STATUSES:
        raise StoreInvalidInput(f"unknown ai_status {ai_status!r}", details={"allowed": list(AI_STATUSES)})
    get_import(s, import_id)
    execute(s, "update asset_import set ai_status = :ai where id = :id", ai=ai_status, id=import_id)


def get_import(s: TenantSession, import_id: UUID) -> AssetImport:
    r = one_or_none(s, f"select {_IMPORT_COLS} from asset_import where id = :id", id=import_id)
    if r is None:
        raise StoreNotFound(f"asset import {import_id} not found",
                            details={"table": "asset_import", "id": str(import_id)})
    return _map_import(r)


# ---- read ---------------------------------------------------------------------------------

def get_machine(s: TenantSession, machine_id: UUID) -> AssetMachine:
    r = one_or_none(s, _M_SELECT + " where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return _map_machine(r)


def list_machines(s: TenantSession, import_id: UUID, cursor: str | None = None,
                  limit: int | None = None) -> Page[AssetMachine]:
    get_import(s, import_id)
    return paged_by_id(s, "asset_machines", _M_SELECT, ["asset_import_id = :i"], {"i": import_id}, cursor, limit,
                       _map_machine)


def list_unmatched(s: TenantSession, import_id: UUID | None = None, cursor: str | None = None,
                   limit: int | None = None) -> Page[AssetMachine]:
    """Imported machines whose manufacturer, model or category is still unresolved."""
    where, params = ["external_id is not null", _UNRESOLVED], {}
    if import_id is not None:
        get_import(s, import_id)
        where.append("asset_import_id = :i")
        params["i"] = import_id
    return paged_by_id(s, "asset_unmatched", _M_SELECT, where, params, cursor, limit, _map_machine)


def list_proposals(s: TenantSession, import_id: UUID | None = None, *, max_confidence: float | None = None,
                   cursor: str | None = None, limit: int | None = None) -> Page[Extraction]:
    """Pending asset proposals (optionally of one import, optionally at or below a confidence)."""
    from dataclasses import replace

    where, params = ["source_kind = :k", "status = 'proposed'"], {"k": SOURCE_KIND}
    if import_id is not None:
        where.append("payload->>'import_id' = :i")
        params["i"] = str(import_id)
    if max_confidence is not None:
        where.append("confidence <= :mc")
        params["mc"] = Decimal(str(max_confidence))
    page = paged_by_id(s, "asset_proposals", extractions._SELECT, where, params, cursor, limit, extractions._map)
    ev = extractions._evidence_for(s, [x.id for x in page.items])
    return Page(items=[replace(x, evidence=ev[x.id]) for x in page.items], next_cursor=page.next_cursor)


# ---- a person's decision ------------------------------------------------------------------

def accept_proposal(s: TenantSession, extraction_id: UUID, reviewer: UUID, *, manufacturer: str | None = None,
                    model: str | None = None, category: str | None = None) -> tuple[AssetMachine, Extraction]:
    """A person accepts an asset proposal, optionally correcting it. Applies it to the machine and
    marks the extraction confirmed (target = the machine). The only path that writes AI values."""
    cur = one_or_none(s, "select source_kind, target_table, status, payload from extraction where id = :id "
                         "for update", id=extraction_id)
    if cur is None:
        raise StoreNotFound(f"extraction {extraction_id} not found",
                            details={"table": "extraction", "id": str(extraction_id)})
    if (cur.source_kind, cur.target_table) != (SOURCE_KIND, "machine"):
        raise StoreInvalidTransition(f"extraction {extraction_id} is not an asset proposal",
                                     details={"id": str(extraction_id), "to": "confirmed"})
    if cur.status != "proposed":
        raise StoreInvalidTransition(f"extraction {extraction_id} is {cur.status}, not proposed",
                                     details={"id": str(extraction_id), "from": cur.status, "to": "confirmed"})
    p = cur.payload if isinstance(cur.payload, dict) else json.loads(cur.payload)
    mfr = (manufacturer if manufacturer is not None else p.get("manufacturer")) or None
    mdl = (model if model is not None else p.get("model")) or None
    cat = (category if category is not None else p.get("category")) or "other"
    if cat not in MACHINE_CATEGORIES:
        raise StoreInvalidInput(f"unknown category {cat!r}", details={"allowed": list(MACHINE_CATEGORIES)})
    machine_id = UUID(p["machine_id"])
    require_visible(s, "machine", machine_id)
    execute(s, "update machine set oem = coalesce(:o, oem), model = coalesce(:m, model), "
               "category = case when :c <> 'other' then :c else category end where id = :id",
            o=mfr.strip()[:200] if mfr else None, m=mdl.strip()[:200] if mdl else None, c=cat, id=machine_id)
    done = extractions.confirm(s, extraction_id, reviewer, target_id=machine_id)
    return get_machine(s, machine_id), done


__all__ = [
    "AI_STATUSES", "DEFAULT_PLANT", "SOURCE_KIND", "UNASSIGNED_LINE", "AssetImport", "AssetMachine", "NeedsReview",
    "ProposalIn", "SavedAssets", "accept_proposal", "get_import", "get_machine", "list_machines",
    "list_proposals", "list_unmatched", "needs_review", "record_proposals", "save_import", "set_ai_status",
]
