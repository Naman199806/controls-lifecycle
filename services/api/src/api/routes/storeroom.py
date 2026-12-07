"""POST /storeroom/import."""
from __future__ import annotations

from pathlib import PurePath

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from parser import StoreroomParseError, import_storeroom_csv

from ..deps import require, MAX_BYTES, read_upload
from ..schemas import RejectedRowOut, StoreroomImportResponse, StoreroomItemModel

router = APIRouter(dependencies=[Depends(require("inventory:write"))])


@router.post("/storeroom/import", response_model=StoreroomImportResponse)
async def storeroom_import(request: Request) -> StoreroomImportResponse:
    filename, data, _ = await read_upload(request, MAX_BYTES)
    if PurePath(filename.replace("\\", "/")).suffix.lower() != ".csv":
        raise HTTPException(415, "Storeroom import accepts .csv files only")
    try:
        result = await run_in_threadpool(import_storeroom_csv, data)
    except StoreroomParseError as exc:
        raise HTTPException(422, str(exc))
    return StoreroomImportResponse(
        items=[StoreroomItemModel.from_item(i) for i in result.items],
        rejected=[RejectedRowOut(row=r.row_number, reason=r.reason) for r in result.rejected],
    )
