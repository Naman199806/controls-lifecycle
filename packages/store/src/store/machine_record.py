"""A complete record for every machine (brief 197): nameplate, documents, fault codes, contacts, notes, change log.

Everything here is typed, linked or imported by a person. Nothing is read from a PLC, and nothing here says a part is
compatible or safe to install. Every edit of a record field writes a ``machine_record_change`` row (who, what, old,
new), so a firmware or PLC program change shows in "What changed".

Tenant isolation is Postgres RLS (migration 0080); every function runs in the caller's ``TenantSession``.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_FAULT_CODES_PER_CALL = 500
MAX_FAULT_CODES_PER_MACHINE = 2000
MAX_DOCUMENTS_PER_MACHINE = 200
MAX_CONTACTS = 20
MAX_LINE_MACHINES = 200
DOC_KINDS = ("manual", "drawing", "wiring", "plc_backup", "photo", "other")
CONTACT_ROLES = ("oem", "integrator", "internal_owner", "other")

# field -> (column limit, change kind). Text columns only; year_built is handled apart.
_TEXT_FIELDS = {
    "vendor": (120, "nameplate"), "model": (120, "nameplate"), "catalog_number": (120, "nameplate"),
    "serial_number": (120, "nameplate"), "voltage": (60, "nameplate"), "controller": (120, "plc_program"),
    "firmware": (60, "firmware"), "notes": (4000, "notes"),
}
FIELDS = tuple(_TEXT_FIELDS) + ("year_built", "contacts")
_COPY_FIELDS = ("vendor", "model", "catalog_number", "voltage", "controller", "firmware")  # not serial or year


@dataclass(frozen=True)
class Document:
    id: UUID
    machine_id: UUID
    kind: str
    title: str
    link: Optional[str]
    reference: Optional[str]
    added_by_name: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class FaultCode:
    id: UUID
    machine_id: UUID
    code: str
    meaning: str
    usual_fix: Optional[str]
    source: Optional[str]


@dataclass(frozen=True)
class Change:
    id: UUID
    machine_id: UUID
    kind: str
    field: str
    old_value: Optional[str]
    new_value: Optional[str]
    changed_by_name: Optional[str]
    changed_at: datetime


@dataclass(frozen=True)
class Record:
    machine_id: UUID
    vendor: Optional[str] = None
    model: Optional[str] = None
    catalog_number: Optional[str] = None
    serial_number: Optional[str] = None
    year_built: Optional[int] = None
    voltage: Optional[str] = None
    controller: Optional[str] = None
    firmware: Optional[str] = None
    contacts: tuple[dict, ...] = ()
    notes: Optional[str] = None
    updated_by_name: Optional[str] = None
    updated_at: Optional[datetime] = None
    documents: tuple[Document, ...] = field(default=())
    fault_codes: tuple[FaultCode, ...] = field(default=())


def _text(value: Any, name: str, limit: int) -> Optional[str]:
    if value is None:
        return None
    v = str(value).strip()
    if len(v) > limit:
        raise StoreInvalidInput(f"{name} is longer than {limit} characters", details={"field": name, "limit": limit})
    return v or None


def _who(name: Optional[str]) -> Optional[str]:
    return _text(name, "changed_by_name", 120)


def _log(s: TenantSession, machine_id: UUID, kind: str, field_: str, old: Any, new: Any, who: Optional[str]) -> None:
    def clip(v):
        return None if v is None else str(v)[:500]
    execute(s, "insert into machine_record_change (id, tenant_id, machine_id, kind, field, old_value, new_value, "
               "changed_by_name, changed_by) values (:id, :t, :m, :k, :f, :o, :n, :w, :u)",
            id=uuid7(), t=s.tenant_id, m=machine_id, k=kind, f=field_, o=clip(old), n=clip(new), w=who, u=s.user_id)


def _contacts(value: Any) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)) or len(value) > MAX_CONTACTS:
        raise StoreInvalidInput(f"contacts must be a list of at most {MAX_CONTACTS}", details={"field": "contacts"})
    out = []
    for c in value:
        role = (c.get("role") if isinstance(c, dict) else None) or "other"
        if role not in CONTACT_ROLES:
            raise StoreInvalidInput(f"contact role must be one of {', '.join(CONTACT_ROLES)}", details={"field": "contacts"})
        name = _text(c.get("name"), "contact name", 120)
        if not name:
            raise StoreInvalidInput("each contact needs a name", details={"field": "contacts"})
        out.append({"role": role, "name": name, "phone": _text(c.get("phone"), "contact phone", 60),
                    "email": _text(c.get("email"), "contact email", 160)})
    return out


def _doc(r) -> Document:
    return Document(r.id, r.machine_id, r.kind, r.title, r.link, r.reference, r.added_by_name, r.created_at)


def _fc(r) -> FaultCode:
    return FaultCode(r.id, r.machine_id, r.code, r.meaning, r.usual_fix, r.source)


_REC = ("vendor, model, catalog_number, serial_number, year_built, voltage, controller, firmware, contacts, notes, "
        "updated_by_name, updated_at")


def _record_from(r, machine_id: UUID, docs, codes) -> Record:
    if r is None:
        return Record(machine_id=machine_id, documents=tuple(docs), fault_codes=tuple(codes))
    contacts = r.contacts if isinstance(r.contacts, list) else json.loads(r.contacts or "[]")
    return Record(machine_id, r.vendor, r.model, r.catalog_number, r.serial_number, r.year_built, r.voltage,
                  r.controller, r.firmware, tuple(contacts), r.notes, r.updated_by_name, r.updated_at,
                  tuple(docs), tuple(codes))


def get(s: TenantSession, machine_id: UUID) -> Record:
    """The machine's record (empty fields when nothing is filled in yet). 404 for a missing or other-tenant machine."""
    require_visible(s, "machine", machine_id)
    r = one_or_none(s, f"select {_REC} from machine_record where machine_id = :m", m=machine_id)
    docs = [_doc(x) for x in rows(s, "select id, machine_id, kind, title, link, reference, added_by_name, created_at "
                                      "from machine_record_document where machine_id = :m order by created_at, id", m=machine_id)]
    codes = [_fc(x) for x in rows(s, "select id, machine_id, code, meaning, usual_fix, source from machine_record_fault_code "
                                     "where machine_id = :m order by code", m=machine_id)]
    return _record_from(r, machine_id, docs, codes)


