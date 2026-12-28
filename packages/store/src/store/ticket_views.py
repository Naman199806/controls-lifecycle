"""Saved ticket views, bulk changes with one undo, and @mentions (brief 237, migration 0237).

A view is filters, sort and columns: it only narrows the tickets the reader may already open (ticket RLS). A bulk change
goes through ``store.tickets`` one ticket at a time, so every ticket gets its own timeline lines; the batch keeps what
each looked like before and after, and undo restores a ticket only when nobody changed that field since. A mention
is recorded once per comment and person, and told through brief 204's events with a key per comment.

Read-only toward PLCs, MES and CMMS: nothing here writes to any of them.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import project_board, tickets
from ._sql import execute, one_or_none, rows
from .errors import StoreError, StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .notification_events import EventIn, emit
from .session import TenantSession
from .walkdowns import uuid7

ACTIONS = ("assign", "label", "due", "project", "status", "priority")
SCOPES = ("personal", "team")
MAX_BATCH = 200
MAX_VIEWS = 100
MAX_MENTIONS = 50


def _bad(code: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"ticket_code": code})


# ---- views ----------------------------------------------------------------------------------------------------------

_VIEW = "v.id, v.plant_id, v.name, v.scope, v.team_id, v.owner_id, v.config, (v.owner_id = :me) as mine"


def _view(r: Any) -> dict[str, Any]:
    d = dict(r._mapping)
    d["config"] = json.loads(d["config"]) if isinstance(d["config"], str) else d["config"]
    return d


def list_views(s: TenantSession, plant_id: UUID) -> list[dict[str, Any]]:
    """My own views, plus team views of the plant: everyone's, or my team's."""
    return [_view(r) for r in rows(
        s, f"select {_VIEW} from ticket_view v where v.plant_id = :p and (v.owner_id = :me or (v.scope = 'team' and "
           "(v.team_id is null or exists (select 1 from team_member m where m.team_id = v.team_id and m.user_id = :me)))) "
           "order by lower(v.name), v.id limit :n", p=plant_id, me=s.user_id, n=MAX_VIEWS)]


def get_view(s: TenantSession, view_id: UUID) -> dict[str, Any]:
    """A shared link: any member of the tenant may read the view; the tickets it shows are still only theirs to see."""
    r = one_or_none(s, f"select {_VIEW} from ticket_view v where v.id = :id", id=view_id, me=s.user_id)
    if r is None:
        raise StoreNotFound(f"view {view_id} not found")
    return _view(r)


def save_view(s: TenantSession, plant_id: UUID, *, name: str, scope: str, config: Mapping[str, Any],
              team_id: Optional[UUID] = None) -> dict[str, Any]:
    """Make a view. Saving under a name of mine replaces it."""
    name = (name or "").strip()[:60]
    if not name:
        raise _bad("TICKET_VIEW_NAME_REQUIRED", "Give the view a name.")
    if scope not in SCOPES:
        raise _bad("TICKET_VIEW_SCOPE_UNKNOWN", "A view is personal or a team's.")
    body = json.dumps(dict(config))
    if len(body) > 4000:
        raise _bad("TICKET_VIEW_TOO_LARGE", "That view is too large to save.")
    if one_or_none(s, "select 1 as x from plant where id = :p", p=plant_id) is None:
        raise StoreNotFound(f"plant {plant_id} not found")
    execute(s, "delete from ticket_view where plant_id = :p and owner_id = :me and lower(name) = lower(:n)",
            p=plant_id, me=s.user_id, n=name)
    if one_or_none(s, "select count(*) as n from ticket_view where plant_id = :p and owner_id = :me", p=plant_id, me=s.user_id).n >= MAX_VIEWS:
        raise _bad("TICKET_VIEW_LIMIT", f"At most {MAX_VIEWS} saved views. Delete one first.")
    vid = uuid7()
    execute(s, "insert into ticket_view (id, tenant_id, plant_id, name, scope, team_id, owner_id, config) "
               "values (:id, :t, :p, :n, :sc, :team, :me, cast(:c as jsonb))",
            id=vid, t=s.tenant_id, p=plant_id, n=name, sc=scope, team=team_id if scope == "team" else None, me=s.user_id, c=body)
    return get_view(s, vid)


def delete_view(s: TenantSession, view_id: UUID) -> None:
    if not execute(s, "delete from ticket_view where id = :id", id=view_id):
        raise StoreNotFound(f"view {view_id} not found")


# ---- what a list row cannot carry -------------------------------------------------------------------------------------

def list_extras(s: TenantSession, plant_id: UUID, *, after: Optional[UUID] = None, limit: int = 200) -> list[dict[str, Any]]:
    """Per ticket that has one: its department request's SLA timer (227) and its linked stop."""
    return [dict(r._mapping) for r in rows(
        s, "select t.id as ticket_id, w.sla_due_at, l.label as stop_label, l.href as stop_href from ticket t "
           "left join department_work w on w.ticket_id = t.id "
           "left join lateral (select label, href from ticket_link x where x.ticket_id = t.id and x.target = 'stop' "
           "order by x.created_at, x.id limit 1) l on true "
           "where t.plant_id = :p and (w.ticket_id is not null or l.label is not null) "
           "and (cast(:after as uuid) is null or t.id > cast(:after as uuid)) order by t.id limit :n",
        p=plant_id, after=after, n=max(1, min(limit, 500)))]


