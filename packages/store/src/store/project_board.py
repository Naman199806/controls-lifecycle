"""Project board repository (brief 201): the work inside an engineering project (brief 124).

A project holds **items** (a ticket from brief 195, or a draft that is not a ticket yet), saved **views** (board, table,
timeline), a **board config** (statuses with optional WIP limits, custom fields, template, scope) and the owner's
**status posts** (on track / at risk / off track). Ticket fields are never copied here: an item that points at a ticket
keeps only its own status inside the project, its dates and its planning numbers. Nothing here computes a KPI or money
result and nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

LAYOUTS = ("board", "table", "timeline")
HEALTH = ("on_track", "at_risk", "off_track")
PRIORITIES = ("urgent", "high", "normal", "low")
FIELD_TYPES = ("text", "number", "select", "date", "cost")
SCOPES = ("line", "plant")
MAX_ITEMS = 500
MAX_VIEWS = 30
MAX_STATUSES = 12
MAX_FIELDS = 20
MAX_BULK = 200

DEFAULT_STATUSES = [
    {"key": "todo", "label": "To do", "wip": None, "done": False},
    {"key": "doing", "label": "Doing", "wip": None, "done": False},
    {"key": "done", "label": "Done", "wip": None, "done": True},
]
UNSET: Any = object()


@dataclass(frozen=True)
class Item:
    id: UUID
    project_id: UUID
    ticket_id: Optional[UUID]
    title: str
    status: str
    owner_name: Optional[str]
    assignee_name: Optional[str]
    team: str
    kind: str
    priority: str
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    start_on: Optional[date]
    due_on: Optional[date]
    milestone_id: Optional[UUID]
    estimate_h: Optional[Decimal]
    cost: Optional[Decimal]
    custom: dict[str, Any]
    position: float
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class View:
    id: UUID
    project_id: UUID
    name: str
    layout: str
    config: dict[str, Any]
    position: int
    created_at: datetime


@dataclass(frozen=True)
class StatusPost:
    id: UUID
    project_id: UUID
    health: str
    note: str
    author_name: str
    created_at: datetime


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _text(name: str, v: Optional[str], lo: int, hi: int) -> str:
    v = (v or "").strip()
    if not lo <= len(v) <= hi:
        raise _bad(name, f"{name} must be {lo} to {hi} characters" if lo else f"{name} must be at most {hi} characters")
    return v


def _num(name: str, v: Any) -> Optional[Decimal]:
    if v is None:
        return None
    d = Decimal(str(v))
    if not d.is_finite() or d < 0 or d >= Decimal("1e10"):
        raise _bad(name, f"{name} must be 0 or more")
    return d


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _project_row(s: TenantSession, project_id: UUID) -> Any:
    r = one_or_none(s, "select id, line_id, goal, board from project where id = :id", id=project_id)
    if r is None:
        raise StoreNotFound(f"project {project_id} not found", details={"table": "project", "id": str(project_id)})
    return r


# ---- board config -------------------------------------------------------------------------------

def check_board(board: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalise a board config: statuses (unique keys, optional WIP limit), fields, template, scope."""
    if not isinstance(board, dict):
        raise _bad("board", "board must be an object")
    out: dict[str, Any] = {}
    statuses = board.get("statuses", DEFAULT_STATUSES)
    if not isinstance(statuses, list) or not 1 <= len(statuses) <= MAX_STATUSES:
        raise _bad("statuses", f"a board needs 1 to {MAX_STATUSES} statuses")
    seen: set[str] = set()
    norm = []
    for st in statuses:
        key = _text("status key", st.get("key") if isinstance(st, dict) else None, 1, 40)
        if key in seen:
            raise _bad("statuses", f"status {key} is listed twice")
        seen.add(key)
        wip = st.get("wip")
        if wip is not None and (not isinstance(wip, int) or isinstance(wip, bool) or not 1 <= wip <= 999):
            raise _bad("wip", "a WIP limit is a whole number from 1 to 999, or empty")
        norm.append({"key": key, "label": _text("status label", st.get("label"), 1, 40), "wip": wip,
                     "done": bool(st.get("done"))})
    if not any(x["done"] for x in norm):
        raise _bad("statuses", "mark at least one status as the finished one")
    out["statuses"] = norm
    fields = board.get("fields", [])
    if not isinstance(fields, list) or len(fields) > MAX_FIELDS:
        raise _bad("fields", f"at most {MAX_FIELDS} custom fields")
    ids: set[str] = set()
    nf = []
    for f in fields:
        fid = _text("field id", f.get("id") if isinstance(f, dict) else None, 1, 40)
        if fid in ids:
            raise _bad("fields", f"field {fid} is listed twice")
        ids.add(fid)
        ftype = f.get("type")
        if ftype not in FIELD_TYPES:
            raise _bad("fields", f"field type must be one of {list(FIELD_TYPES)}")
        opts = [str(o)[:60] for o in f.get("options", [])][:30] if ftype == "select" else []
        if ftype == "select" and not opts:
            raise _bad("fields", "a single-select field needs options")
        nf.append({"id": fid, "name": _text("field name", f.get("name"), 1, 60), "type": ftype, "options": opts})
    out["fields"] = nf
    scope = board.get("scope", "line")
    if scope not in SCOPES:
        raise _bad("scope", f"scope must be one of {list(SCOPES)}")
    out["scope"] = scope
    out["line_ids"] = [str(UUID(str(x))) for x in board.get("line_ids", [])][:50]
    out["template"] = _text("template", board.get("template", "blank"), 1, 40)
    wins = []
    for w in board.get("windows", [])[:20]:
        a, b = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
        if b < a:
            raise _bad("windows", "a shutdown window ends before it starts")
        wins.append({"start": a.isoformat(), "end": b.isoformat(), "label": _text("window label", w.get("label", "Shutdown"), 1, 60)})
    out["windows"] = wins
    return out


