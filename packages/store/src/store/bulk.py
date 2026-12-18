"""Bulk without pain (brief 261): the database side of bulk edit (PM tasks, machines), copy line to line, and paste import.

Tickets keep their own batch (``ticket_views.run_batch``, brief 237). This module adds the same shape for the rest:
every change is planned first with ``bulk_rules`` (so a preview and the real run agree), then applied row by row; a row a rule
refuses is skipped and listed, never half-changed. One bulk edit is one ``bulk_batch`` row holding each row's before and after,
so one Undo puts it back, once, and leaves alone any row somebody changed since.

Everything is inside the caller's tenant (RLS). Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import bulk_rules as B
from . import line_book, loss_tree, machines, pm_plans, spares_book
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreError, StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

Person = tuple[UUID, str]
LOCKED_PM = {"retired": "A retired task is not edited.", "rejected": "A rejected task is not edited."}


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _bad(message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"bulk_code": "BULK_INVALID", **details})


# ---- bulk edit -------------------------------------------------------------------------------------------------------

def _load(s: TenantSession, entity: str, line_id: UUID, ids: Sequence[UUID]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(rows, missing): the rows of this line the caller can open, and the ids it cannot (gone, another line, or no access)."""
    if entity == "pm_task":
        got = rows(s, "select t.id, t.title, m.name as machine_name, t.interval_days, t.interval_hours, t.owner_user_id, t.owner_name, "
                      "t.status from pm_task t join machine m on m.id = t.machine_id where t.id = any(:ids) and t.line_id = :l", ids=list(ids), l=line_id)
        data = {r.id: {"id": str(r.id), "label": f"{r.machine_name}: {r.title}", "interval_days": r.interval_days,
                       "interval_hours": r.interval_hours, "owner": [str(r.owner_user_id), r.owner_name] if r.owner_name else None,
                       "locked": LOCKED_PM.get(r.status)} for r in got}
    else:
        got = rows(s, "select id, name, criticality from machine where id = any(:ids) and line_id = :l", ids=list(ids), l=line_id)
        data = {r.id: {"id": str(r.id), "label": r.name, "criticality": r.criticality, "locked": None} for r in got}
    missing = [{"id": str(i), "label": str(i), "message": "You cannot open this one on this line, so it was left alone."} for i in ids if i not in data]
    return [data[i] for i in ids if i in data], missing


def _check_ids(ids: Sequence[UUID]) -> list[UUID]:
    out = list(dict.fromkeys(ids))
    if not out or len(out) > B.MAX_ROWS:
        raise _bad(f"Pick 1 to {B.MAX_ROWS} rows.")
    return out


def plan(s: TenantSession, entity: str, line_id: UUID, ids: Sequence[UUID], changes: Mapping[str, Any], *,
         blocked: Mapping[str, str] = {}) -> dict[str, Any]:
    """The preview: per row, what it is now and what it would become, or why it is skipped. Writes nothing."""
    ids = _check_ids(ids)
    try:
        want = B.check_changes(entity, changes)
    except B.BulkInvalid as e:
        raise _bad(str(e)) from e
    require_visible(s, "line", line_id)
    found, missing = _load(s, entity, line_id, ids)
    plans = B.plan_edit(entity, found, want, blocked=blocked)
    return {"entity": entity, "changes": want, "blocked": dict(blocked), "plans": plans, "missing": missing, "summary": {
        **B.summarise(plans), "skipped": B.summarise(plans)["skipped"] + len(missing)}}


def _write(s: TenantSession, entity: str, row_id: UUID, values: Mapping[str, Any]) -> None:
    if entity == "machine":
        machines.update(s, row_id, criticality=values["criticality"])
        return
    sets, p = [], {}
    for k, v in values.items():
        if k == "owner":
            sets += ["owner_user_id = :ou", "owner_name = :on"]
            p["ou"], p["on"] = (UUID(v[0]), v[1][:120]) if v else (None, None)
        else:
            sets.append(f"{k} = :{k}")
            p[k] = v
    execute(s, f"update pm_task set {', '.join(sets)}, updated_at = now() where id = :id", id=row_id, **p)   # keys are the fixed names above


