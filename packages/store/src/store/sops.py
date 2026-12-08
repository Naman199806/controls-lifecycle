"""SOP, one-point lesson and skills-matrix repository (brief 95). Every row belongs to one line.

The document (hazards, PPE, tools, parts, steps, cautions, key point) is JSON shaped by ``rules.sop``; this module
stores it and never judges it: the caller runs ``check_sop`` before review and approval. Status moves draft ->
in_review -> approved, in_review -> draft (sent back) and approved -> draft (reopened, version + 1); every change
is kept in ``sop_revision`` with a snapshot, and each approved version stays retrievable.

Skills: people on the line's crew (``skill_person``), skills derived from the line's machines and fault codes
(``skill``), confirmed levels 0-4 (``person_skill``, written only by a supervisor's confirmation) and sign-offs on
approved SOP versions (``sop_signoff``). ``incident_work`` reads brief 88's incidents for evidence (who fixed what).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("sop", "opl")
STATUSES = ("draft", "in_review", "approved")
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"in_review"}),
    "in_review": frozenset({"draft", "approved"}),
    "approved": frozenset({"draft"}),
}
SKILL_KINDS = ("machine", "fault_code")
MAX_HISTORY = 200
MAX_MATCHES = 20
MAX_PEOPLE = 300
MAX_SKILLS = 500
MAX_LEVELS = 5000
MAX_SIGNOFFS = 2000
MAX_WORK = 1000


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _code(v: Optional[str]) -> Optional[str]:
    v = " ".join((v or "").split()).upper()
    return v[:100] or None


def _text(v: Optional[str], name: str, limit: int, *, required: bool = True) -> Optional[str]:
    t = (v or "").strip()
    if not t:
        if required:
            raise _bad(name, f"{name} is required")
        return None
    if len(t) > limit:
        raise _bad(name, f"{name} must be at most {limit} characters")
    return t


# ---- SOPs ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SopIn:
    line_id: UUID
    kind: str
    title: str
    machine_id: Optional[UUID] = None
    fault_code: Optional[str] = None
    content: dict[str, Any] = field(default_factory=dict)
    source_incident_id: Optional[UUID] = None
    source_report_id: Optional[UUID] = None
    draft_meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Sop:
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    fault_code: Optional[str]
    kind: str
    status: str
    title: str
    content: dict[str, Any]
    source_incident_id: Optional[UUID]
    source_report_id: Optional[UUID]
    draft_meta: dict[str, Any]
    version: int
    approved_by: Optional[UUID]
    approved_at: Optional[datetime]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Revision:
    id: UUID
    version: int
    from_status: Optional[str]
    to_status: str
    reason: Optional[str]
    snapshot: Optional[dict[str, Any]]
    changed_by: Optional[UUID]
    changed_at: datetime


_COLS = ("x.id, x.line_id, l.name as line_name, x.machine_id, m.name as machine_name, x.fault_code, x.kind, x.status, "
         "x.title, x.content, x.source_incident_id, x.source_report_id, x.draft_meta, x.version, x.approved_by, "
         "x.approved_at, x.created_by, x.created_at, x.updated_at")
_FROM = "from sop x left join line l on l.id = x.line_id left join machine m on m.id = x.machine_id"


def _map(r: Any) -> Sop:
    return Sop(id=r.id, line_id=r.line_id, line_name=r.line_name, machine_id=r.machine_id, machine_name=r.machine_name,
               fault_code=r.fault_code, kind=r.kind, status=r.status, title=r.title, content=_json(r.content, {}),
               source_incident_id=r.source_incident_id, source_report_id=r.source_report_id,
               draft_meta=_json(r.draft_meta, {}), version=r.version, approved_by=r.approved_by,
               approved_at=r.approved_at, created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def _title(v: Optional[str]) -> str:
    t = (v or "").strip()
    if not t or len(t) > 300:
        raise _bad("title", "title must be 1 to 300 characters")
    return t


def _machine_on_line(s: TenantSession, machine_id: Optional[UUID], line_id: UUID) -> None:
    if machine_id is None:
        return
    r = one_or_none(s, "select line_id from machine where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    if r.line_id != line_id:
        raise _bad("machine_id", "the machine is not on this line", line_id=str(line_id))


def _record(s: TenantSession, x: Sop, from_status: Optional[str], to_status: str, reason: Optional[str],
            version: int) -> None:
    execute(s, "insert into sop_revision (id, tenant_id, sop_id, version, from_status, to_status, reason, snapshot, "
               "changed_by) values (:id, :t, :x, :v, :f, :to, :why, cast(:snap as jsonb), :u)",
            id=uuid7(), t=s.tenant_id, x=x.id, v=version, f=from_status, to=to_status,
            why=(reason or None) and reason[:1000],
            snap=json.dumps({"kind": x.kind, "title": x.title, "content": x.content}, default=str), u=s.user_id)


def create(s: TenantSession, p: SopIn) -> Sop:
    """A draft SOP / OPL on a line (machine, when given, must be on that line)."""
    if p.kind not in KINDS:
        raise _bad("kind", "kind must be sop or opl", allowed=list(KINDS))
    title = _title(p.title)
    require_visible(s, "line", p.line_id)
    _machine_on_line(s, p.machine_id, p.line_id)
    sid = uuid7()
    execute(s, "insert into sop (id, tenant_id, line_id, machine_id, fault_code, kind, title, content, "
               "source_incident_id, source_report_id, draft_meta, created_by) values (:id, :t, :l, :m, :c, :k, :title, "
               "cast(:content as jsonb), :si, :sr, cast(:meta as jsonb), :u)",
            id=sid, t=s.tenant_id, l=p.line_id, m=p.machine_id, c=_code(p.fault_code), k=p.kind, title=title,
            content=json.dumps(p.content, default=str), si=p.source_incident_id, sr=p.source_report_id,
            meta=json.dumps(p.draft_meta, default=str), u=s.user_id)
    x = get(s, sid)
    _record(s, x, None, "draft", None, 1)
    return x


def get(s: TenantSession, sop_id: UUID) -> Sop:
    r = one_or_none(s, f"select {_COLS} {_FROM} where x.id = :id", id=sop_id)
    if r is None:
        raise StoreNotFound(f"SOP {sop_id} not found", details={"table": "sop", "id": str(sop_id)})
    return _map(r)


_UNSET: Any = object()


def update_content(s: TenantSession, sop_id: UUID, *, content: dict[str, Any], title: Optional[str] = None,
                   machine_id: Any = _UNSET, fault_code: Any = _UNSET) -> Sop:
    """Replace the document of a draft (in review and approved are frozen: send back or reopen first)."""
    cur = get(s, sop_id)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"an SOP {cur.status.replace('_', ' ')} cannot be edited; reopen it as a draft",
                                     details={"status": cur.status, "allowed": ["draft"]})
    mid = cur.machine_id if machine_id is _UNSET else machine_id
    if machine_id is not _UNSET:
        _machine_on_line(s, mid, cur.line_id)
    code = cur.fault_code if fault_code is _UNSET else _code(fault_code)
    n = execute(s, "update sop set content = cast(:c as jsonb), title = :title, machine_id = :m, fault_code = :fc, "
                   "updated_at = now() where id = :id and status = 'draft'",
                c=json.dumps(content, default=str), title=_title(title) if title is not None else cur.title, m=mid,
                fc=code, id=sop_id)
    if n != 1:
        raise StoreInvalidTransition("the SOP changed meanwhile; reload it", details={"status": cur.status})
    return get(s, sop_id)


def set_status(s: TenantSession, sop_id: UUID, to_status: str, *, reason: Optional[str] = None) -> Sop:
    """draft -> in_review -> approved (approver kept); in_review -> draft; approved -> draft reopens as version + 1."""
    if to_status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
    cur = get(s, sop_id)
    if to_status not in TRANSITIONS[cur.status]:
        raise StoreInvalidTransition(f"cannot move an SOP {cur.status.replace('_', ' ')} to "
                                     f"{to_status.replace('_', ' ')}",
                                     details={"from": cur.status, "to": to_status,
                                              "allowed": sorted(TRANSITIONS[cur.status])})
    version = cur.version
    if to_status == "approved":
        n = execute(s, "update sop set status = 'approved', approved_by = :u, approved_at = now(), updated_at = now() "
                       "where id = :id and status = :f", u=s.user_id, id=sop_id, f=cur.status)
    elif cur.status == "approved":
        version = cur.version + 1
        n = execute(s, "update sop set status = 'draft', version = :v, approved_by = null, approved_at = null, "
                       "updated_at = now() where id = :id and status = 'approved'", v=version, id=sop_id)
    else:
        n = execute(s, "update sop set status = :to, updated_at = now() where id = :id and status = :f",
                    to=to_status, id=sop_id, f=cur.status)
    if n != 1:
        raise StoreInvalidTransition("the SOP changed meanwhile; reload it", details={"from": cur.status})
    new = get(s, sop_id)
    _record(s, new, cur.status, to_status, reason, version)
    return new


def history(s: TenantSession, sop_id: UUID) -> list[Revision]:
    get(s, sop_id)
    got = rows(s, "select id, version, from_status, to_status, reason, snapshot, changed_by, changed_at "
                  "from sop_revision where sop_id = :x order by id limit :n", x=sop_id, n=MAX_HISTORY)
    return [Revision(id=r.id, version=r.version, from_status=r.from_status, to_status=r.to_status, reason=r.reason,
                     snapshot=_json(r.snapshot, None), changed_by=r.changed_by, changed_at=r.changed_at) for r in got]


def approved_version(s: TenantSession, sop_id: UUID, version: int) -> Revision:
    for r in history(s, sop_id):
        if r.to_status == "approved" and r.version == version:
            return r
    raise StoreNotFound(f"SOP {sop_id} has no approved version {version}",
                        details={"table": "sop_revision", "id": str(sop_id), "version": version})


def list_for_line(s: TenantSession, line_id: UUID, *, kind: Optional[str] = None, status: Optional[str] = None,
                  machine_id: Optional[UUID] = None, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[Sop]:
    """A line's SOPs and OPLs, oldest first (UUIDv7), keyset paged."""
    require_visible(s, "line", line_id)
    where, params = ["line_id = :l"], {"l": line_id}
    if kind is not None:
        if kind not in KINDS:
            raise _bad("kind", "kind must be sop or opl", allowed=list(KINDS))
        where.append("kind = :k")
        params["k"] = kind
    if status is not None:
        if status not in STATUSES:
            raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
        where.append("status = :st")
        params["st"] = status
    if machine_id is not None:
        where.append("machine_id = :m")
        params["m"] = machine_id
    ids = paged_by_id(s, "sop", "select id from sop", where, params, cursor, limit, lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _map(r) for r in rows(s, f"select {_COLS} {_FROM} where x.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


def list_for_source(s: TenantSession, *, incident_id: Optional[UUID] = None,
                    report_id: Optional[UUID] = None) -> list[Sop]:
    if incident_id is None and report_id is None:
        return []
    got = rows(s, f"select {_COLS} {_FROM} where (cast(:i as uuid) is not null and x.source_incident_id = :i) "
                  f"or (cast(:r as uuid) is not null and x.source_report_id = :r) order by x.id limit 20",
               i=incident_id, r=report_id)
    return [_map(r) for r in got]


def for_fault(s: TenantSession, *, machine_id: UUID, fault_code: Optional[str] = None,
              limit: int = 10) -> list[Sop]:
    """Approved SOPs / OPLs for a machine: same fault code first, then the machine's general ones. For the
    troubleshoot and HMI views ("open the SOP for this fault")."""
    code = _code(fault_code)
    got = rows(s, f"select {_COLS}, case when cast(:c as text) is not null and upper(x.fault_code) = cast(:c as text) "
                  f"then 0 when x.fault_code is null then 1 else 9 end as rank {_FROM} "
                  f"where x.machine_id = :m and x.status = 'approved' order by rank, x.kind, x.approved_at desc, x.id "
                  f"limit :n", c=code, m=machine_id, n=max(1, min(limit, MAX_MATCHES)) * 3)
    return [_map(r) for r in got if r.rank < 9][:max(1, min(limit, MAX_MATCHES))]


# ---- people -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Person:
    id: UUID
    line_id: UUID
    name: str
    shift: str
    role: Optional[str]
    user_id: Optional[UUID]
    active: bool
    created_at: datetime


_P_COLS = "id, line_id, name, shift, role, user_id, active, created_at"


def _person(r: Any) -> Person:
    return Person(id=r.id, line_id=r.line_id, name=r.name, shift=r.shift, role=r.role, user_id=r.user_id,
                  active=r.active, created_at=r.created_at)


def add_person(s: TenantSession, line_id: UUID, name: str, *, shift: str = "", role: Optional[str] = None,
               user_id: Optional[UUID] = None) -> Person:
    require_visible(s, "line", line_id)
    pid = uuid7()
    execute(s, "insert into skill_person (id, tenant_id, line_id, name, shift, role, user_id) values "
               "(:id, :t, :l, :n, :sh, :r, :u)", id=pid, t=s.tenant_id, l=line_id, n=_text(name, "name", 120),
            sh=(_text(shift, "shift", 40, required=False) or "").lower(), r=_text(role, "role", 80, required=False),
            u=user_id)
    return get_person(s, pid)


def get_person(s: TenantSession, person_id: UUID) -> Person:
    r = one_or_none(s, f"select {_P_COLS} from skill_person where id = :id", id=person_id)
    if r is None:
        raise StoreNotFound(f"person {person_id} not found", details={"table": "skill_person", "id": str(person_id)})
    return _person(r)


def update_person(s: TenantSession, person_id: UUID, *, name: Optional[str] = None, shift: Optional[str] = None,
                  role: Any = _UNSET, active: Optional[bool] = None) -> Person:
    cur = get_person(s, person_id)
    execute(s, "update skill_person set name = :n, shift = :sh, role = :r, active = :a where id = :id",
            n=_text(name, "name", 120) if name is not None else cur.name,
            sh=(_text(shift, "shift", 40, required=False) or "").lower() if shift is not None else cur.shift,
            r=cur.role if role is _UNSET else _text(role, "role", 80, required=False),
            a=cur.active if active is None else bool(active), id=person_id)
    return get_person(s, person_id)


def list_people(s: TenantSession, line_id: UUID, *, include_inactive: bool = False) -> list[Person]:
    require_visible(s, "line", line_id)
    got = rows(s, f"select {_P_COLS} from skill_person where line_id = :l and (active or :all) "
                  f"order by shift, name, id limit :n", l=line_id, all=include_inactive, n=MAX_PEOPLE)
    return [_person(r) for r in got]


# ---- skills and confirmed levels ---------------------------------------------------------------

@dataclass(frozen=True)
class Skill:
    id: UUID
    line_id: UUID
    key: str
    name: str
    kind: str
    machine_id: Optional[UUID]
    fault_code: Optional[str]


@dataclass(frozen=True)
class PersonSkill:
    person_id: UUID
    skill_id: UUID
    skill_key: str
    level: int
    evidence: list[dict[str, Any]]
    note: Optional[str]
    confirmed_by: Optional[UUID]
    confirmed_at: datetime


def _skill(r: Any) -> Skill:
    return Skill(id=r.id, line_id=r.line_id, key=r.key, name=r.name, kind=r.kind, machine_id=r.machine_id,
                 fault_code=r.fault_code)


def sync_skills(s: TenantSession, line_id: UUID, defs: Sequence[dict[str, Any]]) -> list[Skill]:
    """Add the derived skills the line does not have yet (by key) and refresh their names. Skills that are no
    longer derived are kept: their confirmed levels are history."""
    require_visible(s, "line", line_id)
    for d in list(defs)[:MAX_SKILLS]:
        if d.get("kind") not in SKILL_KINDS:
            raise _bad("kind", "skill kind must be machine or fault_code", allowed=list(SKILL_KINDS))
        mid = d.get("machine_id")
        mid = UUID(str(mid)) if mid else None
        _machine_on_line(s, mid, line_id)
        execute(s, "insert into skill (id, tenant_id, line_id, key, name, kind, machine_id, fault_code) values "
                   "(:id, :t, :l, :k, :n, :kind, :m, :c) on conflict (tenant_id, line_id, key) do update set "
                   "name = excluded.name", id=uuid7(), t=s.tenant_id, l=line_id, k=_text(d.get("key"), "key", 200),
                n=_text(d.get("name"), "name", 300), kind=d["kind"], m=mid, c=_code(d.get("fault_code")))
    return list_skills(s, line_id)


def list_skills(s: TenantSession, line_id: UUID) -> list[Skill]:
    require_visible(s, "line", line_id)
    return [_skill(r) for r in rows(s, "select id, line_id, key, name, kind, machine_id, fault_code from skill "
                                       "where line_id = :l order by id limit :n", l=line_id, n=MAX_SKILLS)]


def confirm_level(s: TenantSession, person_id: UUID, skill_id: UUID, level: int, *,
                  evidence: Sequence[dict[str, Any]] = (), note: Optional[str] = None) -> PersonSkill:
    """A supervisor confirms a person's level in a skill (0-4), with the evidence they looked at. The only way
    a level changes."""
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 4:
        raise _bad("level", "level must be 0 to 4")
    p = get_person(s, person_id)
    sk = one_or_none(s, "select id, line_id from skill where id = :id", id=skill_id)
    if sk is None:
        raise StoreNotFound(f"skill {skill_id} not found", details={"table": "skill", "id": str(skill_id)})
    if sk.line_id != p.line_id:
        raise _bad("skill_id", "the skill and the person are on different lines")
    execute(s, "insert into person_skill (id, tenant_id, person_id, skill_id, level, evidence, note, confirmed_by) "
               "values (:id, :t, :p, :k, :lv, cast(:ev as jsonb), :note, :u) on conflict (tenant_id, person_id, "
               "skill_id) do update set level = excluded.level, evidence = excluded.evidence, note = excluded.note, "
               "confirmed_by = excluded.confirmed_by, confirmed_at = now()",
            id=uuid7(), t=s.tenant_id, p=person_id, k=skill_id, lv=level,
            ev=json.dumps(list(evidence)[:100], default=str), note=_text(note, "note", 1000, required=False),
            u=s.user_id)
    return next(x for x in list_levels(s, p.line_id) if x.person_id == person_id and x.skill_id == skill_id)


def list_levels(s: TenantSession, line_id: UUID) -> list[PersonSkill]:
    require_visible(s, "line", line_id)
    got = rows(s, "select ps.person_id, ps.skill_id, k.key, ps.level, ps.evidence, ps.note, ps.confirmed_by, "
                  "ps.confirmed_at from person_skill ps join skill k on k.id = ps.skill_id where k.line_id = :l "
                  "order by ps.id limit :n", l=line_id, n=MAX_LEVELS)
    return [PersonSkill(person_id=r.person_id, skill_id=r.skill_id, skill_key=r.key, level=r.level,
                        evidence=_json(r.evidence, []), note=r.note, confirmed_by=r.confirmed_by,
                        confirmed_at=r.confirmed_at) for r in got]


# ---- sign-offs ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Signoff:
    id: UUID
    sop_id: UUID
    sop_version: int
    sop_title: str
    sop_kind: str
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    person_id: UUID
    person_name: str
    trainer_person_id: Optional[UUID]
    trainer_name: Optional[str]
    note: Optional[str]
    signed_by: Optional[UUID]
    signed_at: datetime


_SO = ("select so.id, so.sop_id, so.sop_version, x.title as sop_title, x.kind as sop_kind, x.machine_id, x.fault_code, "
       "so.person_id, p.name as person_name, so.trainer_person_id, tp.name as trainer_name, so.note, so.signed_by, "
       "so.signed_at from sop_signoff so join sop x on x.id = so.sop_id join skill_person p on p.id = so.person_id "
       "left join skill_person tp on tp.id = so.trainer_person_id ")


def _signoff(r: Any) -> Signoff:
    return Signoff(id=r.id, sop_id=r.sop_id, sop_version=r.sop_version, sop_title=r.sop_title, sop_kind=r.sop_kind,
                   machine_id=r.machine_id, fault_code=r.fault_code, person_id=r.person_id, person_name=r.person_name,
                   trainer_person_id=r.trainer_person_id, trainer_name=r.trainer_name, note=r.note,
                   signed_by=r.signed_by, signed_at=r.signed_at)


def sign_off(s: TenantSession, sop_id: UUID, person_id: UUID, *, trainer_person_id: Optional[UUID] = None,
             note: Optional[str] = None) -> Signoff:
    """A person signs off on the current approved version (trained and observed doing it)."""
    x = get(s, sop_id)
    if x.status != "approved":
        raise StoreInvalidTransition("only an approved SOP can be signed off", details={"status": x.status})
    for pid, name in ((person_id, "person_id"), (trainer_person_id, "trainer_person_id")):
        if pid is not None and get_person(s, pid).line_id != x.line_id:
            raise _bad(name, "the person is not on this SOP's line")
    if trainer_person_id is not None and trainer_person_id == person_id:
        raise _bad("trainer_person_id", "a person cannot sign themselves off")
    if one_or_none(s, "select 1 as x from sop_signoff where sop_id = :x and sop_version = :v and person_id = :p",
                   x=sop_id, v=x.version, p=person_id) is not None:
        raise _bad("person_id", f"already signed off on version {x.version}")
    sid = uuid7()
    try:                     # a concurrent duplicate still fails cleanly (the transaction is then rolled back)
        execute(s, "insert into sop_signoff (id, tenant_id, sop_id, sop_version, person_id, trainer_person_id, note, "
                   "signed_by) values (:id, :t, :x, :v, :p, :tp, :note, :u)",
                id=sid, t=s.tenant_id, x=sop_id, v=x.version, p=person_id, tp=trainer_person_id,
                note=_text(note, "note", 1000, required=False), u=s.user_id)
    except IntegrityError as e:
        raise _bad("person_id", f"already signed off on version {x.version}") from e
    return _signoff(one_or_none(s, _SO + "where so.id = :id", id=sid))


def list_signoffs(s: TenantSession, sop_id: UUID) -> list[Signoff]:
    get(s, sop_id)
    return [_signoff(r) for r in rows(s, _SO + "where so.sop_id = :x order by so.id limit :n", x=sop_id,
                                      n=MAX_SIGNOFFS)]


def signoffs_for_line(s: TenantSession, line_id: UUID) -> list[Signoff]:
    require_visible(s, "line", line_id)
    return [_signoff(r) for r in rows(s, _SO + "where x.line_id = :l order by so.id limit :n", l=line_id,
                                      n=MAX_SIGNOFFS)]


# ---- evidence from incidents (brief 88) ---------------------------------------------------------

@dataclass(frozen=True)
class IncidentWork:
    """Someone worked on a resolved incident on the line: ``fixed`` (owner, or a try / check that worked) or
    ``assisted`` (logged anything else)."""
    incident_id: UUID
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    title: str
    resolved_at: Optional[datetime]
    user_id: UUID
    role: str


def incident_work(s: TenantSession, line_id: UUID) -> list[IncidentWork]:
    require_visible(s, "line", line_id)
    if one_or_none(s, "select to_regclass('public.incident') is not null as ok").ok is not True:
        return []
    got = rows(s, "with inc as (select id, machine_id, fault_code, title, resolved_at, owner_id from incident "
                  "where line_id = :l and status in ('resolved', 'closed') order by resolved_at desc nulls last "
                  "limit :n), who as (select i.id as incident_id, i.owner_id as user_id, 'fixed' as role from inc i "
                  "where i.owner_id is not null union all select e.incident_id, e.author_id, case when e.kind in "
                  "('action', 'check') and e.result = 'worked' then 'fixed' else 'assisted' end from incident_event e "
                  "join inc i on i.id = e.incident_id where e.author_id is not null and e.kind <> 'status_change') "
                  "select inc.id, inc.machine_id, inc.fault_code, inc.title, inc.resolved_at, who.user_id, "
                  "max(who.role) as role from who join inc on inc.id = who.incident_id "
                  "group by inc.id, inc.machine_id, inc.fault_code, inc.title, inc.resolved_at, who.user_id "
                  "order by inc.resolved_at desc nulls last, inc.id limit :n",
               l=line_id, n=MAX_WORK)
    # max(role): "fixed" > "assisted", so a person who fixed it once counts as fixed
    out: dict[tuple[UUID, UUID], IncidentWork] = {}
    for r in got:
        out[(r.id, r.user_id)] = IncidentWork(incident_id=r.id, machine_id=r.machine_id, fault_code=r.fault_code,
                                              title=r.title, resolved_at=r.resolved_at, user_id=r.user_id,
                                              role=r.role)
    return list(out.values())


__all__ = [
    "KINDS", "SKILL_KINDS", "STATUSES", "TRANSITIONS", "IncidentWork", "Person", "PersonSkill", "Revision", "Signoff",
    "Skill", "Sop", "SopIn", "add_person", "approved_version", "confirm_level", "create", "for_fault", "get",
    "get_person", "history", "incident_work", "list_for_line", "list_for_source", "list_levels", "list_people",
    "list_signoffs", "list_skills", "set_status", "sign_off", "signoffs_for_line", "sync_skills", "update_content",
    "update_person",
]
