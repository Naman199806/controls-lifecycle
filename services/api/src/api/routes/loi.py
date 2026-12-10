"""Design-partner letters of intent (brief 135): the founder prepares a clean, non-binding LOI after a good call.

Platform admin (scope ``admin``; a founder's JWT with ``admin`` in app_metadata.scopes, or an operator key):
GET    /admin/lois                      letters, newest last, filter by status (cursor paged)
GET    /admin/lois/summary              counts by status, "3 signed LOIs" for the deck, reminders (7+ days in sent)
GET    /admin/lois/options              success criteria to pick from, the published price, the footer
POST   /admin/lois                      new draft (price defaults to the published price, rules.pricing)
GET    /admin/lois/{id}                 one letter
PUT    /admin/lois/{id}                 edit a draft (a sent letter stays what the plant read)
PUT    /admin/lois/{id}/notes           the founder's notes, any time
POST   /admin/lois/{id}/send            mark sent: makes the plant's link and returns the prepared email text
GET    /admin/lois/{id}/email           the prepared email again
POST   /admin/lois/{id}/link            a fresh link (older ones stop working);  DELETE: stop the link
POST   /admin/lois/{id}/signed          signed, with a reference to the signed file and the date
POST   /admin/lois/{id}/declined | /expired
GET    /admin/lois/{id}/pdf | /docx     the letter to attach

Plant (public, no login: the signed, expiring link is the credential):
GET    /public/loi/{token}              the letter as a page, with PDF and Word downloads
GET    /public/loi/{token}/pdf | /docx

Nothing here sends email: the API prepares the text and the files and the founder sends them. The link is
``<id hex>.<expiry>.<HMAC>``; the HMAC covers the id, the expiry and the letter's link nonce. No AI is involved, and
nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from rules.pricing import PRICE_BOOK

from ..db import get_engine
from ..deps import require

router = APIRouter(tags=["loi"])

DEV_LINK_SECRET = "dev-loi-link-secret"                  # APP_ENV dev/test only
TOKEN_PATTERN = r"^[0-9a-f]{32}\.[0-9]{9,11}\.[0-9a-f]{64}$"
LoiStatus = Literal["draft", "sent", "signed", "declined", "expired"]
LoiCriterionKey = Literal["time_to_fix", "repeat_stops", "discontinued_parts", "oee_change"]
ADMIN = Depends(require("admin"))
PDF, DOCX = "application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _repo():
    from store import loi  # not re-exported by store/__init__ (see PR integration notes)

    return loi


def _reports():
    import reports

    return reports


@contextmanager
def admin_session() -> Iterator[Any]:
    """Service session: the table has no tenant and no RLS policy (platform admins only). Overridable in tests."""
    import store

    with store.service_session(get_engine()) as ss:
        yield ss


def get_loi_now() -> datetime:
    """Overridable in tests: days since sent, reminders and link expiry use this."""
    return datetime.now(timezone.utc)


def founder_name(env: Optional[dict] = None) -> str:
    e = os.environ if env is None else env
    return (e.get("LOI_FOUNDER_NAME") or "").strip() or "Founder"


# ---- the signed link ------------------------------------------------------------------------------------------

def link_secret(env: Optional[dict] = None) -> Optional[str]:
    """HMAC key: LOI_LINK_SECRET, else EXPORT_LINK_SECRET or the Supabase JWT secret; a fixed key in dev/test."""
    e = os.environ if env is None else env
    s = (e.get("LOI_LINK_SECRET") or e.get("EXPORT_LINK_SECRET") or e.get("SUPABASE_JWT_SECRET") or "").strip()
    if s:
        return s
    return DEV_LINK_SECRET if e.get("APP_ENV", "prod") in ("dev", "test") else None


def _secret() -> str:
    s = link_secret()
    if not s:
        raise HTTPException(503, "LOI links are not configured (set LOI_LINK_SECRET)")
    return s


def _sig(secret: str, loi_id: UUID, expires: int, nonce: str) -> str:
    return hmac.new(secret.encode(), f"loi:{loi_id}:{expires}:{nonce}".encode(), hashlib.sha256).hexdigest()


def make_token(loi_id: UUID, expires_at: datetime, nonce: str, secret: str) -> str:
    exp = int(expires_at.timestamp())
    return f"{loi_id.hex}.{exp}.{_sig(secret, loi_id, exp, nonce)}"


def link_path(token: str) -> str:
    return f"/public/loi/{token}"


def _link_for(x: Any, now: datetime) -> Optional[str]:
    if not x.link_nonce or x.link_expires_at is None or x.link_expires_at <= now or x.status not in ("sent", "signed"):
        return None
    secret = link_secret()
    return link_path(make_token(x.id, x.link_expires_at, x.link_nonce, secret)) if secret else None


def _parse(token: str) -> tuple[UUID, int, str]:
    try:
        rid, exp, sig = token.split(".")
        return UUID(hex=rid), int(exp), sig
    except (ValueError, AttributeError):
        raise HTTPException(404, "This link is not valid") from None


def _by_link(token: str, now: datetime) -> Any:
    rid, exp, sig = _parse(token)
    secret = _secret()
    with admin_session() as ss:
        x = _repo().link_target(ss, rid)
    nonce = x.link_nonce if x is not None else None
    if not (nonce and hmac.compare_digest(_sig(secret, rid, exp, nonce), sig)):
        raise HTTPException(403, "This link is not valid or was replaced; ask Racklore for a new one")
    if now.timestamp() >= exp or x.status not in ("sent", "signed"):
        raise HTTPException(410, "This link has expired; ask Racklore for a new one")
    return x


# ---- models ---------------------------------------------------------------------------------------------------

class LoiCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: LoiCriterionKey
    target: float = Field(gt=0, le=10000)


class LoiIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plant_name: str = Field(min_length=1, max_length=200)
    contact_name: str = Field(min_length=1, max_length=200)
    contact_title: Optional[str] = Field(None, max_length=200)
    contact_email: str = Field(min_length=3, max_length=320)
    line_name: str = Field(min_length=1, max_length=200)
    pilot_start: date
    success_criteria: list[LoiCriterion] = Field(default_factory=list, max_length=4)
    price_after_pilot: Optional[int] = Field(None, ge=0, le=10_000_000,
                                             description="USD a year; omitted = the published price for one line")
    notes: Optional[str] = Field(None, max_length=4000)


class LoiNotesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: Optional[str] = Field(None, max_length=4000)


class LoiSignedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signed_file_ref: str = Field(min_length=1, max_length=500,
                                 description="Where the signed copy is kept, for example a drive path or document id")
    signed_on: date


class LoiOut(BaseModel):
    id: UUID
    plant_name: str
    contact_name: str
    contact_title: Optional[str]
    contact_email: str
    line_name: str
    pilot_start: date
    pilot_days: int
    success_criteria: list[LoiCriterion]
    price_after_pilot: int
    currency: str
    status: LoiStatus
    sent_at: Optional[datetime]
    signed_on: Optional[date]
    decided_at: Optional[datetime]
    signed_file_ref: Optional[str]
    notes: Optional[str]
    link: Optional[str] = Field(description="Path of the plant's signed link, while it works")
    link_expires_at: Optional[datetime]
    days_since_sent: Optional[int]
    needs_reminder: bool = Field(description="Still in 'sent' after 7 days: follow up by hand")
    created_at: datetime
    updated_at: datetime


class LoiPageOut(BaseModel):
    items: list[LoiOut]
    next_cursor: Optional[str]


class LoiSummaryOut(BaseModel):
    counts: dict[str, int]
    signed: int
    deck_line: str = Field(description='For the deck, for example "3 signed LOIs"')
    reminders: list[LoiOut]
    remind_after_days: int


class LoiCriterionOptionOut(BaseModel):
    key: LoiCriterionKey
    label: str
    sentence: str
    unit: str
    max_target: float


class LoiOptionsOut(BaseModel):
    criteria: list[LoiCriterionOptionOut]
    published_price: int
    currency: str
    pilot_days: int
    remind_after_days: int
    link_days: int
    footer: str


class LoiEmailOut(BaseModel):
    to: str
    subject: str
    body: str
    link: str
    attachment: str = Field(description="File name of the PDF to attach")


class LoiSentOut(BaseModel):
    loi: LoiOut
    email: LoiEmailOut
    sent_by_racklore: bool = Field(False, description="Always false: the founder sends the email")


# ---- helpers --------------------------------------------------------------------------------------------------

def _out(x: Any, now: datetime) -> LoiOut:
    r = _repo()
    return LoiOut(
        id=x.id, plant_name=x.plant_name, contact_name=x.contact_name, contact_title=x.contact_title,
        contact_email=x.contact_email, line_name=x.line_name, pilot_start=x.pilot_start, pilot_days=x.pilot_days,
        success_criteria=[LoiCriterion(key=c.key, target=c.target) for c in x.success_criteria],
        price_after_pilot=x.price_after_pilot, currency=x.currency, status=x.status, sent_at=x.sent_at,
        signed_on=x.signed_on, decided_at=x.decided_at, signed_file_ref=x.signed_file_ref, notes=x.notes,
        link=_link_for(x, now), link_expires_at=x.link_expires_at if _link_for(x, now) else None,
        days_since_sent=r.days_since_sent(x, now), needs_reminder=r.needs_reminder(x, now),
        created_at=x.created_at, updated_at=x.updated_at)


def _store_in(body: LoiIn) -> Any:
    r = _repo()
    return r.LoiIn(plant_name=body.plant_name, contact_name=body.contact_name, contact_title=body.contact_title,
                   contact_email=body.contact_email, line_name=body.line_name, pilot_start=body.pilot_start,
                   price_after_pilot=PRICE_BOOK.first_line if body.price_after_pilot is None else body.price_after_pilot,
                   success_criteria=tuple(r.LoiCriterionIn(c.key, c.target) for c in body.success_criteria),
                   pilot_days=PRICE_BOOK.pilot_days, notes=body.notes)


def _doc(x: Any) -> Any:
    rp = _reports()
    letter_date = (x.sent_at.date() if x.sent_at else None)
    try:
        return rp.LoiDoc(plant_name=x.plant_name, contact_name=x.contact_name, contact_title=x.contact_title,
                         contact_email=x.contact_email, line_name=x.line_name, pilot_start=x.pilot_start,
                         price_after_pilot=x.price_after_pilot, currency=x.currency, pilot_days=x.pilot_days,
                         criteria=tuple(rp.LoiCriterion(c.key, c.target) for c in x.success_criteria),
                         founder_name=founder_name(), letter_date=letter_date)
    except rp.LoiTemplateError as e:
        raise HTTPException(422, str(e)) from None


def _email(x: Any, request: Request, now: datetime) -> LoiEmailOut:
    path = _link_for(x, now)
    if path is None:
        raise HTTPException(409, "This letter has no working link; send it or make a new link first")
    base = (os.environ.get("LOI_PUBLIC_BASE_URL") or str(request.base_url)).rstrip("/")
    d = _doc(x)
    e = _reports().loi_email(d, base + path)
    return LoiEmailOut(to=e.to, subject=e.subject, body=e.body, link=base + path,
                       attachment=f"{_reports().loi_file_stem(d)}.pdf")


def _file(x: Any, kind: Literal["pdf", "docx"]) -> Response:
    rp, d = _reports(), _doc(x)
    data = rp.render_loi_pdf(d) if kind == "pdf" else rp.render_loi_docx(d)
    return Response(content=data, media_type=PDF if kind == "pdf" else DOCX, headers={
        "Content-Disposition": f'attachment; filename="{rp.loi_file_stem(d)}.{kind}"', "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff"})


# ---- routes: platform admin -----------------------------------------------------------------------------------

def _need_admin(principal: Any) -> None:
    """Belt and braces: the dependency already checked the scope; a platform admin holds `admin`."""
    if not principal.has_scope("admin"):
        raise HTTPException(403, "Not allowed to perform this action")


@router.get("/admin/lois", response_model=LoiPageOut)
def list_lois(status: Optional[LoiStatus] = None, cursor: Optional[str] = Query(None, max_length=500),
              limit: int = Query(50, ge=1, le=200), now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiPageOut:
    _need_admin(principal)
    with admin_session() as s:
        page = _repo().list_lois(s, status=status, cursor=cursor, limit=limit)
    return LoiPageOut(items=[_out(x, now) for x in page.items], next_cursor=page.next_cursor)


@router.get("/admin/lois/summary", response_model=LoiSummaryOut)
def loi_summary(now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiSummaryOut:
    _need_admin(principal)
    with admin_session() as s:
        got = _repo().summary(s, now)
    return LoiSummaryOut(counts=got.counts, signed=got.signed, deck_line=got.deck_line,
                         reminders=[_out(x, now) for x in got.reminders], remind_after_days=_repo().REMIND_AFTER_DAYS)


@router.get("/admin/lois/options", response_model=LoiOptionsOut)
def loi_options(principal=ADMIN) -> LoiOptionsOut:
    _need_admin(principal)
    rp = _reports()
    return LoiOptionsOut(
        criteria=[LoiCriterionOptionOut(key=c.key, label=c.label, sentence=c.sentence, unit=c.unit,
                                        max_target=c.max_target) for c in rp.LOI_CRITERIA.values()],
        published_price=PRICE_BOOK.first_line, currency="USD", pilot_days=PRICE_BOOK.pilot_days,
        remind_after_days=_repo().REMIND_AFTER_DAYS, link_days=_repo().LINK_DAYS, footer=rp.LOI_FOOTER)


@router.post("/admin/lois", response_model=LoiOut, status_code=201)
def create_loi(body: LoiIn, principal=ADMIN, now: datetime = Depends(get_loi_now)) -> LoiOut:
    _need_admin(principal)
    by = None
    try:
        by = UUID(str(principal.user_id)) if principal.user_id else None
    except ValueError:
        by = None
    with admin_session() as s:
        x = _repo().create(s, _store_in(body), created_by=by)
    return _out(x, now)


@router.get("/admin/lois/{loi_id}", response_model=LoiOut)
def get_loi(loi_id: UUID, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().get(s, loi_id), now)


@router.put("/admin/lois/{loi_id}", response_model=LoiOut)
def update_loi(loi_id: UUID, body: LoiIn, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().update(s, loi_id, _store_in(body)), now)


@router.put("/admin/lois/{loi_id}/notes", response_model=LoiOut)
def set_loi_notes(loi_id: UUID, body: LoiNotesIn, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().set_notes(s, loi_id, body.notes), now)


@router.post("/admin/lois/{loi_id}/send", response_model=LoiSentOut)
def send_loi(loi_id: UUID, request: Request, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiSentOut:
    """Mark the letter sent and prepare the email. Racklore does not send it: copy the text, attach the PDF."""
    _need_admin(principal)
    _secret()
    with admin_session() as s:
        x = _repo().mark_sent(s, loi_id, now)
    return LoiSentOut(loi=_out(x, now), email=_email(x, request, now))


@router.get("/admin/lois/{loi_id}/email", response_model=LoiEmailOut)
def loi_email(loi_id: UUID, request: Request, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiEmailOut:
    _need_admin(principal)
    with admin_session() as s:
        x = _repo().get(s, loi_id)
    return _email(x, request, now)


@router.post("/admin/lois/{loi_id}/link", response_model=LoiOut)
def new_loi_link(loi_id: UUID, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    _secret()
    with admin_session() as s:
        return _out(_repo().new_link(s, loi_id, now), now)


@router.delete("/admin/lois/{loi_id}/link", response_model=LoiOut)
def stop_loi_link(loi_id: UUID, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().stop_link(s, loi_id), now)


@router.post("/admin/lois/{loi_id}/signed", response_model=LoiOut)
def mark_loi_signed(loi_id: UUID, body: LoiSignedIn, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().mark_signed(s, loi_id, signed_file_ref=body.signed_file_ref, signed_on=body.signed_on,
                                        now=now), now)


@router.post("/admin/lois/{loi_id}/declined", response_model=LoiOut)
def mark_loi_declined(loi_id: UUID, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().mark_declined(s, loi_id, now), now)


@router.post("/admin/lois/{loi_id}/expired", response_model=LoiOut)
def mark_loi_expired(loi_id: UUID, now: datetime = Depends(get_loi_now), principal=ADMIN) -> LoiOut:
    _need_admin(principal)
    with admin_session() as s:
        return _out(_repo().mark_expired(s, loi_id, now), now)


@router.get("/admin/lois/{loi_id}/{kind}",
            responses={200: {"content": {PDF: {}, DOCX: {}}, "description": "The letter as PDF or Word"}})
def download_loi(loi_id: UUID, kind: Literal["pdf", "docx"], principal=ADMIN) -> Response:
    _need_admin(principal)
    with admin_session() as s:
        x = _repo().get(s, loi_id)
    return _file(x, kind)


# ---- routes: the plant (public, the signed link is the credential) ----------------------------------------------

Token = Path(pattern=TOKEN_PATTERN, max_length=120, description="The signed LOI link token")
_PUBLIC = {403: {"description": "Bad or replaced link"}, 404: {"description": "Malformed link"}, 422: {"description": "Not a link token"},
           410: {"description": "Link expired"}}
_PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
                               "frame-ancestors 'none'",
    "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def _h(v: object) -> str:
    from html import escape

    return escape("" if v is None else str(v), quote=True)


def render_link_page(x: Any, link: str) -> str:
    """The plant's view: the same sections as the PDF, plain HTML, no script, inline styles only."""
    rp = _reports()
    body: list[str] = []
    for i, s in enumerate(rp.loi_sections(_doc(x))):
        if s.signatures:
            cells = "".join(f'<div class="sig"><h3>{_h(who)}</h3><p>Signature: ____________________</p>'
                            f"<p>Name: {_h(name)}</p><p>Date: ____________</p></div>" for who, name in s.signatures)
            body.append(f'<h2>{_h(s.heading)}</h2><div class="sigs">{cells}</div>')
            continue
        body.append(f"<h1>{_h(s.heading)}</h1>" if i == 0 else f"<h2>{_h(s.heading)}</h2>")
        body.extend(f"<p>{_h(p)}</p>" for p in s.paragraphs)
        if s.bullets:
            body.append("<ul>" + "".join(f"<li>{_h(b)}</li>" for b in s.bullets) + "</ul>")
    signed = (f'<p class="state">Signed on {_h(x.signed_on.isoformat())}. Thank you.</p>'
              if x.status == "signed" and x.signed_on else "")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Letter of intent: {_h(x.plant_name)}</title>
