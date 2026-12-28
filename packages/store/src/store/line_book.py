"""Line book repository (brief 202): one shared book per plant, with a page per plant, line and machine, plus free pages.

General sections save and publish at once, with every edit kept in history and anyone able to revert. Controlled sections
(settings, recipes, safety, quality specs, SOP steps, PLC versions, substitutions, BOM) change only through a **change
request**: the page keeps showing the approved version until every required team (brief 200) has approved and the
effective date has come. A change request is mirrored as a Management of change request on the line (brief 125,
``store.moc``), so that register stays the audit of record; there is no second approval engine, only the team matrix
that says which teams the one request needs. Nothing is ever hard-deleted, and nothing here writes to a PLC, MES or CMMS.
The rules are in ``line_book_rules`` (pure, unit-tested); there is no LLM here.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import line_book_rules as R
from . import routing
from ._sql import execute, one_or_none, rows
from .errors import StoreNotFound
from .session import TenantSession
from .tenants import TenantForbidden
from .walkdowns import uuid7

Person = tuple[UUID, str]
MAX_PAGES = 500
MAX_SECTIONS = 60
MAX_SEARCH = 40

# Template sections: (type, title). The live facts of a line (brief 196) and machine (brief 197) are NOT copied into the
# page: the links section points at them and the Key facts card reads them when it is shown.
LINE_TEMPLATE = ("announcements", "contacts", "shift_pattern", "settings", "recipe", "safety", "quality_spec", "sop_steps",
                 "how_to", "lessons", "links")
MACHINE_TEMPLATE = ("contacts", "settings", "recipe", "safety", "quality_spec", "plc_version", "substitution", "bom",
                    "how_to", "lessons", "links")
PLANT_TEMPLATE = ("announcements", "contacts", "shift_pattern", "safety", "how_to", "links")


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _now(now: Optional[datetime]) -> datetime:
    return now or datetime.now(timezone.utc)


def _dump(v: Any) -> str:
    return json.dumps(v, default=str)


# ---- settings: the approval matrix ----------------------------------------------------------------------------------

def _teams(s: TenantSession, plant_id: UUID) -> list[dict[str, Any]]:
    """The plant's teams (seeding the defaults once). A default approver team that is missing (EHS) is added empty."""
    teams = routing.config(s, plant_id)["teams"]
    have = {str(t["name"]).lower() for t in teams}
    want = {n for t in R.SECTION_TYPES for n in t.teams}
    missing = sorted(n for n in want if n.lower() not in have)
    for n in missing:
        routing.save_team(s, plant_id, name=n)
    return routing.config(s, plant_id)["teams"] if missing else teams


def _overrides(s: TenantSession, plant_id: UUID) -> dict[str, Any]:
    r = one_or_none(s, "select types from book_setting where plant_id = :p", p=plant_id)
    return dict(_json(r.types)) if r else {}


def type_rules(s: TenantSession, plant_id: UUID) -> dict[str, R.TypeRule]:
    teams = _teams(s, plant_id)
    ov = _overrides(s, plant_id)
    return {t.key: R.resolve_type(t.key, ov, teams) for t in R.SECTION_TYPES}


def settings(s: TenantSession, plant_id: UUID) -> dict[str, Any]:
    teams = _teams(s, plant_id)
    names = {str(t["id"]): t["name"] for t in teams}
    return {"plant_id": plant_id, "source": R.RULES_SOURCE,
            "teams": [{"id": t["id"], "name": t["name"]} for t in teams],
            "types": [{"key": r.key, "label": r.label, "content_kind": r.content_kind, "controlled": r.controlled,
                       "team_ids": [UUID(i) for i in r.team_ids], "team_names": [names[i] for i in r.team_ids if i in names],
                       "ack": r.ack, "hint": r.hint} for r in type_rules(s, plant_id).values()]}


def set_type(s: TenantSession, plant_id: UUID, type_key: str, *, controlled: Optional[bool] = None,
             team_ids: Optional[Sequence[UUID]] = None, ack: Optional[bool] = None) -> dict[str, Any]:
    """Admins: make a type Controlled, change its approving teams or whether people must acknowledge a change.
    Making a Controlled type General is refused here: it is a change request (``request_make_general``)."""
    routing.require_admin(s, "change which sections are controlled")
    rules = type_rules(s, plant_id)
    cur = rules.get(type_key)
    if cur is None:
        raise R.bad(R.TYPE_UNKNOWN, "That section type does not exist.", type=type_key)
    R.check_matrix_edit(controlled, cur.controlled, None if team_ids is None else [str(t) for t in team_ids])
    teams = {str(t["id"]) for t in _teams(s, plant_id)}
    ov = _overrides(s, plant_id)
    o = dict(ov.get(type_key) or {})
    if controlled is not None:
        o["controlled"] = controlled
    if team_ids is not None:
        if any(str(t) not in teams for t in team_ids):
            raise R.bad(R.CONTENT_INVALID, "A team in the list is not a team of this plant.")
        o["team_ids"] = [str(t) for t in team_ids]
    if ack is not None:
        o["ack"] = ack
    if (controlled if controlled is not None else cur.controlled) and not (
            o.get("team_ids") if "team_ids" in o else cur.team_ids):
        raise R.bad(R.NO_APPROVERS, "A Controlled section type needs at least one approving team.")
    ov[type_key] = o
    _save_overrides(s, plant_id, ov)
    return settings(s, plant_id)


def _save_overrides(s: TenantSession, plant_id: UUID, ov: Mapping[str, Any]) -> None:
    execute(s, "insert into book_setting (tenant_id, plant_id, types, updated_by) values (:t, :p, cast(:j as jsonb), :u) "
               "on conflict (tenant_id, plant_id) do update set types = excluded.types, updated_by = excluded.updated_by, "
               "updated_at = now()", t=s.tenant_id, p=plant_id, j=_dump(dict(ov)), u=s.user_id)


# ---- pages ----------------------------------------------------------------------------------------------------------

_PAGE = ("p.id, p.plant_id, p.line_id, p.machine_id, p.kind, p.title, p.owner_id, p.owner_name, p.restricted, p.viewers, "
         "p.archived_at, p.created_by_name, p.created_at, p.updated_at")


def _plant_of(s: TenantSession, *, plant_id: Optional[UUID] = None, line_id: Optional[UUID] = None,
              machine_id: Optional[UUID] = None) -> tuple[UUID, Optional[UUID], Any]:
    if machine_id is not None:
        r = one_or_none(s, "select m.line_id, l.plant_id, m.name from machine m join line l on l.id = m.line_id where m.id = :i", i=machine_id)
        if r is None:
            raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine"})
        return r.plant_id, r.line_id, r
    if line_id is not None:
        r = one_or_none(s, "select id, plant_id, name from line where id = :i", i=line_id)
        if r is None:
            raise StoreNotFound(f"line {line_id} not found", details={"table": "line"})
        return r.plant_id, line_id, r
    r = one_or_none(s, "select id, name from plant where id = :i", i=plant_id)
    if r is None:
        raise StoreNotFound(f"plant {plant_id} not found", details={"table": "plant"})
    return plant_id, None, r  # type: ignore[return-value]


def _insert_page(s: TenantSession, *, plant_id: UUID, kind: str, title: str, by: Person, line_id: Optional[UUID] = None,
                 machine_id: Optional[UUID] = None, owner: Optional[Person] = None, restricted: bool = False,
                 viewers: Sequence[UUID] = ()) -> UUID:
    title = (title or "").strip()
    if not 1 <= len(title) <= 200:
        raise R.bad(R.CONTENT_INVALID, "A page title is 1 to 200 characters.")
    if one_or_none(s, "select count(*) as n from book_page where plant_id = :p", p=plant_id).n >= MAX_PAGES:
        raise R.bad(R.CONTENT_INVALID, f"A plant's book holds up to {MAX_PAGES} pages.")
    pid = uuid7()
    execute(s, "insert into book_page (id, tenant_id, plant_id, line_id, machine_id, kind, title, owner_id, owner_name, "
               "restricted, viewers, created_by, created_by_name) values (:id, :t, :p, :l, :m, :k, :ti, :o, :on, :r, :v, :u, :un)",
            id=pid, t=s.tenant_id, p=plant_id, l=line_id, m=machine_id, k=kind, ti=title,
            o=(owner or by)[0], on=(owner or by)[1], r=restricted, v=list(viewers), u=by[0], un=by[1])
    return pid