# ---- bulk changes ---------------------------------------------------------------------------------------------------

def _snapshot(s: TenantSession, t: Mapping[str, Any]) -> dict[str, Any]:
    """The fields a bulk action can change, as plain JSON."""
    return {
        "assignees": sorted([[str(a["user_id"]), a["name"]] for a in t["assignees"]]),
        "labels": list(t["labels"]),
        "due_on": t["due_on"].isoformat() if t["due_on"] else None,
        "priority": t["priority"],
        "status": t["status"], "wait_reason": t["wait_reason"], "close_reason": t["close_reason"],
        "duplicate_of": str(t["duplicate_of"]) if t["duplicate_of"] else None,
    }


_FIELD = {"assign": "assignees", "label": "labels", "due": "due_on", "status": "status", "priority": "priority"}


def changed_since(action: str, after: Mapping[str, Any], current: Mapping[str, Any]) -> bool:
    """Has someone changed the batch's field after the batch did? Then undo leaves that ticket alone."""
    a, c = after[_FIELD[action]], current[_FIELD[action]]
    return sorted(a) != sorted(c) if isinstance(a, list) else a != c


def _project_item(s: TenantSession, ticket_id: UUID) -> Any:
    return one_or_none(s, "select i.id, i.project_id, i.status, i.position, i.milestone_id from project_item i join ticket t on t.id = i.ticket_id "
                          "where i.ticket_id = :t order by (i.project_id = t.project_id) desc nulls last, i.created_at limit 1", t=ticket_id)


def _move_to_project(s: TenantSession, ticket_id: UUID, project_id: UUID, by: tickets.Person) -> Optional[dict[str, Any]]:
    """Put the ticket on ``project_id``, moving its item from the project it was on. None when it is already there."""
    project = one_or_none(s, "select title from project where id = :p", p=project_id)
    if project is None:
        raise StoreNotFound(f"project {project_id} not found")
    if one_or_none(s, "select 1 as x from project_item where project_id = :p and ticket_id = :t", p=project_id, t=ticket_id):
        return None
    was_project = one_or_none(s, "select project_id from ticket where id = :t", t=ticket_id).project_id
    item = _project_item(s, ticket_id)
    if item is None:
        made = project_board.add_item(s, project_id, title="", ticket_id=ticket_id)
        state = {"item_id": str(made.id), "from": None}
    else:
        first = project_board.get_board(s, project_id)["statuses"][0]["key"]
        execute(s, "update project_item set project_id = :p, status = :st, milestone_id = null, updated_at = now() where id = :id",
                p=project_id, st=first, id=item.id)
        state = {"item_id": str(item.id), "from": {"project_id": str(item.project_id), "status": item.status,
                 "milestone_id": str(item.milestone_id) if item.milestone_id else None}}
    execute(s, "update ticket set project_id = :p where id = :t", p=project_id, t=ticket_id)
    tickets._event(s, ticket_id, "field", f"Moved to project {project.title}", by)
    return {**state, "project_id": str(project_id), "was_project": str(was_project) if was_project else None}


