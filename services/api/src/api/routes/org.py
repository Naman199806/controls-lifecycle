"""The org chart (brief 223). Visibility is decided here, on the server (store.org.OrgSnapshot).

GET    /org                                    the positions YOU may see, dotted-line work you own, departments, pickers
GET    /org/people/{user_id}                   someone in your subtree; for a dotted-line owner, that slice only; else 404
GET    /org/people/{user_id}/history           positions they have held (subtree only, else 404)
GET    /org/health                             owners, admins and operations: the gaps
POST   /org/positions                          admin: a new seat (vacant or with a person)
PATCH  /org/positions/{position_id}            admin: title, level, department, plant, person
POST   /org/positions/{position_id}/move       admin: who it reports to (the subtree moves too; loops are refused)
DELETE /org/positions/{position_id}            admin: remove a seat; its reports move up
PUT    /org/positions/{position_id}/dotted-lines   admin: lines, areas and projects outside the chain
PUT    /org/positions/{position_id}/ownership      admin: the places and things this seat owns
PUT    /org/departments/{key}                  admin: rename or hide one of the eight
POST   /org/import/preview                     admin: check a CSV, write nothing
POST   /org/import/apply                       admin: write a CSV with no errors, all or nothing

Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from rules import org as rules_org
from store import audit, org as store_org
from store.errors import StoreInvalidInput

from ..core.permissions import require_permission
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["org"])
MAX_CSV_CHARS = 1_000_000


# ---- schemas ----------------------------------------------------------------------------------------------------

Level = Literal["director", "manager", "lead", "individual"]


class OrgPositionIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    level: Level = "individual"
    department: Optional[str] = Field(default=None, max_length=40, description="department key or id")
    plant_id: Optional[UUID] = None
    reports_to_position_id: Optional[UUID] = None
    user_id: Optional[UUID] = None
    email: Optional[str] = Field(default=None, max_length=320)
    name: Optional[str] = Field(default=None, max_length=120)


class OrgPositionPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=120)
    level: Optional[Level] = None
    department: Optional[str] = Field(default=None, max_length=40)
    plant_id: Optional[UUID] = None
    user_id: Optional[UUID] = None
    email: Optional[str] = Field(default=None, max_length=320)
    name: Optional[str] = Field(default=None, max_length=120)
    vacate: bool = False


class OrgMoveIn(BaseModel):
    reports_to_position_id: Optional[UUID] = None


class OrgDottedIn(BaseModel):
    target_kind: Literal["line", "project", "area"]
    target_id: str = Field(min_length=1, max_length=120)


class OrgDottedList(BaseModel):
    items: list[OrgDottedIn] = Field(max_length=store_org.MAX_LINKS)


class OrgOwnedIn(BaseModel):
    kind: Literal["line", "machine", "area", "process", "launch", "department", "team"]
    target_id: str = Field(min_length=1, max_length=120)


class OrgOwnedList(BaseModel):
    items: list[OrgOwnedIn] = Field(max_length=store_org.MAX_LINKS)


class OrgDepartmentIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    hidden: Optional[bool] = None
    plant_id: Optional[UUID] = None


class OrgCsvIn(BaseModel):
    csv: str = Field(min_length=1, max_length=MAX_CSV_CHARS)


# ---- helpers ----------------------------------------------------------------------------------------------------

@contextmanager
def _open(principal: Any) -> Iterator[tuple[Any, Any]]:
    """A tenant session and the chart. First links a chart entry added by email to the person who just signed in."""
    if principal.email and principal.user_id:
        from store import service_session
        with service_session(get_engine()) as ss:
            store_org.claim(ss, principal.tenant_id, principal.user_id, principal.email)
    with tenant_db(principal) as s:
        yield s, store_org.Org(s)


def _labels(d: dict[str, list[dict[str, Any]]], org: Any) -> dict[str, str]:
    out = {x["id"]: x["name"] for k in ("plants", "lines", "machines", "projects", "teams") for x in d[k]}
    out.update({x.id: x.name for x in org.departments})
    return out


def _person(org: Any, user_id: Optional[str]) -> dict[str, Any]:
    p = org.people.get(user_id) if user_id else None
    return {"user_id": user_id, "name": (p.name or p.email) if p else None, "email": p.email if p else None,
            "joined": p.joined if p else None}


def _dotted(org: Any, position_id: str, labels: dict[str, str]) -> list[dict[str, str]]:
    return [{"kind": d.target_kind, "target_id": d.target_id, "label": labels.get(d.target_id, d.target_id)}
            for d in org.dotted if d.position_id == position_id]


def _position(org: Any, p: Any, labels: dict[str, str]) -> dict[str, Any]:
    person = _person(org, p.person_id)
    manager = org.manager_of(p.person_id) if p.person_id else None
    return {"id": p.id, **person, "title": p.title, "department_id": p.department_id, "plant_id": p.plant_id,
            "level": p.level, "reports_to_position_id": p.reports_to_position_id,
            "manager_name": _person(org, manager)["name"] if manager else None,
            "dotted_lines": _dotted(org, p.id, labels),
            "owns": [{"kind": o.kind, "target_id": o.target_id, "label": labels.get(o.target_id, o.target_id)}
                     for o in org.ownerships if o.position_id == p.id]}


def _visible(org: Any, viewer: str) -> list[Any]:
    if org.sees_all(viewer):
        return org.positions
    root = org.position_of(viewer)
    if root is None:
        return []
    below, queue = {root.id}, [root.id]
    for node in queue:                                      # the whole solid-line subtree, vacant seats included
        for p in org.positions:
            if p.reports_to_position_id == node and p.id not in below:
                below.add(p.id)
                queue.append(p.id)
    return [p for p in org.positions if p.id in below]


def _slice_view(org: Any, viewer: str, user_id: str, labels: dict[str, str]) -> Optional[dict[str, Any]]:
    """What a dotted-line owner gets: who, their title, and only the work on what the viewer owns."""
    mine = org.slices(viewer, user_id)
    if not mine:
        return None
    pos = org.position_of(user_id)
    return {"scope": "slice", "user_id": user_id, "name": _person(org, user_id)["name"], "title": pos.title,
            "dotted_lines": [{"kind": k, "target_id": t, "label": labels.get(t, t)} for k, t in mine]}


def _audit(s: Any, action: str, target_id: Optional[str] = None, **detail: Any) -> None:
    audit.record(s, action, source="app", target_table="org_position", target_id=target_id, detail=detail)


def _write(principal: Any, action: str, fn: Any, target_id: Optional[str] = None) -> Any:
    with tenant_db(principal) as s:
        out = fn(s)
        _audit(s, action, target_id or (out if isinstance(out, str) else None))
    return out


admin = require_permission("permissions.edit")            # owners and admins only; nobody can be given it


# ---- reads ------------------------------------------------------------------------------------------------------

@router.get("/org")
def get_org(principal=Depends(require("plant:read"))) -> dict[str, Any]:
    me = str(principal.user_id)
    with _open(principal) as (s, org):
        d = store_org.directory(s)
        labels = _labels(d, org)
        visible = _visible(org, me)
        shown = {p.id for p in visible}
        positions = []
        for p in visible:
            out = _position(org, p, labels)
            if out["reports_to_position_id"] not in shown:
                out["reports_to_position_id"] = None
            positions.append(out)
        seen = {p.person_id for p in visible if p.person_id}
        work = [v for u in (p.person_id for p in org.positions) if u and u not in seen
                for v in [_slice_view(org, me, u, labels)] if v]
        admin_here = me in org.admins
        mine = org.position_of(me)
        return {
            "me": {"user_id": me, "position_id": mine.id if mine else None, "can_edit": admin_here,
                   "sees_all": org.sees_all(me)},
            "departments": [asdict(x) for x in org.departments],
            "positions": positions,
            "dotted_work": work,
            "targets": {k: d[k] for k in ("plants", "lines", "machines", "projects", "teams")}
            | {"members": d["members"] if admin_here else []},
        }


@router.get("/org/people/{user_id}")
def get_person(user_id: str, principal=Depends(require("plant:read"))) -> dict[str, Any]:
    me = str(principal.user_id)
    with _open(principal) as (s, org):
        labels = _labels(store_org.directory(s), org)
        pos = org.position_of(user_id)
        if pos is not None and org.can_see(me, user_id):
            return {"scope": "full", **_position(org, pos, labels)}
        view = _slice_view(org, me, user_id, labels)
        if view is None:
            raise HTTPException(404, "Person not found")
        return view


@router.get("/org/people/{user_id}/history")
def get_history(user_id: str, principal=Depends(require("plant:read"))) -> dict[str, Any]:
    with _open(principal) as (s, org):
        if not org.can_see(str(principal.user_id), user_id):
            raise HTTPException(404, "Person not found")
        items = store_org.history(s, user_id)
        for i in items:
            i["manager_name"] = _person(org, i["manager_user_id"])["name"] if i["manager_user_id"] else None
        return {"items": items}


@router.get("/org/health")
def get_health(principal=Depends(require("plant:read"))) -> dict[str, Any]:
    with _open(principal) as (s, org):
        if not org.sees_all(str(principal.user_id)):
            raise HTTPException(403, "Org health is for owners, admins and the operations role")
        d = store_org.directory(s)
        occupied = [p for p in org.positions if p.person_id]
        names = {p.person_id: _person(org, p.person_id)["name"] or "Unnamed" for p in occupied}
        nobody = [{"user_id": p.person_id, "name": names[p.person_id], "title": p.title}
                  for p in occupied if not p.department_id]
        nobody += [{"user_id": m["id"], "name": m["name"] or "A member with no name", "title": None}
                   for m in d["members"] if m["id"] not in names]
        return rules_org.health(
            people_without_department=nobody,
            lines=[(x["id"], x["name"]) for x in d["lines"]],
            machines=[(x["id"], x["name"], x["line_id"]) for x in d["machines"]],
            owned=[(o.kind, o.target_id) for o in org.ownerships
                   if org.by_id.get(o.position_id) and org.by_id[o.position_id].person_id],
            direct_reports={u: len(org.subtree(u, direct_only=True)) for u in names}, names=names,
            vacant=[{"position_id": p.id, "title": p.title} for p in org.positions if not p.person_id])


# ---- writes -----------------------------------------------------------------------------------------------------

def _fields(body: BaseModel, **dump: Any) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, UUID) else v) for k, v in body.model_dump(**dump).items()}


@router.post("/org/positions", status_code=201)
def post_position(body: OrgPositionIn, principal=Depends(admin)) -> dict[str, str]:
    return {"id": _write(principal, "org.position_created", lambda s: store_org.create_position(s, **_fields(body)))}


@router.patch("/org/positions/{position_id}", status_code=204)
def patch_position(position_id: UUID, body: OrgPositionPatch, principal=Depends(admin)) -> None:
    changes = _fields(body, exclude_unset=True)
    _write(principal, "org.position_changed", lambda s: store_org.update_position(s, str(position_id), changes),
           str(position_id))


@router.post("/org/positions/{position_id}/move", status_code=204)
def post_move(position_id: str, body: OrgMoveIn, principal=Depends(admin)) -> None:
    to = str(body.reports_to_position_id) if body.reports_to_position_id else None
    _write(principal, "org.position_moved", lambda s: store_org.move(s, position_id, to), position_id)


@router.delete("/org/positions/{position_id}", status_code=204)
def delete_position(position_id: str, principal=Depends(admin)) -> None:
    _write(principal, "org.position_removed", lambda s: store_org.delete_position(s, position_id), position_id)


@router.put("/org/positions/{position_id}/dotted-lines", status_code=204)
def put_dotted(position_id: str, body: OrgDottedList, principal=Depends(admin)) -> None:
    items = [(i.target_kind, i.target_id) for i in body.items]
    _write(principal, "org.dotted_lines_changed", lambda s: store_org.set_dotted(s, position_id, items), position_id)


@router.put("/org/positions/{position_id}/ownership", status_code=204)
def put_ownership(position_id: str, body: OrgOwnedList, principal=Depends(admin)) -> None:
    items = [(i.kind, i.target_id) for i in body.items]
    _write(principal, "org.ownership_changed", lambda s: store_org.set_ownership(s, position_id, items), position_id)


@router.put("/org/departments/{key}")
def put_department(key: str, body: OrgDepartmentIn, principal=Depends(admin)) -> dict[str, Any]:
    with tenant_db(principal) as s:
        dept = store_org.set_department(s, key, name=body.name, hidden=body.hidden,
                                        plant_id=str(body.plant_id) if body.plant_id else None)
        _audit(s, "org.department_changed", dept.id, key=key)
    return asdict(dept)


# ---- CSV import -------------------------------------------------------------------------------------------------

def _preview(s: Any, org: Any, text: str) -> tuple[rules_org.Preview, dict[str, list[dict[str, Any]]]]:
    d = store_org.directory(s)
    plants = {x["id"]: x["name"] for x in d["plants"]}
    email = {u: p.email.lower() for u, p in org.people.items() if p.email}
    managers = {}
    for p in org.positions:
        if p.person_id in email:
            boss = org.manager_of(p.person_id)
            managers[email[p.person_id]] = email.get(boss) if boss else None
    names = [(x.key, x.name) for x in org.departments if x.scope == "company"]
    ctx = rules_org.ImportContext(
        departments=names + [(k, n) for k, n in store_org.DEPARTMENTS], plants=list(plants.values()),
        lines={x["name"]: plants.get(x["plant_id"], "") for x in d["lines"]},
        projects=[x["name"] for x in d["projects"]], managers=managers)
    return rules_org.validate_csv(text, ctx), d


def _preview_out(p: rules_org.Preview) -> dict[str, Any]:
    return {"ok": p.ok, "error_count": p.error_count, "file_errors": p.file_errors,
            "rows": [{**asdict(r), "dotted": [{"kind": k, "label": t} for k, t in r.dotted or []]} for r in p.rows]}


def _resolve(rows: list[rules_org.Row], d: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Names to ids. A line name used in two plants means the one in the person's own plant."""
    plants = {x["name"]: x["id"] for x in d["plants"]}
    projects = {x["name"]: x["id"] for x in d["projects"]}
    out = []
    for r in rows:
        plant = plants.get(r.plant) if r.plant else None
        dotted = None
        if r.dotted is not None:
            dotted = []
            for kind, name in r.dotted:
                if kind == "line":
                    same = sorted((x for x in d["lines"] if x["name"] == name), key=lambda x: x["plant_id"] != plant)
                    dotted.append((kind, same[0]["id"]))
                else:
                    dotted.append((kind, projects[name] if kind == "project" else name))
        out.append({"email": r.email, "title": r.title, "department": r.department, "plant_id": plant,
                    "manager_email": r.manager_email, "level": r.level, "name": r.name, "dotted": dotted})
    return out


@router.post("/org/import/preview")
def post_preview(body: OrgCsvIn, principal=Depends(admin)) -> dict[str, Any]:
    with _open(principal) as (s, org):
        return _preview_out(_preview(s, org, body.csv)[0])


@router.post("/org/import/apply")
def post_apply(body: OrgCsvIn, principal=Depends(admin)) -> dict[str, int]:
    with _open(principal) as (s, org):
        preview, d = _preview(s, org, body.csv)
        if not preview.ok:
            raise StoreInvalidInput("The file has errors. Preview it, fix them and try again.",
                                    details={"field": "csv", "error_count": preview.error_count})
        done = store_org.apply_import(s, _resolve(preview.rows, d))
        _audit(s, "org.imported", **done)
    return done