def _add_template(s: TenantSession, page_id: UUID, keys: Sequence[str], links: Sequence[Mapping[str, str]]) -> None:
    for i, k in enumerate(keys):
        t = R.TYPES[k]
        content = R.empty_content(t.content_kind)
        version = 0
        if k == "links" and links:
            content = {"items": [{"id": R.new_id(), "label": x["label"], "kind": "url", "ref": "", "url": x["url"]} for x in links]}
            version = 1
        sid = uuid7()
        execute(s, "insert into book_section (id, tenant_id, page_id, position, type, title, content_kind, content, version, "
                   "updated_by_name) values (:id, :t, :pg, :pos, :ty, :ti, :ck, cast(:c as jsonb), :v, :u)",
                id=sid, t=s.tenant_id, pg=page_id, pos=i, ty=k, ti=t.label, ck=t.content_kind, c=_dump(content), v=version,
                u="Racklore template" if version else None)
        if version:
            execute(s, "insert into book_section_version (id, tenant_id, section_id, version, title, content, summary, by_name) "
                       "values (:id, :t, :s, 1, :ti, cast(:c as jsonb), 'Template: live links', 'Racklore template')",
                    id=uuid7(), t=s.tenant_id, s=sid, ti=t.label, c=_dump(content))


def ensure_page(s: TenantSession, by: Person, *, plant_id: Optional[UUID] = None, line_id: Optional[UUID] = None,
                machine_id: Optional[UUID] = None) -> UUID:
    """The plant, line or machine page, made from its template the first time. Idempotent."""
    plant, line, ref = _plant_of(s, plant_id=plant_id, line_id=line_id, machine_id=machine_id)
    kind, col, val = (("machine", "machine_id", machine_id) if machine_id else ("line", "line_id", line_id)
                      if line_id else ("plant", "plant_id", plant_id))
    r = one_or_none(s, f"select id from book_page where kind = :k and {col} = :v", k=kind, v=val)
    if r is not None:
        return r.id
    owner: Optional[Person] = None
    if line_id is not None and machine_id is None:   # the line owner from line main (brief 143) owns the page, shown live
        st = one_or_none(s, "select user_id, display_name from line_steward where line_id = :l and role = 'owner' limit 1", l=line_id)
        owner = (st.user_id, st.display_name) if st else None
    title = {"plant": f"{ref.name} book", "line": f"{ref.name} line book", "machine": f"{ref.name} machine book"}[kind]
    pid = _insert_page(s, plant_id=plant, kind=kind, title=title, by=by, line_id=line, machine_id=machine_id, owner=owner)
    if kind == "plant":
        _add_template(s, pid, PLANT_TEMPLATE, [])
    elif kind == "line":
        _add_template(s, pid, LINE_TEMPLATE, [
            {"label": "Line setup (live)", "url": f"/lines/{line_id}/setup"}, {"label": "Line main", "url": f"/lines/{line_id}/hub"},
            {"label": "Tickets", "url": "/tickets"}, {"label": "Projects", "url": f"/lines/{line_id}/projects"}])
    else:
        _add_template(s, pid, MACHINE_TEMPLATE, [
            {"label": "Machine record (live)", "url": f"/machines/{machine_id}"}, {"label": "Tickets", "url": "/tickets"}])
    return pid


def create_free_page(s: TenantSession, plant_id: UUID, title: str, by: Person, *, restricted: bool = False,
                     viewers: Sequence[UUID] = (), sections: Sequence[str] = ("notes",)) -> UUID:
    _plant_of(s, plant_id=plant_id)
    pid = _insert_page(s, plant_id=plant_id, kind="free", title=title, by=by, restricted=restricted, viewers=viewers)
    _add_template(s, pid, [k for k in sections if k in R.TYPES][:10], [])
    return pid


def update_page(s: TenantSession, page_id: UUID, *, title: Optional[str] = None, owner: Optional[Person] = None,
                restricted: Optional[bool] = None, viewers: Optional[Sequence[UUID]] = None) -> UUID:
    cur = _page_row(s, page_id)
    if title is not None and not 1 <= len(title.strip()) <= 200:
        raise R.bad(R.CONTENT_INVALID, "A page title is 1 to 200 characters.")
    if restricted is not None and cur.kind != "free" and restricted:
        raise R.bad(R.CONTENT_INVALID, "Only free pages can be Restricted: plant, line and machine pages are read by everyone in the plant.")
    execute(s, "update book_page set title = coalesce(:ti, title), owner_id = coalesce(:o, owner_id), owner_name = coalesce(:on, owner_name), "
               "restricted = coalesce(:r, restricted), viewers = coalesce(:v, viewers), updated_at = now() where id = :id",
            id=page_id, ti=title.strip() if title else None, o=owner[0] if owner else None, on=owner[1] if owner else None,
            r=restricted, v=list(viewers) if viewers is not None else None)
    return page_id


def archive_page(s: TenantSession, page_id: UUID, archived: bool = True) -> None:
    cur = _page_row(s, page_id)
    if cur.kind != "free":
        raise R.bad(R.CONTENT_INVALID, "Plant, line and machine pages cannot be archived; free pages can.")
    execute(s, "update book_page set archived_at = case when :a then now() else null end, updated_at = now() where id = :id",
            id=page_id, a=archived)


def _page_row(s: TenantSession, page_id: UUID) -> Any:
    r = one_or_none(s, f"select {_PAGE} from book_page p where p.id = :id", id=page_id)
    if r is None:
        raise StoreNotFound(f"book page {page_id} not found", details={"table": "book_page", "id": str(page_id)})
    return r


def _section_dict(s: TenantSession, r: Any, rules: Mapping[str, R.TypeRule]) -> dict[str, Any]:
    rule = rules.get(r.type)
    open_n = one_or_none(s, "select count(*) as n from book_change where section_id = :i and status in ('draft', 'in_review', "
                            "'changes_requested', 'approved')", i=r.id).n
    return {"id": r.id, "page_id": r.page_id, "position": r.position, "type": r.type, "title": r.title,
            "content_kind": r.content_kind, "content": _json(r.content), "version": r.version,
            "controlled": bool(rule.controlled) if rule else False, "ack": bool(rule.ack) if rule else False,
            "team_names": _team_names(s, rule), "updated_by_name": r.updated_by_name, "updated_at": r.updated_at,
            "open_changes": int(open_n)}


def _team_names(s: TenantSession, rule: Optional[R.TypeRule]) -> list[str]:
    if rule is None or not rule.team_ids:
        return []
    return [r.name for r in rows(s, "select name from team where id = any(:i) order by position", i=[UUID(x) for x in rule.team_ids])]


def get_page(s: TenantSession, page_id: UUID, *, today: Optional[date] = None, now: Optional[datetime] = None) -> dict[str, Any]:
    p = _page_row(s, page_id)
    publish_due(s, p.plant_id, today=today, now=now)
    p = _page_row(s, page_id)
    rules = type_rules(s, p.plant_id)
    secs = rows(s, "select * from book_section where page_id = :p and archived_at is null order by position, created_at", p=page_id)
    return {**_page_dict(s, p), "sections": [_section_dict(s, x, rules) for x in secs]}