def get_board(s: TenantSession, project_id: UUID) -> dict[str, Any]:
    """The stored config; a project that never had one reads as the three default statuses."""
    stored = _json(_project_row(s, project_id).board) or {}
    return check_board({**stored}) if stored else check_board({})


def set_board(s: TenantSession, project_id: UUID, board: dict[str, Any], *, goal: Any = UNSET) -> dict[str, Any]:
    """Replace the config. Items sitting in a status that is gone are refused (move them first)."""
    _project_row(s, project_id)
    norm = check_board(board)
    keys = [x["key"] for x in norm["statuses"]]
    stranded = one_or_none(s, "select count(*) as n from project_item where project_id = :p and not (status = any(:k))",
                           p=project_id, k=keys).n
    if stranded:
        raise _bad("statuses", f"{stranded} item(s) are in a status you removed: move them first", count=stranded)
    execute(s, "update project set board = cast(:b as jsonb), updated_at = now() where id = :id",
            b=json.dumps(norm), id=project_id)
    if goal is not UNSET:
        execute(s, "update project set goal = :g where id = :id", g=_text("goal", goal, 0, 1000), id=project_id)
    return norm


def get_goal(s: TenantSession, project_id: UUID) -> str:
    return _project_row(s, project_id).goal


# ---- items --------------------------------------------------------------------------------------

_ICOLS = ("id, project_id, ticket_id, title, status, owner_name, assignee_name, team, kind, priority, line_id, "
          "machine_id, start_on, due_on, milestone_id, estimate_h, cost, custom, position, created_at, updated_at")


def _item(r: Any) -> Item:
    return Item(id=r.id, project_id=r.project_id, ticket_id=r.ticket_id, title=r.title, status=r.status,
                owner_name=r.owner_name, assignee_name=r.assignee_name, team=r.team, kind=r.kind, priority=r.priority,
                line_id=r.line_id, machine_id=r.machine_id, start_on=r.start_on, due_on=r.due_on,
                milestone_id=r.milestone_id, estimate_h=r.estimate_h, cost=r.cost, custom=_json(r.custom) or {},
                position=r.position, created_at=r.created_at, updated_at=r.updated_at)