def update(s: TenantSession, machine_id: UUID, changes: dict[str, Any], *, changed_by_name: Optional[str] = None) -> Record:
    """Set the named fields (the others keep their value; ``None`` clears). Each real change is logged."""
    before = get(s, machine_id)
    who = _who(changed_by_name)
    clean: dict[str, Any] = {}
    for k, v in changes.items():
        if k in _TEXT_FIELDS:
            clean[k] = _text(v, k, _TEXT_FIELDS[k][0])
        elif k == "year_built":
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not 1950 <= v <= 2100):
                raise StoreInvalidInput("year_built must be a year between 1950 and 2100", details={"field": k})
            clean[k] = v
        elif k == "contacts":
            clean[k] = _contacts(v)
        else:
            raise StoreInvalidInput(f"unknown record field {k}", details={"field": k})
    diff = {k: v for k, v in clean.items() if getattr(before, k) != (tuple(v) if k == "contacts" else v)}
    if not diff:
        return before
    cols = list(diff)
    params = {k: (json.dumps(v) if k == "contacts" else v) for k, v in diff.items()}
    ins_cols = ", ".join(cols)
    ins_vals = ", ".join(f"cast(:{k} as jsonb)" if k == "contacts" else f":{k}" for k in cols)
    upd = ", ".join(f"{k} = excluded.{k}" for k in cols)
    execute(s, f"insert into machine_record (machine_id, tenant_id, {ins_cols}, updated_by_name, updated_at) "   # names are fixed above
               f"values (:m, :t, {ins_vals}, :w, now()) on conflict (machine_id) do update set {upd}, "
               "updated_by_name = excluded.updated_by_name, updated_at = now()",
            m=machine_id, t=s.tenant_id, w=who, **params)
    for k, v in diff.items():
        if k == "contacts":
            _log(s, machine_id, "contact", "contacts", f"{len(before.contacts)} contacts", f"{len(v)} contacts", who)
        elif k == "year_built":
            _log(s, machine_id, "nameplate", k, before.year_built, v, who)
        else:
            _log(s, machine_id, _TEXT_FIELDS[k][1], k, getattr(before, k), v, who)
    return get(s, machine_id)


