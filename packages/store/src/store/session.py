"""Tenant and service sessions.

Every repository call runs inside one of these. A tenant session sets the Supabase
JWT claims for the transaction and drops to the ``authenticated`` role, so Postgres
row-level security decides what the caller can see. Repositories never filter by
tenant_id themselves.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, create_engine, text


def make_engine(url: str, **kw: Any) -> Engine:
    """Create an engine. The caller passes the URL; this library never reads env vars."""
    kw.setdefault("pool_pre_ping", True)
    return create_engine(url, **kw)


def claims_json(user_id: UUID | str, tenant_id: UUID | str) -> str:
    """The ``request.jwt.claims`` value Supabase's ``auth.uid()`` reads."""
    return json.dumps(
        {"sub": str(user_id), "role": "authenticated", "tenant_id": str(tenant_id)},
        sort_keys=True,
    )


@dataclass(frozen=True)
class TenantSession:
    conn: Connection
    tenant_id: UUID
    user_id: UUID


@dataclass(frozen=True)
class ServiceSession:
    conn: Connection


@contextmanager
def tenant_session(engine: Engine, tenant_id: UUID | str, user_id: UUID | str) -> Iterator[TenantSession]:
    """One transaction as ``user_id`` acting in ``tenant_id``. Commits on success."""
    tid, uid = UUID(str(tenant_id)), UUID(str(user_id))
    with engine.begin() as conn:
        conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": claims_json(uid, tid)},
        )
        conn.execute(text("set local role authenticated"))
        yield TenantSession(conn, tid, uid)


@contextmanager
def service_session(engine: Engine) -> Iterator[ServiceSession]:
    """One transaction as ``service_role`` (bypasses RLS). Catalog writes and llm_call_log only."""
    with engine.begin() as conn:
        conn.execute(text("set local role service_role"))
        yield ServiceSession(conn)