def _page_dict(s: TenantSession, p: Any) -> dict[str, Any]:
    place = [x.name for x in rows(s, "select pl.name from plant pl where pl.id = :i", i=p.plant_id)]
    line = one_or_none(s, "select name from line where id = :i", i=p.line_id) if p.line_id else None
    mach = one_or_none(s, "select name, line_id from machine where id = :i", i=p.machine_id) if p.machine_id else None
    if mach is not None and line is None:
        line = one_or_none(s, "select name from line where id = :i", i=mach.line_id)
    path = [{"kind": "plant", "id": p.plant_id, "name": place[0] if place else ""}]
    lid = p.line_id or (mach.line_id if mach else None)
    if line is not None:
        path.append({"kind": "line", "id": lid, "name": line.name})
    if mach is not None:
        path.append({"kind": "machine", "id": p.machine_id, "name": mach.name})
    unacked = one_or_none(s, "select count(distinct user_id) as n from book_ack where required and acked_at is null and page_id = :i", i=p.id).n
    return {"id": p.id, "plant_id": p.plant_id, "line_id": lid, "machine_id": p.machine_id, "kind": p.kind, "title": p.title,
            "owner_id": p.owner_id, "owner_name": p.owner_name, "restricted": p.restricted, "viewers": list(p.viewers or []),
            "archived": p.archived_at is not None, "path": path, "created_by_name": p.created_by_name,
            "created_at": p.created_at, "updated_at": p.updated_at, "unacknowledged": int(unacked)}


def list_pages(s: TenantSession, plant_id: UUID, *, kind: Optional[str] = None, line_id: Optional[UUID] = None,
               include_archived: bool = False) -> list[dict[str, Any]]:
    _plant_of(s, plant_id=plant_id)
    where, params = ["p.plant_id = :p"], {"p": plant_id}
    if kind:
        where.append("p.kind = :k")
        params["k"] = kind
    if line_id:
        where.append("(p.line_id = :l or p.machine_id in (select id from machine where line_id = :l))")
        params["l"] = line_id
    if not include_archived:
        where.append("p.archived_at is null")
    got = rows(s, f"select {_PAGE}, (select count(*) from book_section x where x.page_id = p.id and x.archived_at is null) as sections "
                  f"from book_page p where {' and '.join(where)} order by p.updated_at desc limit :n", n=MAX_PAGES, **params)
    out = []
    for r in got:
        d = _page_dict(s, r)
        d["section_count"] = int(r.sections)
        out.append(d)
    return out


# ---- sections -------------------------------------------------------------------------------------------------------

def _section_row(s: TenantSession, section_id: UUID) -> Any:
    r = one_or_none(s, "select * from book_section where id = :id", id=section_id)
    if r is None:
        raise StoreNotFound(f"book section {section_id} not found", details={"table": "book_section", "id": str(section_id)})
    return r


def get_section(s: TenantSession, section_id: UUID) -> dict[str, Any]:
    r = _section_row(s, section_id)
    p = _page_row(s, r.page_id)
    return _section_dict(s, r, type_rules(s, p.plant_id))


def add_section(s: TenantSession, page_id: UUID, type_key: str, title: Optional[str], by: Person) -> dict[str, Any]:
    """A new, empty section at the end. A Controlled one starts with nothing approved: its first content is a change request."""
    p = _page_row(s, page_id)
    t = R.TYPES.get(type_key)
    if t is None:
        raise R.bad(R.TYPE_UNKNOWN, "That section type does not exist.", type=type_key)
    if one_or_none(s, "select count(*) as n from book_section where page_id = :p and archived_at is null", p=page_id).n >= MAX_SECTIONS:
        raise R.bad(R.CONTENT_INVALID, f"A page holds up to {MAX_SECTIONS} sections.")
    ti = (title or t.label).strip()
    if not 1 <= len(ti) <= 200:
        raise R.bad(R.CONTENT_INVALID, "A section title is 1 to 200 characters.")
    sid = uuid7()
    execute(s, "insert into book_section (id, tenant_id, page_id, position, type, title, content_kind, content, version) "
               "values (:id, :t, :p, (select coalesce(max(position), -1) + 1 from book_section where page_id = :p), :ty, :ti, "
               ":ck, cast(:c as jsonb), 0)", id=sid, t=s.tenant_id, p=page_id, ty=type_key, ti=ti, ck=t.content_kind,
            c=_dump(R.empty_content(t.content_kind)))
    execute(s, "update book_page set updated_at = now() where id = :i", i=page_id)
    return _section_dict(s, _section_row(s, sid), type_rules(s, p.plant_id))


def _rule_for(s: TenantSession, sec: Any) -> tuple[Any, R.TypeRule]:
    p = _page_row(s, sec.page_id)
    rule = type_rules(s, p.plant_id).get(sec.type)
    if rule is None:
        raise R.bad(R.TYPE_UNKNOWN, "This section's type is no longer defined for the plant.")
    return p, rule


def _write_version(s: TenantSession, sec: Any, *, title: str, content: Mapping[str, Any], summary: str, by: Person,
                   change_id: Optional[UUID] = None, reverted_to: Optional[int] = None) -> int:
    v = sec.version + 1
    execute(s, "insert into book_section_version (id, tenant_id, section_id, version, title, content, summary, change_id, "
               "reverted_to, by_id, by_name) values (:id, :t, :s, :v, :ti, cast(:c as jsonb), :su, :ch, :rv, :u, :un)",
            id=uuid7(), t=s.tenant_id, s=sec.id, v=v, ti=title, c=_dump(dict(content)), su=summary[:500], ch=change_id,
            rv=reverted_to, u=by[0], un=by[1])
    execute(s, "update book_section set title = :ti, content = cast(:c as jsonb), version = :v, updated_by_name = :un, "
               "updated_at = now() where id = :id", id=sec.id, ti=title, c=_dump(dict(content)), v=v, un=by[1])
    execute(s, "update book_page set updated_at = now() where id = :i", i=sec.page_id)
    return v


def save_general(s: TenantSession, section_id: UUID, content: Any, by: Person, *, title: Optional[str] = None,
                 base_version: Optional[int] = None, summary: str = "") -> dict[str, Any]:
    """Save a General section at once. A Controlled one is refused: propose a change instead."""
    sec = _section_row(s, section_id)
    p, rule = _rule_for(s, sec)
    if rule.controlled:
        raise R.blocked(R.CONTROLLED, f"{rule.label} is a Controlled section: propose a change and the teams that own it approve it.",
                        section_id=str(section_id), teams=_team_names(s, rule))
    if base_version is not None and base_version != sec.version:
        raise R.blocked(R.VERSION_CONFLICT, "Someone saved this section while you were editing. Reload it and apply your edit again.",
                        current=sec.version)
    new = R.validate_content(sec.content_kind, content)
    ti = (title or sec.title).strip()
    if not 1 <= len(ti) <= 200:
        raise R.bad(R.CONTENT_INVALID, "A section title is 1 to 200 characters.")
    if R.same_content(new, _json(sec.content)) and ti == sec.title:
        return _section_dict(s, sec, type_rules(s, p.plant_id))
    _write_version(s, sec, title=ti, content=new, summary=summary or "Edited", by=by)
    return _section_dict(s, _section_row(s, section_id), type_rules(s, p.plant_id))


def revert(s: TenantSession, section_id: UUID, version: int, by: Person) -> dict[str, Any]:
    """Anyone: put an older version of a General section back (as a new version). Controlled: propose it as a change."""
    sec = _section_row(s, section_id)
    p, rule = _rule_for(s, sec)
    if rule.controlled:
        raise R.blocked(R.CONTROLLED, "A Controlled section is put back through a change request: propose that version.",
                        section_id=str(section_id))
    old = get_version(s, section_id, version)
    _write_version(s, sec, title=old["title"], content=old["content"], summary=f"Reverted to version {version}", by=by,
                   reverted_to=version)
    return _section_dict(s, _section_row(s, section_id), type_rules(s, p.plant_id))


