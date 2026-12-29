"""The plant's loss tree and fault-code map (brief 213).

Reasons come from the plant's own loss tree (up to 3 levels, each leaf rolled up to one of the six big losses or planned
stops), and PLC fault codes map to those reasons so most stops get a suggested reason without typing.

**For brief 211 (stop reasons at the machine), the stable read functions are:**

* ``read_tree(s, plant_id)``       the tree: nodes, the picker list of active leaves (``reasons``), version, sample flag
* ``read_fault_map(s, plant_id)``  every map line (machine or model scope)
* ``suggest_reason(s, plant_id, machine_id, fault_code)``  the mapped leaf for a fault code, or None
* ``roll_up(s, plant_id)``         reason id -> big loss (retired reasons count under the leaf they were retired into)

They only read; they never create a tree, so a plant with no tree gets an empty list and 211 shows its own empty state.
See ``docs/loss-tree-api.md``.

Before go-live the tree and the map are edited directly. After go-live (``live_at`` set) they change only through a
**change request** that both the Production and Quality teams approve (the same all-teams-required rule as the line book,
brief 202, via ``line_book_rules``), because a change re-rolls past KPIs: the request carries the before/after minutes of
the last 90 days. Nothing is deleted, only retired into another reason, so history never loses a reason.
Fixed rules only (``loss_tree_rules``): no LLM. Read-only toward plant systems.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import line_book_rules as BOOK
from . import loss_tree_rules as R
from . import routing
from ._sql import execute, one_or_none, rows
from .errors import StoreNotFound
from .session import TenantSession
from .tenants import TenantForbidden
from .walkdowns import uuid7

Person = tuple[UUID, str]
APPROVER_TEAMS = ("production", "quality")
HISTORY_DAYS = 90
MAX_STOPS = 20000
MAX_MAP = 5000


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _dump(v: Any) -> str:
    return json.dumps(v, default=str)


def _plant(s: TenantSession, plant_id: UUID) -> None:
    if one_or_none(s, "select 1 as x from plant where id = :i", i=plant_id) is None:
        raise StoreNotFound(f"plant {plant_id} not found", details={"table": "plant"})


def _tree_row(s: TenantSession, plant_id: UUID) -> Any:
    return one_or_none(s, "select nodes, version, source, sample, live_at, updated_at from loss_tree where plant_id = :p", p=plant_id)


# ---- reading (the contract brief 211 uses) ---------------------------------------------------------------------------

def read_tree(s: TenantSession, plant_id: UUID) -> dict[str, Any]:
    _plant(s, plant_id)
    r = _tree_row(s, plant_id)
    nodes = list(_json(r.nodes)) if r else []
    by_id = {n["id"]: n for n in nodes}
    parents = {n.get("parent_id") for n in nodes}
    return {"plant_id": plant_id, "exists": r is not None, "version": r.version if r else 0, "source": r.source if r else None,
            "sample": bool(r.sample) if r else False, "live": bool(r and r.live_at), "live_at": r.live_at if r else None,
            "nodes": [{**n, "path": R.path_names(n["id"], by_id), "depth": R.depth_of(n["id"], by_id),
                       "leaf": n["id"] not in parents}
                      for n in nodes],
            "reasons": R.reason_view(nodes), "big_losses": [{"key": k, "label": l, "hint": h, "factor": R.FACTOR[k]} for k, l, h in R.BIG_LOSSES],
            "rules_source": R.RULES_SOURCE, "updated_at": r.updated_at if r else None}


def roll_up(s: TenantSession, plant_id: UUID) -> dict[str, str]:
    r = _tree_row(s, plant_id)
    return R.roll_up(list(_json(r.nodes))) if r else {}


def _entries(s: TenantSession, plant_id: UUID) -> list[dict[str, Any]]:
    return [{"id": r.id, "code": r.code, "code_key": r.code_key, "reason_id": r.reason_id,
             "machine_id": str(r.machine_id) if r.machine_id else None, "machine_name": r.machine_name, "model": r.model,
             "model_label": r.model_label, "source": r.source, "updated_at": r.updated_at}
            for r in rows(s, "select f.id, f.code, f.code_key, f.reason_id, f.machine_id, m.name as machine_name, f.model, f.model_label, "
                             "f.source, f.updated_at from loss_fault_map f left join machine m on m.id = f.machine_id "
                             "where f.plant_id = :p order by f.code_key, m.name nulls last, f.model limit :n", p=plant_id, n=MAX_MAP)]


def read_fault_map(s: TenantSession, plant_id: UUID) -> list[dict[str, Any]]:
    _plant(s, plant_id)
    r = _tree_row(s, plant_id)
    nodes = list(_json(r.nodes)) if r else []
    by_id = {n["id"]: n for n in nodes}
    out = []
    for e in _entries(s, plant_id):
        leaf = R.resolve_leaf(e["reason_id"], by_id)
        out.append({**e, "reason_id": str(leaf["id"]) if leaf else e["reason_id"],
                    "reason_label": " › ".join(R.path_names(str(leaf["id"]), by_id)) if leaf else None,
                    "big_loss": leaf["big_loss"] if leaf else None})
    return out


def _machine_model(s: TenantSession, machine_id: UUID) -> Optional[str]:
    r = one_or_none(s, "select model from machine_record where machine_id = :m", m=machine_id)
    return r.model if r and r.model else None


def suggest_reason(s: TenantSession, plant_id: UUID, machine_id: Optional[UUID], fault_code: str) -> Optional[dict[str, Any]]:
    """The reason a PLC fault code maps to on this machine (its own line first, then its model's). None when unmapped.
    Fixed lookup, never a guess: 211 shows it as a suggestion the operator confirms."""
    r = _tree_row(s, plant_id)
    if r is None or not (fault_code or "").strip():
        return None
    nodes = list(_json(r.nodes))
    by_id = {n["id"]: n for n in nodes}
    model = _machine_model(s, machine_id) if machine_id else None
    e = R.resolve_fault(fault_code, machine_id=str(machine_id) if machine_id else None, model=model, entries=_entries(s, plant_id))
    if e is None:
        return None
    leaf = R.resolve_leaf(str(e["reason_id"]), by_id)
    if leaf is None:
        return None
    return {"reason_id": str(leaf["id"]), "label": " › ".join(R.path_names(str(leaf["id"]), by_id)), "name": leaf["name"],
            "big_loss": leaf["big_loss"], "fault_code": e["code"], "scope": "machine" if e.get("machine_id") else "model",
            "source": "fault_map"}


# ---- stops for the roll-up -------------------------------------------------------------------------------------------

def stops(s: TenantSession, plant_id: UUID, *, days: int = HISTORY_DAYS, now: Optional[datetime] = None) -> list[R.Stop]:
    """The plant's stops of the last ``days`` as roll-up inputs. The recorded reason is the stop's reason (a loss-tree id,
    or a path in the reason text); the fault code is its reason code. Open stops are left out (no end yet)."""
    since = (now or datetime.now(timezone.utc)).timestamp() - days * 86400
    got = rows(s, "select d.reason_code, d.reason_text, d.planned, d.machine_id, mr.model, "
                  "extract(epoch from (d.ended_at - d.started_at)) / 60.0 as minutes "
                  "from downtime_counted d join line l on l.id = d.line_id left join machine_record mr on mr.machine_id = d.machine_id "
                  "where l.plant_id = :p and d.started_at >= to_timestamp(:since) and not d.is_open "
                  "order by d.started_at desc limit :n", p=plant_id, since=since, n=MAX_STOPS)
    tr = _tree_row(s, plant_id)
    ids = {n["id"] for n in (_json(tr.nodes) if tr else [])}
    out = []
    for r in got:
        code = (r.reason_code or "").strip() or None
        reason = code if code in ids else ((r.reason_text or "").strip() or None)
        out.append(R.Stop(float(r.minutes or 0), reason, code, str(r.machine_id) if r.machine_id else None, r.model, bool(r.planned)))
    return out


def plant_lines(s: TenantSession, plant_id: UUID) -> list[tuple[UUID, str]]:
    """(id, name) of the plant's lines."""
    return [(r.id, r.name) for r in rows(s, "select id, name from line where plant_id = :p order by name, id limit 500", p=plant_id)]


def unmapped(s: TenantSession, plant_id: UUID, *, days: int = HISTORY_DAYS, limit: int = 100) -> dict[str, Any]:
    """Fault codes with stop minutes and no reason: the biggest first, so the largest get mapped first."""
    _plant(s, plant_id)
    r = _tree_row(s, plant_id)
    nodes = list(_json(r.nodes)) if r else []
    items = R.unmapped_faults(stops(s, plant_id, days=days), nodes, _entries(s, plant_id), limit=limit)
    names = {str(m.id): m.name for m in rows(s, "select m.id, m.name from machine m join line l on l.id = m.line_id where l.plant_id = :p", p=plant_id)}
    meaning = {(str(m.machine_id), R.code_key(m.code)): m.meaning for m in rows(
        s, "select f.machine_id, f.code, f.meaning from machine_record_fault_code f join machine m on m.id = f.machine_id "
           "join line l on l.id = m.line_id where l.plant_id = :p", p=plant_id)}
    for i in items:
        i["machine_name"] = names.get(str(i["machine_id"])) if i["machine_id"] else None
        i["meaning"] = meaning.get((str(i["machine_id"]), i["code_key"]))
    return {"plant_id": plant_id, "days": days, "items": items, "minutes": round(sum(i["minutes"] for i in items), 1)}


def record_candidates(s: TenantSession, plant_id: UUID) -> list[dict[str, Any]]:
    """Fault codes on the plant's machine records (brief 197) that no map line covers yet, to map in one go."""
    _plant(s, plant_id)
    have = _entries(s, plant_id)
    out = []
    for r in rows(s, "select f.code, f.meaning, f.usual_fix, m.id as machine_id, m.name as machine_name, mr.model "
                     "from machine_record_fault_code f join machine m on m.id = f.machine_id join line l on l.id = m.line_id "
                     "left join machine_record mr on mr.machine_id = m.id where l.plant_id = :p order by m.name, f.code limit 2000", p=plant_id):
        if R.resolve_fault(r.code, machine_id=str(r.machine_id), model=r.model, entries=have) is None:
            out.append({"code": r.code, "code_key": R.code_key(r.code), "meaning": r.meaning, "usual_fix": r.usual_fix,
                        "machine_id": str(r.machine_id), "machine_name": r.machine_name, "model": r.model})
    return out


# ---- direct edits (before go-live) -----------------------------------------------------------------------------------

def _require_not_live(s: TenantSession, plant_id: UUID, what: str) -> Any:
    r = _tree_row(s, plant_id)
    if r is not None and r.live_at is not None:
        raise R.blocked_live(what)
    return r


def _store_tree(s: TenantSession, plant_id: UUID, nodes: list[dict[str, Any]], *, source: str, sample: bool, by: Person,
                summary: str, change_id: Optional[UUID] = None, live: bool = False) -> None:
    cur = _tree_row(s, plant_id)
    version = (cur.version + 1) if cur else 1
    if cur is None:
        execute(s, "insert into loss_tree (tenant_id, plant_id, nodes, version, source, sample, live_at, updated_by) "
                   "values (:t, :p, cast(:n as jsonb), :v, :src, :sa, case when :live then now() end, :u)",
                t=s.tenant_id, p=plant_id, n=_dump(nodes), v=version, src=source, sa=sample, live=live, u=by[0])
    else:
        execute(s, "update loss_tree set nodes = cast(:n as jsonb), version = :v, source = :src, sample = :sa, updated_by = :u, "
                   "updated_at = now() where plant_id = :p", p=plant_id, n=_dump(nodes), v=version, src=source, sa=sample, u=by[0])
    execute(s, "insert into loss_tree_revision (id, tenant_id, plant_id, version, nodes, summary, by_name, change_id) "
               "values (:id, :t, :p, :v, cast(:n as jsonb), :su, :bn, :c)",
            id=uuid7(), t=s.tenant_id, p=plant_id, v=version, n=_dump(nodes), su=summary[:500], bn=by[1][:120], c=change_id)


def start_sample(s: TenantSession, plant_id: UUID, by: Person) -> dict[str, Any]:
    """Begin from the labelled sample tree (only when the plant has none yet)."""
    _plant(s, plant_id)
    if _tree_row(s, plant_id) is not None:
        raise R.bad(R.TREE_INVALID, "This plant already has a loss tree.")
    _store_tree(s, plant_id, R.validate_tree(R.sample_tree(lambda: uuid7().hex[-12:])), source="sample", sample=True, by=by,
                summary="Started from the sample tree")
    return read_tree(s, plant_id)


def save_tree(s: TenantSession, plant_id: UUID, nodes: Any, by: Person, *, summary: str = "") -> dict[str, Any]:
    """Save the whole tree (editor). Before go-live only; afterwards propose a change. Reasons are retired, never dropped."""
    _plant(s, plant_id)
    cur = _require_not_live(s, plant_id, "the loss tree")
    clean = R.validate_tree(nodes, previous=list(_json(cur.nodes)) if cur else None)
    if cur is not None and R.same_tree(clean, list(_json(cur.nodes))):
        raise R.bad(R.NO_CHANGE, "Nothing changed.")
    _store_tree(s, plant_id, clean, source="editor", sample=False, by=by, summary=summary or "Edited in the editor")
    _repoint_map(s, plant_id, clean)
    return read_tree(s, plant_id)


def import_tree_csv(s: TenantSession, plant_id: UUID, text: str, by: Person) -> dict[str, Any]:
    """Merge a CSV into the tree: same-path reasons are kept, new ones added. Before go-live only."""
    _plant(s, plant_id)
    cur = _require_not_live(s, plant_id, "the loss tree")
    merged = merge_csv(list(_json(cur.nodes)) if cur else [], text)
    _store_tree(s, plant_id, merged, source="csv", sample=False, by=by, summary="Imported from CSV")
    return read_tree(s, plant_id)


def merge_csv(existing: Sequence[Mapping[str, Any]], text: str) -> list[dict[str, Any]]:
    """The tree a CSV makes when merged into ``existing`` (used by import and by the change request)."""
    incoming = R.parse_tree_csv(text, new_id=lambda: uuid7().hex[-12:])
    by_in = {n["id"]: n for n in incoming}
    paths = []
    for n in incoming:
        if n.get("big_loss"):
            paths.append((R.path_names(n["id"], by_in), n["big_loss"]))
    nodes = R.build_from_paths(paths, existing=existing, new_id=lambda: uuid7().hex[-12:])
    # a reason that already had children in the plant's tree cannot also become a leaf from the file
    return R.validate_tree(nodes, previous=existing)


def go_live(s: TenantSession, plant_id: UUID, by: Person) -> dict[str, Any]:
    """Admins: from now on the tree and the map change only through an approved change request."""
    routing.require_admin(s, "set the loss tree live")
    r = _tree_row(s, plant_id)
    if r is None or not list(_json(r.nodes)):
        raise R.bad(R.TREE_INVALID, "Make the loss tree first.")
    R.validate_tree(list(_json(r.nodes)))
    execute(s, "update loss_tree set live_at = coalesce(live_at, now()), updated_at = now() where plant_id = :p", p=plant_id)
    return read_tree(s, plant_id)


def _repoint_map(s: TenantSession, plant_id: UUID, nodes: Sequence[Mapping[str, Any]]) -> None:
    """A retired reason's map lines move to the leaf it was retired into, so the map keeps pointing at active reasons."""
    by_id = {str(n["id"]): n for n in nodes}
    for n in nodes:
        if n.get("retired_into"):
            leaf = R.resolve_leaf(str(n["id"]), by_id)
            if leaf is not None:
                execute(s, "update loss_fault_map set reason_id = :to, updated_at = now() where plant_id = :p and reason_id = :old",
                        p=plant_id, to=str(leaf["id"]), old=str(n["id"]))


def _active_ids(s: TenantSession, plant_id: UUID) -> set[str]:
    r = _tree_row(s, plant_id)
    return {str(n["id"]) for n in R.active_leaves(list(_json(r.nodes)))} if r else set()


def save_map(s: TenantSession, plant_id: UUID, ops: Sequence[Mapping[str, Any]], by: Person, *, source: str = "manual") -> dict[str, Any]:
    """Add, change or remove fault map lines. Before go-live only; afterwards propose a change."""
    _plant(s, plant_id)
    _require_not_live(s, plant_id, "the fault-code map")
    ops = [_scoped(s, plant_id, o) for o in ops]
    new = R.apply_map_ops(_entries(s, plant_id), ops, active_ids=_active_ids(s, plant_id))
    _write_map(s, plant_id, new, by, source)
    return {"lines": len(new), "map": read_fault_map(s, plant_id)}


def _scoped(s: TenantSession, plant_id: UUID, o: Mapping[str, Any]) -> dict[str, Any]:
    if o.get("machine_id"):
        m = one_or_none(s, "select 1 as x from machine m join line l on l.id = m.line_id where m.id = :m and l.plant_id = :p", m=o["machine_id"], p=plant_id)
        if m is None:
            raise R.bad(R.MAP_INVALID, "That machine is not in this plant.", machine_id=str(o["machine_id"]))
    return dict(o)


def _write_map(s: TenantSession, plant_id: UUID, new: Sequence[Mapping[str, Any]], by: Person, source: str) -> None:
    old = {R._scope_key(e): e for e in _entries(s, plant_id)}
    keep = set()
    for e in new:
        k = R._scope_key(e)
        keep.add(k)
        o = old.get(k)
        if o is None:
            execute(s, "insert into loss_fault_map (id, tenant_id, plant_id, machine_id, model, model_label, code, code_key, reason_id, source, updated_by) "
                       "values (:id, :t, :p, :m, :mo, :ml, :c, :ck, :r, :src, :u)", id=uuid7(), t=s.tenant_id, p=plant_id,
                    m=e.get("machine_id"), mo=e.get("model"), ml=e.get("model_label"), c=e["code"], ck=e["code_key"], r=e["reason_id"],
                    src=source, u=by[0])
        elif o["reason_id"] != e["reason_id"] or o["code"] != e["code"]:
            execute(s, "update loss_fault_map set reason_id = :r, code = :c, source = :src, updated_by = :u, updated_at = now() where id = :i",
                    r=e["reason_id"], c=e["code"], src=source, u=by[0], i=o["id"])
    for k, o in old.items():
        if k not in keep:
            execute(s, "delete from loss_fault_map where id = :i", i=o["id"])


def resolve_map_csv(s: TenantSession, plant_id: UUID, text: str) -> dict[str, Any]:
    """Read a fault map CSV against the plant's tree and machines. Returns the lines that can be saved and, for every row that
    cannot, a plain reason; nothing is stored here."""
    _plant(s, plant_id)
    tr = _tree_row(s, plant_id)
    nodes = list(_json(tr.nodes)) if tr else []
    machines = {R.key_of(m.name): str(m.id) for m in rows(
        s, "select m.id, m.name from machine m join line l on l.id = m.line_id where l.plant_id = :p", p=plant_id)}
    ok, errors = [], []
    for raw in R.parse_map_csv(text):
        leaf = R.find_by_path(raw["reason"], nodes)
        if leaf is None:
            errors.append({"row": raw["row"], "code": raw["code"], "message": f"Reason “{raw['reason']}” is not a reason in the loss tree."})
            continue
        if raw["machine"] and R.key_of(raw["machine"]) not in machines:
            errors.append({"row": raw["row"], "code": raw["code"], "message": f"Machine “{raw['machine']}” is not in this plant."})
            continue
        try:
            e = R.validate_map_entry(raw["code"], leaf["id"], machine_id=machines.get(R.key_of(raw["machine"] or "")) if raw["machine"] else None,
                                     model=None if raw["machine"] else raw["model"], active_ids={str(n["id"]) for n in R.active_leaves(nodes)})
        except Exception as ex:   # a row with neither machine nor model, or a bad code
            errors.append({"row": raw["row"], "code": raw["code"], "message": str(ex)})
            continue
        ok.append({"code": e["code"], "reason_id": e["reason_id"], "machine_id": e["machine_id"], "model": e["model_label"],
                   "row": raw["row"], "reason_label": " › ".join(R.path_names(str(leaf["id"]), {str(n["id"]): n for n in nodes}))})
    return {"lines": ok, "errors": errors}


# ---- change requests (after go-live) ---------------------------------------------------------------------------------

def _next_ref(s: TenantSession) -> str:
    execute(s, "select pg_advisory_xact_lock(hashtext('loss_ref:' || cast(:t as text)))", t=s.tenant_id)
    n = one_or_none(s, "select coalesce(max(substring(ref from 4)::int), 0) as n from loss_change where tenant_id = :t", t=s.tenant_id).n
    return f"LT-{n + 1:04d}"


def _change_row(s: TenantSession, change_id: UUID) -> Any:
    r = one_or_none(s, "select * from loss_change where id = :i", i=change_id)
    if r is None:
        raise StoreNotFound(f"change {change_id} not found", details={"table": "loss_change"})
    return r


def _required(s: TenantSession, plant_id: UUID) -> list[dict[str, str]]:
    teams = routing.config(s, plant_id)["teams"]
    got = [{"team_id": str(t["id"]), "name": t["name"]} for t in teams if str(t["name"]).strip().casefold() in APPROVER_TEAMS]
    if {g["name"].casefold() for g in got} != set(APPROVER_TEAMS):
        raise R.bad(R.NO_APPROVERS, "Changing the loss tree after go-live needs both a Production team and a Quality team in "
                                    "Settings → Teams. Add the missing team first.")
    return got


def _proposed_state(s: TenantSession, plant_id: UUID, target: str, proposed: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(nodes, map lines) after the proposal, validated against the current tree."""
    tr = _tree_row(s, plant_id)
    cur_nodes = list(_json(tr.nodes)) if tr else []
    cur_map = _entries(s, plant_id)
    if target == "tree":
        if not isinstance(proposed, Mapping) or "nodes" not in proposed:
            raise R.bad(R.TREE_INVALID, "A tree change carries the whole proposed tree.")
        nodes = R.validate_tree(proposed["nodes"], previous=cur_nodes)
        by_id = {n["id"]: n for n in nodes}
        mp = []
        for e in cur_map:   # map lines follow a retired reason to the leaf it was retired into
            leaf = R.resolve_leaf(e["reason_id"], by_id)
            mp.append({**e, "reason_id": str(leaf["id"]) if leaf else e["reason_id"]})
        return nodes, mp
    if not isinstance(proposed, Mapping) or not isinstance(proposed.get("ops"), list):
        raise R.bad(R.MAP_INVALID, "A fault map change carries a list of lines.")
    ops = [_scoped(s, plant_id, o) for o in proposed["ops"]]
    return cur_nodes, R.apply_map_ops(cur_map, ops, active_ids={str(n["id"]) for n in R.active_leaves(cur_nodes)})


def preview(s: TenantSession, plant_id: UUID, target: str, proposed: Any, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """Re-roll the last 90 days through the current and the proposed version: what each KPI input would become."""
    tr = _tree_row(s, plant_id)
    cur_nodes = list(_json(tr.nodes)) if tr else []
    nodes, mp = _proposed_state(s, plant_id, target, proposed)
    d = R.reroll_diff(stops(s, plant_id, now=now), old_nodes=cur_nodes, new_nodes=nodes, old_entries=_entries(s, plant_id), new_entries=mp)
    d["days"] = HISTORY_DAYS
    return d


def propose(s: TenantSession, plant_id: UUID, by: Person, *, target: str, proposed: Any, title: str, reason: str = "",
            effective_on: Optional[date] = None, submit: bool = False, now: Optional[datetime] = None) -> dict[str, Any]:
    _plant(s, plant_id)
    if target not in ("tree", "fault_map"):
        raise R.bad(R.TREE_INVALID, "A change is to the tree or the fault map.")
    title = (title or "").strip()
    if not 1 <= len(title) <= 200:
        raise R.bad(R.TREE_INVALID, "A change has a title of 1 to 200 characters.")
    pv = preview(s, plant_id, target, proposed, now=now)     # also validates the proposal
    tr = _tree_row(s, plant_id)
    cid = uuid7()
    execute(s, "insert into loss_change (id, tenant_id, plant_id, ref, target, proposed, title, reason, status, preview, base_version, "
               "effective_on, requested_by, requested_by_name) values (:id, :t, :p, :ref, :tg, cast(:pr as jsonb), :ti, :re, 'draft', "
               "cast(:pv as jsonb), :bv, :ef, :u, :un)", id=cid, t=s.tenant_id, p=plant_id, ref=_next_ref(s), tg=target, pr=_dump(proposed),
            ti=title, re=(reason or "").strip()[:2000], pv=_dump(pv), bv=tr.version if tr else 0, ef=effective_on, u=by[0], un=by[1][:120])
    return submit_change(s, cid, by, now=now) if submit else get_change(s, cid)


def submit_change(s: TenantSession, change_id: UUID, by: Person, *, now: Optional[datetime] = None) -> dict[str, Any]:
    c = _change_row(s, change_id)
    if c.requested_by != by[0]:
        raise TenantForbidden("Only the person who asked for this change sends it for review.", details={"loss_code": R.NOT_AN_APPROVER})
    if c.status not in ("draft", "changes_requested"):
        raise R.blocked(R.BAD_STATE, f"This request is {c.status.replace('_', ' ')}.", status=c.status)
    if not c.reason.strip():
        raise R.bad(R.REASON_REQUIRED, "Say why the change is needed: the approving teams read it first.")
    required = _required(s, c.plant_id)
    pv = preview(s, c.plant_id, c.target, _json(c.proposed), now=now)      # fresh numbers at the moment of review
    again = c.status == "changes_requested"
    execute(s, "update loss_change set status = 'in_review', required = cast(:rq as jsonb), preview = cast(:pv as jsonb), "
               "round = :r, submitted_at = coalesce(submitted_at, :now), updated_at = now() where id = :i",
            i=change_id, rq=_dump(required), pv=_dump(pv), r=c.round + 1 if again else c.round, now=now or datetime.now(timezone.utc))
    return get_change(s, change_id)


def _team_people(s: TenantSession, team_id: UUID) -> tuple[set[UUID], bool]:
    members = {r.user_id for r in rows(s, "select user_id from team_member where team_id = :t", t=team_id)}
    lead = one_or_none(s, "select lead_id from team where id = :t", t=team_id)
    if lead and lead.lead_id:
        members.add(lead.lead_id)
    return members, bool(members)


def my_team_ids(s: TenantSession, plant_id: UUID) -> set[str]:
    return {str(r.id) for r in rows(s, "select t.id from team t where t.plant_id = :p and (t.lead_id = :u or exists "
                                       "(select 1 from team_member m where m.team_id = t.id and m.user_id = :u))", p=plant_id, u=s.user_id)}


def _decisions(s: TenantSession, change_id: UUID, rnd: int) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in rows(s, "select team_id, team_name, decision, comment, by_name, created_at from loss_change_decision "
                                              "where change_id = :c and round = :r order by created_at, id", c=change_id, r=rnd)]


def decide(s: TenantSession, change_id: UUID, team_id: UUID, decision: str, by: Person, *, comment: str = "",
           today: Optional[date] = None, now: Optional[datetime] = None) -> dict[str, Any]:
    """Production and Quality each answer. Both must approve; either can reject or ask for changes (with a reason)."""
    if decision not in BOOK.DECISIONS:
        raise R.bad(R.TREE_INVALID, "Decide with approve, reject or changes.")
    c = _change_row(s, change_id)
    if c.status != "in_review":
        raise R.blocked(R.BAD_STATE, f"This request is {c.status.replace('_', ' ')}, so it cannot be decided now.", status=c.status)
    required = _json(c.required)
    team = next((r for r in required if str(r["team_id"]) == str(team_id)), None)
    if team is None:
        raise R.bad(R.NOT_AN_APPROVER, "That team does not approve this change.")
    comment = (comment or "").strip()
    if decision != "approve" and not comment:
        raise R.bad(R.REASON_REQUIRED, "Give the reason (reject) or say what to change (changes requested).")
    people, has_people = _team_people(s, team_id)
    why = BOOK.can_decide(user_id=str(by[0]), requester_id=str(c.requested_by) if c.requested_by else None,
                          is_lead_or_member=by[0] in people, team_has_people=has_people, is_admin=routing.is_admin(s))
    if why is not None:
        raise TenantForbidden(why, details={"loss_code": R.NOT_AN_APPROVER})
    execute(s, "insert into loss_change_decision (id, tenant_id, change_id, round, team_id, team_name, decision, comment, by_id, by_name) "
               "values (:id, :t, :c, :r, :tm, :tn, :d, :co, :u, :n)", id=uuid7(), t=s.tenant_id, c=change_id, r=c.round, tm=team_id,
            tn=team["name"], d=decision, co=comment or None, u=by[0], n=by[1][:120])
    ev = BOOK.evaluate(required, _decisions(s, change_id, c.round))
    if ev.state == "rejected":
        execute(s, "update loss_change set status = 'rejected', decided_at = now(), closed_reason = :r, updated_at = now() where id = :i", i=change_id, r=comment)
    elif ev.state == "changes":
        execute(s, "update loss_change set status = 'changes_requested', updated_at = now() where id = :i", i=change_id)
    elif ev.state == "approved":
        execute(s, "update loss_change set status = 'approved', decided_at = now(), updated_at = now() where id = :i", i=change_id)
        _publish_if_due(s, change_id, today=today, now=now)
    return get_change(s, change_id)


def withdraw(s: TenantSession, change_id: UUID, by: Person, reason: str = "") -> dict[str, Any]:
    c = _change_row(s, change_id)
    if c.requested_by != by[0] and not routing.is_admin(s):
        raise TenantForbidden("Only the person who asked for it, or an admin, withdraws a change.", details={"loss_code": R.NOT_AN_APPROVER})
    if c.status not in ("draft", "in_review", "changes_requested", "approved"):
        raise R.blocked(R.BAD_STATE, f"This request is {c.status.replace('_', ' ')}.", status=c.status)
    execute(s, "update loss_change set status = 'withdrawn', closed_reason = :r, updated_at = now() where id = :i", i=change_id, r=(reason or "")[:500])
    return get_change(s, change_id)


def _publish_if_due(s: TenantSession, change_id: UUID, *, today: Optional[date], now: Optional[datetime]) -> None:
    c = _change_row(s, change_id)
    if c.status != "approved":
        return
    if BOOK.publish_state(c.effective_on, today or (now or datetime.now(timezone.utc)).date()) == "publish":
        _publish(s, c, now=now)


def publish_due(s: TenantSession, plant_id: UUID, *, today: Optional[date] = None) -> int:
    n = 0
    for r in rows(s, "select id from loss_change where plant_id = :p and status = 'approved'", p=plant_id):
        _publish_if_due(s, r.id, today=today, now=None)
        n += 1
    return n


def _publish(s: TenantSession, c: Any, *, now: Optional[datetime]) -> None:
    by: Person = (c.requested_by or s.user_id, c.requested_by_name or "Loss tree change")
    proposed = _json(c.proposed)
    nodes, mp = _proposed_state(s, c.plant_id, c.target, proposed)       # re-validated against what is live now
    if c.target == "tree":
        _store_tree(s, c.plant_id, nodes, source="editor", sample=False, by=by, summary=f"{c.ref}: {c.title}", change_id=c.id)
        _repoint_map(s, c.plant_id, nodes)
    else:
        _write_map(s, c.plant_id, mp, by, "manual")
    execute(s, "update loss_change set status = 'published', published_at = :n, updated_at = now() where id = :i",
            i=c.id, n=now or datetime.now(timezone.utc))


def _change_dict(s: TenantSession, c: Any, *, detail: bool) -> dict[str, Any]:
    required = _json(c.required) or []
    ev = BOOK.evaluate(required, _decisions(s, c.id, c.round)) if required else None
    out = {"id": c.id, "plant_id": c.plant_id, "ref": c.ref, "target": c.target, "title": c.title, "reason": c.reason, "status": c.status,
           "round": c.round, "effective_on": c.effective_on, "requested_by": c.requested_by, "requested_by_name": c.requested_by_name,
           "submitted_at": c.submitted_at, "decided_at": c.decided_at, "published_at": c.published_at, "closed_reason": c.closed_reason,
           "created_at": c.created_at, "base_version": c.base_version,
           "teams": [{"team_id": t.team_id, "name": t.name, "state": t.state, "by_name": t.by_name, "comment": t.comment, "at": t.at}
                     for t in (ev.teams if ev else [])],
           "waiting_for": ev.pending if ev else [], "preview": _json(c.preview)}
    if detail:
        out["proposed"] = _json(c.proposed)
    return out


def get_change(s: TenantSession, change_id: UUID) -> dict[str, Any]:
    return _change_dict(s, _change_row(s, change_id), detail=True)


def list_changes(s: TenantSession, plant_id: UUID, *, status: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
    publish_due(s, plant_id)
    got = rows(s, "select * from loss_change where plant_id = :p and (cast(:st as text) is null or status = :st) "
                  "order by created_at desc limit :n", p=plant_id, st=status, n=min(max(limit, 1), 200))
    return [_change_dict(s, c, detail=False) for c in got]


def overview(s: TenantSession, plant_id: UUID) -> dict[str, Any]:
    t = read_tree(s, plant_id)
    mine = my_team_ids(s, plant_id)
    open_changes = list_changes(s, plant_id, limit=200)
    return {"tree": t, "map_lines": len(_entries(s, plant_id)), "my_team_ids": sorted(mine), "is_admin": routing.is_admin(s),
            "open_changes": sum(1 for c in open_changes if c["status"] in ("draft", "in_review", "changes_requested", "approved"))}