def apply(s: TenantSession, by: Person, entity: str, line_id: UUID, ids: Sequence[UUID], changes: Mapping[str, Any], *,
          blocked: Mapping[str, str] = {}) -> dict[str, Any]:
    """Do the planned change. A row whose write is refused is skipped and listed; the rest go ahead. Returns the batch for Undo."""
    pl = plan(s, entity, line_id, ids, changes, blocked=blocked)
    items, skipped = [], list(pl["missing"])
    for p in pl["plans"]:
        if p.skipped:
            skipped.append({"id": p.id, "label": p.label, "message": p.skipped})
        elif p.changed:
            try:
                with s.conn.begin_nested():
                    _write(s, entity, UUID(p.id), {c["field"]: c["after"] for c in p.changes})
            except StoreError as e:
                skipped.append({"id": p.id, "label": p.label, "message": e.message})
                continue
            items.append({"id": p.id, "label": p.label, "before": {c["field"]: c["before"] for c in p.changes},
                          "after": {c["field"]: c["after"] for c in p.changes}})
    batch_id = None
    if items:
        batch_id = uuid7()
        execute(s, "insert into bulk_batch (id, tenant_id, user_id, entity, items) values (:id, :t, :u, :e, cast(:i as jsonb))",
                id=batch_id, t=s.tenant_id, u=by[0], e=entity, i=json.dumps(items))
    return {"batch_id": batch_id, "changed": len(items), "already": pl["summary"]["already"], "skipped": skipped,
            "blocked": dict(blocked), "rows": items}


def undo(s: TenantSession, batch_id: UUID) -> dict[str, Any]:
    """Put a batch back, once. A row whose changed fields were changed again since is left as it is and listed."""
    r = one_or_none(s, "select entity, items, undone_at from bulk_batch where id = :id for update", id=batch_id)
    if r is None:
        raise StoreNotFound(f"bulk change {batch_id} not found")
    if r.undone_at is not None:
        raise StoreInvalidTransition("That bulk change was already undone.", details={"bulk_code": "BULK_UNDONE"})
    changed, skipped = 0, []
    for it in _json(r.items):
        now = _load(s, r.entity, _line_of(s, r.entity, UUID(it["id"])), [UUID(it["id"])])[0] if _line_of(s, r.entity, UUID(it["id"])) else []
        if not now:
            skipped.append({"id": it["id"], "label": it["label"], "message": f"{it['label']} is gone or you cannot open it, so it was left alone."})
        elif B.changed_since(list(it["after"]), it["after"], now[0]):
            skipped.append({"id": it["id"], "label": it["label"], "message": f"{it['label']} was changed since, so it was left as it is."})
        else:
            _write(s, r.entity, UUID(it["id"]), it["before"])
            changed += 1
    execute(s, "update bulk_batch set undone_at = now() where id = :id", id=batch_id)
    return {"batch_id": batch_id, "changed": changed, "skipped": skipped}


def _line_of(s: TenantSession, entity: str, row_id: UUID) -> Optional[UUID]:
    r = one_or_none(s, f"select line_id from {'pm_task' if entity == 'pm_task' else 'machine'} where id = :i", i=row_id)
    return r.line_id if r else None


def pm_owners(s: TenantSession, line_id: UUID, *, limit: int = 1000) -> dict[str, dict[str, str]]:
    """task id -> {user_id, name}, for the tasks of a line that have an owner (the PM list reads this next to its own rows)."""
    require_visible(s, "line", line_id)
    return {str(r.id): {"user_id": str(r.owner_user_id), "name": r.owner_name} for r in rows(
        s, "select id, owner_user_id, owner_name from pm_task where line_id = :l and owner_name is not null order by id limit :n", l=line_id, n=limit)}


# ---- copy line to line -----------------------------------------------------------------------------------------------

KINDS = ("pm_plan", "round_checklist", "stop_reasons")


def _machine_names(s: TenantSession, line_id: UUID) -> dict[str, UUID]:
    return {B._key(r.name): r.id for r in rows(s, "select id, name from machine where line_id = :l order by name", l=line_id)}