def versions(s: TenantSession, section_id: UUID) -> list[dict[str, Any]]:
    _section_row(s, section_id)
    return [{"version": r.version, "title": r.title, "summary": r.summary, "by_name": r.by_name, "created_at": r.created_at,
             "change_id": r.change_id, "reverted_to": r.reverted_to}
            for r in rows(s, "select version, title, summary, by_name, created_at, change_id, reverted_to from book_section_version "
                             "where section_id = :i order by version desc limit 500", i=section_id)]


def get_version(s: TenantSession, section_id: UUID, version: int) -> dict[str, Any]:
    r = one_or_none(s, "select version, title, content, summary, by_name, created_at from book_section_version "
                       "where section_id = :i and version = :v", i=section_id, v=version)
    if r is None:
        raise StoreNotFound(f"version {version} not found", details={"table": "book_section_version"})
    return {"version": r.version, "title": r.title, "content": _json(r.content), "summary": r.summary, "by_name": r.by_name,
            "created_at": r.created_at}


def diff_versions(s: TenantSession, section_id: UUID, version: int, against: Optional[int] = None) -> dict[str, Any]:
    sec = _section_row(s, section_id)
    new = get_version(s, section_id, version)
    old = get_version(s, section_id, against) if against else (get_version(s, section_id, version - 1) if version > 1 else None)
    d = R.diff_content(sec.content_kind, old["content"] if old else None, new["content"])
    return {**d, "from_version": old["version"] if old else None, "to_version": version}


# ---- change requests ------------------------------------------------------------------------------------------------

_CHANGE = ("c.id, c.plant_id, c.ref, c.kind, c.section_id, c.page_id, c.section_type, c.status, c.title, c.proposed_title, "
           "c.proposed_content, c.base_version, c.reason, c.impact, c.effective_on, c.ticket_id, c.project_id, c.moc_id, "
           "c.attachments, c.required, c.round, c.requested_by, c.requested_by_name, c.created_at, c.submitted_at, "
           "c.decided_at, c.published_at, c.published_version, c.closed_reason, c.updated_at")


def _change_row(s: TenantSession, change_id: UUID) -> Any:
    r = one_or_none(s, f"select {_CHANGE} from book_change c where c.id = :i", i=change_id)
    if r is None:
        raise StoreNotFound(f"change request {change_id} not found", details={"table": "book_change", "id": str(change_id)})
    return r


def _next_ref(s: TenantSession) -> str:
    execute(s, "select pg_advisory_xact_lock(hashtext('book_ref:' || cast(:t as text)))", t=s.tenant_id)
    n = one_or_none(s, "select coalesce(max(substring(ref from 4)::int), 0) as n from book_change where tenant_id = :t", t=s.tenant_id).n
    return f"LB-{n + 1:04d}"


def _impact(v: Any) -> dict[str, list[str]]:
    if v is None:
        return {"lines": [], "machines": [], "shifts": []}
    if not isinstance(v, Mapping):
        raise R.bad(R.CONTENT_INVALID, "Impact lists the lines, machines and shifts it touches.")
    out = {}
    for k in ("lines", "machines", "shifts"):
        items = v.get(k, [])
        if not isinstance(items, list) or len(items) > 50:
            raise R.bad(R.CONTENT_INVALID, f"Impact {k} is a list of up to 50 names.")
        out[k] = [str(x).strip()[:120] for x in items if str(x).strip()]
    return out


def _attachments(v: Any) -> list[dict[str, str]]:
    items = v or []
    if not isinstance(items, list) or len(items) > 20:
        raise R.bad(R.CONTENT_INVALID, "A change can carry up to 20 photos or files.")
    return [{"name": str(x.get("name", ""))[:200], "caption": str(x.get("caption", ""))[:300], "url": str(x.get("url", ""))[:500]}
            for x in items if isinstance(x, Mapping) and x.get("name")]


def _check_links(s: TenantSession, plant_id: UUID, ticket_id: Optional[UUID], project_id: Optional[UUID]) -> None:
    if ticket_id is not None and one_or_none(s, "select 1 as x from ticket where id = :i and plant_id = :p", i=ticket_id, p=plant_id) is None:
        raise R.bad(R.CONTENT_INVALID, "The linked ticket is not in this plant.")
    if project_id is not None and one_or_none(s, "select 1 as x from project where id = :i", i=project_id) is None:
        raise R.bad(R.CONTENT_INVALID, "The linked project does not exist.")


def create_change(s: TenantSession, section_id: UUID, by: Person, *, content: Any, title: Optional[str] = None, reason: str = "",
                  impact: Any = None, effective_on: Optional[date] = None, ticket_id: Optional[UUID] = None,
                  project_id: Optional[UUID] = None, attachments: Any = None, submit: bool = False,
                  now: Optional[datetime] = None) -> dict[str, Any]:
    """Propose a change to a Controlled section: an edited copy, why, what it affects and when it should take effect."""
    sec = _section_row(s, section_id)
    p, rule = _rule_for(s, sec)
    if not rule.controlled:
        raise R.blocked(R.GENERAL, f"{rule.label} is a General section: edit it directly, it saves at once.", section_id=str(section_id))
    new = R.validate_content(sec.content_kind, content)
    ti = (title or sec.title).strip()
    if R.same_content(new, _json(sec.content)) and ti == sec.title:
        raise R.bad(R.NO_CHANGE, "Nothing differs from the approved version.")
    if len(reason.strip()) > 2000:
        raise R.bad(R.CONTENT_INVALID, "The reason can be up to 2000 characters.")
    _check_links(s, p.plant_id, ticket_id, project_id)
    cid = uuid7()
    execute(s, "insert into book_change (id, tenant_id, plant_id, ref, kind, section_id, page_id, section_type, status, title, "
               "proposed_title, proposed_content, base_version, reason, impact, effective_on, ticket_id, project_id, attachments, "
               "requested_by, requested_by_name) values (:id, :t, :p, :ref, 'edit', :s, :pg, :ty, 'draft', :ti, :pt, "
               "cast(:pc as jsonb), :bv, :re, cast(:im as jsonb), :ef, :tk, :pj, cast(:at as jsonb), :u, :un)",
            id=cid, t=s.tenant_id, p=p.plant_id, ref=_next_ref(s), s=section_id, pg=sec.page_id, ty=sec.type,
            ti=f"{p.title}: {ti}"[:300], pt=ti, pc=_dump(new), bv=sec.version, re=reason.strip(), im=_dump(_impact(impact)),
            ef=effective_on, tk=ticket_id, pj=project_id, at=_dump(_attachments(attachments)), u=by[0], un=by[1])
    _event(s, cid, "state", "Draft started", by)
    return submit_change(s, cid, by, now=now) if submit else get_change(s, cid)


def update_change(s: TenantSession, change_id: UUID, by: Person, *, content: Any = None, title: Optional[str] = None,
                  reason: Optional[str] = None, impact: Any = None, effective_on: Optional[date] = None,
                  clear_effective: bool = False, ticket_id: Optional[UUID] = None, project_id: Optional[UUID] = None,
                  attachments: Any = None) -> dict[str, Any]:
    """The requester edits a draft, or a request that came back with changes requested."""
    c = _change_row(s, change_id)
    _own(c, by)
    if c.status not in ("draft", "changes_requested"):
        raise R.blocked(R.BAD_STATE, f"This request is {c.status.replace('_', ' ')}; only a draft can be edited.", status=c.status)
    if c.kind != "edit":
        raise R.blocked(R.BAD_STATE, "A request to make a section type General has nothing to edit.")
    sec = _section_row(s, c.section_id)
    new = R.validate_content(sec.content_kind, content) if content is not None else _json(c.proposed_content)
    _check_links(s, c.plant_id, ticket_id, project_id)
    execute(s, "update book_change set proposed_content = cast(:pc as jsonb), proposed_title = coalesce(:pt, proposed_title), "
               "reason = coalesce(:re, reason), impact = case when cast(:hi as boolean) then cast(:im as jsonb) else impact end, "
               "effective_on = case when cast(:ce as boolean) then null when cast(:ef as date) is not null then cast(:ef as date) else effective_on end, "
               "ticket_id = coalesce(:tk, ticket_id), project_id = coalesce(:pj, project_id), "
               "attachments = case when cast(:ha as boolean) then cast(:at as jsonb) else attachments end, updated_at = now() where id = :id",
            id=change_id, pc=_dump(new), pt=title.strip() if title else None, re=reason.strip() if reason is not None else None,
            hi=impact is not None, im=_dump(_impact(impact)), ce=clear_effective, ef=effective_on, tk=ticket_id, pj=project_id,
            ha=attachments is not None, at=_dump(_attachments(attachments)))
    return get_change(s, change_id)


