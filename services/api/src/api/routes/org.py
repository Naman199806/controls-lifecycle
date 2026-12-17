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
GET    /org/positions/{position_id}/move-preview?to=   admin: who would move, from whom to whom, the new chain (247)
POST   /org/positions/{position_id}/move/undo          admin: put the last move back, within 10 minutes (247)
POST   /org/positions/{position_id}/dotted-lines/add   admin: one dotted line to a person, line, area or project (247)
POST   /org/positions/{position_id}/dotted-lines/remove  admin: take one dotted line away (247)
PUT    /org/positions/{position_id}/ownership      admin: the places and things this seat owns
PUT    /org/departments/{key}                  admin: rename or hide one of the eight
POST   /org/import/preview                     admin: check a CSV, write nothing
POST   /org/import/apply                       admin: write a CSV with no errors, all or nothing

Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from rules import org as rules_org
from store import audit, org as store_org
from store.errors import StoreInvalidInput, StoreNotFound

from ..core.permissions import require_permission
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["org"])
POSITION_PREFIX = "position:"           # a dotted line to a person or branch is an "area" link to position:<id> (247)
UNDO_WINDOW = timedelta(minutes=10)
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


def dotted_label(org: Any, target_id: str, labels: dict[str, str]) -> str:
    """A dotted line to a person reads as their name (or the vacant seat's title); the rest as the line or project name."""
    if target_id.startswith(POSITION_PREFIX):
        seat = org.by_id.get(target_id[len(POSITION_PREFIX):])
        return (_person(org, seat.person_id)["name"] or seat.title) if seat else "Removed position"
    return labels.get(target_id, target_id)


def _person_lines(org: Any, lines: list[dict[str, str]], shown: set[str]) -> list[dict[str, str]]:
    """Dotted lines to a person are named; one to someone the viewer may not see is left out."""
    out = []
    for l in lines:
        if l["target_id"].startswith(POSITION_PREFIX):
            if l["target_id"][len(POSITION_PREFIX):] not in shown:
                continue
            l = {**l, "label": dotted_label(org, l["target_id"], {})}
        out.append(l)
    return out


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
            out["dotted_lines"] = _person_lines(org, out["dotted_lines"], shown)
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
    with tenant_db(principal) as s:
        seat = store_org.load(s).by_id.get(position_id)
        store_org.move(s, position_id, to)
        _audit(s, "org.position_moved", position_id, to=to, **{"from": seat.reports_to_position_id if seat else None})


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


# ---- drag to move, undo and dotted lines (brief 247) -----------------------------------------------------------------

def _admins_only(org: Any, principal: Any) -> None:
    """The route dependency already refuses non-admins; this refuses them again, first, from the chart itself, so a
    member never reaches the move or link rules (and never learns that a move is, or is not, undoable)."""
    if str(principal.user_id) not in org.admins:
        raise HTTPException(403, "Only a plant admin can do this.")


def _seat_name(org: Any, p: Any) -> str:
    return _person(org, p.person_id)["name"] or f"{p.title} (vacant)"


def move_plan(org: Any, position_id: str, to: Optional[str]) -> dict[str, Any]:
    """What a move would do, without doing it: who moves, from whom to whom, the new chain. 223's loop rule decides ok."""
    me = org.by_id.get(position_id)
    if me is None or (to is not None and to not in org.by_id):
        raise StoreNotFound("position not found")
    moving, queue = [me], [me.id]
    for node in queue:
        for p in org.positions:
            if p.reports_to_position_id == node and p not in moving:
                moving.append(p)
                queue.append(p.id)
    dest = org.by_id.get(to) if to else None
    old = org.by_id.get(me.reports_to_position_id) if me.reports_to_position_id else None
    out: dict[str, Any] = {"ok": True, "reason": None, "sentence": "",
                           "from": _seat_name(org, old) if old else "the top", "to": _seat_name(org, dest) if dest else "the top",
                           "moving": [{"id": p.id, "name": _seat_name(org, p)} for p in moving], "chain": []}
    try:
        org.with_parent(position_id, to)
    except StoreInvalidInput:
        out.update(ok=False, reason="That is their own branch. It would make a reporting loop.")
    if out["ok"] and (me.reports_to_position_id or None) == to:
        out.update(ok=False, reason=f"{_seat_name(org, me)} already reports there.")
    if out["ok"]:
        chain, seat, seen = [], dest, set()
        while seat is not None and seat.id not in seen:
            seen.add(seat.id)
            chain.insert(0, {"id": seat.id, "name": _seat_name(org, seat)})
            seat = org.by_id.get(seat.reports_to_position_id) if seat.reports_to_position_id else None
        n = len(moving) - 1
        who = _seat_name(org, me) + (f" and {n} report{'' if n == 1 else 's'} move" if n else " moves")
        out.update(chain=chain, sentence=f"{who} from {out['from']} to {out['to']}.")
    else:
        out["sentence"] = out["reason"]
    return out


