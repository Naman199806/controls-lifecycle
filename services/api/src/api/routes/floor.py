"""Floor app (brief 110): scan a machine's QR label, see its card, log work, even offline.

POST /lines/{id}/floor/labels.pdf      a sheet of labels (2 x 5 per A4 page): machine name + QR with a random token
GET  /lines/{id}/floor/tags            the line's live labels
POST /floor/tags/{id}/revoke           kill a lost label (its token resolves to nothing)
POST /machines/{id}/floor/tag/reissue  revoke + new label for one machine
GET  /floor/resolve/{token}            scanned token -> machine (inside the caller's tenant only)
GET  /machines/{id}/floor/card         open faults, last 3 fixes, spares with stock, SOPs, newest logs
POST /floor/photos                     a photo for a log (idempotent by the phone's photo id)
POST /floor/sync                       a batch of logs from the phone's offline queue (retry-safe; conflicts kept)
GET  /machines/{id}/floor/logs         newest logs of a machine
GET  /floor/logs/{id}/photo            the photo of a log
GET  /floor/stock-proposals            parts used, waiting for a person to accept or reject the stock change
POST /floor/logs/{id}/stock-decision   that person's decision (records it; writes no stock)

The QR code carries only `{base_url}/floor/t/{token}`: no machine, line or tenant id. Parts used decrement nothing.
Nothing here decides whether a part is compatible or safe to install. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import importlib
import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import read_upload, require

router = APIRouter(tags=["floor"])

PHOTO_MAX_BYTES = 10 * 1024 * 1024
LABELS_PER_PAGE = 10            # 2 columns x 5 rows
LINE_MAIN_TEXT = 4000            # characters of one line main item kept on the card (and offline)
MAX_BATCH = 100                 # same as store.machine_tags.MAX_BATCH
PHOTO_REF_RE = re.compile(r"^floor-photo-[0-9a-f]{32}\.(png|jpg|webp)$")
PHOTO_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
EXT_TYPE = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}
BASE_URL_RE = re.compile(r"^https?://[^\s/?#]+(/[^\s?#]*)?$")


def _repo() -> Any:
    import store

    return getattr(store, "machine_tags", None) or importlib.import_module("store.machine_tags")


def _s(v: Any) -> Optional[str]:
    return None if v is None else str(v)


# ---- schemas --------------------------------------------------------------------------------

class FloorTagOut(BaseModel):
    id: str
    machine_id: str
    machine_name: str
    token: str
    printed_at: Optional[datetime] = None
    revoked: bool
    revoked_at: Optional[datetime] = None
    created_at: datetime


class TagList(BaseModel):
    items: list[FloorTagOut]


class LabelsIn(BaseModel):
    base_url: Optional[str] = Field(None, max_length=200,
                                     description="Web app origin the QR points at; default: the request's Origin")
    machine_ids: Optional[list[UUID]] = Field(None, max_length=500, description="Only these machines (default all)")


class ResolveOut(BaseModel):
    tag_id: str
    machine_id: str
    machine_name: str
    line_id: str
    line_name: str
    plant_id: str
    plant_name: str


class FloorMachineOut(BaseModel):
    id: str
    name: str
    line_id: str
    line_name: str
    plant_id: str
    plant_name: str


class FaultOut(BaseModel):
    id: str
    title: str
    status: str
    severity: int
    fault_code: Optional[str] = None
    started_at: datetime


class FixOut(BaseModel):
    source: Literal["incident", "work_order"]
    id: str
    title: str
    fix: str
    fault_code: Optional[str] = None
    done_at: Optional[datetime] = None


class SpareLocationOut(BaseModel):
    storeroom: str
    bin: Optional[str] = None


class SpareOut(BaseModel):
    catalog_number: str
    series: Optional[str] = None
    raw_catalog_number: str
    installed: int
    on_shelf: int
    locations: list[SpareLocationOut]


class FloorSopOut(BaseModel):
    id: str
    title: str
    kind: str
    fault_code: Optional[str] = None
    version: int


class PartUsedIn(BaseModel):
    catalog_number: str = Field(min_length=1, max_length=100)
    quantity: int = Field(ge=1, le=1000)


class PartUsedOut(BaseModel):
    catalog_number: str
    series: Optional[str] = None
    raw: str
    quantity: int


class FloorLogOut(BaseModel):
    id: str
    client_id: str
    machine_id: str
    conflict_of: Optional[str] = None
    tag_id: Optional[str] = None
    note: Optional[str] = None
    voice_text: Optional[str] = None
    photo_url: Optional[str] = None
    photo_caption: Optional[str] = None
    parts_used: list[PartUsedOut]
    minutes: Optional[int] = None
    started_at: Optional[datetime] = None
    logged_at: datetime
    stock_status: Literal["none", "proposed", "accepted", "rejected"]
    stock_note: Optional[str] = None
    stock_decided_at: Optional[datetime] = None
    logged_by: Optional[str] = None
    created_at: datetime


class FloorLineMainOut(BaseModel):
    """Brief 128: line main for this machine (its own items, then line-wide), then the asker's own drafts."""
    label: Literal["line main", "draft"]
    title: str
    kind: str
    revision: Optional[str] = None
    text: Optional[str] = None
    library_item_id: Optional[str] = None
    workspace_item_id: Optional[str] = None


