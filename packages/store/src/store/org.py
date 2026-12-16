"""The people side of the plant (brief 223, docs/org-contract.md): departments, positions, reporting lines, dotted lines
and ownership.

``OrgSnapshot`` holds one tenant's chart in memory and answers every contract question (``can_see``, ``subtree``,
``owned_by``, ``owners_of``, ``department_of``, ``manager_of``). ``Org(session)`` is the same object loaded from Postgres,
so it and ``store.org_fake.FakeOrg`` are interchangeable. The module functions of the same names take the session first.

Visibility is computed here, on the server: a person sees themself and their solid-line subtree; tenant owners, admins
and the operations role see everyone. The owner of a line or project also gets a *slice* of a dotted-line person's work
on that line or project (``slices``), which never makes ``can_see`` true. Vacant seats are looked through. Writes are for
tenant owners and admins. Fixed rules, no AI. Read-only toward PLCs, MES and CMMS.

Tables (0223): org_department, org_person, org_position, org_dotted_line, org_ownership, org_position_history.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID, uuid5

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .permissions import require_admin
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

DEPARTMENTS: tuple[tuple[str, str], ...] = (               # docs/departments.md; no others in this release
    ("plant_leadership", "Plant leadership"),
    ("production", "Production"),
    ("maintenance", "Maintenance and reliability"),
    ("quality", "Quality"),
    ("controls", "Controls and automation"),
    ("process_engineering", "Process engineering"),
    ("continuous_improvement", "Continuous improvement"),
    ("npi", "NPI / launch"),
)
DEPARTMENT_KEYS = tuple(k for k, _ in DEPARTMENTS)
LEVELS = ("director", "manager", "lead", "individual")
DOTTED_KINDS = ("line", "project", "area")
#: The contract's kinds plus "team" (the brief lists teams; reuses the teams of brief 200).
OWNERSHIP_KINDS = ("line", "machine", "area", "process", "launch", "department", "team")
MAX_POSITIONS = 5000
MAX_LINKS = 100                                             # dotted lines or owned things on one position


@dataclass(frozen=True)
class Department:
    id: str
    key: str
    name: str
    scope: str                                              # "company" | "plant"
    plant_id: Optional[str]
    hidden: bool


@dataclass(frozen=True)
class Position:
    id: str
    person_id: Optional[str]                                # None = vacant
    title: str
    department_id: Optional[str]                            # None = not set yet (Org health lists it)
    plant_id: Optional[str]                                 # None = company level
    level: str
    reports_to_position_id: Optional[str]


@dataclass(frozen=True)
class DottedLine:
    position_id: str
    target_kind: str
    target_id: str


@dataclass(frozen=True)
class Ownership:
    position_id: str
    kind: str
    target_id: str


@dataclass(frozen=True)
class Person:
    id: str
    name: Optional[str] = None
    email: Optional[str] = None
    joined: bool = True                                     # False until they sign in (id is then their user id)


def would_cycle(parents: Mapping[str, Optional[str]], child: str, new_parent: Optional[str]) -> bool:
    """Would pointing ``child`` at ``new_parent`` make a reporting loop?"""
    seen: set[str] = set()
    node = new_parent
    while node is not None and node not in seen:
        if node == child:
            return True
        seen.add(node)
        node = parents.get(node)
    return False


class OrgSnapshot:
    def __init__(self, departments: Iterable[Department] = (), positions: Iterable[Position] = (),
                 dotted: Iterable[DottedLine] = (), ownerships: Iterable[Ownership] = (),
                 people: Optional[Mapping[str, Person]] = None, project_owners: Optional[Mapping[str, str]] = None,
                 admins: Iterable[str] = (), operations: Iterable[str] = ()) -> None:
        self.departments = list(departments)
        self.positions = list(positions)
        self.dotted = list(dotted)
        self.ownerships = list(ownerships)
        self.people = dict(people or {})
        self.project_owners = dict(project_owners or {})
        self.admins = frozenset(admins)
        self.operations = frozenset(operations)
        self.by_id = {p.id: p for p in self.positions}
        self._seat = {p.person_id: p for p in self.positions if p.person_id}
        self._children: dict[str, list[Position]] = {}
        for p in self.positions:
            if p.reports_to_position_id:
                self._children.setdefault(p.reports_to_position_id, []).append(p)

    # ---- the contract ------------------------------------------------------------------------------------------------

    def position_of(self, user_id: str) -> Optional[Position]:
        return self._seat.get(str(user_id))

    def sees_all(self, viewer_user_id: str) -> bool:
        v = str(viewer_user_id)
        return v in self.admins or v in self.operations

    def can_see(self, viewer_user_id: str, person_user_id: str) -> bool:
        v, p = str(viewer_user_id), str(person_user_id)
        return v == p or self.sees_all(v) or p in self.subtree(v)

    def subtree(self, user_id: str, direct_only: bool = False) -> list[str]:
        start = self.position_of(user_id)
        if start is None:
            return []
        out: list[str] = []
        seen, queue = {start.id}, [start.id]
        for node in queue:                                  # the queue grows while we walk it: breadth first
            for child in self._children.get(node, ()):
                if child.id in seen:
                    continue
                seen.add(child.id)
                if child.person_id:
                    out.append(child.person_id)
                    if direct_only:
                        continue
                queue.append(child.id)
        return out

    def manager_of(self, user_id: str) -> Optional[str]:
        pos = self.position_of(user_id)
        seen = {pos.id} if pos else set()
        while pos and pos.reports_to_position_id and pos.reports_to_position_id not in seen:
            seen.add(pos.reports_to_position_id)
            pos = self.by_id.get(pos.reports_to_position_id)
            if pos and pos.person_id:
                return pos.person_id
        return None

    def owned_by(self, user_id: str) -> list[Ownership]:
        pos = self.position_of(user_id)
        return [o for o in self.ownerships if pos and o.position_id == pos.id]

    def owners_of(self, kind: str, target_id: str) -> list[str]:
        t = str(target_id)
        if kind == "project":                               # projects have their own owner (brief 124)
            return [self.project_owners[t]] if t in self.project_owners else []
        out = []
        for o in self.ownerships:
            if o.kind == kind and o.target_id == t:
                pos = self.by_id.get(o.position_id)
                if pos and pos.person_id and pos.person_id not in out:
                    out.append(pos.person_id)
        return out

    def department_of(self, user_id: str) -> Optional[Department]:
        pos = self.position_of(user_id)
        return next((d for d in self.departments if pos and d.id == pos.department_id), None)

    # ---- beyond the contract -----------------------------------------------------------------------------------------

    def slices(self, viewer_user_id: str, person_user_id: str) -> list[tuple[str, str]]:
        """The dotted-line work of ``person`` that ``viewer`` owns: only these lines, areas or projects."""
        pos, v = self.position_of(person_user_id), str(viewer_user_id)
        if pos is None:
            return []
        return [(d.target_kind, d.target_id) for d in self.dotted
                if d.position_id == pos.id and v in self.owners_of(d.target_kind, d.target_id)]

    def with_parent(self, position_id: str, parent_id: Optional[str]) -> "OrgSnapshot":
        """The chart after a move; the whole subtree comes along. Loops are refused."""
        if position_id not in self.by_id or (parent_id is not None and parent_id not in self.by_id):
            raise StoreNotFound("position not found")
        if would_cycle({p.id: p.reports_to_position_id for p in self.positions}, position_id, parent_id):
            raise StoreInvalidInput("That would make a reporting loop", details={"field": "reports_to_position_id"})
        moved = [replace(p, reports_to_position_id=parent_id) if p.id == position_id else p for p in self.positions]
        return OrgSnapshot(self.departments, moved, self.dotted, self.ownerships, self.people, self.project_owners,
                           self.admins, self.operations)


# ---- database: reads -------------------------------------------------------------------------------------------------

def department_id(tenant_id: UUID, key: str) -> str:
    """The id of a tenant's company-level department: fixed, so the eight exist before anyone writes them."""
    return str(uuid5(tenant_id, f"org-department:{key}"))