def _undo_project(s: TenantSession, ticket_id: UUID, moved: Mapping[str, Any], by: tickets.Person) -> bool:
    here = one_or_none(s, "select 1 as x from project_item where id = :i and project_id = :p", i=UUID(moved["item_id"]), p=UUID(moved["project_id"]))
    if here is None:
        return False
    back = moved["from"]
    if back is None:
        execute(s, "delete from project_item where id = :i", i=UUID(moved["item_id"]))
    else:
        execute(s, "update project_item set project_id = :p, status = :st, milestone_id = :m, updated_at = now() where id = :i",
                p=UUID(back["project_id"]), st=back["status"], m=back["milestone_id"], i=UUID(moved["item_id"]))
    execute(s, "update ticket set project_id = :p where id = :t", p=moved["was_project"], t=ticket_id)
    tickets._event(s, ticket_id, "field", "Bulk change undone: moved back out of the project", by)
    return True


def _apply(s: TenantSession, t: Mapping[str, Any], action: str, by: tickets.Person, value: Mapping[str, Any]) -> bool:
    """One action on one ticket. False when the ticket is already that way."""
    tid = t["id"]
    if action == "assign":
        who = value.get("assignee")
        if sorted(str(a["user_id"]) for a in t["assignees"]) == ([str(who[0])] if who else []):
            return False
        tickets.set_assignees(s, tid, by, [who] if who else [])
    elif action == "label":
        name = tickets.clean_labels([value.get("label") or ""])
        if not name or name[0] in t["labels"]:
            return False
        if len(t["labels"]) >= tickets.MAX_LABELS:
            raise _bad("TICKET_LABEL_LIMIT", f"A ticket holds at most {tickets.MAX_LABELS} labels.")
        tickets.update_fields(s, tid, by, labels=[*t["labels"], name[0]])
    elif action == "due":
        due: Optional[date] = value.get("due_on")
        if t["due_on"] == due:
            return False
        tickets.update_fields(s, tid, by, due_on=due)
    elif action == "priority":
        if t["priority"] == value.get("priority"):
            return False
        tickets.update_fields(s, tid, by, priority=value.get("priority"))
    else:
        if t["status"] == value["status"]:
            return False
        tickets.set_status(s, tid, by, value["status"], wait_reason=value.get("wait_reason"), close_reason=value.get("close_reason"))
    return True


