"""Small helpers shared by the repositories."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text

from .errors import StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import ServiceSession, TenantSession

Session = TenantSession | ServiceSession


def rows(s: Session, sql: str, /, **params: Any) -> list[Any]:
    return s.conn.execute(text(sql), params).fetchall()   # one driver fetch, not one per row (brief 327)


def one_or_none(s: Session, sql: str, /, **params: Any) -> Any:
    """First row of a statement that returns rows (SELECT or ... RETURNING).

    `s` and `sql` are positional-only, so a SQL parameter may be named `s` or `sql`."""
    return s.conn.execute(text(sql), params).first()


def execute(s: Session, sql: str, /, **params: Any) -> int:
    """Run a statement that returns no rows (DELETE/INSERT/UPDATE without RETURNING).

    Returns the affected row count. Never call one_or_none() on such statements: the result
    has no rows and SQLAlchemy raises ResourceClosedError.
    """
    return s.conn.execute(text(sql), params).rowcount


def require_visible(s: TenantSession, table: str, id_: UUID) -> None:
    """Raise StoreNotFound unless the row is visible through RLS.

    FK checks bypass RLS, so a parent from another tenant would otherwise be
    accepted silently. The table name is a module constant, never user input.
    """
    if one_or_none(s, f"select 1 from {table} where id = :id", id=id_) is None:
        raise StoreNotFound(f"{table} {id_} not found", details={"table": table, "id": str(id_)})


def paged_by_id(
    s: Session, kind: str, select_sql: str, where: list[str], params: dict[str, Any],
    cursor: str | None, limit: int | None, mapper: Any,
) -> Page[Any]:
    """Keyset pagination on ``id``. ``select_sql`` has no WHERE/ORDER/LIMIT."""
    n = clamp_limit(limit)
    key = decode_cursor(kind, cursor)
    where = list(where)
    params = dict(params, _lim=n + 1)
    if key is not None:
        where.append("id > :_after")
        params["_after"] = UUID(key[0])
    sql = select_sql
    if where:
        sql += " where " + " and ".join(where)
    sql += " order by id limit :_lim"
    got = rows(s, sql, **params)
    items = [mapper(r) for r in got[:n]]
    nxt = encode_cursor(kind, [got[n - 1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)