def _own(c: Any, by: Person) -> None:
    if c.requested_by != by[0]:
        raise R.blocked(R.NOT_YOURS, "Only the person who asked for this change can do that.")


def _event(s: TenantSession, change_id: UUID, kind: str, body: str, by: Person) -> None:
    execute(s, "insert into book_change_event (id, tenant_id, change_id, kind, body, by_id, by_name) values (:id, :t, :c, :k, :b, :u, :n)",
            id=uuid7(), t=s.tenant_id, c=change_id, k=kind, b=body[:4000], u=by[0], n=by[1])


def submit_change(s: TenantSession, change_id: UUID, by: Person, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """Draft (or changes requested) -> In review. The required teams are taken from the plant's matrix now, and the request
    is mirrored as a Management of change request on the line."""
    c = _change_row(s, change_id)
    _own(c, by)
    if c.status not in ("draft", "changes_requested"):
        raise R.blocked(R.BAD_STATE, f"This request is {c.status.replace('_', ' ')}.", status=c.status)
    if c.kind == "edit" and not c.reason.strip():
        raise R.bad(R.REASON_REQUIRED, "Say why the change is needed: the approving teams read it first.")
    rule = type_rules(s, c.plant_id)[c.section_type]
    required = R.required_teams(rule, _teams(s, c.plant_id))
    if not required:
        raise R.bad(R.NO_APPROVERS, f"No team is set to approve {rule.label}. An admin picks the teams in the line book settings.")
    again = c.status == "changes_requested"
    rnd = c.round + 1 if again else c.round
    base = one_or_none(s, "select version from book_section where id = :i", i=c.section_id).version if c.section_id else c.base_version
    execute(s, "update book_change set status = 'in_review', required = cast(:rq as jsonb), round = :r, base_version = :bv, "
               "submitted_at = coalesce(case when :again then null else submitted_at end, :now), updated_at = now() where id = :id",
            id=change_id, rq=_dump(required), r=rnd, bv=base, again=again, now=_now(now))
    _event(s, change_id, "state", ("Resubmitted" if again else "Submitted") + " for review by " + ", ".join(r["name"] for r in required), by)
    _mirror_moc(s, change_id, by)
    return get_change(s, change_id)


def _mirror_moc(s: TenantSession, change_id: UUID, by: Person) -> None:
    """One Management of change request per change (brief 125). Skipped, with a note, when the page has no line or machine."""
    from . import moc
    c = _change_row(s, change_id)
    if c.moc_id is not None:
        return
    pg = _page_row(s, c.page_id) if c.page_id else None
    line_id = pg.line_id if pg is not None else None
    machine_ids: list[UUID] = []
    if pg is not None and pg.machine_id is not None:
        m = one_or_none(s, "select line_id from machine where id = :i", i=pg.machine_id)
        line_id, machine_ids = m.line_id, [pg.machine_id]
    elif line_id is not None:
        machine_ids = [r.id for r in rows(s, "select id from machine where line_id = :l order by name limit 50", l=line_id)]
    if line_id is None or not machine_ids:
        _event(s, change_id, "state", "No line or machine on this page, so there is no Management of change entry; the approvals here are the record.", by)
        return
    rule = R.TYPES[c.section_type]
    m = moc.create_request(s, moc.MocIn(
        line_id=line_id, machine_ids=machine_ids, kind=rule.moc_kind, title=c.title[:300],
        reason=(c.reason or "Line book change")[:2000], requester_name=by[1],
        rollback_plan=f"Put back version {c.base_version} of the section: the line book keeps every version."))
    moc.submit(s, m.id, routing={"source": "Line book approval matrix", "teams": _json(c.required) if not isinstance(c.required, list) else c.required},
               safety=c.section_type == "safety", safety_matched=["line book safety section"] if c.section_type == "safety" else [])
    execute(s, "update book_change set moc_id = :m where id = :id", m=m.id, id=change_id)
    _event(s, change_id, "state", f"Recorded as {m.ref} in the Management of change register.", by)


def _team_people(s: TenantSession, team_id: UUID) -> tuple[set[UUID], bool]:
    members = {r.user_id for r in rows(s, "select user_id from team_member where team_id = :t", t=team_id)}
    lead = one_or_none(s, "select lead_id from team where id = :t", t=team_id)
    if lead and lead.lead_id:
        members.add(lead.lead_id)
    return members, bool(members)


def my_team_ids(s: TenantSession, plant_id: UUID) -> set[str]:
    got = rows(s, "select t.id from team t where t.plant_id = :p and (t.lead_id = :u or exists "
                  "(select 1 from team_member m where m.team_id = t.id and m.user_id = :u))", p=plant_id, u=s.user_id)
    return {str(r.id) for r in got}


def decide(s: TenantSession, change_id: UUID, team_id: UUID, decision: str, by: Person, *, comment: str = "",
           now: Optional[datetime] = None, today: Optional[date] = None) -> dict[str, Any]:
    """A required team answers: approve, reject (with a reason) or ask for changes (with what to change)."""
    if decision not in R.DECISIONS:
        raise R.bad(R.CONTENT_INVALID, "Decide with approve, reject or changes.")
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
    why = R.can_decide(user_id=str(by[0]), requester_id=str(c.requested_by) if c.requested_by else None,
                       is_lead_or_member=by[0] in people, team_has_people=has_people, is_admin=routing.is_admin(s))
    if why is not None:
        raise (R.blocked(R.OWN_CHANGE, why) if by[0] == c.requested_by else TenantForbidden(why, details={"book_code": R.NOT_AN_APPROVER}))
    execute(s, "insert into book_change_decision (id, tenant_id, change_id, round, team_id, team_name, decision, comment, by_id, by_name) "
               "values (:id, :t, :c, :r, :tm, :tn, :d, :co, :u, :n)", id=uuid7(), t=s.tenant_id, c=change_id, r=c.round, tm=team_id,
            tn=team["name"], d=decision, co=comment or None, u=by[0], n=by[1])
    verb = {"approve": "approved", "reject": "rejected", "changes": "asked for changes"}[decision]
    _event(s, change_id, "state", f"{team['name']} {verb}" + (f": {comment}" if comment else ""), by)
    ev = R.evaluate(required, _decisions(s, change_id, c.round))
    _moc_follow(s, c, decision, team["name"], comment, by, ev.state)
    if ev.state == "rejected":
        execute(s, "update book_change set status = 'rejected', decided_at = now(), closed_reason = :r, updated_at = now() where id = :i",
                i=change_id, r=comment)
    elif ev.state == "changes":
        execute(s, "update book_change set status = 'changes_requested', updated_at = now() where id = :i", i=change_id)
    elif ev.state == "approved":
        execute(s, "update book_change set status = 'approved', decided_at = now(), updated_at = now() where id = :i", i=change_id)
        _event(s, change_id, "state", "Every required team approved", by)
        _publish_if_due(s, change_id, today=today, now=now, by=by)
    return get_change(s, change_id)


def _moc_follow(s: TenantSession, c: Any, decision: str, team_name: str, comment: str, by: Person, state: str) -> None:
    """Carry each answer to the mirrored Management of change request; it is approved when the last team approves."""
    from . import moc
    if c.moc_id is None:
        return
    cur = moc.get_request(s, c.moc_id)
    if cur.status != "review":
        return
    note = f"{team_name}: " + (comment or "approved")
    if decision == "changes":
        moc.record_decision(s, c.moc_id, "comment", approver_name=by[1], comment=note, covering_for=None, new_status=None)
    else:
        moc.record_decision(s, c.moc_id, "approve" if decision == "approve" else "reject", approver_name=by[1], comment=note,
                            covering_for=None, new_status="rejected" if decision == "reject" else ("approved" if state == "approved" else None))


def _decisions(s: TenantSession, change_id: UUID, rnd: int) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in rows(s, "select team_id, team_name, decision, comment, by_name, created_at from book_change_decision "
                                              "where change_id = :c and round = :r order by created_at, id", c=change_id, r=rnd)]