def _status_keys(s: TenantSession, project_id: UUID) -> list[str]:
    return [x["key"] for x in get_board(s, project_id)["statuses"]]


def _next_position(s: TenantSession, project_id: UUID, status: str) -> float:
    return float(one_or_none(s, "select coalesce(max(position), 0) + 1 as p from project_item "
                                "where project_id = :p and status = :s", p=project_id, s=status).p)


def _check_milestone(s: TenantSession, project_id: UUID, milestone_id: Optional[UUID]) -> None:
    if milestone_id is not None and one_or_none(
            s, "select 1 from project_milestone where id = :m and project_id = :p", m=milestone_id, p=project_id) is None:
        raise _bad("milestone_id", "the milestone must belong to this project")


def _check_custom(board: dict[str, Any], custom: Any) -> dict[str, Any]:
    if not isinstance(custom, dict):
        raise _bad("custom", "custom must be an object")
    defs = {f["id"]: f for f in board["fields"]}
    out: dict[str, Any] = {}
    for k, v in custom.items():
        f = defs.get(k)
        if f is None:
            raise _bad("custom", f"unknown field {k}")
        if v in (None, ""):
            continue
        if f["type"] in ("number", "cost"):
            out[k] = float(_num(f["name"], v))
        elif f["type"] == "date":
            out[k] = date.fromisoformat(str(v)).isoformat()
        elif f["type"] == "select":
            if v not in f["options"]:
                raise _bad("custom", f"{f['name']} must be one of {f['options']}")
            out[k] = v
        else:
            out[k] = _text(f["name"], str(v), 0, 300)
    return out


def _dates(a: Optional[date], b: Optional[date]) -> None:
    if a is not None and b is not None and b < a:
        raise _bad("due_on", "due date is before the start date")


def get_item(s: TenantSession, item_id: UUID) -> Item:
    r = one_or_none(s, f"select {_ICOLS} from project_item where id = :id", id=item_id)
    if r is None:
        raise StoreNotFound(f"project item {item_id} not found", details={"table": "project_item", "id": str(item_id)})
    return _item(r)


def list_items(s: TenantSession, project_id: UUID) -> list[Item]:
    _project_row(s, project_id)
    return [_item(r) for r in rows(s, f"select {_ICOLS} from project_item where project_id = :p "
                                      f"order by status, position, id limit {MAX_ITEMS}", p=project_id)]


def items_for_ticket(s: TenantSession, ticket_id: UUID) -> list[tuple[UUID, str, str, str]]:
    """(project id, project title, status key, status label) for every project a ticket sits in."""
    out = []
    for r in rows(s, "select i.project_id, p.title, i.status, p.board from project_item i join project p on p.id = i.project_id "
                     "where i.ticket_id = :t order by p.title", t=ticket_id):
        board = _json(r.board) or {}
        label = next((x["label"] for x in board.get("statuses", DEFAULT_STATUSES) if x["key"] == r.status), r.status)
        out.append((r.project_id, r.title, r.status, label))
    return out