def _s(v: Any) -> Optional[str]:
    return None if v is None else str(v)


def departments(s: TenantSession) -> list[Department]:
    stored = [Department(str(r.id), r.key, r.name, r.scope, _s(r.plant_id), r.hidden) for r in rows(
        s, "select id, key, name, scope, plant_id, hidden from org_department where tenant_id = :t", t=s.tenant_id)]
    company = {d.key: d for d in stored if d.scope == "company"}
    base = [company.get(k) or Department(department_id(s.tenant_id, k), k, n, "company", None, False)
            for k, n in DEPARTMENTS]
    return base + sorted((d for d in stored if d.scope == "plant"), key=lambda d: (DEPARTMENT_KEYS.index(d.key), d.id))


def load(s: TenantSession) -> OrgSnapshot:
    t = s.tenant_id
    positions = [Position(str(r.id), _s(r.person_id), r.title, _s(r.department_id), _s(r.plant_id), r.level,
                          _s(r.reports_to_position_id)) for r in rows(
        s, "select * from org_position where tenant_id = :t order by created_at, id limit :n", t=t, n=MAX_POSITIONS)]
    people = {str(r.id): Person(str(r.id), r.name, r.email, r.joined) for r in rows(
        s, "select p.id, coalesce(p.name, (select m.user_name from team_member m where m.tenant_id = p.tenant_id "
           "and m.user_id = p.id limit 1)) as name, p.email, p.joined from org_person p where p.tenant_id = :t", t=t)}
    return OrgSnapshot(
        departments(s), positions,
        [DottedLine(str(r.position_id), r.target_kind, r.target_id) for r in rows(
            s, "select position_id, target_kind, target_id from org_dotted_line where tenant_id = :t "
               "order by target_kind, target_id", t=t)],
        [Ownership(str(r.position_id), r.kind, r.target_id) for r in rows(
            s, "select position_id, kind, target_id from org_ownership where tenant_id = :t order by kind, target_id", t=t)],
        people,
        {str(r.id): str(r.owner_id) for r in rows(
            s, "select id, owner_id from project where tenant_id = :t and owner_id is not null", t=t)},
        [str(r.user_id) for r in rows(
            s, "select user_id from tenant_member where tenant_id = :t and role in ('owner', 'admin')", t=t)],
        [str(r.user_id) for r in rows(s, "select user_id from operations_member where tenant_id = :t", t=t)],
    )


