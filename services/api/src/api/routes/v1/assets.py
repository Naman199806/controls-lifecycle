"""Assets in and out (brief 296): POST/PATCH /v1/assets and an idempotent bulk upsert on the external id.

An asset's ``external_id`` + ``external_system`` is how your ERP/CMMS names the machine; it is unique per tenant.
These routes write only to Racklore's own register. Nothing is ever sent to a PLC, MES or CMMS.
"""
from __future__ import annotations

from typing import Annotated, Any, Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from . import queries as q
from .common import operation_id, session_for, write_scope
from .schemas import V1AssetBulkIn, V1AssetBulkOut, V1AssetIn, V1AssetOut, V1AssetPatch

router = APIRouter(prefix="/v1", tags=["v1"], dependencies=[write_scope], generate_unique_id_function=operation_id)
Session = Annotated[Callable[[], Any], Depends(session_for)]

_FIELD_COL = {"name": "name", "line_id": "line_id", "external_id": "external_id", "external_system": "source_format",
              "manufacturer": "oem", "model": "model", "serial_number": "serial_number", "category": "category",
              "criticality": "criticality", "location": "location"}


def _category(value: str | None) -> str | None:
    if value is None:
        return None
    from store import machines

    try:
        return machines.normalize_category(value)
    except Exception as exc:  # noqa: BLE001 - StoreInvalidInput
        raise HTTPException(422, str(exc)) from None


def _x(s, sql: str, /, **params):
    return s.conn.execute(text(sql), params)


def _line_visible(s, line_id: UUID) -> None:
    if _x(s, "select 1 from line where id = :i", i=line_id).first() is None:
        raise HTTPException(404, f"line {line_id} not found")


def _by_external(s, system: str, external_id: str):
    return _x(s, q.ASSET_SELECT + " where source_format = :s and external_id = :x", s=system, x=external_id).first()


def _get(s, asset_id: UUID):
    r = _x(s, q.ASSET_SELECT + " where id = :i", i=asset_id).first()
    if r is None:
        raise HTTPException(404, f"asset {asset_id} not found")
    return r


def _insert(s, tenant_id: UUID, v: dict[str, Any]):
    return _x(s, "insert into machine (tenant_id, line_id, name, external_id, source_format, oem, model, serial_number, "
                 "category, criticality, location) values (:t, :line_id, :name, :external_id, :external_system, "
                 ":manufacturer, :model, :serial_number, coalesce(:category, 'other'), :criticality, :location) "
                 "returning id, line_id, name, external_id, source_format, oem, model, serial_number, category, "
                 "criticality, location, parent_machine_id", t=tenant_id, **v).first()


def _update(s, asset_id: UUID, changes: dict[str, Any]):
    if not changes:
        return _get(s, asset_id)
    sets = ", ".join(f"{_FIELD_COL[k]} = :{k}" for k in changes)    # keys come from _FIELD_COL, never from input
    r = _x(s, f"update machine set {sets} where id = :_id returning id, line_id, name, external_id, source_format, oem, "
              f"model, serial_number, category, criticality, location, parent_machine_id", _id=asset_id, **changes).first()
    if r is None:
        raise HTTPException(404, f"asset {asset_id} not found")
    return r


def _tenant(s) -> UUID:
    return s.tenant_id


@router.post("/assets", response_model=V1AssetOut, status_code=201, summary="Create an asset",
             description="409 when `external_id` is already used in that `external_system`; use the bulk upsert to create-or-update.")
def create_asset(body: V1AssetIn, session: Session):
    v = body.model_dump()
    v["category"] = _category(v["category"])
    with session() as s:
        _line_visible(s, body.line_id)
        if body.external_id and _by_external(s, body.external_system, body.external_id):
            raise HTTPException(409, "An asset with this external_id already exists in this external_system")
        return q.asset_dict(_insert(s, _tenant(s), v))


@router.patch("/assets/{asset_id}", response_model=V1AssetOut, summary="Change an asset",
              description="Only the fields you send change; null clears an optional field.")
def patch_asset(asset_id: UUID, body: V1AssetPatch, session: Session):
    changes = body.model_dump(exclude_unset=True)
    for required in ("name", "line_id", "external_system"):
        if required in changes and changes[required] is None:
            raise HTTPException(422, f"'{required}' cannot be cleared")
    if "category" in changes:
        changes["category"] = _category(changes["category"]) or "other"
    with session() as s:
        cur = _get(s, asset_id)
        if "line_id" in changes:
            _line_visible(s, changes["line_id"])
        system = changes.get("external_system", cur.source_format)
        ext = changes.get("external_id", cur.external_id)
        if ext and system and ("external_id" in changes or "external_system" in changes):
            other = _by_external(s, system, ext)
            if other is not None and other.id != asset_id:
                raise HTTPException(409, "An asset with this external_id already exists in this external_system")
        if "external_id" in changes and ext is None:
            changes["external_system"] = None
        return q.asset_dict(_update(s, asset_id, changes))


@router.post("/assets/bulk", response_model=V1AssetBulkOut, summary="Bulk upsert assets by external id",
             description="Up to 500 items, one transaction. Each item is matched on (`external_system`, `external_id`): "
                         "found -> updated (only the fields you send), not found -> created (needs `line_id`). "
                         "Sending the same body twice changes nothing the second time.")
def bulk_assets(body: V1AssetBulkIn, session: Session):
    seen: set[tuple[str, str]] = set()
    for i, it in enumerate(body.items):
        k = (it.external_system, it.external_id)
        if k in seen:
            raise HTTPException(422, f"items[{i}]: duplicate external_id {it.external_id!r} in this request")
        seen.add(k)
    out, counts = [], {"created": 0, "updated": 0, "unchanged": 0}
    with session() as s:
        for i, it in enumerate(body.items):
            sent = it.model_dump(exclude_unset=True)
            if "category" in sent:
                sent["category"] = _category(sent["category"]) or "other"
            cur = _by_external(s, it.external_system, it.external_id)
            if cur is None:
                if it.line_id is None:
                    raise HTTPException(422, f"items[{i}]: line_id is required to create {it.external_id!r}")
                _line_visible(s, it.line_id)
                v = {k: sent.get(k) for k in _FIELD_COL}
                v["external_system"], v["external_id"] = it.external_system, it.external_id
                row, action = _insert(s, _tenant(s), v), "created"
            else:
                if it.line_id is not None:
                    _line_visible(s, it.line_id)
                now = q.asset_dict(cur)
                changes = {k: v for k, v in sent.items()
                           if k not in ("external_id", "external_system") and now.get(k) != v}
                row = _update(s, cur.id, changes) if changes else cur
                action = "updated" if changes else "unchanged"
            counts[action] += 1
            out.append({"index": i, "id": row.id, "external_id": it.external_id,
                        "external_system": it.external_system, "action": action})
    return {**counts, "items": out}
