"""Papercuts (brief 264). Table (0246): papercut.

A papercut is one line of friction a person flags from the app: the text, the page and role it came from, and an
optional screenshot of the app area (a small image data URL; the browser masks inputs before taking it). Reporters
read their own rows; owners and admins read all and set a status or reply. Nothing here decides anything about parts.
Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from . import permissions
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

STATUSES = ("new", "seen", "planned", "fixed", "wont_fix")
MAX_TEXT = 500
MAX_PAGE = 300
MAX_ROLE = 60
MAX_REPLY = 1000
MAX_SCREENSHOT = 400_000
MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 50
SHOT_TYPES = ("data:image/jpeg;base64,", "data:image/png;base64,", "data:image/webp;base64,")
# A page that shows customer files never gets a screenshot, whatever the browser sent.
NO_SHOT_PREFIXES = ("/customer-data",)


@dataclass(frozen=True)
class PapercutIn:
    text: str
    page: str
    role: str
    screenshot: Optional[str] = None


@dataclass(frozen=True)
class Papercut:
    id: UUID
    user_id: UUID
    text: str
    page: str
    role: str
    has_screenshot: bool
    status: str
    reply: Optional[str]
    replied_at: Optional[datetime]
    reply_seen: bool
    created_at: datetime


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def check_new(p: PapercutIn) -> PapercutIn:
    text = " ".join((p.text or "").split())
    if not text or len(text) > MAX_TEXT:
        raise _bad("text", f"Say it in one line, 1 to {MAX_TEXT} characters")
    page = (p.page or "").strip()
    if not page or len(page) > MAX_PAGE:
        raise _bad("page", "A page path is required")
    role = (p.role or "").strip()
    if not role or len(role) > MAX_ROLE:
        raise _bad("role", "A role is required")
    shot = p.screenshot or None
    if shot is not None:
        if not shot.startswith(SHOT_TYPES):
            raise _bad("screenshot", "A screenshot is a JPEG, PNG or WebP image")
        if len(shot) > MAX_SCREENSHOT:
            raise _bad("screenshot", "The screenshot is too large")
        if page.startswith(NO_SHOT_PREFIXES):
            shot = None
    return PapercutIn(text, page, role, shot)


def check_response(status: Optional[str], reply: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if status is not None and status not in STATUSES:
        raise _bad("status", "Status is new, seen, planned, fixed or wont_fix")
    r = " ".join((reply or "").split()) or None
    if r is not None and len(r) > MAX_REPLY:
        raise _bad("reply", f"A reply is at most {MAX_REPLY} characters")
    if status is None and r is None:
        raise _bad("status", "Set a status or write a reply")
    return status, r


_COLS = ("id, user_id, text, page, role, (screenshot is not null) as has_screenshot, status, reply, replied_at, "
         "reply_seen_at, created_at")


def _map(r: Any) -> Papercut:
    return Papercut(r.id, r.user_id, r.text, r.page, r.role, bool(r.has_screenshot), r.status, r.reply, r.replied_at,
                    r.reply_seen_at is not None, r.created_at)


def create(s: TenantSession, p: PapercutIn) -> Papercut:
    c = check_new(p)
    r = one_or_none(s, "insert into papercut (id, tenant_id, user_id, text, page, role, screenshot) "
                       "values (:id, :t, :u, :tx, :pg, :ro, :sh) returning " + _COLS,
                    id=uuid7(), t=s.tenant_id, u=s.user_id, tx=c.text, pg=c.page, ro=c.role, sh=c.screenshot)
    return _map(r)


def list_mine(s: TenantSession, limit: int = DEFAULT_PAGE_SIZE) -> list[Papercut]:
    """My own papercuts, newest first (own rows only, whatever my role)."""
    n = max(1, min(limit, MAX_PAGE_SIZE))
    got = rows(s, f"select {_COLS} from papercut where tenant_id = :t and user_id = :u order by id desc limit :n",
               t=s.tenant_id, u=s.user_id, n=n)
    return [_map(r) for r in got]


def list_all(s: TenantSession, status: Optional[str] = None, limit: int = DEFAULT_PAGE_SIZE,
             before: Optional[UUID] = None) -> list[Papercut]:
    """Every papercut in the company, newest first. Owners and admins only. ``before`` is the last id of the page."""
    permissions.require_admin(s, "read the papercuts list")
    if status is not None and status not in STATUSES:
        raise _bad("status", "Status is new, seen, planned, fixed or wont_fix")
    n = max(1, min(limit, MAX_PAGE_SIZE))
    got = rows(s, f"select {_COLS} from papercut where tenant_id = :t and (cast(:st as text) is null or status = :st) "
                  "and (cast(:b as uuid) is null or id < :b) order by id desc limit :n",
               t=s.tenant_id, st=status, b=before, n=n)
    return [_map(r) for r in got]


def get_screenshot(s: TenantSession, papercut_id: UUID) -> str:
    """The image: its reporter, or an owner or admin."""
    r = one_or_none(s, "select user_id, screenshot from papercut where tenant_id = :t and id = :i",
                    t=s.tenant_id, i=papercut_id)
    if r is None or r.screenshot is None:
        raise StoreNotFound(f"papercut {papercut_id} has no screenshot", details={"table": "papercut"})
    if r.user_id != s.user_id:
        permissions.require_admin(s, "see another person's screenshot")
    return r.screenshot


def respond(s: TenantSession, papercut_id: UUID, status: Optional[str], reply: Optional[str]) -> Papercut:
    permissions.require_admin(s, "answer a papercut")
    st, rp = check_response(status, reply)
    r = one_or_none(s, "update papercut set status = coalesce(:st, status), "
                       "reply = coalesce(:rp, reply), replied_by = case when cast(:rp as text) is null then replied_by else :u end, "
                       "replied_at = case when cast(:rp as text) is null then replied_at else now() end, "
                       "reply_seen_at = case when cast(:rp as text) is null then reply_seen_at else null end, "
                       "updated_at = now() where tenant_id = :t and id = :i returning " + _COLS,
                    st=st, rp=rp, u=s.user_id, t=s.tenant_id, i=papercut_id)
    if r is None:
        raise StoreNotFound(f"papercut {papercut_id} not found", details={"table": "papercut"})
    return _map(r)


def mark_replies_seen(s: TenantSession) -> int:
    """I have read the replies on my papercuts."""
    return execute(s, "update papercut set reply_seen_at = now() where tenant_id = :t and user_id = :u "
                      "and reply is not null and reply_seen_at is null", t=s.tenant_id, u=s.user_id)


__all__ = ["Papercut", "PapercutIn", "STATUSES", "check_new", "check_response", "create", "get_screenshot",
           "list_all", "list_mine", "mark_replies_seen", "respond"]