def directory(s: TenantSession) -> dict[str, list[dict[str, Any]]]:
    """Names for the places, projects, teams and members the chart points at."""
    t = s.tenant_id

    def q(sql: str) -> list[dict[str, Any]]:
        return [{k: (str(v) if isinstance(v, UUID) else v) for k, v in r._mapping.items()}
                for r in rows(s, sql, t=t, n=MAX_POSITIONS)]

    return {
        "plants": q("select id, name from plant where tenant_id = :t order by name, id limit :n"),
        "lines": q("select id, name, plant_id from line where tenant_id = :t order by name, id limit :n"),
        "machines": q("select id, name, line_id from machine where tenant_id = :t order by name, id limit :n"),
        "projects": q("select id, title as name from project where tenant_id = :t order by title, id limit :n"),
        "teams": q("select id, name, plant_id from team where tenant_id = :t order by name, id limit :n"),
        "members": q("select m.user_id as id, coalesce(p.name, (select tm.user_name from team_member tm where "
                     "tm.tenant_id = m.tenant_id and tm.user_id = m.user_id limit 1)) as name from tenant_member m "
                     "left join org_person p on p.tenant_id = m.tenant_id and p.id = m.user_id "
                     "where m.tenant_id = :t order by m.user_id limit :n"),
    }


class Org:
    """The contract's functions over the database, with the same signatures as ``FakeOrg``. Loads once, on first use."""

    def __init__(self, s: TenantSession) -> None:
        self._session = s

    @cached_property
    def snapshot(self) -> OrgSnapshot:
        return load(self._session)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name == "snapshot":
            raise AttributeError(name)
        return getattr(self.snapshot, name)


def can_see(s: TenantSession, viewer_user_id: str, person_user_id: str) -> bool:
    return load(s).can_see(viewer_user_id, person_user_id)


def subtree(s: TenantSession, user_id: str, direct_only: bool = False) -> list[str]:
    return load(s).subtree(user_id, direct_only)


def owned_by(s: TenantSession, user_id: str) -> list[Ownership]:
    return load(s).owned_by(user_id)