class FloorCardOut(BaseModel):
    machine: FloorMachineOut
    open_faults: list[FaultOut]
    fixes: list[FixOut]
    spares: list[SpareOut]
    sops: list[FloorSopOut]
    recent_logs: list[FloorLogOut]
    line_main: list[FloorLineMainOut] = Field(default_factory=list)
    fetched_at: datetime


class FloorLogIn(BaseModel):
    client_id: UUID = Field(description="Made on the phone; the idempotency key of this entry")
    machine_id: UUID
    logged_at: datetime
    note: Optional[str] = Field(None, max_length=4000)
    voice_text: Optional[str] = Field(None, max_length=4000, description="Voice note, as text from the phone")
    photo_ref: Optional[str] = Field(None, max_length=200, description="From POST /floor/photos")
    photo_caption: Optional[str] = Field(None, max_length=500)
    parts_used: list[PartUsedIn] = Field(default_factory=list, max_length=20)
    minutes: Optional[int] = Field(None, ge=0, le=1440)
    started_at: Optional[datetime] = None
    tag_id: Optional[UUID] = None


class SyncIn(BaseModel):
    logs: list[FloorLogIn] = Field(max_length=MAX_BATCH)


class FloorSyncOut(BaseModel):
    accepted: list[FloorLogOut]
    duplicates: list[str]
    conflicts: list[FloorLogOut]


class FloorLogList(BaseModel):
    items: list[FloorLogOut]


class StockPage(BaseModel):
    items: list[FloorLogOut]
    next_cursor: Optional[str] = None


class StockDecisionIn(BaseModel):
    decision: Literal["accepted", "rejected"]
    note: Optional[str] = Field(None, max_length=500)


class PhotoOut(BaseModel):
    photo_ref: str
    media_type: str


# ---- mappers --------------------------------------------------------------------------------

def tag_out(t: Any) -> FloorTagOut:
    return FloorTagOut(id=str(t.id), machine_id=str(t.machine_id), machine_name=t.machine_name, token=t.token,
                  printed_at=t.printed_at, revoked=t.revoked, revoked_at=t.revoked_at, created_at=t.created_at)


def log_out(x: Any) -> FloorLogOut:
    return FloorLogOut(
        id=str(x.id), client_id=str(x.client_id), machine_id=str(x.machine_id), conflict_of=_s(x.conflict_of),
        tag_id=_s(x.tag_id), note=x.note, voice_text=x.voice_text,
        photo_url=f"/floor/logs/{x.id}/photo" if x.photo_ref else None, photo_caption=x.photo_caption,
        parts_used=[PartUsedOut(catalog_number=p["catalog_number"], series=p.get("series"), raw=p.get("raw") or
                                p["catalog_number"], quantity=p["quantity"]) for p in x.parts_used],
        minutes=x.minutes, started_at=x.started_at, logged_at=x.logged_at, stock_status=x.stock_status,
        stock_note=x.stock_note, stock_decided_at=x.stock_decided_at, logged_by=_s(x.logged_by),
        created_at=x.created_at)


