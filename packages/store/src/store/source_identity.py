"""What a connection's source says about itself (brief 377), one row per connection.

``rules.source_identity`` cleans and compares; nothing is judged here. The serial number is plant data: it stays in the
tenant's own row (RLS, in the export, gone with the connection) and is never logged. Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .session import TenantSession

MAX_CHANGED = 500

_COLS = "i.connection_id, i.identity, i.first_seen, i.last_seen, i.previous, i.changed_at, i.change_kind"


@dataclass(frozen=True)
class Identity:
    connection_id: UUID
    identity: dict[str, Any]
    first_seen: datetime
    last_seen: datetime
    previous: Optional[dict[str, Any]] = None
    changed_at: Optional[datetime] = None
    change_kind: Optional[str] = None


@dataclass(frozen=True)
class Changed:
    """A change on a connection that is on, with what an alert needs to name it."""
    record: Identity
    line_id: UUID
    line_name: Optional[str]
    endpoint_label: str


def _doc(v: Any) -> Optional[dict[str, Any]]:
    return json.loads(v) if isinstance(v, str) else v


def _row(r: Any) -> Identity:
    return Identity(r.connection_id, _doc(r.identity) or {}, r.first_seen, r.last_seen, _doc(r.previous),
                    r.changed_at, r.change_kind)


def get(s: TenantSession, connection_id: UUID) -> Optional[Identity]:
    require_visible(s, "connection", connection_id)
    r = one_or_none(s, f"select {_COLS} from connection_identity i where i.connection_id = :c", c=connection_id)
    return None if r is None else _row(r)


def save(s: TenantSession, x: Identity) -> None:
    require_visible(s, "connection", x.connection_id)
    execute(s, "insert into connection_identity (connection_id, tenant_id, identity, first_seen, last_seen, previous, "
               "changed_at, change_kind) values (:c, :t, cast(:i as jsonb), :f, :l, cast(:p as jsonb), :a, :k) "
               "on conflict (connection_id) do update set identity = excluded.identity, "
               "first_seen = excluded.first_seen, last_seen = excluded.last_seen, previous = excluded.previous, "
               "changed_at = excluded.changed_at, change_kind = excluded.change_kind",
            c=x.connection_id, t=s.tenant_id, i=json.dumps(x.identity), f=x.first_seen, l=x.last_seen,
            p=None if x.previous is None else json.dumps(x.previous), a=x.changed_at, k=x.change_kind)


def changed_since(s: TenantSession, since: datetime) -> list[Changed]:
    """Identity changes of connections that are on: the ones their connection alerts are about."""
    got = rows(s, f"select {_COLS}, c.line_id, l.name as line_name, c.endpoint_label from connection_identity i "
                  "join connection c on c.id = i.connection_id left join line l on l.id = c.line_id "
                  "where i.changed_at >= :since and c.status = 'on' order by i.changed_at, i.connection_id limit :n",
               since=since, n=MAX_CHANGED)
    return [Changed(_row(r), r.line_id, r.line_name, r.endpoint_label) for r in got]


__all__ = ["Changed", "Identity", "changed_since", "get", "save"]