def owners_of(s: TenantSession, kind: str, target_id: str) -> list[str]:
    return load(s).owners_of(kind, target_id)


def department_of(s: TenantSession, user_id: str) -> Optional[Department]:
    return load(s).department_of(user_id)


def manager_of(s: TenantSession, user_id: str) -> Optional[str]:
    return load(s).manager_of(user_id)


def history(s: TenantSession, user_id: UUID | str, limit: int = 100) -> list[dict[str, Any]]:
    """Every position this person has held, newest first. The caller checks ``can_see``."""
    out = []
    for r in rows(s, "select * from org_position_history where tenant_id = :t and person_id = :p "
                     "order by started_at desc, id desc limit :n", t=s.tenant_id, p=UUID(str(user_id)), n=limit):
        out.append({"title": r.title, "level": r.level, "department_id": _s(r.department_id), "plant_id": _s(r.plant_id),
                    "manager_user_id": _s(r.manager_person_id), "started_at": r.started_at, "ended_at": r.ended_at})
    return out


# ---- database: writes (tenant owners and admins) ---------------------------------------------------------------------

def _begin(s: TenantSession) -> None:
    require_admin(s, "change the org chart")
    # One writer per tenant at a time, so two moves cannot close a loop between them.
    one_or_none(s, "select pg_advisory_xact_lock(hashtext(:k))", k=f"org:{s.tenant_id}")
    for key, name in DEPARTMENTS:
        execute(s, "insert into org_department (id, tenant_id, key, name, scope) values (:i, :t, :k, :n, 'company') "
                   "on conflict do nothing", i=department_id(s.tenant_id, key), t=s.tenant_id, k=key, n=name)


def _sync_history(s: TenantSession) -> None:
    """Close and open history rows so that each person's open row says where they sit now."""
    o = load(s)
    now = {p.person_id: (p.id, p.title, p.department_id, p.plant_id, p.level, o.manager_of(p.person_id))
           for p in o.positions if p.person_id}
    was = {str(r.person_id): (str(r.id), (_s(r.position_id), r.title, _s(r.department_id), _s(r.plant_id), r.level,
                                          _s(r.manager_person_id)))
           for r in rows(s, "select * from org_position_history where tenant_id = :t and ended_at is null", t=s.tenant_id)}
    for person, (row_id, state) in was.items():
        if now.get(person) != state:
            execute(s, "update org_position_history set ended_at = clock_timestamp() where id = :i", i=row_id)
    for person, state in now.items():
        if person not in was or was[person][1] != state:
            execute(s, "insert into org_position_history (id, tenant_id, person_id, position_id, title, department_id, "
                       "plant_id, level, manager_person_id, started_at) values (:i, :t, :p, :pos, :ti, :d, :pl, :l, :m, "
                       "clock_timestamp())", i=uuid7(), t=s.tenant_id, p=person, pos=state[0], ti=state[1], d=state[2],
                    pl=state[3], l=state[4], m=state[5])


def upsert_person(s: TenantSession, *, user_id: Optional[str] = None, email: Optional[str] = None,
                  name: Optional[str] = None) -> str:
    """Find a person by user id or email, or add them. Returns their id (their user id once they have signed in)."""
    email = (email or "").strip().lower() or None
    name = (name or "").strip() or None
    if not user_id and not email:
        raise StoreInvalidInput("A person needs an account or an email address", details={"field": "email"})
    found = None
    if user_id:
        if one_or_none(s, "select 1 from tenant_member where tenant_id = :t and user_id = :u",
                       t=s.tenant_id, u=UUID(str(user_id))) is None:
            raise StoreNotFound(f"user {user_id} is not a member")
        found = one_or_none(s, "select id from org_person where tenant_id = :t and id = :i", t=s.tenant_id, i=UUID(str(user_id)))
    if found is None and email:
        found = one_or_none(s, "select id from org_person where tenant_id = :t and lower(email) = :e", t=s.tenant_id, e=email)
    if found is not None:
        execute(s, "update org_person set name = coalesce(:n, name), email = coalesce(email, :e) "
                   "where tenant_id = :t and id = :i", n=name, e=email, t=s.tenant_id, i=found.id)
        return str(found.id)
    new_id = UUID(str(user_id)) if user_id else uuid7()
    execute(s, "insert into org_person (tenant_id, id, email, name, joined) values (:t, :i, :e, :n, :j)",
            t=s.tenant_id, i=new_id, e=email, n=name, j=bool(user_id))
    return str(new_id)