def card_out(c: Any) -> FloorCardOut:
    m = c.machine
    return FloorCardOut(
        machine=FloorMachineOut(id=str(m.id), name=m.name, line_id=str(m.line_id), line_name=m.line_name,
                                plant_id=str(m.plant_id), plant_name=m.plant_name),
        open_faults=[FaultOut(id=str(f.id), title=f.title, status=f.status, severity=f.severity,
                              fault_code=f.fault_code, started_at=f.started_at) for f in c.open_faults],
        fixes=[FixOut(source=f.source, id=str(f.id), title=f.title, fix=f.fix, fault_code=f.fault_code,
                      done_at=f.done_at) for f in c.fixes],
        spares=[SpareOut(catalog_number=p.catalog_number, series=p.series, raw_catalog_number=p.raw_catalog_number,
                         installed=p.installed, on_shelf=p.on_shelf,
                         locations=[SpareLocationOut(storeroom=r, bin=b) for r, b in p.locations]) for p in c.spares],
        sops=[FloorSopOut(id=str(x.id), title=x.title, kind=x.kind, fault_code=x.fault_code, version=x.version)
              for x in c.sops],
        recent_logs=[log_out(x) for x in c.recent_logs],
        line_main=[FloorLineMainOut(label=x.label, title=x.title, kind=x.kind, revision=x.revision_label,
                                    text=(x.text or "")[:LINE_MAIN_TEXT] or None,
                                    library_item_id=_s(x.library_item_id), workspace_item_id=_s(x.workspace_item_id))
                   for x in getattr(c, "line_main", [])],
        fetched_at=datetime.now(timezone.utc),
    )


# ---- labels ---------------------------------------------------------------------------------

def _base_url(body: LabelsIn, request: Request) -> str:
    raw = (body.base_url or request.headers.get("origin") or "").strip().rstrip("/")
    if not raw or not BASE_URL_RE.fullmatch(raw):
        raise HTTPException(422, "base_url must be the web app's http(s) address, e.g. https://app.example.com")
    return raw


def scan_url(base_url: str, token: str) -> str:
    """What the QR code says. Only the random token, never an id."""
    return f"{base_url.rstrip('/')}/floor/t/{token}"


@dataclass(frozen=True)
class LabelCell:
    page: int
    row: int
    col: int
    machine_name: str
    url: str


def layout_labels(tags: list[Any], base_url: str) -> list[LabelCell]:
    """Pure: tags -> cells, 2 columns x 5 rows per page, filled across then down."""
    out = []
    for i, t in enumerate(tags):
        page, k = divmod(i, LABELS_PER_PAGE)
        out.append(LabelCell(page=page, row=k // 2, col=k % 2, machine_name=t.machine_name,
                             url=scan_url(base_url, t.token)))
    return out


def render_labels_pdf(cells: list[LabelCell], *, line_name: str, printed_on: str) -> bytes:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Machine labels - {line_name}")
    page_w, page_h = A4
    margin_x, margin_y = 15 * mm, 23.5 * mm
    cell_w, cell_h = (page_w - 2 * margin_x) / 2, (page_h - 2 * margin_y) / 5
    qr_size = 40 * mm

    def fit(text: str, font: str, size: float, width: float) -> str:
        if stringWidth(text, font, size) <= width:
            return text
        while text and stringWidth(text + "...", font, size) > width:
            text = text[:-1]
        return text + "..."

    pages = max((x.page for x in cells), default=-1) + 1
    for p in range(pages):
        for x in (x for x in cells if x.page == p):
            left = margin_x + x.col * cell_w
            bottom = page_h - margin_y - (x.row + 1) * cell_h
            c.setLineWidth(0.4)
            c.setDash(2, 2)
            c.rect(left, bottom, cell_w, cell_h)                     # cut line
            c.setDash()
            w = QrCodeWidget(x.url, barLevel="M")
            x0, y0, x1, y1 = w.getBounds()
            d = Drawing(qr_size, qr_size, transform=[qr_size / (x1 - x0), 0, 0, qr_size / (y1 - y0), 0, 0])
            d.add(w)
            renderPDF.draw(d, c, left + 4 * mm, bottom + (cell_h - qr_size) / 2)
            tx = left + qr_size + 8 * mm
            tw = cell_w - qr_size - 12 * mm
            c.setFont("Helvetica-Bold", 14)
            c.drawString(tx, bottom + cell_h - 14 * mm, fit(x.machine_name, "Helvetica-Bold", 14, tw))
            c.setFont("Helvetica", 9)
            c.drawString(tx, bottom + cell_h - 20 * mm, fit(line_name, "Helvetica", 9, tw))
            c.drawString(tx, bottom + 14 * mm, "Scan for faults, spares, SOPs")
            c.drawString(tx, bottom + 9 * mm, "and to log work.")
            c.setFont("Helvetica", 7)
            c.drawString(tx, bottom + 4 * mm, f"Printed {printed_on}")
        c.showPage()
    c.save()
    return buf.getvalue()