def _plant_of_line(s: TenantSession, line_id: UUID) -> UUID:
    r = one_or_none(s, "select plant_id from line where id = :l", l=line_id)
    if r is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    return r.plant_id


def _pm_rows(s: TenantSession, line_id: UUID) -> list[dict[str, Any]]:
    return [{"id": r.id, "machine_id": r.machine_id, "machine_name": r.machine_name, "title": r.title, "kind": r.kind,
             "interval_days": r.interval_days, "interval_hours": r.interval_hours, "failure_mode": r.failure_mode}
            for r in rows(s, "select t.id, t.machine_id, m.name as machine_name, t.title, t.kind, t.interval_days, t.interval_hours, t.failure_mode "
                             "from pm_task t join machine m on m.id = t.machine_id where t.line_id = :l and t.status = 'active' "
                             "order by m.name, t.title limit :n", l=line_id, n=B.MAX_COPY_ITEMS)]


def _rounds_section(s: TenantSession, line_id: UUID) -> Optional[Any]:
    return one_or_none(
        s, "select s.id, s.title, s.version, s.content, p.plant_id from book_section s join book_page p on p.id = s.page_id "
           "where s.type = 'rounds' and s.archived_at is null and p.archived_at is null and s.version > 0 and p.kind = 'line' and p.line_id = :l "
           "order by s.title limit 1", l=line_id)


def _line_map(s: TenantSession, plant_id: UUID, line_id: UUID) -> list[dict[str, Any]]:
    mine = set(_machine_names(s, line_id).values())
    return [e for e in loss_tree.read_fault_map(s, plant_id) if e.get("machine_id") and UUID(str(e["machine_id"])) in mine]


def copy_plan(s: TenantSession, kind: str, from_line: UUID, to_line: UUID) -> dict[str, Any]:
    """What copying ``kind`` from one line to another would add, change or leave alone, item by item. Writes nothing."""
    if kind not in KINDS:
        raise _bad("That cannot be copied from line to line.")
    if from_line == to_line:
        raise _bad("Pick two different lines.")
    require_visible(s, "line", from_line)
    require_visible(s, "line", to_line)
    out: dict[str, Any] = {"kind": kind, "from_line_id": from_line, "to_line_id": to_line, "note": None, "how": "direct", "items": []}
    if kind == "pm_plan":
        out["items"] = B.plan_pm_copy(_pm_rows(s, from_line), _pm_rows(s, to_line), _machine_names(s, to_line))
    elif kind == "round_checklist":
        a, b = _rounds_section(s, from_line), _rounds_section(s, to_line)
        if a is None:
            raise _bad("The first line has no published operator round to copy.")
        if b is None:
            raise _bad("The other line has no operator round yet. Make one in its line book first, then copy into it.")
        out["items"] = B.plan_checkpoint_copy(_json(a.content).get("rows") or [], _json(b.content).get("rows") or [])
        out["note"] = f"From “{a.title}” (version {a.version}) into “{b.title}” (version {b.version})."
        out["to_section_id"] = b.id
        rule = line_book.type_rules(s, b.plant_id)["rounds"]
        out["how"] = "change_request" if rule.controlled else "direct"
    else:
        plant = _plant_of_line(s, from_line)
        if _plant_of_line(s, to_line) != plant:
            raise _bad("Stop reasons are copied between lines of the same plant.")
        out["items"] = B.plan_map_copy(_line_map(s, plant, from_line), _line_map(s, plant, to_line), _machine_names(s, to_line))
        out["how"] = "change_request" if loss_tree.read_tree(s, plant)["live"] else "direct"
    out["summary"] = B.copy_summary(out["items"])
    return out