def claim(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str, email: str) -> bool:
    """Someone who was added by email has signed in: their chart entry takes their user id (cascades to their seat).

    ``email`` must come from the verified sign-in token, never from the request."""
    t, u, e = UUID(str(tenant_id)), UUID(str(user_id)), (email or "").strip().lower()
    if not e:
        return False
    return execute(s, "update org_person set id = :u, joined = true where tenant_id = :t and lower(email) = :e "
                      "and not joined and exists (select 1 from tenant_member m where m.tenant_id = :t and m.user_id = :u) "
                      "and not exists (select 1 from org_person o where o.tenant_id = :t and o.id = :u)",
                   t=t, u=u, e=e) > 0


def _check_department(s: TenantSession, dept: Optional[str]) -> Optional[str]:
    if dept is None:
        return None
    if dept in DEPARTMENT_KEYS:
        return department_id(s.tenant_id, dept)
    require_visible(s, "org_department", UUID(str(dept)))
    return str(dept)


def _check_fields(title: str, level: str) -> str:
    title = (title or "").strip()
    if not 1 <= len(title) <= 120:
        raise StoreInvalidInput("A title is 1 to 120 characters", details={"field": "title"})
    if level not in LEVELS:
        raise StoreInvalidInput("Unknown level", details={"field": "level", "allowed": list(LEVELS)})
    return title


def _free_seat(s: TenantSession, person_id: Optional[str], keep: Optional[str] = None) -> None:
    """A person holds one position: any other seat they have becomes vacant (and keeps its reports)."""
    if person_id:
        execute(s, "update org_position set person_id = null, updated_at = now() where tenant_id = :t and person_id = :p "
                   "and id is distinct from :k", t=s.tenant_id, p=person_id, k=keep)


def _insert_position(s: TenantSession, *, person_id: Optional[str], title: str, department: Optional[str],
                     plant_id: Optional[str], level: str, reports_to: Optional[str]) -> str:
    title = _check_fields(title, level)
    if plant_id:
        require_visible(s, "plant", UUID(str(plant_id)))
    if reports_to:
        require_visible(s, "org_position", UUID(str(reports_to)))
    if one_or_none(s, "select count(*) as n from org_position where tenant_id = :t", t=s.tenant_id).n >= MAX_POSITIONS:
        raise StoreInvalidInput(f"At most {MAX_POSITIONS} positions")
    new_id = uuid7()
    _free_seat(s, person_id)
    execute(s, "insert into org_position (id, tenant_id, person_id, title, department_id, plant_id, level, "
               "reports_to_position_id) values (:i, :t, :p, :ti, :d, :pl, :l, :r)", i=new_id, t=s.tenant_id, p=person_id,
            ti=title, d=_check_department(s, department), pl=plant_id, l=level, r=reports_to)
    return str(new_id)


def create_position(s: TenantSession, *, title: str, level: str = "individual", department: Optional[str] = None,
                    plant_id: Optional[str] = None, reports_to_position_id: Optional[str] = None,
                    user_id: Optional[str] = None, email: Optional[str] = None, name: Optional[str] = None) -> str:
    """A new seat, vacant unless a person is named. ``department`` is a department key or id."""
    _begin(s)
    person = upsert_person(s, user_id=user_id, email=email, name=name) if (user_id or email) else None
    pid = _insert_position(s, person_id=person, title=title, department=department, plant_id=plant_id, level=level,
                           reports_to=reports_to_position_id)
    _sync_history(s)
    return pid


def _position(s: TenantSession, position_id: str) -> Any:
    r = one_or_none(s, "select * from org_position where tenant_id = :t and id = :i", t=s.tenant_id, i=UUID(str(position_id)))
    if r is None:
        raise StoreNotFound(f"position {position_id} not found")
    return r