def undo_target(entries: list[Any], position_id: str, current_parent: Optional[str], now: datetime) -> Optional[str]:
    """Where an undo puts the position back: the "from" of its newest audited move, if that move is under ten minutes old,
    was not already undone, and nobody has moved the position since. Entries are newest first."""
    mine = [e for e in entries if e.target_id == position_id and e.action.startswith("org.position_move")]
    last = mine[0] if mine else None
    if last is None or last.action != "org.position_moved":
        raise StoreInvalidInput("There is no recent move to undo", details={"field": "position_id"})
    if now - last.at > UNDO_WINDOW:
        raise StoreInvalidInput("Moves can be undone for 10 minutes", details={"field": "position_id"})
    if (last.detail.get("to") or None) != (current_parent or None):
        raise StoreInvalidInput("This position has moved again since", details={"field": "position_id"})
    return last.detail.get("from") or None


def dotted_after(current: list[tuple[str, str]], add: Optional[tuple[str, str]] = None,
                 remove: Optional[tuple[str, str]] = None) -> list[tuple[str, str]]:
    out = [c for c in current if c != remove]
    if add is not None and add not in out:
        out.append(add)
    return out


def check_dotted_target(org: Any, position_id: str, kind: str, target_id: str) -> None:
    """A dotted line to a person must name another seat in this chart."""
    if kind == "area" and target_id.startswith(POSITION_PREFIX):
        seat = target_id[len(POSITION_PREFIX):]
        if seat == position_id:
            raise StoreInvalidInput("A dotted line to oneself is not a line", details={"field": "target_id"})
        if seat not in org.by_id:
            raise StoreInvalidInput("That position does not exist", details={"field": "target_id"})


@router.get("/org/positions/{position_id}/move-preview")
def get_move_preview(position_id: str, to: Optional[str] = None, principal=Depends(admin)) -> dict[str, Any]:
    with _open(principal) as (_, org):
        _admins_only(org, principal)
        try:
            return move_plan(org, position_id, to or None)
        except StoreNotFound:
            raise HTTPException(404, "That position was not found") from None


@router.post("/org/positions/{position_id}/move/undo", status_code=204)
def post_undo_move(position_id: str, principal=Depends(admin)) -> None:
    now = datetime.now(timezone.utc)
    with tenant_db(principal) as s:
        org = store_org.load(s)
        _admins_only(org, principal)
        seat = org.by_id.get(position_id)
        if seat is None:
            raise HTTPException(404, "That position was not found")
        entries = audit.search(s, audit.AuditFilter(action="org.position_move", q=position_id, since=now - UNDO_WINDOW * 2),
                               limit=20).items
        back = undo_target(entries, position_id, seat.reports_to_position_id, now)
        store_org.move(s, position_id, back)
        _audit(s, "org.position_move_undone", position_id, to=back, **{"from": seat.reports_to_position_id})


def _change_dotted(principal: Any, position_id: str, add: Optional[tuple[str, str]], remove: Optional[tuple[str, str]],
                   action: str) -> None:
    with tenant_db(principal) as s:
        org = store_org.load(s)
        _admins_only(org, principal)
        if position_id not in org.by_id:
            raise HTTPException(404, "That position was not found")
        if add:
            check_dotted_target(org, position_id, *add)
        current = [(d.target_kind, d.target_id) for d in org.dotted if d.position_id == position_id]
        store_org.set_dotted(s, position_id, dotted_after(current, add, remove))
        _audit(s, action, position_id, kind=(add or remove or ("", ""))[0], target=(add or remove or ("", ""))[1])


@router.post("/org/positions/{position_id}/dotted-lines/add", status_code=204)
def post_dotted_add(position_id: str, body: OrgDottedIn, principal=Depends(admin)) -> None:
    _change_dotted(principal, position_id, (body.target_kind, body.target_id), None, "org.dotted_line_added")


@router.post("/org/positions/{position_id}/dotted-lines/remove", status_code=204)
def post_dotted_remove(position_id: str, body: OrgDottedIn, principal=Depends(admin)) -> None:
    _change_dotted(principal, position_id, None, (body.target_kind, body.target_id), "org.dotted_line_removed")