def add_document(s: TenantSession, machine_id: UUID, *, kind: str, title: str, link: Optional[str] = None,
                 reference: Optional[str] = None, added_by_name: Optional[str] = None) -> Document:
    require_visible(s, "machine", machine_id)
    if kind not in DOC_KINDS:
        raise StoreInvalidInput(f"kind must be one of {', '.join(DOC_KINDS)}", details={"field": "kind"})
    t = _text(title, "title", 200)
    lk, ref = _text(link, "link", 2000), _text(reference, "reference", 500)
    if not t:
        raise StoreInvalidInput("title is required", details={"field": "title"})
    if not lk and not ref:
        raise StoreInvalidInput("give a link or a reference (where the file lives)", details={"field": "link"})
    if lk and not lk.lower().startswith(("http://", "https://", "/")):
        raise StoreInvalidInput("a link must start with http://, https:// or /", details={"field": "link"})
    n = one_or_none(s, "select count(*) as n from machine_record_document where machine_id = :m", m=machine_id).n
    if n >= MAX_DOCUMENTS_PER_MACHINE:
        raise StoreInvalidInput(f"at most {MAX_DOCUMENTS_PER_MACHINE} documents per machine", details={"limit": MAX_DOCUMENTS_PER_MACHINE})
    who = _who(added_by_name)
    r = one_or_none(s, "insert into machine_record_document (id, tenant_id, machine_id, kind, title, link, reference, added_by_name) "
                       "values (:id, :t, :m, :k, :ti, :l, :r, :w) returning id, machine_id, kind, title, link, reference, added_by_name, created_at",
                    id=uuid7(), t=s.tenant_id, m=machine_id, k=kind, ti=t, l=lk, r=ref, w=who)
    _log(s, machine_id, "plc_program" if kind == "plc_backup" else "document", kind, None, t, who)
    return _doc(r)


def remove_document(s: TenantSession, document_id: UUID, *, changed_by_name: Optional[str] = None) -> None:
    r = one_or_none(s, "delete from machine_record_document where id = :id returning machine_id, kind, title", id=document_id)
    if r is None:
        raise StoreNotFound(f"document {document_id} not found", details={"table": "machine_record_document", "id": str(document_id)})
    _log(s, r.machine_id, "plc_program" if r.kind == "plc_backup" else "document", r.kind, r.title, None, _who(changed_by_name))


def _fault_row(raw: dict) -> tuple[str, str, Optional[str], Optional[str]]:
    code = _text(raw.get("code"), "code", 80)
    meaning = _text(raw.get("meaning"), "meaning", 500)
    if not code or not meaning:
        raise StoreInvalidInput("each fault code needs a code and a meaning", details={"field": "code"})
    return code, meaning, _text(raw.get("usual_fix"), "usual_fix", 1000), _text(raw.get("source"), "source", 300)


def upsert_fault_codes(s: TenantSession, machine_id: UUID, items: Sequence[dict], *,
                       changed_by_name: Optional[str] = None) -> tuple[int, int]:
    """Add or update fault codes by code (an import or a single add). Returns (added, updated)."""
    require_visible(s, "machine", machine_id)
    if len(items) > MAX_FAULT_CODES_PER_CALL:
        raise StoreInvalidInput(f"at most {MAX_FAULT_CODES_PER_CALL} fault codes per call", details={"limit": MAX_FAULT_CODES_PER_CALL})
    parsed = {}
    for raw in items:
        c = _fault_row(raw)
        parsed[c[0].casefold()] = c           # the last row of a duplicated code wins
    existing = {r.code.casefold(): r.id for r in rows(s, "select id, code from machine_record_fault_code where machine_id = :m", m=machine_id)}
    new = [k for k in parsed if k not in existing]
    if len(existing) + len(new) > MAX_FAULT_CODES_PER_MACHINE:
        raise StoreInvalidInput(f"at most {MAX_FAULT_CODES_PER_MACHINE} fault codes per machine", details={"limit": MAX_FAULT_CODES_PER_MACHINE})
    added = updated = 0
    for key, (code, meaning, fix, source) in parsed.items():
        if key in existing:
            execute(s, "update machine_record_fault_code set code = :c, meaning = :me, usual_fix = :f, source = :so where id = :id",
                    id=existing[key], c=code, me=meaning, f=fix, so=source)
            updated += 1
        else:
            execute(s, "insert into machine_record_fault_code (id, tenant_id, machine_id, code, meaning, usual_fix, source) "
                       "values (:id, :t, :m, :c, :me, :f, :so)", id=uuid7(), t=s.tenant_id, m=machine_id, c=code, me=meaning, f=fix, so=source)
            added += 1
    if added or updated:
        _log(s, machine_id, "fault_code", "fault_codes", None, f"{added} added, {updated} updated", _who(changed_by_name))
    return added, updated