@router.post("/lines/{line_id}/floor/labels.pdf", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
def print_labels(line_id: UUID, body: LabelsIn, request: Request,
                 principal=Depends(require("plant:write"))) -> Response:
    """Issue a label for each machine that has none, stamp printed_at, and return the sheet."""
    base = _base_url(body, request)
    repo = _repo()
    with tenant_db(principal) as s:
        tags = repo.print_line(s, line_id, body.machine_ids)
        import store

        line = store.lines.get(s, line_id)
    if not tags:
        raise HTTPException(422, "This line has no machines to label yet")
    now = datetime.now(timezone.utc)
    pdf = render_labels_pdf(layout_labels(tags, base), line_name=line.name, printed_on=now.strftime("%Y-%m-%d"))
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", line.name).strip("-")[:60] or "line"
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="labels-{name}.pdf"',
                             "Cache-Control": "no-store", "X-Labels": str(len(tags))})


@router.get("/lines/{line_id}/floor/tags", response_model=TagList)
def line_tags(line_id: UUID, principal=Depends(require("plant:read"))) -> TagList:
    with tenant_db(principal) as s:
        return TagList(items=[tag_out(t) for t in _repo().list_for_line(s, line_id)])


@router.post("/floor/tags/{tag_id}/revoke", response_model=FloorTagOut)
def revoke_tag(tag_id: UUID, principal=Depends(require("plant:write"))) -> FloorTagOut:
    with tenant_db(principal) as s:
        return tag_out(_repo().revoke(s, tag_id))


@router.post("/machines/{machine_id}/floor/tag/reissue", response_model=FloorTagOut)
def reissue_tag(machine_id: UUID, principal=Depends(require("plant:write"))) -> FloorTagOut:
    with tenant_db(principal) as s:
        return tag_out(_repo().reissue(s, machine_id))


@router.get("/floor/resolve/{token}", response_model=ResolveOut)
def resolve_token(token: str, principal=Depends(require("plant:read"))) -> ResolveOut:
    """A scanned label. Unknown, revoked and other companies' tokens are all 404 (nothing leaks)."""
    with tenant_db(principal) as s:
        r = _repo().resolve(s, token[:100])
    return ResolveOut(tag_id=str(r.tag_id), machine_id=str(r.machine_id), machine_name=r.machine_name,
                      line_id=str(r.line_id), line_name=r.line_name, plant_id=str(r.plant_id),
                      plant_name=r.plant_name)


# ---- card and logs --------------------------------------------------------------------------

@router.get("/machines/{machine_id}/floor/card", response_model=FloorCardOut)
def machine_card(machine_id: UUID, principal=Depends(require("plant:read"))) -> FloorCardOut:
    with tenant_db(principal) as s:
        return card_out(_repo().card(s, machine_id))