def update_position(s: TenantSession, position_id: str, changes: Mapping[str, Any]) -> None:
    """Change any of title, level, department, plant_id, or the person (user_id/email/name; ``vacate`` empties it)."""
    _begin(s)
    r = _position(s, position_id)
    title = _check_fields(changes.get("title") or r.title, changes.get("level") or r.level)
    dept = _check_department(s, changes["department"]) if "department" in changes else _s(r.department_id)
    plant = changes["plant_id"] if "plant_id" in changes else _s(r.plant_id)
    if plant:
        require_visible(s, "plant", UUID(str(plant)))
    person = _s(r.person_id)
    if changes.get("vacate"):
        person = None
    elif changes.get("user_id") or changes.get("email"):
        person = upsert_person(s, user_id=changes.get("user_id"), email=changes.get("email"), name=changes.get("name"))
        _free_seat(s, person, keep=str(r.id))
    execute(s, "update org_position set title = :ti, level = :l, department_id = :d, plant_id = :pl, person_id = :p, "
               "updated_at = now() where id = :i", ti=title, l=changes.get("level") or r.level, d=dept, pl=plant,
            p=person, i=r.id)
    _sync_history(s)


def move(s: TenantSession, position_id: str, reports_to_position_id: Optional[str]) -> None:
    _begin(s)
    load(s).with_parent(str(position_id), _s(reports_to_position_id))         # raises on a loop or an unknown seat
    execute(s, "update org_position set reports_to_position_id = :r, updated_at = now() where tenant_id = :t and id = :i",
            r=reports_to_position_id, t=s.tenant_id, i=UUID(str(position_id)))
    _sync_history(s)


def delete_position(s: TenantSession, position_id: str) -> None:
    """Remove a seat. Its reports move up to its manager; the person's history stays."""
    _begin(s)
    r = _position(s, position_id)
    execute(s, "update org_position set reports_to_position_id = :up where tenant_id = :t and reports_to_position_id = :i",
            up=r.reports_to_position_id, t=s.tenant_id, i=r.id)
    execute(s, "delete from org_position where id = :i", i=r.id)
    _sync_history(s)


def _target(s: TenantSession, kind: str, target_id: str, allowed: Sequence[str]) -> str:
    target = str(target_id or "").strip()
    if kind not in allowed or not 1 <= len(target) <= 120:
        raise StoreInvalidInput("Unknown kind or empty target", details={"field": "kind", "allowed": list(allowed)})
    if kind in ("line", "machine", "project", "team"):
        try:
            tid = UUID(target)
        except ValueError:
            raise StoreNotFound(f"{kind} {target} not found") from None
        require_visible(s, kind, tid)
        return str(tid)
    if kind == "department":
        return _check_department(s, target)
    return target


def _replace_links(s: TenantSession, table: str, column: str, position_id: str,
                   items: Sequence[tuple[str, str]], allowed: Sequence[str]) -> None:
    if len(items) > MAX_LINKS:
        raise StoreInvalidInput(f"At most {MAX_LINKS} per position")
    clean = list(dict.fromkeys((k, _target(s, k, t, allowed)) for k, t in items))
    execute(s, f"delete from {table} where position_id = :p", p=position_id)      # table/column: constants below
    for kind, target in clean:
        execute(s, f"insert into {table} (position_id, tenant_id, {column}, target_id) values (:p, :t, :k, :i)",
                p=position_id, t=s.tenant_id, k=kind, i=target)


def set_dotted(s: TenantSession, position_id: str, items: Sequence[tuple[str, str]]) -> None:
    _begin(s)
    _replace_links(s, "org_dotted_line", "target_kind", str(_position(s, position_id).id), items, DOTTED_KINDS)


def set_ownership(s: TenantSession, position_id: str, items: Sequence[tuple[str, str]]) -> None:
    _begin(s)
    _replace_links(s, "org_ownership", "kind", str(_position(s, position_id).id), items, OWNERSHIP_KINDS)


