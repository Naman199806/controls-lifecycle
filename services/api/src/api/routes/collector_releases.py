"""A collector release's program file (brief 331).

PUT /collector-fleet/releases/{version}/file/{part}   Racklore staff upload it, in order, 4 MB a part
GET /collector/releases/latest?site=                  a plant's collector key: its signed offer, or 204
GET /collector/releases/{version}/collector.exe       the same key: the file, with Range so a slow line can resume

The API holds no release key, so it can neither sign a manifest nor alter one: it passes the signed text on byte for
byte, and keeps a file only when it hashes to the sha256 inside that text. A stored file never changes. The collector
checks both again before installing. Outbound HTTPS from the plant only; nothing here connects to a plant.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Iterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from jobqueue.documents import get_documents
from store import collector_fleet as fleet

from .. import key_lines
from ..core.auth import Principal
from .collector_fleet import (_INGEST, _STAFF, FleetReleaseList, FleetSignedRelease, _releases, get_fleet_store,
                              get_session_factory)

router = APIRouter(tags=["collector-fleet"])

_STORAGE_OWNER = "platform"          # the releases are ours, not a company's: their own prefix in object storage
_RANGE = re.compile(r"^bytes=(\d+)-(\d*)$")


def collector_key(principal: Principal = Depends(_INGEST)) -> Principal:
    """A collector signs in with an API key; a signed-in person is not one."""
    if principal.kind != "service":
        raise HTTPException(403, "Only a collector's API key may fetch a release")
    return principal


def _ref(sha256: str, part: int) -> str:
    return f"collector-releases/{sha256}/{part:04d}.bin"


def _signed_file(release: Any) -> tuple[str, int]:
    doc = json.loads(release.manifest)
    return str(doc["sha256"]).lower(), int(doc["size"])


def _digest(sha256: str, parts: int) -> str:
    h = hashlib.sha256()
    for n in range(parts):
        h.update(get_documents().get(_ref(sha256, n), _STORAGE_OWNER))
    return h.hexdigest()


def _store_part(principal: Principal, factory: Any, st: Any, version: str, part: int, data: bytes) -> FleetReleaseList:
    with factory(principal, staff=True) as s:
        release = st.get_release(s, version)
    if not release.hosted:
        raise HTTPException(422, f"The signed manifest does not point at {fleet.file_path(version)} on this API")
    if release.file_ready:
        raise HTTPException(409, "The file is already stored and cannot be changed; publish a new version")
    sha256, size = _signed_file(release)
    if size > fleet.MAX_FILE_BYTES:
        raise HTTPException(413, "The signed size is larger than a collector would download")
    total = math.ceil(size / fleet.FILE_PART_BYTES)
    want = fleet.FILE_PART_BYTES if part < total - 1 else size - fleet.FILE_PART_BYTES * (total - 1)
    if part >= total or len(data) != want:
        raise HTTPException(422, f"The file has {total} parts; part {part} is not {len(data)} bytes long")
    if part > release.file_parts:
        raise HTTPException(409, f"Send part {release.file_parts} first")
    get_documents().put(_ref(sha256, part), _STORAGE_OWNER, data)
    stored = max(release.file_parts, part + 1)
    ready = stored == total
    if ready and _digest(sha256, total) != sha256:
        with factory(principal, staff=True) as s:
            st.set_file_progress(s, version, parts=0, ready=False)
        raise HTTPException(422, "The file does not match the signed manifest; it was not kept")
    with factory(principal, staff=True) as s:
        st.set_file_progress(s, version, parts=stored, ready=ready)
        return _releases(st, s)


@router.put("/collector-fleet/releases/{version}/file/{part}", response_model=FleetReleaseList)
async def put_release_part(version: str, part: int, request: Request, principal: Principal = Depends(_STAFF),
                           factory=Depends(get_session_factory), st=Depends(get_fleet_store)) -> FleetReleaseList:
    if part < 0:
        raise HTTPException(422, "Parts are numbered from 0")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > fleet.FILE_PART_BYTES:
            raise HTTPException(413, f"A part is at most {fleet.FILE_PART_BYTES} bytes")
    return await run_in_threadpool(_store_part, principal, factory, st, version, part, bytes(data))


@router.get("/collector/releases/latest", response_model=FleetSignedRelease, responses={204: {"description": "Nothing offered"}})
def latest_release(site: str = Query(min_length=1, max_length=80), principal: Principal = Depends(collector_key),
                   factory=Depends(get_session_factory), st=Depends(get_fleet_store)) -> Any:
    """What this collector is offered, for the updater when the service has left no offer on disk."""
    with factory(principal, staff=False) as s:
        c = st.find_collector(s, site) if key_lines.site(s, principal, site) else None
        release = st.offered_to(st.list_releases(s), c) if c else None
    if release is None:
        return Response(status_code=204)
    return FleetSignedRelease(manifest=release.manifest, signature=release.signature)


def _requested(header: Optional[str], size: int) -> Optional[tuple[int, int]]:
    """(first, last) byte of a single ``bytes=a-`` or ``bytes=a-b``; None means the whole file."""
    m = _RANGE.match(header or "")
    if not m:
        return None
    first, last = int(m[1]), int(m[2]) if m[2] else size - 1
    if first >= size:
        raise HTTPException(416, "The range starts after the end of the file",
                            headers={"Content-Range": f"bytes */{size}"})
    return (first, min(last, size - 1)) if last >= first else None


def _read(sha256: str, first: int, last: int) -> Iterator[bytes]:
    step = fleet.FILE_PART_BYTES
    for part in range(first // step, last // step + 1):
        data = get_documents().get(_ref(sha256, part), _STORAGE_OWNER)
        yield data[max(0, first - part * step):last - part * step + 1]


@router.get("/collector/releases/{version}/collector.exe", response_class=StreamingResponse,
            responses={200: {"content": {"application/octet-stream": {}}}, 206: {"description": "Part of the file"}})
def release_file(version: str, request: Request, principal: Principal = Depends(collector_key),
                 factory=Depends(get_session_factory), st=Depends(get_fleet_store)) -> StreamingResponse:
    with factory(principal, staff=False) as s:
        release = next((r for r in st.list_releases(s) if r.version == version), None)
        if release is None or not st.may_download(
                release, [c for c in st.tenant_collectors(s) if key_lines.site(s, principal, c.site)]):
            raise HTTPException(404, "No such release is offered to this plant")
    sha256, size = _signed_file(release)
    part = _requested(request.headers.get("range"), size)
    first, last = part or (0, size - 1)
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(last - first + 1), "ETag": f'"{sha256}"'}
    if part:
        headers["Content-Range"] = f"bytes {first}-{last}/{size}"
    return StreamingResponse(_read(sha256, first, last), status_code=206 if part else 200, headers=headers,
                             media_type="application/octet-stream")
