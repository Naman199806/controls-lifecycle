"""Failure-code map and machine aliases (brief 118): what a person confirmed once is reused on every upload.

* ``failure_code_map``: pattern (normalised words) -> failure code. ``rules.repeat_faults`` suggests entries
  from repeat description groups (``suggest``); only ``confirm`` / ``add_confirmed`` (a person) make an entry
  apply (``confirmed_map``). A confirmed entry is never overwritten by a later suggestion.
* ``machine_alias``: a raw CMMS machine name confirmed as one machine of a line, stored under
  ``parser.messy.normalise_machine_name`` so "Rbt 4 cell" and "RBT-04 CELL" are one alias.

Tenant isolation is Postgres RLS (migration 0050). FK checks bypass RLS, so every parent row is checked
visible first. Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Optional, Sequence
from uuid import UUID

from parser.messy import normalise_machine_name

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

SOURCES = ("suggested", "confirmed")
MAX_PATTERN_WORDS = 12
MAX_EVIDENCE = 200
MAX_MAP = 5_000
MAX_ALIASES = 5_000
_CODE = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{0,39}$")
_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class FailureCode:
    id: UUID
    pattern: str
    code: str
    label: Optional[str]
    source: str
    occurrences: int
    evidence_ids: list[str]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]

    @property
    def confirmed(self) -> bool:
        return self.source == "confirmed"


@dataclass(frozen=True)
class MachineAlias:
    id: UUID
    line_id: UUID
    machine_id: UUID
    machine: str
    raw_name: str
    normalised: str
    confirmed_by: Optional[UUID]
    created_at: datetime


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def normalise_pattern(pattern: Any) -> str:
    """Lower-case words of letters and digits, sorted, no repeats: "Comms LOSS hmi" -> "comms hmi loss"."""
    if not isinstance(pattern, str):
        raise _bad("pattern", "pattern must be text")
    words = sorted(set(_WORD.findall(pattern.lower())))
    if not 1 <= len(words) <= MAX_PATTERN_WORDS:
        raise _bad("pattern", f"a pattern is 1 to {MAX_PATTERN_WORDS} words of letters and digits")
    return " ".join(words)


def normalise_code(code: Any) -> str:
    c = code.strip().upper().replace(" ", "-") if isinstance(code, str) else ""
    if not _CODE.match(c):
        raise _bad("code", "a failure code is 1 to 40 letters, digits, '-', '_', '.' or '/', starting with a "
                           "letter or digit")
    return c


def _label(label: Any) -> Optional[str]:
    if label is None:
        return None
    v = label.strip() if isinstance(label, str) else ""
    if not 1 <= len(v) <= 200:
        raise _bad("label", "label is 1 to 200 characters")
    return v


def _evidence(ids: Iterable[str]) -> list[str]:
    out = [str(i) for i in ids]
    if len(out) > MAX_EVIDENCE or any(not 1 <= len(i) <= 200 for i in out):
        raise _bad("evidence_ids", f"at most {MAX_EVIDENCE} evidence ids of 1 to 200 characters")
    return out


_F_COLS = ("id, pattern, code, label, source, occurrences, evidence_ids, created_by, created_at, updated_at, "
           "confirmed_by, confirmed_at")


def _map_f(r: Any) -> FailureCode:
    return FailureCode(id=r.id, pattern=r.pattern, code=r.code, label=r.label, source=r.source,
                       occurrences=r.occurrences, evidence_ids=list(r.evidence_ids or []), created_by=r.created_by,
                       created_at=r.created_at, updated_at=r.updated_at, confirmed_by=r.confirmed_by,
                       confirmed_at=r.confirmed_at)


# ---- failure-code map -----------------------------------------------------------------------------------

def get_code(s: TenantSession, entry_id: UUID) -> FailureCode:
    r = one_or_none(s, f"select {_F_COLS} from failure_code_map where id = :id", id=entry_id)
    if r is None:
        raise StoreNotFound(f"failure code {entry_id} not found",
                            details={"table": "failure_code_map", "id": str(entry_id)})
    return _map_f(r)


def _by_pattern(s: TenantSession, pattern: str) -> Optional[FailureCode]:
    r = one_or_none(s, f"select {_F_COLS} from failure_code_map where pattern = :p", p=pattern)
    return _map_f(r) if r else None


def suggest(s: TenantSession, pattern: str, code: str, *, label: Optional[str] = None, occurrences: int = 0,
            evidence_ids: Sequence[str] = ()) -> FailureCode:
    """Record a suggestion (waits for a person). A confirmed entry with the same pattern is left as it is;
    an earlier suggestion is refreshed (code, label, occurrences, evidence)."""
    p, c, lb, ev = normalise_pattern(pattern), normalise_code(code), _label(label), _evidence(evidence_ids)
    if isinstance(occurrences, bool) or not isinstance(occurrences, int) or occurrences < 0:
        raise _bad("occurrences", "occurrences must be a whole number of zero or more")
    have = _by_pattern(s, p)
    if have is not None and have.confirmed:
        return have
    if have is not None:
        execute(s, "update failure_code_map set code = :c, label = :l, occurrences = :n, evidence_ids = :e, "
                   "updated_at = now() where id = :id", c=c, l=lb, n=occurrences, e=ev, id=have.id)
        return get_code(s, have.id)
    eid = uuid7()
    execute(s, "insert into failure_code_map (id, tenant_id, pattern, code, label, source, occurrences, evidence_ids, "
               "created_by) values (:id, :t, :p, :c, :l, 'suggested', :n, :e, :u)",
            id=eid, t=s.tenant_id, p=p, c=c, l=lb, n=occurrences, e=ev, u=s.user_id)
    return get_code(s, eid)


def confirm(s: TenantSession, entry_id: UUID, *, code: Optional[str] = None,
            label: Optional[str] = None) -> FailureCode:
    """A person confirms an entry (optionally with their own code / label). From now on it applies."""
    have = get_code(s, entry_id)
    c = normalise_code(code) if code is not None else have.code
    lb = _label(label) if label is not None else have.label
    execute(s, "update failure_code_map set source = 'confirmed', code = :c, label = :l, confirmed_by = :u, "
               "confirmed_at = coalesce(confirmed_at, now()), updated_at = now() where id = :id",
            c=c, l=lb, u=s.user_id, id=have.id)
    return get_code(s, have.id)


def add_confirmed(s: TenantSession, pattern: str, code: str, *, label: Optional[str] = None,
                  evidence_ids: Sequence[str] = ()) -> FailureCode:
    """A person writes an entry directly (or confirms the suggestion with that pattern)."""
    p = normalise_pattern(pattern)
    have = _by_pattern(s, p)
    if have is None:
        have = suggest(s, p, code, label=label, evidence_ids=evidence_ids)
    return confirm(s, have.id, code=code, label=label)


def delete_code(s: TenantSession, entry_id: UUID) -> None:
    get_code(s, entry_id)
    execute(s, "delete from failure_code_map where id = :id", id=entry_id)


def list_codes(s: TenantSession, *, source: Optional[str] = None, cursor: Optional[str] = None,
               limit: Optional[int] = None) -> Page[FailureCode]:
    where, params = [], {}
    if source is not None:
        if source not in SOURCES:
            raise _bad("source", f"source is one of {list(SOURCES)}")
        where.append("source = :src")
        params["src"] = source
    return paged_by_id(s, "failure_code_map", f"select {_F_COLS} from failure_code_map", where, params, cursor,
                       limit, _map_f)


def confirmed_map(s: TenantSession) -> list[tuple[str, str]]:
    """(pattern, code) of every confirmed entry, pattern order (what ``rules.repeat_faults`` applies)."""
    got = rows(s, "select pattern, code from failure_code_map where source = 'confirmed' order by pattern "
                  "limit :n", n=MAX_MAP)
    return [(r.pattern, r.code) for r in got]


# ---- machine aliases ------------------------------------------------------------------------------------

_A_SQL = ("select a.id, a.line_id, a.machine_id, m.name as machine, a.raw_name, a.normalised, a.confirmed_by, "
          "a.created_at from machine_alias a join machine m on m.id = a.machine_id")


def _map_a(r: Any) -> MachineAlias:
    return MachineAlias(id=r.id, line_id=r.line_id, machine_id=r.machine_id, machine=r.machine, raw_name=r.raw_name,
                        normalised=r.normalised, confirmed_by=r.confirmed_by, created_at=r.created_at)


def get_alias(s: TenantSession, alias_id: UUID) -> MachineAlias:
    r = one_or_none(s, f"{_A_SQL} where a.id = :id", id=alias_id)
    if r is None:
        raise StoreNotFound(f"machine alias {alias_id} not found",
                            details={"table": "machine_alias", "id": str(alias_id)})
    return _map_a(r)


def save_alias(s: TenantSession, line_id: UUID, machine_id: UUID, raw_name: str) -> MachineAlias:
    """A person says ``raw_name`` (as the CMMS writes it) is ``machine_id`` of ``line_id``. Saving the same
    spelling again points it at the new machine."""
    require_visible(s, "line", line_id)
    m = one_or_none(s, "select id, line_id from machine where id = :id", id=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    if m.line_id != line_id:
        raise _bad("machine_id", "the machine is not on this line", line_id=str(line_id))
    raw = raw_name.strip() if isinstance(raw_name, str) else ""
    norm = normalise_machine_name(raw)
    if not 1 <= len(raw) <= 200 or not norm or len(norm) > 200:
        raise _bad("raw_name", "the machine name as written in the CMMS: 1 to 200 characters with a letter or digit")
    have = one_or_none(s, "select id from machine_alias where line_id = :l and normalised = :n", l=line_id, n=norm)
    if have is not None:
        execute(s, "update machine_alias set machine_id = :m, raw_name = :r, confirmed_by = :u where id = :id",
                m=machine_id, r=raw, u=s.user_id, id=have.id)
        return get_alias(s, have.id)
    aid = uuid7()
    execute(s, "insert into machine_alias (id, tenant_id, line_id, machine_id, raw_name, normalised, confirmed_by) "
               "values (:id, :t, :l, :m, :r, :n, :u)",
            id=aid, t=s.tenant_id, l=line_id, m=machine_id, r=raw, n=norm, u=s.user_id)
    return get_alias(s, aid)


def aliases_for_line(s: TenantSession, line_id: UUID) -> dict[str, str]:
    """normalised name -> machine id (text), for ``parser.messy.match_machine_names``."""
    got = rows(s, "select normalised, machine_id from machine_alias where line_id = :l order by id limit :n",
               l=line_id, n=MAX_ALIASES)
    out = {normalise_machine_name(r.raw_name): str(r.machine_id) for r in rows(
        s, "select raw_name, machine_id from known_name where kind = 'machine' and same and line_id = :l "
           "order by id limit :n", l=line_id, n=MAX_ALIASES)}
    return out | {r.normalised: str(r.machine_id) for r in got}


def list_aliases(s: TenantSession, line_id: UUID, *, cursor: Optional[str] = None,
                 limit: Optional[int] = None) -> Page[MachineAlias]:
    require_visible(s, "line", line_id)
    return paged_by_id(s, "machine_alias", "select * from (" + _A_SQL + ") x", ["line_id = :l"], {"l": line_id},
                       cursor, limit, _map_a)


def delete_alias(s: TenantSession, alias_id: UUID) -> None:
    get_alias(s, alias_id)
    execute(s, "delete from machine_alias where id = :id", id=alias_id)


__all__ = [
    "FailureCode", "MachineAlias", "SOURCES", "add_confirmed", "aliases_for_line", "confirm", "confirmed_map",
    "delete_alias", "delete_code", "get_alias", "get_code", "list_aliases", "list_codes", "normalise_code",
    "normalise_pattern", "save_alias", "suggest",
]