def set_department(s: TenantSession, key: str, *, name: Optional[str] = None, hidden: Optional[bool] = None,
                   plant_id: Optional[str] = None) -> Department:
    """Rename or hide one of the eight. With ``plant_id`` it is that plant's own version of the department."""
    _begin(s)
    if key not in DEPARTMENT_KEYS:
        raise StoreNotFound(f"department {key} not found")
    if name is not None and not 1 <= len(name.strip()) <= 80:
        raise StoreInvalidInput("A department name is 1 to 80 characters", details={"field": "name"})
    if plant_id:
        require_visible(s, "plant", UUID(str(plant_id)))
        execute(s, "insert into org_department (id, tenant_id, key, name, scope, plant_id) values (:i, :t, :k, :n, "
                   "'plant', :p) on conflict do nothing", i=uuid7(), t=s.tenant_id, k=key, n=dict(DEPARTMENTS)[key],
                p=plant_id)
    execute(s, "update org_department set name = coalesce(:n, name), hidden = coalesce(:h, hidden) "
               "where tenant_id = :t and key = :k and plant_id is not distinct from cast(:p as uuid)",
            n=name.strip() if name else None, h=hidden, t=s.tenant_id, k=key, p=plant_id)
    return next(d for d in departments(s) if d.key == key and d.plant_id == _s(plant_id))


def apply_import(s: TenantSession, items: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Write a validated CSV: each item has email, title, department (key), plant_id, manager_email, level, name and
    dotted ([(kind, target_id)] or None to leave them). One transaction: all or nothing."""
    _begin(s)
    seat: dict[str, str] = {}                               # email -> position id
    for r in rows(s, "select p.id, lower(n.email) as email from org_position p join org_person n on n.tenant_id = "
                     "p.tenant_id and n.id = p.person_id where p.tenant_id = :t and n.email is not null", t=s.tenant_id):
        seat[r.email] = str(r.id)
    reporting = {i["manager_email"] for i in items if i.get("manager_email")}
    created = updated = 0
    for item in items:
        email = item["email"]
        person = upsert_person(s, email=email, name=item.get("name"))
        existing = one_or_none(s, "select * from org_position where tenant_id = :t and person_id = :p", t=s.tenant_id, p=person)
        level = item.get("level") or (existing.level if existing else None) or (
            ("manager" if item.get("manager_email") else "director") if email in reporting else "individual")
        if existing is None:
            seat[email] = _insert_position(s, person_id=person, title=item["title"], department=item.get("department"),
                                           plant_id=item.get("plant_id"), level=level, reports_to=None)
            created += 1
        else:
            seat[email] = str(existing.id)
            dept = _check_department(s, item["department"]) if item.get("department") else _s(existing.department_id)
            execute(s, "update org_position set title = :ti, level = :l, department_id = :d, plant_id = :pl, "
                       "updated_at = now() where id = :i", ti=_check_fields(item["title"], level), l=level, d=dept,
                    pl=item.get("plant_id"), i=existing.id)
            updated += 1
    for item in items:
        manager = item.get("manager_email")
        if manager and manager not in seat:
            raise StoreInvalidInput(f"Manager {manager} has no position", details={"field": "manager_email"})
        execute(s, "update org_position set reports_to_position_id = :r, updated_at = now() where id = :i",
                r=seat[manager] if manager else None, i=seat[item["email"]])
        if item.get("dotted") is not None:
            _replace_links(s, "org_dotted_line", "target_kind", seat[item["email"]], item["dotted"], DOTTED_KINDS)
    if one_or_none(s, "with recursive up(start, node) as (select id, reports_to_position_id from org_position where "
                      "tenant_id = :t union select up.start, p.reports_to_position_id from up join org_position p on "
                      "p.id = up.node) select 1 from up where start = node limit 1", t=s.tenant_id):
        raise StoreInvalidInput("That would make a reporting loop", details={"field": "manager_email"})
    _sync_history(s)
    return {"created": created, "updated": updated}


__all__ = ["DEPARTMENTS", "DEPARTMENT_KEYS", "DOTTED_KINDS", "Department", "DottedLine", "LEVELS", "OWNERSHIP_KINDS",
           "Org", "OrgSnapshot", "Ownership", "Person", "Position", "apply_import", "can_see", "claim",
           "create_position", "delete_position", "department_id", "directory", "department_of", "departments", "history", "load",
           "manager_of", "move", "owned_by", "owners_of", "set_department", "set_dotted", "set_ownership", "subtree",
           "update_position", "upsert_person", "would_cycle"]
