"""CMMS JSON -> the records file imports already produce (`AssetResult`, `WorkOrderResult`).

Deterministic and read-only. The results go through the same store paths as file imports
(`store.assets.save_import`, `store.work_orders.save_import`), so dedupe is the same: machines by
(source_format, external_id), work orders by (tenant, source_format, external_id). Fiix records use
the record code (``strCode``) as external id, the same id a Fiix CSV export carries, so a sync and
an earlier file import of the same CMMS update one record instead of creating two.

`source_row` is the record's 1-based position in the sync (there is no file); `raw` keeps the CMMS
id so a person can find the record in the CMMS.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Optional

from parser.assets import AssetResult, AssetRow, parse_criticality, parse_year
from parser.assets import RejectedRow as AssetRejected
from parser.core.catalog import normalize_catalog_number
from parser.workorders import RejectedRow as WorkOrderRejected
from parser.workorders import WorkOrder, WorkOrderResult
from parser.workorders.formats import normalise_type

from .base import CmmsSnapshot, changed_since, parse_time

FORMATS = ("maintainx", "fiix")
MAX_TEXT = 2000


def _s(v: Any) -> Optional[str]:
    if v is None or isinstance(v, (dict, list)):
        return None
    t = str(v).strip()
    return t[:MAX_TEXT] or None


def _id(v: Any) -> Optional[str]:
    if v is None or isinstance(v, bool) or v == "":
        return None
    return str(v).strip() or None


def _extra(item: Mapping[str, Any], *names: str) -> Optional[str]:
    """A custom field by any of `names` (case and spacing ignored)."""
    fields = item.get("extraFields")
    if not isinstance(fields, Mapping):
        return None
    want = {n.replace(" ", "").lower() for n in names}
    for k, v in fields.items():
        if str(k).replace(" ", "").lower() in want:
            return _s(v)
    return None


def _crit(v: Any) -> Optional[int]:
    """1-5 like a file import; an unreadable value is left empty (the asset itself is still good)."""
    try:
        return parse_criticality(str(v)) if v not in (None, "") else None
    except ValueError:
        return None


def _year(v: Optional[str]) -> Optional[int]:
    try:
        return parse_year(v, day_first=False) if v else None
    except ValueError:
        return None


# ---- assets -------------------------------------------------------------------------------

def _asset_rows(snap: CmmsSnapshot) -> list[tuple[dict, dict[str, str], AssetRow | str]]:
    """(item, raw, AssetRow or the reason it was rejected), in the order read."""
    out: list[tuple[dict, dict[str, str], AssetRow | str]] = []
    if snap.kind == "maintainx":
        locs = {_id(x.get("id")): _s(x.get("name")) for x in snap.locations}
        for n, a in enumerate(snap.assets, start=1):
            ext, name = _id(a.get("id")), _s(a.get("name"))
            raw = {"id": ext or "", "name": name or ""}
            if not ext:
                out.append((a, raw, "missing asset id"))
                continue
            types = a.get("assetTypes")
            category = (_s(types[0]) if isinstance(types, list) and types else None) or _extra(
                a, "Category", "Asset type")
            year = _extra(a, "Year installed", "Install date", "In service")
            out.append((a, raw, AssetRow(
                external_id=ext, description=name or _s(a.get("description")),
                manufacturer_raw=_s(a.get("manufacturer")) or _extra(a, "Manufacturer", "Make"),
                model_raw=_s(a.get("model")) or _extra(a, "Model"),
                serial=_s(a.get("serialNumber")) or _extra(a, "Serial number"),
                location=locs.get(_id(a.get("locationId"))),
                parent=_id(a.get("parentId")),
                criticality=_crit(a.get("criticality")) or _crit(_extra(a, "Criticality", "Priority")),
                install_year=_year(year),
                category_raw=category, source_row=n)))
    else:
        sites = {_id(x.get("id")): _s(x.get("strName")) for x in snap.locations}
        code_of = {_id(a.get("id")): _s(a.get("strCode")) for a in snap.assets}
        for n, a in enumerate(snap.assets, start=1):
            code, name = _s(a.get("strCode")), _s(a.get("strName"))
            raw = {"id": _id(a.get("id")) or "", "code": code or "", "name": name or ""}
            if not code:
                out.append((a, raw, "missing asset code"))
                continue
            out.append((a, raw, AssetRow(
                external_id=code, description=name, manufacturer_raw=_s(a.get("strMake")),
                model_raw=_s(a.get("strModel")), serial=_s(a.get("strSerialNumber")),
                location=sites.get(_id(a.get("intSiteID"))),
                parent=code_of.get(_id(a.get("intAssetParentID"))),
                criticality=_crit(a.get("intPriority")), install_year=None,
                category_raw=_s(a.get("strCategory")), source_row=n)))
    return out


def to_asset_result(snap: CmmsSnapshot, *, changed_only: bool = True) -> AssetResult:
    """Assets of a snapshot as an `AssetResult` (format = the CMMS kind).

    With `changed_only`, only assets updated since the snapshot's starting cursor are included; the
    rest were written by an earlier sync and are unchanged.
    """
    _check(snap)
    key = "updatedAt" if snap.kind == "maintainx" else "dtmDateLastModified"
    rows = _asset_rows(snap)
    keep: Optional[set[int]] = None
    if changed_only and snap.since.get("assets"):
        keep = {id(x) for x in changed_since(snap.assets, snap.since["assets"], key)}
        # Ancestors of a changed asset come along: the importer links parents inside one import,
        # so leaving them out would clear an unchanged parent link.
        parent_of = {r.external_id: r.parent for _, _, r in rows if not isinstance(r, str)}
        item_of = {r.external_id: it for it, _, r in rows if not isinstance(r, str)}
        for it, _, r in rows:
            if isinstance(r, str) or id(it) not in keep:
                continue
            seen, p = set(), r.parent
            while p and p in item_of and p not in seen:
                seen.add(p)
                keep.add(id(item_of[p]))
                p = parent_of.get(p)
    res = AssetResult(format=snap.kind, headers=[], column_map={})
    n = 0
    for item, raw, row in rows:
        if keep is not None and id(item) not in keep:
            continue
        n += 1
        res.raw_rows.append((n, raw))
        if isinstance(row, str):
            res.rejected.append(AssetRejected(row_number=n, reason=row, raw=raw))
        else:
            res.assets.append(AssetRow(**{**row.to_dict(), "source_row": n}))
    return res


# ---- work orders ---------------------------------------------------------------------------

def _wo_maintainx(snap: CmmsSnapshot, w: dict, names: dict, parts: dict) -> tuple[dict[str, str], Any]:
    ext = _id(w.get("id"))
    raw = {"id": ext or "", "number": _id(w.get("sequentialId")) or "", "title": _s(w.get("title")) or ""}
    if not ext:
        return raw, "missing work order id"
    cats = w.get("categories") if isinstance(w.get("categories"), list) else []
    kind = next((t for t in (normalise_type(str(c)) for c in cats) if t != "other"), "other")
    part_ids = [_id(p.get("partId")) for p in (w.get("parts") or []) if isinstance(p, Mapping)]
    raw_part = next((parts[p] for p in part_ids if parts.get(p)), None)
    return raw, dict(external_id=ext, opened=w.get("createdAt"), closed=w.get("completedAt"),
                     asset=names.get(_id(w.get("assetId"))), part=raw_part,
                     description=_s(w.get("title")) or _s(w.get("description")),
                     failure=_extra(w, "Failure code", "Problem code"), type=kind)


def _wo_fiix(snap: CmmsSnapshot, w: dict, names: dict, types: dict, wo_assets: dict) -> tuple[dict[str, str], Any]:
    code = _s(w.get("strCode"))
    raw = {"id": _id(w.get("id")) or "", "code": code or ""}
    if not code:
        return raw, "missing work order code"
    return raw, dict(external_id=code, opened=w.get("dtmDateCreated"), closed=w.get("dtmDateCompleted"),
                     asset=names.get(wo_assets.get(_id(w.get("id")))), part=None,
                     description=_s(w.get("strDescription")), failure=None,
                     type=normalise_type(types.get(_id(w.get("intMaintenanceTypeID"))) or ""))


def to_work_order_result(snap: CmmsSnapshot) -> WorkOrderResult:
    """Work orders of a snapshot as a `WorkOrderResult` (format = the CMMS kind).

    `asset_ref` is the asset's name, which is what the work-order matcher compares with machine
    names (the asset sync names machines the same way). `part_ref` is normalised with
    `normalize_catalog_number`, like a file import.
    """
    _check(snap)
    res = WorkOrderResult(format=snap.kind, headers=[], column_map={})
    if snap.kind == "maintainx":
        names = {_id(a.get("id")): _s(a.get("name")) for a in snap.assets if _id(a.get("id"))}
        parts = {_id(p.get("id")): _s(p.get("partNumber")) or _s(p.get("name")) for p in snap.parts}
        mapped = [_wo_maintainx(snap, w, names, parts) for w in snap.work_orders]
    else:
        names = {_id(a.get("id")): _s(a.get("strName")) for a in snap.assets if _id(a.get("id"))}
        types = {_id(t.get("id")): _s(t.get("strName")) for t in snap.extra.get("maintenance_types", [])}
        wo_assets: dict[Optional[str], Optional[str]] = {}
        for link in snap.extra.get("work_order_assets", []):
            wo_assets.setdefault(_id(link.get("intWorkOrderID")), _id(link.get("intAssetID")))
        mapped = [_wo_fiix(snap, w, names, types, wo_assets) for w in snap.work_orders]
    for n, (raw, m) in enumerate(mapped, start=1):
        res.raw_rows.append((n, raw))
        why = m if isinstance(m, str) else None
        order = None
        if why is None:
            order, why = _order(m, n)
        if order is None:
            res.rejected.append(WorkOrderRejected(row_number=n, reason=why or "unreadable", raw=raw))
        else:
            res.orders.append(order)
    return res


def _order(m: dict, n: int) -> tuple[Optional[WorkOrder], Optional[str]]:
    opened: Optional[datetime] = parse_time(m["opened"])
    if opened is None:
        return None, "missing or unreadable open date"
    closed = parse_time(m["closed"])
    if closed is not None and closed < opened:
        return None, "close date is before open date"
    if not m["asset"] and not m["part"]:
        return None, "no asset or part reference to match on"
    base, series = normalize_catalog_number(m["part"]) if m["part"] else (None, None)
    return WorkOrder(external_id=m["external_id"], opened_at=opened, closed_at=closed, asset_ref=m["asset"],
                     part_ref=base or None, part_series=series, raw_part_ref=m["part"],
                     description=m["description"], failure_code=m["failure"], downtime_minutes=None,
                     type=m["type"], source_row=n), None


def _check(snap: CmmsSnapshot) -> None:
    if snap.kind not in FORMATS:
        raise ValueError(f"unknown CMMS kind {snap.kind!r}")


__all__ = ["FORMATS", "to_asset_result", "to_work_order_result"]