<style>
body{{margin:0;background:#F5F6F8;color:#121820;font:15px/1.55 Inter,system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:760px;margin:24px auto;padding:32px;background:#fff;border:1px solid #DDE1E7;border-radius:8px}}
h1{{font-size:24px;line-height:1.25;margin:0 0 8px}} h2{{font-size:17px;margin:22px 0 6px}} h3{{font-size:15px;margin:0 0 18px}}
p,li{{margin:0 0 6px}} ul{{padding-left:20px;margin:0}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 20px}}
.btn{{display:inline-block;padding:9px 14px;border-radius:6px;border:1px solid #DDE1E7;color:#121820;text-decoration:none;font-weight:600;min-height:24px}}
.btn.primary{{background:#E8890C;border-color:#E8890C;color:#1A1206}}
.btn:focus-visible{{outline:2px solid #C46F00;outline-offset:2px}}
.sigs{{display:grid;grid-template-columns:1fr 1fr;gap:24px;border-top:1px solid #DDE1E7;padding-top:12px}}
.state{{padding:8px 12px;border-radius:6px;background:#E3F4EA;color:#1F8A4C;font-weight:600}}
footer{{margin-top:24px;padding-top:12px;border-top:1px solid #DDE1E7;color:#556171;font-size:13px}}
@media (max-width:560px){{main{{margin:0;border-radius:0;border-width:0;padding:20px}} .sigs{{grid-template-columns:1fr}}}}
</style></head>
<body><main>
<div class="actions"><a class="btn primary" href="{_h(link)}/pdf">Download PDF</a><a class="btn" href="{_h(link)}/docx">Download Word file</a></div>
{signed}{"".join(body)}
<footer>{_h(rp.LOI_FOOTER)}</footer>
</main></body></html>"""


@router.get("/public/loi/{token}", response_class=HTMLResponse, responses=_PUBLIC)
def public_loi_page(token: str = Token, now: datetime = Depends(get_loi_now)) -> HTMLResponse:
    x = _by_link(token, now)
    return HTMLResponse(render_link_page(x, link_path(token)), headers=_PAGE_HEADERS)


@router.get("/public/loi/{token}/{kind}", responses={**_PUBLIC, 200: {"content": {PDF: {}, DOCX: {}}}})
def public_loi_file(kind: Literal["pdf", "docx"], token: str = Token, now: datetime = Depends(get_loi_now)) -> Response:
    return _file(_by_link(token, now), kind)


__all__ = ["DEV_LINK_SECRET", "admin_session", "founder_name", "get_loi_now", "link_path", "link_secret", "make_token",
           "render_link_page", "router"]