def add_item(s: TenantSession, project_id: UUID, *, title: str, status: Optional[str] = None, owner_name: Any = None,
             assignee_name: Any = None, team: str = "", kind: str = "task", priority: str = "normal",
             line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None, start_on: Optional[date] = None,
             due_on: Optional[date] = None, milestone_id: Optional[UUID] = None, estimate_h: Any = None, cost: Any = None,
             custom: Optional[dict[str, Any]] = None, ticket_id: Optional[UUID] = None) -> Item:
    """A draft item (title only) or, with ``ticket_id``, a ticket put on this project."""
    board = get_board(s, project_id)
    keys = [x["key"] for x in board["statuses"]]
    status = status or keys[0]
    if status not in keys:
        raise _bad("status", f"status must be one of {keys}", allowed=keys)
    if priority not in PRIORITIES:
        raise _bad("priority", f"priority must be one of {list(PRIORITIES)}")
    _dates(start_on, due_on)
    _check_milestone(s, project_id, milestone_id)
    if line_id is not None:
        require_visible(s, "line", line_id)
    if machine_id is not None:
        require_visible(s, "machine", machine_id)
    if ticket_id is not None:
        t = one_or_none(s, "select title, owner_name, team, kind, priority, line_id, machine_id, due_on, project_id from ticket "
                           "where id = :t", t=ticket_id)
        if t is None:
            raise StoreNotFound(f"ticket {ticket_id} not found", details={"table": "ticket", "id": str(ticket_id)})
        if one_or_none(s, "select 1 from project_item where project_id = :p and ticket_id = :t", p=project_id, t=ticket_id):
            raise _bad("ticket_id", "that ticket is already on this project")
        title = title or t.title
        owner_name = owner_name if owner_name is not None else t.owner_name
        team, kind, priority = team or t.team, kind if kind != "task" else t.kind, priority if priority != "normal" else t.priority
        line_id, machine_id = line_id or t.line_id, machine_id or t.machine_id
        due_on = due_on or t.due_on
    iid = uuid7()
    execute(s, "insert into project_item (id, tenant_id, project_id, ticket_id, title, status, owner_name, assignee_name, "
               "team, kind, priority, line_id, machine_id, start_on, due_on, milestone_id, estimate_h, cost, custom, "
               "position, created_by) values (:id, :t, :p, :tk, :title, :st, :o, :a, :team, :kind, :pr, :l, :m, :sd, "
               ":dd, :ms, :e, :c, cast(:cu as jsonb), :pos, :u)",
            id=iid, t=s.tenant_id, p=project_id, tk=ticket_id, title=_text("title", title, 1, 200), st=status,
            o=(_text("owner_name", owner_name, 0, 120) or None) if owner_name is not None else None,
            a=(_text("assignee_name", assignee_name, 0, 120) or None) if assignee_name is not None else None,
            team=_text("team", team, 0, 80), kind=_text("kind", kind, 1, 40), pr=priority, l=line_id, m=machine_id,
            sd=start_on, dd=due_on, ms=milestone_id, e=_num("estimate_h", estimate_h), c=_num("cost", cost),
            cu=json.dumps(_check_custom(board, custom or {})), pos=_next_position(s, project_id, status), u=s.user_id)
    if ticket_id is not None:
        execute(s, "update ticket set project_id = :p where id = :t and project_id is null", p=project_id, t=ticket_id)
    return get_item(s, iid)


def add_tickets(s: TenantSession, project_id: UUID, ticket_ids: Sequence[UUID], *, status: Optional[str] = None) -> list[Item]:
    """Bulk add from a ticket filter: tickets already on the project are skipped, not an error."""
    ids = list(dict.fromkeys(ticket_ids))
    if len(ids) > MAX_BULK:
        raise _bad("ticket_ids", f"at most {MAX_BULK} tickets at once")
    have = {r.ticket_id for r in rows(s, "select ticket_id from project_item where project_id = :p and ticket_id is not null", p=project_id)}
    return [add_item(s, project_id, title="", status=status, ticket_id=t) for t in ids if t not in have]