def run_batch(s: TenantSession, plant_id: UUID, by: tickets.Person, ticket_ids: Sequence[UUID], action: str,
              value: Mapping[str, Any]) -> dict[str, Any]:
    """Do ``action`` on up to 200 tickets. A ticket a rule refuses is reported and left as it was."""
    ids = list(dict.fromkeys(ticket_ids))
    if action not in ACTIONS:
        raise _bad("TICKET_BATCH_ACTION_UNKNOWN", "That bulk action does not exist.")
    if not ids or len(ids) > MAX_BATCH:
        raise _bad("TICKET_BATCH_SIZE", f"Pick 1 to {MAX_BATCH} tickets.")
    if action == "status" and value.get("status") not in tickets.STATUSES:
        raise _bad("TICKET_STATUS_UNKNOWN", "That status does not exist.")
    if action == "priority" and value.get("priority") not in tickets.PRIORITIES:
        raise _bad("TICKET_PRIORITY_UNKNOWN", "That priority does not exist.")
    if value.get("close_reason") == "duplicate":
        raise _bad("TICKET_BATCH_DUPLICATE", "Close duplicates one at a time: each names its own original.")
    if action == "project" and not value.get("project_id"):
        raise _bad("TICKET_BATCH_PROJECT_REQUIRED", "Pick a project.")
    if one_or_none(s, "select 1 as x from plant where id = :p", p=plant_id) is None:
        raise StoreNotFound(f"plant {plant_id} not found")      # brief 370: another company's plant took an empty batch
    items: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for tid in ids:
        try:
            t = tickets.get(s, tid)
            if t["plant_id"] != plant_id:
                raise StoreNotFound(f"ticket {tid} not found")
            if action == "project":
                moved = _move_to_project(s, tid, value["project_id"], by)
                if moved:
                    items.append({"ticket_id": str(tid), "moved": moved})
                continue
            before = _snapshot(s, t)
            if _apply(s, t, action, by, value):
                items.append({"ticket_id": str(tid), "before": before, "after": _snapshot(s, tickets.get(s, tid))})
        except (StoreInvalidInput, StoreInvalidTransition, StoreNotFound) as e:   # raised before anything is written
            skipped.append({"ticket_id": tid, "message": e.message})
    batch_id = uuid7()
    execute(s, "insert into ticket_batch (id, tenant_id, plant_id, user_id, action, items) values (:id, :t, :p, :u, :a, cast(:i as jsonb))",
            id=batch_id, t=s.tenant_id, p=plant_id, u=s.user_id, a=action, i=json.dumps(items))
    return {"batch_id": batch_id, "changed": len(items), "skipped": skipped}


class _PreviewDone(Exception):
    """Carries a dry run's answer out of the savepoint that is rolled back."""

    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result


def preview_batch(s: TenantSession, plant_id: UUID, by: tickets.Person, ticket_ids: Sequence[UUID], action: str,
                  value: Mapping[str, Any]) -> dict[str, Any]:
    """What ``run_batch`` would do, ticket by ticket (number, title, before, after, or why it is skipped), with nothing kept.

    It runs the real batch inside a savepoint and rolls the savepoint back, so a preview and the change cannot disagree and no
    timeline line, notice or batch row is left behind."""
    try:
        with s.conn.begin_nested():
            got = run_batch(s, plant_id, by, ticket_ids, action, value)
            batch = one_or_none(s, "select items from ticket_batch where id = :id", id=got["batch_id"])
            items = []
            for it in (json.loads(batch.items) if isinstance(batch.items, str) else batch.items):
                if "moved" in it:
                    continue
                t = tickets.get(s, UUID(it["ticket_id"]))
                items.append({"ticket_id": UUID(it["ticket_id"]), "number": t["number"], "title": t["title"], "before": it["before"], "after": it["after"]})
            raise _PreviewDone({"changed": got["changed"], "items": items, "skipped": got["skipped"]})
    except _PreviewDone as done:
        return done.result
    raise AssertionError("unreachable")  # pragma: no cover


def _restore(s: TenantSession, tid: UUID, action: str, before: Mapping[str, Any], by: tickets.Person) -> None:
    if action == "assign":
        tickets.set_assignees(s, tid, by, [(UUID(u), n) for u, n in before["assignees"]])
    elif action == "label":
        tickets.update_fields(s, tid, by, labels=before["labels"])
    elif action == "due":
        tickets.update_fields(s, tid, by, due_on=date.fromisoformat(before["due_on"]) if before["due_on"] else None)
    elif action == "priority":
        tickets.update_fields(s, tid, by, priority=before["priority"])
    else:
        tickets.set_status(s, tid, by, before["status"], wait_reason=before["wait_reason"], close_reason=before["close_reason"],
                           duplicate_of=UUID(before["duplicate_of"]) if before["duplicate_of"] else None)


