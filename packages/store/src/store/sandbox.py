"""Try-it sandbox and files-only trial (brief 127).

A sandbox is a private, short-lived tenant created from a template with no login and no user. The visitor holds a random
token (``sbx_...``); only its SHA-256 is stored. Every sandbox expires 24 hours after creation (a database CHECK
makes a longer life impossible) and ``purge_expired`` deletes the tenant, everything under it, and everything under it. A session counts its canned "ask" answers so a public visitor can never run up an AI bill.

The files-only trial marks a signed-up user's own tenant: no collector, no live connection, no network access to
the plant. Sandbox calls use a service session (nobody is signed in); trial calls use the user's tenant session.

Read-only toward plant systems: rows are only ever written to our own database.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from . import ai_switch
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

TOKEN_PREFIX = "sbx_"
TEMPLATES = ("riverside-line2",)
TTL = timedelta(hours=24)
MAX_ACTIVE = 500
MAX_ASKS = 20
MAX_VISITED = 20


@dataclass(frozen=True)
class SandboxSession:
    id: UUID
    tenant_id: UUID
    template: str
    created_at: datetime
    expires_at: datetime
    state: dict[str, Any]
    token: Optional[str] = None  # plaintext, only on the create call

    def seconds_left(self, now: Optional[datetime] = None) -> int:
        return max(0, int((self.expires_at - (now or _now())).total_seconds()))


class SandboxFull(StoreInvalidInput):
    """Too many live sandboxes; the visitor is asked to try again later."""

    code = "STORE_SANDBOX_FULL"


@dataclass(frozen=True)
class TrialWorkspace:
    tenant_id: UUID
    files_only: bool
    collector_enabled: bool
    network_access: bool
    created_at: datetime


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _row(r: Any, token: Optional[str] = None) -> SandboxSession:
    state = r.state if isinstance(r.state, dict) else json.loads(r.state)
    return SandboxSession(r.id, r.tenant_id, r.template, r.created_at, r.expires_at, state, token)


_COLS = "id, tenant_id, template, state, created_at, expires_at"


def create(s: ServiceSession, template: str = "riverside-line2", *, now: Optional[datetime] = None) -> SandboxSession:
    if template not in TEMPLATES:
        raise StoreInvalidInput(f"unknown sandbox template {template!r}")
    now = now or _now()
    if one_or_none(s, "select count(*) as n from sandbox_session where expires_at > :now", now=now).n >= MAX_ACTIVE:
        raise SandboxFull("too many live sandboxes right now")
    sid = uuid7()
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    tid = one_or_none(s, "insert into tenant (name) values (:n) returning id",
                      n="Sandbox: Riverside Packaging, Line 2").id
    ai_switch.start_on(s, tid)  # the sample company shows the AI features (its answers are canned)
    r = one_or_none(
        s,
        f"insert into sandbox_session (id, tenant_id, template, token_hash, state, created_at, expires_at) "
        f"values (:id, :t, :tpl, :h, '{{}}'::jsonb, :c, :e) returning {_COLS}",
        id=sid, t=tid, tpl=template, h=hash_token(token), c=now, e=now + TTL)
    return _row(r, token)


def get(s: ServiceSession, token: str, *, now: Optional[datetime] = None) -> SandboxSession:
    """The live session for a token. Unknown, malformed or expired tokens are all StoreNotFound."""
    if not token.startswith(TOKEN_PREFIX) or len(token) > 100:
        raise StoreNotFound("sandbox not found")
    r = one_or_none(s, f"select {_COLS} from sandbox_session where token_hash = :h and expires_at > :now",
                    h=hash_token(token), now=now or _now())
    if r is None:
        raise StoreNotFound("sandbox not found or expired")
    return _row(r)


def mark_visited(s: ServiceSession, sandbox_id: UUID, step: str) -> SandboxSession:
    r = one_or_none(
        s,
        "update sandbox_session set state = jsonb_set(state, '{visited}', "
        "(select to_jsonb(array(select distinct v from jsonb_array_elements_text("
        "coalesce(state->'visited', '[]'::jsonb) || to_jsonb(cast(:step as text))) v limit :cap)))) "
        f"where id = :id returning {_COLS}",
        id=sandbox_id, step=step, cap=MAX_VISITED)
    if r is None:
        raise StoreNotFound("sandbox not found")
    return _row(r)


def spend_ask(s: ServiceSession, sandbox_id: UUID) -> Optional[int]:
    """Use one of the session's ask answers. Returns how many are left, or None when the budget is spent."""
    r = one_or_none(
        s,
        "update sandbox_session set state = jsonb_set(state, '{asks}', "
        "to_jsonb(coalesce((state->>'asks')::int, 0) + 1)) "
        "where id = :id and coalesce((state->>'asks')::int, 0) < :cap returning (state->>'asks')::int as asks",
        id=sandbox_id, cap=MAX_ASKS)
    return None if r is None else MAX_ASKS - r.asks


def purge_expired(s: ServiceSession, *, now: Optional[datetime] = None) -> int:
    """Delete expired sandboxes with their tenant data. Returns how many were removed."""
    now = now or _now()
    gone = rows(s, "select tenant_id from sandbox_session where expires_at <= :now", now=now)
    if not gone:
        return 0
    execute(s, "delete from tenant where id = any(:ids)", ids=[g.tenant_id for g in gone])
    return len(gone)


def count_active(s: ServiceSession, *, now: Optional[datetime] = None) -> int:
    return one_or_none(s, "select count(*) as n from sandbox_session where expires_at > :now", now=now or _now()).n


# ---- files-only trial ----------------------------------------------------------------------------

def start_trial(s: TenantSession) -> TrialWorkspace:
    """Mark the caller's tenant as a files-only trial (idempotent). No collector, no live link, no network."""
    r = one_or_none(
        s,
        "insert into trial_workspace (tenant_id, created_by) values (:t, :u) "
        "on conflict (tenant_id) do update set tenant_id = excluded.tenant_id "
        "returning tenant_id, files_only, collector_enabled, network_access, created_at",
        t=s.tenant_id, u=s.user_id)
    return TrialWorkspace(r.tenant_id, r.files_only, r.collector_enabled, r.network_access, r.created_at)


def get_trial(s: TenantSession) -> Optional[TrialWorkspace]:
    r = one_or_none(s, "select tenant_id, files_only, collector_enabled, network_access, created_at "
                       "from trial_workspace where tenant_id = :t", t=s.tenant_id)
    return None if r is None else TrialWorkspace(r.tenant_id, r.files_only, r.collector_enabled,
                                                  r.network_access, r.created_at)