def update_item(s: TenantSession, item_id: UUID, *, title: Any = UNSET, owner_name: Any = UNSET, assignee_name: Any = UNSET,
                team: Any = UNSET, kind: Any = UNSET, priority: Any = UNSET, start_on: Any = UNSET, due_on: Any = UNSET,
                milestone_id: Any = UNSET, estimate_h: Any = UNSET, cost: Any = UNSET, custom: Any = UNSET,
                machine_id: Any = UNSET, line_id: Any = UNSET) -> Item:
    cur = get_item(s, item_id)
    sets: dict[str, Any] = {}
    if title is not UNSET:
        sets["title"] = _text("title", title, 1, 200)
    for name, v, hi in (("owner_name", owner_name, 120), ("assignee_name", assignee_name, 120)):
        if v is not UNSET:
            sets[name] = None if v is None else (_text(name, v, 0, hi) or None)
    if team is not UNSET:
        sets["team"] = _text("team", team, 0, 80)
    if kind is not UNSET:
        sets["kind"] = _text("kind", kind, 1, 40)
    if priority is not UNSET:
        if priority not in PRIORITIES:
            raise _bad("priority", f"priority must be one of {list(PRIORITIES)}")
        sets["priority"] = priority
    sd = cur.start_on if start_on is UNSET else start_on
    dd = cur.due_on if due_on is UNSET else due_on
    _dates(sd, dd)
    if start_on is not UNSET:
        sets["start_on"] = start_on
    if due_on is not UNSET:
        sets["due_on"] = due_on
    if milestone_id is not UNSET:
        _check_milestone(s, cur.project_id, milestone_id)
        sets["milestone_id"] = milestone_id
    for name, v in (("estimate_h", estimate_h), ("cost", cost)):
        if v is not UNSET:
            sets[name] = _num(name, v)
    for name, v, table in (("machine_id", machine_id, "machine"), ("line_id", line_id, "line")):
        if v is not UNSET:
            if v is not None:
                require_visible(s, table, v)
            sets[name] = v
    if custom is not UNSET:
        merged = {**cur.custom, **(custom or {})}
        sets["custom"] = json.dumps(_check_custom(get_board(s, cur.project_id), merged))
    if sets:
        assign = ", ".join(f"{k} = cast(:{k} as jsonb)" if k == "custom" else f"{k} = :{k}" for k in sets)
        execute(s, f"update project_item set {assign}, updated_at = now() where id = :_id", _id=item_id, **sets)
    return get_item(s, item_id)


def move_item(s: TenantSession, item_id: UUID, status: str, *, before_id: Optional[UUID] = None) -> Item:
    """Put an item in a status column, ahead of ``before_id`` (or last). Position is a gap-free float: the midpoint
    between neighbours, so a drag changes one row. WIP limits are shown by the screens, not enforced here."""
    cur = get_item(s, item_id)
    keys = _status_keys(s, cur.project_id)
    if status not in keys:
        raise _bad("status", f"status must be one of {keys}", allowed=keys)
    if before_id is not None and before_id != item_id:
        b = one_or_none(s, "select status, position from project_item where id = :b and project_id = :p",
                        b=before_id, p=cur.project_id)
        if b is None or b.status != status:
            raise _bad("before_id", "the item to go before must be in the same status")
        prev = one_or_none(s, "select max(position) as p from project_item where project_id = :p and status = :s "
                              "and position < :pos and id <> :i", p=cur.project_id, s=status, pos=b.position, i=item_id).p
        pos = (b.position + prev) / 2 if prev is not None else b.position - 1
    else:
        pos = _next_position(s, cur.project_id, status)
    execute(s, "update project_item set status = :s, position = :pos, updated_at = now() where id = :id",
            s=status, pos=pos, id=item_id)
    return get_item(s, item_id)


def delete_item(s: TenantSession, item_id: UUID) -> bool:
    cur = get_item(s, item_id)
    n = execute(s, "delete from project_item where id = :id", id=item_id)
    if cur.ticket_id is not None:
        execute(s, "update ticket set project_id = (select project_id from project_item where ticket_id = :t "
                   "order by created_at limit 1) where id = :t and project_id = :p", t=cur.ticket_id, p=cur.project_id)
    return n > 0


# ---- views --------------------------------------------------------------------------------------