def undo_batch(s: TenantSession, batch_id: UUID, by: tickets.Person) -> dict[str, Any]:
    """Put a whole batch back, once. A ticket changed since is left as it is and reported."""
    r = one_or_none(s, "select action, items, undone_at from ticket_batch where id = :id for update", id=batch_id)
    if r is None:
        raise StoreNotFound(f"bulk change {batch_id} not found")
    if r.undone_at is not None:
        raise StoreInvalidTransition("That bulk change was already undone.", details={"ticket_code": "TICKET_BATCH_UNDONE"})
    items = json.loads(r.items) if isinstance(r.items, str) else r.items
    changed, skipped = 0, []
    for item in items:
        tid = UUID(item["ticket_id"])
        try:
            if r.action == "project":
                if not _undo_project(s, tid, item["moved"], by):
                    raise StoreInvalidTransition("It was moved since, so it was left where it is.")
            else:
                t = tickets.get(s, tid)
                if changed_since(r.action, item["after"], _snapshot(s, t)):
                    raise StoreInvalidTransition(f"#{t['number']} was changed since, so it was left as it is.")
                _restore(s, tid, r.action, item["before"], by)
                tickets._event(s, tid, "system", "Bulk change undone", by)
            changed += 1
        except StoreError as e:
            skipped.append({"ticket_id": tid, "message": e.message})
    execute(s, "update ticket_batch set undone_at = now() where id = :id", id=batch_id)
    return {"batch_id": batch_id, "changed": changed, "skipped": skipped}


# ---- @mentions ------------------------------------------------------------------------------------------------------

def mention_targets(author: UUID, mentioned: Sequence[UUID], members: set[UUID], restricted: bool, may_open: set[UUID]) -> list[UUID]:
    """Who an @mention tells: each person once, never the author, only members, and on a restricted ticket only
    those who can open it."""
    return [u for u in dict.fromkeys(mentioned)
            if u != author and u in members and (not restricted or u in may_open)][:MAX_MENTIONS]


def record_mentions(s: TenantSession, ticket_id: UUID, comment_id: UUID, by: tickets.Person, mentioned: Sequence[UUID]) -> list[UUID]:
    """Called once when a comment is posted. Records each mention and hands one event to brief 204."""
    if not mentioned:
        return []
    t = one_or_none(s, "select number, title, restricted, owner_id from ticket where id = :t", t=ticket_id)
    if t is None:
        return []
    members = {r.user_id: r.role for r in rows(s, "select user_id, role from tenant_member where tenant_id = :t", t=s.tenant_id)}
    may_open = {t.owner_id, *(r.user_id for r in rows(s, "select user_id from ticket_assignee where ticket_id = :t", t=ticket_id)),
                *(u for u, role in members.items() if role in ("owner", "admin"))}
    out = mention_targets(by[0], mentioned, set(members), t.restricted, may_open)
    told = [u for u in out if execute(
        s, "insert into ticket_mention (comment_id, user_id, tenant_id, ticket_id, by_name) values (:c, :u, :t, :tk, :n) "
           "on conflict do nothing", c=comment_id, u=u, t=s.tenant_id, tk=ticket_id, n=by[1])]
    if told:
        emit(s, EventIn(event_type="ticket_comment", title=f"{by[1]} mentioned you on #{t.number} {t.title}",
                        dedupe_key=f"mention:{comment_id}", link=f"/tickets/{ticket_id}", ref_id=ticket_id,
                        restricted=t.restricted, assigned_to=told, actor_id=by[0]))
    return told


def my_mentions(s: TenantSession, *, limit: int = 50) -> list[dict[str, Any]]:
    """Comments that named me, newest first. A struck or deleted comment, or a ticket I can no longer open, is gone."""
    return [dict(r._mapping) for r in rows(
        s, "select m.comment_id as id, m.ticket_id, t.number, t.title, m.by_name, m.created_at from ticket_mention m "
           "join ticket t on t.id = m.ticket_id join ticket_event e on e.id = m.comment_id "
           "where m.user_id = :me and e.struck_at is null order by m.created_at desc, m.comment_id limit :n",
        me=s.user_id, n=max(1, min(limit, 200)))]