def copy_apply(s: TenantSession, by: Person, kind: str, from_line: UUID, to_line: UUID, keys: Optional[Sequence[str]]) -> dict[str, Any]:
    """Copy the picked items (or every new/differing one). PM plans are written at once; a controlled round checklist and a live
    plant's stop reasons become a draft change request for the teams that approve them, never a silent edit."""
    pl = copy_plan(s, kind, from_line, to_line)
    chosen = B.pick(pl["items"], keys)
    if not chosen:
        raise _bad("Nothing to copy: every picked item is the same already, or cannot go to that line.")
    res: dict[str, Any] = {"kind": kind, "how": pl["how"], "copied": len(chosen), "skipped": [
        {"key": i.key, "label": i.label, "message": i.why or "Already the same."} for i in pl["items"] if i not in chosen
        and (keys is None or i.key in keys)], "change_ref": None}
    if kind == "pm_plan":
        made = 0
        for i in chosen:
            p = i.payload
            if "task_id" in p:
                pm_plans.update_task(s, UUID(p["task_id"]), kind=p["kind"], interval_days=p["interval_days"], interval_hours=p["interval_hours"])
            else:
                pm_plans.create_task(s, pm_plans.TaskIn(machine_id=UUID(p["machine_id"]), title=p["title"], source="person", kind=p["kind"],
                                                         interval_days=p["interval_days"], interval_hours=p["interval_hours"],
                                                         failure_mode=p.get("failure_mode")))
            made += 1
        res["copied"] = made
    elif kind == "round_checklist":
        b = _rounds_section(s, to_line)
        content = {**_json(b.content), "rows": B.apply_checkpoint_copy(_json(b.content).get("rows") or [], chosen)}
        reason = f"Copied {len(chosen)} checkpoint(s) from another line."
        if pl["how"] == "direct":
            line_book.save_general(s, b.id, content, by, base_version=b.version, summary=reason)
        else:
            c = line_book.create_change(s, b.id, by, content=content, reason=reason)
            res["change_ref"] = c.get("ref")
    else:
        plant = _plant_of_line(s, from_line)
        ops = [{"code": i.payload["code"], "reason_id": i.payload["reason_id"], "machine_id": i.payload["machine_id"]} for i in chosen]
        if pl["how"] == "direct":
            loss_tree.save_map(s, plant, ops, by, source="manual")
        else:
            c = loss_tree.propose(s, plant, by, target="fault_map", proposed={"ops": ops}, title="Copy stop reasons from another line",
                                  reason=f"Copied {len(ops)} fault-code reason(s) from another line.")
            res["change_ref"] = c.get("ref")
    return res


# ---- import from paste -----------------------------------------------------------------------------------------------

TARGETS = ("pm", "spares", "machines")


def _row_error(n: int, message: str) -> dict[str, Any]:
    return {"row": n, "message": message}


def paste_rows(s: TenantSession, target: str, scope_id: UUID, rows_in: Sequence[Mapping[str, Any]], *, write: bool,
               ) -> dict[str, Any]:
    """Check (and, with ``write``, store) rows pasted from a sheet. ``scope_id`` is the line (PM, machines) or the plant (spares).
    Each row is tried on its own: a bad row is listed with its reason and the others go ahead. Without ``write`` everything is
    tried inside a savepoint that is rolled back, so the preview shows exactly what the real run would do and stores nothing."""
    if target not in TARGETS:
        raise _bad("Pick PM tasks, spares or machines.")
    if not rows_in or len(rows_in) > B.MAX_PASTE_ROWS:
        raise _bad(f"Paste 1 to {B.MAX_PASTE_ROWS} rows.")
    require_visible(s, "plant" if target == "spares" else "line", scope_id)
    names = _machine_names(s, scope_id) if target != "spares" else {}
    good: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    sp = s.conn.begin_nested()
    try:
        for r in rows_in:
            n = int(r.get("row", 0))
            try:
                with s.conn.begin_nested():
                    good.append(_one_row(s, target, scope_id, r, names))
            except (StoreError, ValueError, ArithmeticError) as e:
                bad.append(_row_error(n, getattr(e, "message", None) or str(e)))
    finally:
        if write:
            sp.commit()
        else:
            sp.rollback()
    return {"target": target, "written": len(good) if write else 0, "would_add": sum(g["action"] == "add" for g in good),
            "would_update": sum(g["action"] == "update" for g in good), "good": good, "rejected": bad, "stored": write}