def _image_type(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.post("/floor/photos", response_model=PhotoOut, status_code=201)
async def upload_photo(request: Request, principal=Depends(require("plant:write"))) -> PhotoOut:
    """A photo for a log: PNG, JPEG or WebP up to 10 MB. `photo_id` (made on the phone) makes a retry safe."""
    from jobqueue import get_documents

    _, data, fields = await read_upload(request, PHOTO_MAX_BYTES, fields=("photo_id",))
    media = _image_type(data)
    if media is None:
        raise HTTPException(422, "The photo must be a PNG, JPEG or WebP image")
    try:
        pid = UUID((fields.get("photo_id") or "").strip())
    except ValueError:
        raise HTTPException(422, "photo_id must be a UUID made on the phone") from None
    ref = f"floor-photo-{pid.hex}{PHOTO_EXT[media]}"

    def put() -> None:
        get_documents().put(ref, str(principal.tenant_id), data)

    await run_in_threadpool(put)
    return PhotoOut(photo_ref=ref, media_type=media)


@router.post("/floor/sync", response_model=FloorSyncOut)
def sync_logs(body: SyncIn, principal=Depends(require("plant:write"))) -> FloorSyncOut:
    """Logs from the phone's queue. Same entry again: `duplicates`. Same client_id with other content: kept as a
    second entry in `conflicts` (conflict_of names the first), never overwritten."""
    repo = _repo()
    batch = []
    for x in body.logs:
        media = None
        if x.photo_ref is not None:
            m = PHOTO_REF_RE.fullmatch(x.photo_ref)
            if not m:
                raise HTTPException(422, "photo_ref must come from POST /floor/photos")
            media = EXT_TYPE["." + m.group(1)]
        batch.append(repo.LogIn(
            client_id=x.client_id, machine_id=x.machine_id, logged_at=x.logged_at, note=x.note,
            voice_text=x.voice_text, photo_ref=x.photo_ref, photo_media_type=media, photo_caption=x.photo_caption,
            parts_used=[p.model_dump() for p in x.parts_used], minutes=x.minutes, started_at=x.started_at,
            tag_id=x.tag_id))
    with tenant_db(principal) as s:
        r = repo.record_logs(s, batch)
    return FloorSyncOut(accepted=[log_out(x) for x in r.accepted], duplicates=[str(x) for x in r.duplicates],
                   conflicts=[log_out(x) for x in r.conflicts])


@router.get("/machines/{machine_id}/floor/logs", response_model=FloorLogList)
def machine_logs(machine_id: UUID, limit: int = Query(50, ge=1, le=200),
                 principal=Depends(require("plant:read"))) -> FloorLogList:
    with tenant_db(principal) as s:
        import store

        store.machines.get(s, machine_id)                 # 404 for another tenant's machine
        return FloorLogList(items=[log_out(x) for x in _repo().list_logs(s, machine_id, limit=limit)])


@router.get("/floor/logs/{log_id}/photo")
def log_photo(log_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    from jobqueue import get_documents

    with tenant_db(principal) as s:
        x = _repo().get_log(s, log_id)
    if not x.photo_ref:
        raise HTTPException(404, "Photo not found")
    try:
        data = get_documents().get(x.photo_ref, str(principal.tenant_id))
    except Exception:  # noqa: BLE001 - not uploaded yet or gone from storage: the log stays
        raise HTTPException(404, "Photo not found") from None
    return Response(content=data, media_type=x.photo_media_type or "application/octet-stream",
                    headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@router.get("/floor/stock-proposals", response_model=StockPage)
def stock_proposals(status: Literal["proposed", "accepted", "rejected"] = "proposed", cursor: Optional[str] = None,
                    limit: int = Query(50, ge=1, le=200),
                    principal=Depends(require("review:read"))) -> StockPage:
    with tenant_db(principal) as s:
        page = _repo().stock_proposals(s, status=status, cursor=cursor, limit=limit)
    return StockPage(items=[log_out(x) for x in page.items], next_cursor=page.next_cursor)


@router.post("/floor/logs/{log_id}/stock-decision", response_model=FloorLogOut)
def stock_decision(log_id: UUID, body: StockDecisionIn, principal=Depends(require("review:write"))) -> FloorLogOut:
    """A person accepts or rejects the stock change a log proposed. Records the decision; writes no stock."""
    with tenant_db(principal) as s:
        return log_out(_repo().decide_stock(s, log_id, body.decision, note=body.note))


__all__ = ["LABELS_PER_PAGE", "LabelCell", "card_out", "layout_labels", "log_out", "render_labels_pdf", "router",
           "scan_url", "tag_out"]

# Old names, kept for imports (OpenAPI uses the prefixed names).
CardOut = FloorCardOut
SyncOut = FloorSyncOut
TagOut = FloorTagOut