def _check_config(layout: str, config: Any) -> dict[str, Any]:
    if layout not in LAYOUTS:
        raise _bad("layout", f"layout must be one of {list(LAYOUTS)}")
    if not isinstance(config, dict) or len(json.dumps(config)) > 4000:
        raise _bad("config", "config must be an object under 4000 characters")
    return config


def _view(r: Any) -> View:
    return View(id=r.id, project_id=r.project_id, name=r.name, layout=r.layout, config=_json(r.config) or {},
                position=r.position, created_at=r.created_at)


def create_view(s: TenantSession, project_id: UUID, *, name: str, layout: str, config: Optional[dict[str, Any]] = None) -> View:
    _project_row(s, project_id)
    if one_or_none(s, "select count(*) as n from project_view where project_id = :p", p=project_id).n >= MAX_VIEWS:
        raise _bad("name", f"at most {MAX_VIEWS} views per project")
    vid = uuid7()
    pos = one_or_none(s, "select coalesce(max(position), -1) + 1 as p from project_view where project_id = :p", p=project_id).p
    execute(s, "insert into project_view (id, tenant_id, project_id, name, layout, config, position, created_by) "
               "values (:id, :t, :p, :n, :l, cast(:c as jsonb), :pos, :u)",
            id=vid, t=s.tenant_id, p=project_id, n=_text("name", name, 1, 80), l=layout,
            c=json.dumps(_check_config(layout, config or {})), pos=pos, u=s.user_id)
    return get_view(s, vid)


def get_view(s: TenantSession, view_id: UUID) -> View:
    r = one_or_none(s, "select id, project_id, name, layout, config, position, created_at from project_view where id = :id", id=view_id)
    if r is None:
        raise StoreNotFound(f"project view {view_id} not found", details={"table": "project_view", "id": str(view_id)})
    return _view(r)


def list_views(s: TenantSession, project_id: UUID) -> list[View]:
    return [_view(r) for r in rows(s, "select id, project_id, name, layout, config, position, created_at from project_view "
                                      "where project_id = :p order by position, id", p=project_id)]


def update_view(s: TenantSession, view_id: UUID, *, name: Any = UNSET, config: Any = UNSET) -> View:
    cur = get_view(s, view_id)
    if name is not UNSET:
        execute(s, "update project_view set name = :n, updated_at = now() where id = :id", n=_text("name", name, 1, 80), id=view_id)
    if config is not UNSET:
        execute(s, "update project_view set config = cast(:c as jsonb), updated_at = now() where id = :id",
                c=json.dumps(_check_config(cur.layout, config)), id=view_id)
    return get_view(s, view_id)


def delete_view(s: TenantSession, view_id: UUID) -> bool:
    return execute(s, "delete from project_view where id = :id", id=view_id) > 0


# ---- status posts -------------------------------------------------------------------------------

def add_post(s: TenantSession, project_id: UUID, *, health: str, note: str, author_name: str) -> StatusPost:
    _project_row(s, project_id)
    if health not in HEALTH:
        raise _bad("health", f"health must be one of {list(HEALTH)}")
    pid = uuid7()
    execute(s, "insert into project_status_post (id, tenant_id, project_id, health, note, author_id, author_name) "
               "values (:id, :t, :p, :h, :n, :u, :a)",
            id=pid, t=s.tenant_id, p=project_id, h=health, n=_text("note", note, 0, 2000), u=s.user_id,
            a=_text("author_name", author_name, 1, 120))
    return list_posts(s, project_id, limit=1)[0]


def list_posts(s: TenantSession, project_id: UUID, *, limit: int = 20) -> list[StatusPost]:
    return [StatusPost(id=r.id, project_id=r.project_id, health=r.health, note=r.note, author_name=r.author_name,
                       created_at=r.created_at)
            for r in rows(s, "select id, project_id, health, note, author_name, created_at from project_status_post "
                             "where project_id = :p order by created_at desc, id desc limit :n", p=project_id,
                          n=max(1, min(limit, 100)))]
