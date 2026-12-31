"""POST /storeroom/import."""
from __future__ import annotations

from contextlib import suppress
from pathlib import PurePath

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from parser import StoreroomParseError, import_storeroom_csv

from ..db import tenant_db
from ..reading_choice import csv_headers, decimal_field, format_key, keep, readings_out, with_kept
from ..deps import require, MAX_BYTES, read_upload
from ..schemas import RejectedRowOut, StoreroomImportResponse, StoreroomItemModel

router = APIRouter(dependencies=[Depends(require("inventory:write"))])


@router.post("/storeroom/import", response_model=StoreroomImportResponse)
async def storeroom_import(request: Request,
                           principal=Depends(require("inventory:write"))) -> StoreroomImportResponse:
    filename, data, fields = await read_upload(request, MAX_BYTES, fields=("decimal",))
    if PurePath(filename.replace("\\", "/")).suffix.lower() != ".csv":
        raise HTTPException(415, "Storeroom import accepts .csv files only")
    asked = {"decimal": decimal_field(fields)}
    key = format_key("storeroom", csv_headers(data))
    try:
        result = await run_in_threadpool(_read, principal, data, key, asked)
    except StoreroomParseError as exc:
        raise HTTPException(422, str(exc))
    return StoreroomImportResponse(
        items=[StoreroomItemModel.from_item(i) for i in result.items],
        rejected=[RejectedRowOut(row=r.row_number, reason=r.reason) for r in result.rejected],
        readings=readings_out(result.readings),
    )


def _read(principal, data: bytes, key: str, asked: dict):
    opts = with_kept(principal, key, asked)
    result = import_storeroom_csv(data, decimal=opts["decimal"])
    if asked["decimal"]:
        with suppress(HTTPException), tenant_db(principal) as s:     # an ownerless key has nowhere to keep it
            keep(s, key, asked)
    return result
