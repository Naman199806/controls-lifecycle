"""A collector key's lines, held inside each collector route (brief 371).

A key tied to lines answers only for connections, machines, jobs and plant PCs of those lines. Anything else gets the
same "not found" as an id that does not exist. Keys without a list (every key made before, and env keys) are not
narrowed; what a database key sends is noted per line, to propose the lines when a person ties it. Read-only toward
the plant.
"""
from __future__ import annotations

from typing import Any, Optional
from uuid import UUID


def lines(principal: Any) -> Optional[frozenset[str]]:
    """The lines the caller is held to, or None for every line."""
    return getattr(principal, "line_ids", None)


def key_id(principal: Any) -> Optional[UUID]:
    """The database key behind the call, or None (a person, or an env key)."""
    got = getattr(principal, "key_id", None)
    return None if got is None else UUID(str(got))


def _missing(table: str, id_: UUID) -> Exception:
    from store.errors import StoreNotFound

    return StoreNotFound(f"{table} {id_} not found", details={"table": table, "id": str(id_)})


def connection(st: Any, s: Any, principal: Any, connection_id: UUID) -> None:
    """Refuse a connection outside the key's lines. ``st`` is the connections store (an unknown id raises there)."""
    held = lines(principal)
    if held is not None and str(st.get(s, connection_id).line_id) not in held:
        raise _missing("connection", connection_id)


def machine(s: Any, principal: Any, machine_id: UUID) -> None:
    held = lines(principal)
    if held is not None:
        from store import machines

        if str(machines.get(s, machine_id).line_id) not in held:
            raise _missing("machine", machine_id)


def sent_for_connection(st: Any, s: Any, principal: Any, connection_id: UUID) -> None:
    """Note the line a database key sent for."""
    key = key_id(principal)
    if key is not None:
        from store import api_keys

        api_keys.note_sent(s, key, st.get(s, connection_id).line_id)


def sent_for_machine(s: Any, principal: Any, machine_id: UUID) -> None:
    key = key_id(principal)
    if key is not None:
        from store import api_keys, machines

        api_keys.note_sent(s, key, machines.get(s, machine_id).line_id)


def site(s: Any, principal: Any, name: str) -> bool:
    """May this caller speak for the plant PC ``name``?"""
    held = lines(principal)
    if held is None:
        return True
    from store import api_keys

    return api_keys.may_use_site(s, key_id(principal), held, name)


__all__ = ["connection", "key_id", "lines", "machine", "sent_for_connection", "sent_for_machine", "site"]