def remove_fault_code(s: TenantSession, fault_code_id: UUID, *, changed_by_name: Optional[str] = None) -> None:
    r = one_or_none(s, "delete from machine_record_fault_code where id = :id returning machine_id, code", id=fault_code_id)
    if r is None:
        raise StoreNotFound(f"fault code {fault_code_id} not found", details={"table": "machine_record_fault_code", "id": str(fault_code_id)})
    _log(s, r.machine_id, "fault_code", "fault_codes", r.code, None, _who(changed_by_name))


def copy_from(s: TenantSession, machine_id: UUID, source_id: UUID, *, changed_by_name: Optional[str] = None) -> Record:
    """Copy the record of an identical machine: vendor, model, catalog number, voltage, controller, firmware,
    contacts, documents (links) and fault codes. The serial number, year and notes belong to ONE machine and are
    never copied. Existing fault codes on this machine win over the source's."""
    if machine_id == source_id:
        raise StoreInvalidInput("pick a different machine to copy from", details={"field": "source_id"})
    src = get(s, source_id)
    who = _who(changed_by_name)
    fields = {k: getattr(src, k) for k in _COPY_FIELDS if getattr(src, k) is not None}   # an empty source field never blanks this machine's
    if src.contacts:
        fields["contacts"] = list(src.contacts)
    update(s, machine_id, fields, changed_by_name=who)
    have = {d.title.casefold() + d.kind for d in get(s, machine_id).documents}
    for d in src.documents:
        if d.title.casefold() + d.kind not in have:
            add_document(s, machine_id, kind=d.kind, title=d.title, link=d.link, reference=d.reference, added_by_name=who)
    mine = {c.code.casefold() for c in get(s, machine_id).fault_codes}
    upsert_fault_codes(s, machine_id, [{"code": c.code, "meaning": c.meaning, "usual_fix": c.usual_fix, "source": c.source}
                                       for c in src.fault_codes if c.code.casefold() not in mine], changed_by_name=who)
    _log(s, machine_id, "copy", "copied_from", None, str(source_id), who)
    return get(s, machine_id)


def changes(s: TenantSession, machine_id: UUID, *, limit: int = 50) -> list[Change]:
    """Newest first. Bounded."""
    require_visible(s, "machine", machine_id)
    n = max(1, min(int(limit), 200))
    return [Change(r.id, r.machine_id, r.kind, r.field, r.old_value, r.new_value, r.changed_by_name, r.changed_at)
            for r in rows(s, "select id, machine_id, kind, field, old_value, new_value, changed_by_name, changed_at "
                             "from machine_record_change where machine_id = :m order by changed_at desc, id desc limit :n", m=machine_id, n=n)]


def for_line(s: TenantSession, line_id: UUID) -> list[tuple[Any, Record]]:
    """Every machine of a line (at most MAX_LINE_MACHINES) with its record, for the line completeness view."""
    require_visible(s, "line", line_id)
    ms = rows(s, "select id, name, criticality from machine where line_id = :l order by criticality desc nulls last, name, id limit :n",
              l=line_id, n=MAX_LINE_MACHINES)
    ids = [m.id for m in ms]
    if not ids:
        return []
    recs = {r.machine_id: r for r in rows(s, f"select machine_id, {_REC} from machine_record where machine_id = any(:ids)", ids=ids)}
    docs: dict[UUID, list] = {}
    for d in rows(s, "select id, machine_id, kind, title, link, reference, added_by_name, created_at from machine_record_document "
                     "where machine_id = any(:ids) order by created_at, id", ids=ids):
        docs.setdefault(d.machine_id, []).append(_doc(d))
    codes: dict[UUID, list] = {}
    for c in rows(s, "select id, machine_id, code, meaning, usual_fix, source from machine_record_fault_code "
                     "where machine_id = any(:ids) order by code", ids=ids):
        codes.setdefault(c.machine_id, []).append(_fc(c))
    return [(m, _record_from(recs.get(m.id), m.id, docs.get(m.id, []), codes.get(m.id, []))) for m in ms]