def _one_row(s: TenantSession, target: str, scope: UUID, r: Mapping[str, Any], names: Mapping[str, UUID]) -> dict[str, Any]:
    n = int(r.get("row", 0))
    if target == "pm":
        m = names.get(B._key(r.get("machine")))
        if m is None:
            raise ValueError(f'There is no machine called "{r.get("machine", "")}" on this line.')
        title = (r.get("title") or "").strip()
        if not title:
            raise ValueError("The task has no title.")
        kind = B._key(r.get("kind")).replace(" ", "_") or "other"
        if kind not in pm_plans.TASK_KINDS:
            raise ValueError(f'"{r.get("kind")}" is not a task kind. Use one of: {", ".join(pm_plans.TASK_KINDS)}.')
        days = B.whole_number(r.get("interval_days"), "Interval in days", 1, 3650)
        hours = B.whole_number(r.get("interval_hours"), "Interval in hours", 1, 200000)
        if days is None and hours is None:
            raise ValueError("The task has no interval (days or hours).")
        existing = one_or_none(s, "select id from pm_task where machine_id = :m and lower(title) = lower(:t) and status = 'active'", m=m, t=title)
        if existing is not None:
            pm_plans.update_task(s, existing.id, kind=kind, interval_days=days, interval_hours=hours)
            return {"row": n, "label": f'{r["machine"]}: {title}', "action": "update"}
        pm_plans.create_task(s, pm_plans.TaskIn(machine_id=m, title=title, source="person", kind=kind, interval_days=days, interval_hours=hours,
                                                 failure_mode=r.get("failure_mode"), external_id=None))
        return {"row": n, "label": f'{r["machine"]}: {title}', "action": "add"}
    if target == "machines":
        name = (r.get("name") or "").strip()
        if not name:
            raise ValueError("The machine has no name.")
        crit = B.whole_number(r.get("criticality"), "Criticality", 1, 5)
        if names.get(B._key(name)) is not None:
            raise ValueError(f'"{name}" is already on this line.')
        cost = None
        if r.get("downtime_cost_per_hour"):
            from decimal import Decimal, InvalidOperation
            try:
                cost = Decimal(str(r["downtime_cost_per_hour"]).replace(",", ""))
            except InvalidOperation:
                raise ValueError(f'Downtime cost "{r["downtime_cost_per_hour"]}" is not a number.') from None
        machines.create(s, scope, name, criticality=crit, downtime_cost_per_hour=cost, category=B._key(r.get("category")).replace(" ", "_") or None,
                        oem=r.get("oem"), model=r.get("model"))
        return {"row": n, "label": name, "action": "add"}
    cat = (r.get("catalog_number") or "").strip()
    if not cat:
        raise ValueError("The row has no catalog number.")
    ints = {k: B.whole_number(r.get(k), lbl, 0, 10**7) for k, lbl in (("on_hand", "On hand"), ("min_qty", "Min"), ("max_qty", "Max"), ("lead_time_days", "Lead time"))}
    cost = None
    if r.get("unit_cost"):
        from decimal import Decimal, InvalidOperation
        try:
            cost = Decimal(str(r["unit_cost"]).replace(",", "").lstrip("$"))
        except InvalidOperation:
            raise ValueError(f'Unit cost "{r["unit_cost"]}" is not a number.') from None
    _raw, base, series = spares_book._split(cat)
    had = one_or_none(s, "select 1 as x from spare_stock where plant_id = :p and catalog_number = :b and coalesce(series, '') = coalesce(:se, '')",
                      p=scope, b=base, se=series)
    spares_book.stock_set(s, scope, cat, on_hand=ints["on_hand"], min_qty=ints["min_qty"], max_qty=ints["max_qty"], set_max=ints["max_qty"] is not None,
                          bin=r.get("bin"), unit_cost=cost, lead_time_days=ints["lead_time_days"], vendor=r.get("vendor"),
                          description=r.get("description"), kind="import", note="Pasted from a sheet")
    return {"row": n, "label": cat, "action": "update" if had else "add"}