def comment(s: TenantSession, change_id: UUID, by: Person, text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not 1 <= len(text) <= 4000:
        raise R.bad(R.CONTENT_INVALID, "A comment is 1 to 4000 characters.")
    _change_row(s, change_id)
    _event(s, change_id, "comment", text, by)
    return get_change(s, change_id)


def withdraw(s: TenantSession, change_id: UUID, by: Person, reason: str = "") -> dict[str, Any]:
    c = _change_row(s, change_id)
    _own(c, by)
    if c.status not in ("draft", "in_review", "changes_requested"):
        raise R.blocked(R.BAD_STATE, f"This request is {c.status.replace('_', ' ')}; it cannot be withdrawn.", status=c.status)
    execute(s, "update book_change set status = 'withdrawn', closed_reason = :r, updated_at = now() where id = :i",
            i=change_id, r=reason.strip() or "Withdrawn by the requester")
    _event(s, change_id, "state", "Withdrawn" + (f": {reason.strip()}" if reason.strip() else ""), by)
    return get_change(s, change_id)


def _publish_if_due(s: TenantSession, change_id: UUID, *, today: Optional[date], now: Optional[datetime], by: Person) -> None:
    c = _change_row(s, change_id)
    if c.status != "approved":
        return
    day = today or _now(now).date()
    if R.publish_state(c.effective_on, day) == "publish":
        _publish(s, c, by, now=now)


def publish_due(s: TenantSession, plant_id: UUID, *, today: Optional[date] = None, now: Optional[datetime] = None) -> int:
    """Publish approved changes whose effective date has come. Safe to call often; every page read does."""
    day = today or _now(now).date()
    n = 0
    for r in rows(s, "select id, requested_by, requested_by_name from book_change where plant_id = :p and status = 'approved' "
                     "and effective_on is not null and effective_on <= :d order by effective_on, created_at", p=plant_id, d=day):
        _publish(s, _change_row(s, r.id), (r.requested_by or s.user_id, r.requested_by_name), now=now)
        n += 1
    return n


def _publish(s: TenantSession, c: Any, by: Person, *, now: Optional[datetime] = None) -> None:
    if c.kind == "make_general":
        ov = _overrides(s, c.plant_id)
        o = dict(ov.get(c.section_type) or {})
        o["controlled"] = False
        ov[c.section_type] = o
        _save_overrides(s, c.plant_id, ov)
        execute(s, "update book_change set status = 'published', published_at = :n, updated_at = now() where id = :i", i=c.id, n=_now(now))
        _event(s, c.id, "state", f"{R.TYPES[c.section_type].label} is now a General section type", by)
        return
    sec = _section_row(s, c.section_id)
    if sec.version != c.base_version:   # another approved change was published first: never overwrite it silently
        execute(s, "update book_change set status = 'changes_requested', updated_at = now() where id = :i", i=c.id)
        _event(s, c.id, "state", f"Version {sec.version} was published while this was in review. Update the proposal against it and "
                                 "resubmit; the teams approve again.", by)
        return
    content = _json(c.proposed_content)
    title = c.proposed_title or sec.title
    v = _write_version(s, sec, title=title, content=content, summary=(c.reason or "Approved change")[:500], by=(c.requested_by or by[0], c.requested_by_name),
                       change_id=c.id)
    execute(s, "update book_change set status = 'published', published_at = :n, published_version = :v, updated_at = now() where id = :i",
            i=c.id, v=v, n=_now(now))
    _event(s, c.id, "state", f"Published as version {v}", by)
    _notify_people(s, c, sec, v, title)


def _affected_people(s: TenantSession, c: Any, sec: Any) -> list[Person]:
    """People on the line's teams: the teams that approved plus the teams that own its machines (brief 200)."""
    pg = _page_row(s, sec.page_id)
    team_ids = {UUID(str(r["team_id"])) for r in _json(c.required)}
    line_id = pg.line_id
    machines: list[UUID] = []
    if pg.machine_id:
        machines = [pg.machine_id]
        line_id = one_or_none(s, "select line_id from machine where id = :i", i=pg.machine_id).line_id
    elif line_id:
        machines = [r.id for r in rows(s, "select id from machine where line_id = :l", l=line_id)]
    if machines:
        team_ids |= {r.team_id for r in rows(s, "select distinct team_id from machine_owner where machine_id = any(:m)", m=machines)}
    people: dict[UUID, str] = {}
    for r in rows(s, "select user_id, user_name from team_member where team_id = any(:t)", t=list(team_ids)):
        people[r.user_id] = r.user_name
    for r in rows(s, "select t.lead_id as user_id, u.user_name from team t join team_member u on u.team_id = t.id and u.user_id = t.lead_id "
                     "where t.id = any(:t)", t=list(team_ids)):
        people[r.user_id] = r.user_name
    people.pop(c.requested_by, None)
    return list(people.items())


def _notify_people(s: TenantSession, c: Any, sec: Any, version: int, title: str) -> None:
    rule = type_rules(s, c.plant_id)[sec.type]
    pg = _page_row(s, sec.page_id)
    line_id = pg.line_id or (one_or_none(s, "select line_id from machine where id = :i", i=pg.machine_id).line_id if pg.machine_id else None)
    place = pg.title if pg.kind == "free" else _page_dict(s, pg)["path"][-1]["name"]
    head = f"Changed: {place} · {title}"[:300]
    for uid, uname in _affected_people(s, c, sec):
        execute(s, "insert into book_ack (id, tenant_id, plant_id, page_id, section_id, line_id, version, change_id, user_id, user_name, "
                   "headline, required) values (:id, :t, :p, :pg, :s, :l, :v, :c, :u, :n, :h, :rq) "
                   "on conflict (section_id, version, user_id) do nothing", id=uuid7(), t=s.tenant_id, p=c.plant_id, pg=sec.page_id,
                s=sec.id, l=line_id, v=version, c=c.id, u=uid, n=uname, h=head, rq=rule.ack)


def request_make_general(s: TenantSession, plant_id: UUID, type_key: str, by: Person, reason: str, *,
                         now: Optional[datetime] = None) -> dict[str, Any]:
    """Turning a Controlled section type into General is itself a change: the teams that approve it today approve this."""
    routing.require_admin(s, "ask to make a section type General")
    rule = type_rules(s, plant_id).get(type_key)
    if rule is None:
        raise R.bad(R.TYPE_UNKNOWN, "That section type does not exist.", type=type_key)
    if not rule.controlled:
        raise R.blocked(R.GENERAL, f"{rule.label} is already General.")
    if not reason.strip():
        raise R.bad(R.REASON_REQUIRED, "Say why it should stop needing approval.")
    required = R.required_teams(rule, _teams(s, plant_id))
    if not required:
        raise R.bad(R.NO_APPROVERS, f"No team is set to approve {rule.label}.")
    dup = one_or_none(s, "select id from book_change where plant_id = :p and kind = 'make_general' and section_type = :t and status = 'in_review'",
                      p=plant_id, t=type_key)
    if dup is not None:
        return get_change(s, dup.id)
    cid = uuid7()
    execute(s, "insert into book_change (id, tenant_id, plant_id, ref, kind, section_type, status, title, reason, required, "
               "requested_by, requested_by_name, submitted_at) values (:id, :t, :p, :ref, 'make_general', :ty, 'in_review', :ti, :re, "
               "cast(:rq as jsonb), :u, :un, :now)", id=cid, t=s.tenant_id, p=plant_id, ref=_next_ref(s), ty=type_key,
            ti=f"Make {rule.label} a General section type", re=reason.strip(), rq=_dump(required), u=by[0], un=by[1], now=_now(now))
    _event(s, cid, "state", "Submitted for review by " + ", ".join(r["name"] for r in required), by)
    return get_change(s, cid)


def _change_dict(s: TenantSession, c: Any, *, detail: bool = False) -> dict[str, Any]:
    required = _json(c.required) or []
    ev = R.evaluate(required, _decisions(s, c.id, c.round)) if required else R.Evaluation("unrouted", [], [])
    mine = my_team_ids(s, c.plant_id)
    sec = one_or_none(s, "select title, content_kind, version from book_section where id = :i", i=c.section_id) if c.section_id else None
    pg = one_or_none(s, "select title, kind, line_id, machine_id from book_page where id = :i", i=c.page_id) if c.page_id else None
    moc = one_or_none(s, "select ref, status from moc_request where id = :i", i=c.moc_id) if c.moc_id else None
    out = {"id": c.id, "plant_id": c.plant_id, "ref": c.ref, "kind": c.kind, "section_id": c.section_id, "page_id": c.page_id,
           "page_title": pg.title if pg else None, "section_title": sec.title if sec else None, "section_type": c.section_type,
           "section_label": R.TYPES[c.section_type].label, "status": c.status, "title": c.title, "reason": c.reason,
           "base_version": c.base_version, "current_version": sec.version if sec else None, "effective_on": c.effective_on,
           "impact": _json(c.impact), "ticket_id": c.ticket_id, "project_id": c.project_id, "moc_id": c.moc_id,
           "moc_ref": moc.ref if moc else None, "moc_status": moc.status if moc else None,
           "attachments": _json(c.attachments), "round": c.round, "requested_by": c.requested_by,
           "requested_by_name": c.requested_by_name, "created_at": c.created_at, "submitted_at": c.submitted_at,
           "decided_at": c.decided_at, "published_at": c.published_at, "published_version": c.published_version,
           "closed_reason": c.closed_reason, "updated_at": c.updated_at,
           "teams": [{"team_id": UUID(t.team_id), "name": t.name, "state": t.state, "by_name": t.by_name, "comment": t.comment,
                      "at": t.at, "mine": t.team_id in mine} for t in ev.teams],
           "approval": ev.state, "pending": ev.pending,
           "waiting_for_me": c.status == "in_review" and c.requested_by != s.user_id and any(
               t.state == "pending" and t.team_id in mine for t in ev.teams),
           "mine": c.requested_by == s.user_id}
    if detail:
        out["events"] = [{"id": e.id, "kind": e.kind, "body": e.body, "by_id": e.by_id, "by_name": e.by_name, "created_at": e.created_at}
                         for e in rows(s, "select id, kind, body, by_id, by_name, created_at from book_change_event "
                                          "where change_id = :c order by created_at, id", c=c.id)]
        out["decisions"] = [{**d, "team_id": d["team_id"]} for d in _decisions(s, c.id, c.round)]
        if sec is not None:
            old = _json(one_or_none(s, "select content from book_section where id = :i", i=c.section_id).content)
            out["proposed_content"] = _json(c.proposed_content)
            out["proposed_title"] = c.proposed_title
            out["content_kind"] = sec.content_kind
            out["approved_content"] = old
            out["diff"] = R.diff_content(sec.content_kind, old if c.status != "published" else _version_before(s, c), _json(c.proposed_content))
            out["stale"] = c.status not in ("published", "rejected", "withdrawn") and sec.version != c.base_version
    return out


def _version_before(s: TenantSession, c: Any) -> Optional[dict[str, Any]]:
    """For a published change: the content it replaced (the version just before the one it published)."""
    if not c.published_version or c.published_version < 2:
        return None
    r = one_or_none(s, "select content from book_section_version where section_id = :s and version = :v", s=c.section_id, v=c.published_version - 1)
    return _json(r.content) if r else None


def get_change(s: TenantSession, change_id: UUID) -> dict[str, Any]:
    return _change_dict(s, _change_row(s, change_id), detail=True)


def list_changes(s: TenantSession, plant_id: UUID, *, status: Optional[str] = None, section_id: Optional[UUID] = None,
                 page_id: Optional[UUID] = None, line_id: Optional[UUID] = None, waiting_for_me: bool = False,
                 mine: bool = False, limit: int = 100) -> list[dict[str, Any]]:
    publish_due(s, plant_id)
    where, params = ["c.plant_id = :p"], {"p": plant_id}
    if status == "open":
        where.append("c.status in ('draft', 'in_review', 'changes_requested', 'approved')")
    elif status:
        where.append("c.status = :st")
        params["st"] = status
    if section_id:
        where.append("c.section_id = :sec")
        params["sec"] = section_id
    if page_id:
        where.append("c.page_id = :pg")
        params["pg"] = page_id
    if line_id:
        where.append("c.page_id in (select id from book_page where line_id = :l or machine_id in (select id from machine where line_id = :l))")
        params["l"] = line_id
    if mine:
        where.append("c.requested_by = :me")
        params["me"] = s.user_id
    got = rows(s, f"select {_CHANGE} from book_change c where {' and '.join(where)} order by c.updated_at desc limit :n",
               n=max(1, min(limit, 200)), **params)
    out = [_change_dict(s, c) for c in got]
    return [c for c in out if c["waiting_for_me"]] if waiting_for_me else out


def reminders(s: TenantSession, plant_id: UUID, *, now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Requests in review for a day or more: who has not answered yet, and (after three days) who it escalates to. Nothing is
    sent from here: the notification channels of brief 200 pick these up."""
    out = []
    n = _now(now)
    for c in list_changes(s, plant_id, status="in_review"):
        level = R.reminders_due(c["submitted_at"], n)
        if level == "none":
            continue
        pending_ids = [t["team_id"] for t in c["teams"] if t["state"] == "pending"]
        leads = [r.user_name for r in rows(s, "select m.user_name from team t join team_member m on m.team_id = t.id and m.user_id = t.lead_id "
                                              "where t.id = any(:i)", i=pending_ids)] if pending_ids else []
        out.append({"change_id": c["id"], "ref": c["ref"], "title": c["title"], "level": level, "waiting_teams": c["pending"],
                    "remind": leads, "escalate_to": [r.owner_name for r in rows(
                        s, "select owner_name from book_page where id = :i and owner_name is not null", i=c["page_id"])] if level == "escalate" and c["page_id"] else [],
                    "submitted_at": c["submitted_at"]})
    return out


# ---- acknowledgements -----------------------------------------------------------------------------------------------

def my_acks(s: TenantSession, *, pending_only: bool = True) -> list[dict[str, Any]]:
    got = rows(s, "select id, page_id, section_id, line_id, version, change_id, headline, required, created_at, seen_at, acked_at "
                  "from book_ack where user_id = :u" + (" and acked_at is null" if pending_only else "") +
                  " order by required desc, created_at desc limit 200", u=s.user_id)
    return [dict(r._mapping) for r in got]


def acknowledge(s: TenantSession, ack_id: UUID) -> dict[str, Any]:
    r = one_or_none(s, "select id, user_id from book_ack where id = :i", i=ack_id)
    if r is None or r.user_id != s.user_id:
        raise StoreNotFound(f"acknowledgement {ack_id} not found")
    execute(s, "update book_ack set acked_at = coalesce(acked_at, now()), seen_at = coalesce(seen_at, now()) where id = :i", i=ack_id)
    return [a for a in my_acks(s, pending_only=False) if a["id"] == ack_id][0]


def unacknowledged(s: TenantSession, *, line_id: Optional[UUID] = None, page_id: Optional[UUID] = None) -> dict[str, Any]:
    where, params = ["required", "acked_at is null"], {}
    if line_id:
        where.append("line_id = :l")
        params["l"] = line_id
    if page_id:
        where.append("page_id = :pg")
        params["pg"] = page_id
    got = rows(s, f"select user_id, user_name, headline, created_at, section_id, version from book_ack where {' and '.join(where)} "
                  "order by created_at limit 200", **params)
    people = sorted({r.user_name for r in got})
    return {"count": len({r.user_id for r in got}), "people": people,
            "items": [{"user_id": r.user_id, "user_name": r.user_name, "headline": r.headline, "since": r.created_at} for r in got]}


# ---- overview, key facts, search, audit -----------------------------------------------------------------------------

def overview(s: TenantSession, plant_id: UUID, *, now: Optional[datetime] = None) -> dict[str, Any]:
    _plant_of(s, plant_id=plant_id)
    publish_due(s, plant_id, now=now)
    pages = list_pages(s, plant_id)
    recent = rows(s, "select v.section_id, v.version, v.summary, v.by_name, v.created_at, sec.title as section_title, sec.page_id, "
                     "pg.title as page_title from book_section_version v join book_section sec on sec.id = v.section_id "
                     "join book_page pg on pg.id = sec.page_id where pg.plant_id = :p order by v.created_at desc limit 12", p=plant_id)
    ann = rows(s, "select sec.id, sec.title, sec.content, sec.updated_at, sec.updated_by_name, sec.page_id, pg.title as page_title "
                  "from book_section sec join book_page pg on pg.id = sec.page_id where pg.plant_id = :p and sec.type = 'announcements' "
                  "and sec.version > 0 and sec.archived_at is null and pg.archived_at is null order by sec.updated_at desc limit 8", p=plant_id)
    return {"plant_id": plant_id, "pages": pages,
            "recent": [dict(r._mapping) for r in recent],
            "announcements": [{"section_id": r.id, "page_id": r.page_id, "page_title": r.page_title, "text": _json(r.content).get("text", ""),
                               "updated_at": r.updated_at, "by_name": r.updated_by_name} for r in ann if _json(r.content).get("text", "").strip()],
            "waiting_for_you": list_changes(s, plant_id, status="in_review", waiting_for_me=True),
            "my_acks": my_acks(s), "reminders": reminders(s, plant_id, now=now)}


def key_facts(s: TenantSession, page_id: UUID) -> dict[str, Any]:
    """The few most important facts of a line or machine page, read from the approved sections and the live records."""
    p = _page_row(s, page_id)
    secs = {r.type: r for r in rows(s, "select * from book_section where page_id = :p and archived_at is null order by position", p=page_id)}
    lid = p.line_id or (one_or_none(s, "select line_id from machine where id = :i", i=p.machine_id).line_id if p.machine_id else None)

    def first_line(t: str) -> Optional[str]:
        sec = secs.get(t)
        if sec is None or sec.version == 0:
            return None
        txt = R.content_text(sec.content_kind, _json(sec.content)).strip()
        return txt.splitlines()[0][:160] if txt else None

    contacts = secs.get("contacts")
    people = _json(contacts.content).get("people", []) if contacts is not None else []
    owner = p.owner_name
    if lid:
        st = one_or_none(s, "select display_name from line_steward where line_id = :l and role = 'owner' limit 1", l=lid)
        owner = owner or (st.display_name if st else None)
    open_n = one_or_none(s, "select count(*) as n from book_change where page_id = :p and status in ('draft', 'in_review', 'changes_requested', 'approved')", p=page_id).n
    facts = [
        {"key": "owner", "label": "Owner", "value": owner},
        {"key": "shift_contacts", "label": "Shift contacts", "value": "; ".join(
            f"{c['name']} ({c['shift']})" if c.get("shift") else c["name"] for c in people[:3]) or None},
        {"key": "recipe", "label": "Current recipe", "value": first_line("recipe")},
        {"key": "settings", "label": "Key setpoint", "value": first_line("settings")},
        {"key": "safety", "label": "Safety notes", "value": first_line("safety")},
        {"key": "quality", "label": "Quality limits", "value": first_line("quality_spec")},
        {"key": "open_changes", "label": "Open change requests", "value": str(int(open_n))},
        {"key": "unacknowledged", "label": "Not yet acknowledged", "value": str(unacknowledged(s, page_id=page_id)["count"])},
    ]
    return {"page_id": page_id, "title": p.title, "facts": facts, "updated_at": p.updated_at,
            "unacknowledged": unacknowledged(s, page_id=page_id)["count"], "open_changes": int(open_n)}


def search(s: TenantSession, plant_id: UUID, q: str, *, limit: int = MAX_SEARCH) -> list[dict[str, Any]]:
    """Page titles and section text (Ctrl K). The approved text only, never a draft."""
    q = (q or "").strip()
    if len(q) < 2:
        return []
    _plant_of(s, plant_id=plant_id)
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    out: list[dict[str, Any]] = []
    for r in rows(s, "select id, title, kind from book_page where plant_id = :p and archived_at is null and title ilike :q order by updated_at desc limit :n",
                  p=plant_id, q=like, n=limit):
        out.append({"type": "page", "page_id": r.id, "section_id": None, "page_title": r.title, "section_title": None, "snippet": r.title})
    for r in rows(s, "select sec.id, sec.page_id, sec.title, sec.content_kind, sec.content, pg.title as page_title from book_section sec "
                     "join book_page pg on pg.id = sec.page_id where pg.plant_id = :p and pg.archived_at is null and sec.archived_at is null "
                     "and sec.version > 0 and (sec.title ilike :q or sec.content::text ilike :q) order by sec.updated_at desc limit :n",
                  p=plant_id, q=like, n=limit):
        text = R.content_text(r.content_kind, _json(r.content))
        if q.lower() in text.lower() or q.lower() in r.title.lower():
            out.append({"type": "section", "page_id": r.page_id, "section_id": r.id, "page_title": r.page_title,
                        "section_title": r.title, "snippet": R.snippet(text or r.title, q)})
    return out[:limit]


def audit_rows(s: TenantSession, plant_id: UUID, *, page_id: Optional[UUID] = None) -> list[dict[str, Any]]:
    """Who changed what, who approved it and when it was published: every version and every decision, oldest first."""
    _plant_of(s, plant_id=plant_id)
    pg = "and pg.id = :pg" if page_id else ""
    params: dict[str, Any] = {"p": plant_id, **({"pg": page_id} if page_id else {})}
    out: list[dict[str, Any]] = []
    for r in rows(s, "select v.created_at, pg.title as page, sec.title as section, v.version, v.summary, v.by_name, v.reverted_to, "
                     "c.ref from book_section_version v join book_section sec on sec.id = v.section_id join book_page pg on pg.id = sec.page_id "
                     f"left join book_change c on c.id = v.change_id where pg.plant_id = :p {pg} order by v.created_at", **params):
        kind = "Published (approved change)" if r.ref else ("Reverted" if r.reverted_to else "Saved (general edit)")
        out.append({"at": r.created_at, "page": r.page, "section": r.section, "event": kind, "version": r.version,
                    "who": r.by_name, "detail": r.summary, "change_ref": r.ref})
    for r in rows(s, "select e.created_at, pg.title as page, sec.title as section, e.kind, e.body, e.by_name, c.ref, c.title as ctitle, c.published_version "
                     "from book_change_event e join book_change c on c.id = e.change_id left join book_section sec on sec.id = c.section_id "
                     "left join book_page pg on pg.id = c.page_id where c.plant_id = :p " + ("and c.page_id = :pg " if page_id else "") +
                     "order by e.created_at", **params):
        out.append({"at": r.created_at, "page": r.page or "(setting)", "section": r.section or r.ctitle,
                    "event": "Change request: comment" if r.kind == "comment" else "Change request", "version": r.published_version,
                    "who": r.by_name, "detail": r.body, "change_ref": r.ref})
    out.sort(key=lambda x: x["at"])
    return out
