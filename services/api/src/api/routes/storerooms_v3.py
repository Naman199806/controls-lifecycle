"""Persistent storerooms under a plant, and CSV replacement of their items (api-contract-v3)."""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from ..db import tenant_db
from ..deps import require
from ..schemas.storeroom import RejectedRowOut
from ..schemas.storerooms import StoreroomCreate, StoreroomItemsWritten, StoreroomOut, StoreroomPage, storeroom_out

router = APIRouter(tags=["storerooms"])


@router.post("/plants/{plant_id}/storerooms", status_code=201, response_model=StoreroomOut)
def create_storeroom(plant_id: UUID, body: StoreroomCreate,
                     principal=Depends(require("inventory:write"))) -> StoreroomOut:
    from store import plants, storeroom

    with tenant_db(principal) as s:
        plants.get(s, plant_id)  # 404 for a missing or other-tenant plant
        return storeroom_out(storeroom.create(s, body.name, plant_id=plant_id))


@router.get("/plants/{plant_id}/storerooms", response_model=StoreroomPage)
def list_storerooms(plant_id: UUID, cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                    principal=Depends(require("inventory:write"))) -> StoreroomPage:
    """The plant's storerooms; an empty page (not an error) when it has none yet."""
    from store import plants, storeroom

    with tenant_db(principal) as s:
        plants.get(s, plant_id)  # 404 for a missing or other-tenant plant
        page = storeroom.list_for_plant(s, plant_id, cursor=cursor, limit=limit)
        return StoreroomPage(items=[storeroom_out(r) for r in page.items], next_cursor=page.next_cursor)


@router.put("/storerooms/{storeroom_id}/items", response_model=StoreroomItemsWritten)
def replace_storeroom_items(storeroom_id: UUID, file: UploadFile = File(...),
                            principal=Depends(require("inventory:write"))) -> StoreroomItemsWritten:
    from parser import StoreroomParseError, import_storeroom_csv
    from store import storeroom

    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="storeroom items must be a .csv file")
    data = file.file.read()
    with tenant_db(principal) as s:
        storeroom.get(s, storeroom_id)  # 404 before parsing anything
        try:
            result = import_storeroom_csv(data)
        except StoreroomParseError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        written = storeroom.replace_items(s, storeroom_id, result.items)
    return StoreroomItemsWritten(
        items_written=written if isinstance(written, int) else len(result.items),
        rejected=[RejectedRowOut(row=r.row_number, reason=r.reason) for r in result.rejected],
    )
