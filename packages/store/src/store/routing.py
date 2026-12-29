"""Teams, routing and access (brief 200, migration 0200). Builds on the tickets of brief 195: one ticket model.

Role decides what you see; team decides what lands on you. Routing is deterministic and visible, never an AI:

  kind + fault code -> team (first matching rule), then inside the team the owner of the machine on the current
  shift, then its backup, then the team lead. The reason is kept on the ticket ("Controls · Ravi (owns Capper, night
  shift) · rule: servo fault F-4xx"). The pure rules below are the same ones the web demo runs
  (apps/web/features/action-routing); both are unit-tested.

Escalation: a high or urgent item nobody accepted within the plant's window (30 minutes by default) goes to the
backup, then the team lead, then the line owner, one step per window. A hand-off to another team can ask for a
sign-off; the ticket cannot close until every sign-off is released (``open_signoffs``, checked by ``tickets.set_status``).

Links: the shift board token (one live per plant, revocable) and guest links (one ticket, read and comment, at most
14 days). Only a SHA-256 of the token is stored; the plaintext is returned once. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

Person = tuple[UUID, str]

DEFAULT_TEAMS = ("Maintenance", "Controls", "Quality", "Rework", "Production", "Engineering")
DEFAULT_SHIFTS = [
    {"id": "day", "label": "day shift", "start": "06:00", "end": "14:00"},
    {"id": "evening", "label": "evening shift", "start": "14:00", "end": "22:00"},
    {"id": "night", "label": "night shift", "start": "22:00", "end": "06:00"},
]
# (label, kinds, fault patterns, team name): the rules a new plant starts with. Same list as the web default.
DEFAULT_RULES: list[tuple[str, list[str], list[str], str]] = [
    ("quality hold", ["quality_hold"], [], "Quality"),
    ("rework", ["rework"], [], "Rework"),
    ("servo fault F-4xx", [], ["F-4*", "SERVO*", "DRIVE*"], "Controls"),
    ("PLC or network fault", [], ["PLC*", "COMM*", "NET*", "F-5*"], "Controls"),
    ("controls check", ["controls_check"], [], "Controls"),
    ("reject rate or spec deviation", [], ["REJECT*", "SPEC*", "QC*"], "Quality"),
    ("parts on hold", [], ["HOLD*"], "Rework"),
    ("mechanical fault", [], ["MECH*", "JAM*", "F-1*", "F-2*", "F-3*"], "Maintenance"),
    ("improvement", ["improvement"], [], "Engineering"),
    ("work order", ["work_order"], [], "Maintenance"),
]
ESCALATING = ("urgent", "high")
MAX_GUEST_DAYS = 14
MAX_TEAMS = 30
MAX_RULES = 100
TOKEN_PREFIX = "rlk_"
TICKET_KINDS = ("work_order", "quality_hold", "rework", "controls_check", "follow_up", "improvement")

# Stable codes the API maps (docs/error-codes.md).
SIGNOFF_REQUIRED = "TICKET_SIGNOFF_REQUIRED"
SIGNOFF_TEAM_ONLY = "ROUTING_SIGNOFF_TEAM_ONLY"
LINK_INVALID = "ACCESS_LINK_INVALID"


def _bad(code: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"routing_code": code, **details})


# ---- pure rules (no database) ---------------------------------------------------------------------------------------

def pattern_matches(pattern: str, code: str) -> bool:
    """``*`` ends a family: ``F-4*`` matches ``f-401``. Case is ignored; an empty pattern or code never matches."""
    p, c = pattern.strip().lower(), code.strip().lower()
    if not p or not c:
        return False
    return c.startswith(p[:-1]) if p.endswith("*") else c == p


def match_rule(rules: Sequence[Mapping[str, Any]], kind: str, fault_code: Optional[str]) -> Optional[Mapping[str, Any]]:
    """First rule that matches. A rule with kinds needs that kind; one with patterns needs a matching code; both need both."""
    for r in rules:
        kinds, pats = list(r.get("kinds") or []), list(r.get("fault_patterns") or [])
        if not kinds and not pats:
            continue
        if kinds and kind not in kinds:
            continue
        if pats and not (fault_code and any(pattern_matches(p, fault_code) for p in pats)):
            continue
        return r
    return None


def _mins(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def shift_at(shifts: Sequence[Mapping[str, Any]], at: datetime) -> Optional[Mapping[str, Any]]:
    """The shift a local time falls in. A shift may run past midnight (22:00 to 06:00)."""
    now = at.hour * 60 + at.minute
    for s in shifts:
        a, b = _mins(s["start"]), _mins(s["end"])
        if a == b or (a < b and a <= now < b) or (a > b and (now >= a or now < b)):
            return s
    return None


def _owner_entry(owners: Sequence[Mapping[str, Any]], team_id: Any, machine_id: Any, shift: Optional[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    mine = [o for o in owners if machine_id and str(o["machine_id"]) == str(machine_id) and str(o["team_id"]) == str(team_id)]
    return next((o for o in mine if shift and o["shift_id"] == shift["id"]), None) or next((o for o in mine if o["shift_id"] == "*"), None)


def pick_person(owners: Sequence[Mapping[str, Any]], team: Mapping[str, Any], machine_id: Optional[UUID | str],
                shift: Optional[Mapping[str, Any]], unavailable: Sequence[UUID | str] = (),
                skip: Sequence[UUID | str] = ()) -> tuple[Optional[Person], Optional[str]]:
    """Inside a team: the machine's owner on this shift, then its backup, then the lead. Skips anyone off or declined."""
    off = {str(x) for x in (*unavailable, *skip)}
    entry = _owner_entry(owners, team["id"], machine_id, shift)
    if entry and entry.get("owner_id") and str(entry["owner_id"]) not in off:
        return (entry["owner_id"], entry.get("owner_name") or ""), "owner"
    if entry and entry.get("backup_id") and str(entry["backup_id"]) not in off:
        return (entry["backup_id"], entry.get("backup_name") or ""), "backup"
    if team.get("lead_id") and str(team["lead_id"]) not in off:
        return (team["lead_id"], team.get("lead_name") or ""), "lead"
    return None, None


def reason_text(team_name: str, person: Optional[Person], role: Optional[str], machine: Optional[str],
                shift: Optional[Mapping[str, Any]], rule_label: Optional[str]) -> str:
    where = ", ".join(x for x in (machine, shift["label"] if shift else None) if x) or "this machine"
    if person is None or role is None:
        who = "nobody on duty yet"
    else:
        first = person[1].split(" ")[0] or person[1]
        who = {"owner": f"{first} (owns {where})", "backup": f"{first} (backup for {where})"}.get(role, f"{first} (team lead)")
    return f"{team_name} · {who} · rule: {rule_label or 'no rule matched, sent to the default team'}"


def route(cfg: Mapping[str, Any], *, kind: str, fault_code: Optional[str], machine_id: Optional[UUID | str],
          machine_name: Optional[str], at: datetime, skip: Sequence[UUID | str] = ()) -> Optional[dict[str, Any]]:
    """kind + machine + shift -> team -> person. ``cfg`` is the dict ``config()`` returns. None only when there are no teams."""
    teams = cfg["teams"]
    rule = match_rule(cfg["rules"], kind, fault_code)
    team = next((t for t in teams if rule and str(t["id"]) == str(rule["team_id"])), None)
    if team is None:
        rule = None
        team = next((t for t in teams if t["name"] == "Maintenance"), None) or (teams[0] if teams else None)
    if team is None:
        return None
    shift = shift_at(cfg["settings"]["shifts"], at)
    person, role = pick_person(cfg["owners"], team, machine_id, shift, cfg["settings"]["unavailable"], skip)
    return {"team": team, "rule": rule, "shift": shift, "person": person, "role": role,
            "reason": reason_text(team["name"], person, role, machine_name, shift, rule["label"] if rule else None)}


def escalation_chain(cfg: Mapping[str, Any], routing: Mapping[str, Any], machine_id: Optional[UUID | str],
                     line_owner: Optional[Person], at: datetime) -> list[tuple[str, Person]]:
    """Backup, then lead, then line owner: no repeats, never the person it was first offered to, never someone off."""
    team = next((t for t in cfg["teams"] if str(t["id"]) == str(routing["team_id"])), None)
    seen = {str(routing["origin"][0])} if routing.get("origin") else set()
    off = {str(x) for x in cfg["settings"]["unavailable"]}
    out: list[tuple[str, Person]] = []

    def add(role: str, p: Optional[Person]) -> None:
        if p and str(p[0]) not in seen and str(p[0]) not in off:
            seen.add(str(p[0]))
            out.append((role, p))

    if team:
        entry = _owner_entry(cfg["owners"], team["id"], machine_id, shift_at(cfg["settings"]["shifts"], at))
        add("backup", (entry["backup_id"], entry.get("backup_name") or "") if entry and entry.get("backup_id") else None)
        add("lead", (team["lead_id"], team.get("lead_name") or "") if team.get("lead_id") else None)
    add("line_owner", line_owner)
    return out


def next_escalation(cfg: Mapping[str, Any], ticket: Mapping[str, Any], line_owner: Optional[Person], now: datetime
                    ) -> Optional[dict[str, Any]]:
    """The escalation due now, or None. Accepted, closed or lower priority items never escalate."""
    r = ticket.get("routing")
    if not r or r.get("accepted_at") or ticket["status"] in ("done", "verified") or ticket["priority"] not in ESCALATING:
        return None
    window = timedelta(minutes=max(1, int(cfg["settings"]["escalation_minutes"])))
    offered = datetime.fromisoformat(r["offered_at"])
    chain = escalation_chain(cfg, r, ticket.get("machine_id"), line_owner, now)
    due = min(int((now - offered) / window), len(chain))
    if due <= int(r.get("escalation_level", 0)):
        return None
    role, person = chain[due - 1]
    return {"level": due, "role": role, "to": person}


def link_state(link: Optional[Mapping[str, Any]], now: datetime) -> str:
    """ok, expired, revoked or unknown."""
    if not link:
        return "unknown"
    if link.get("revoked_at"):
        return "revoked"
    if link.get("expires_at") and link["expires_at"] <= now:
        return "expired"
    return "ok"


def guest_expiry(now: datetime, days: int) -> datetime:
    return now + timedelta(days=min(max(1, int(days)), MAX_GUEST_DAYS))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_hex(18)


_SHIFT = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def check_shifts(shifts: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for s in shifts:
        sid, label = str(s.get("id", "")).strip(), str(s.get("label", "")).strip()
        a, b = str(s.get("start", "")), str(s.get("end", ""))
        if not sid or not label or sid in seen or not _SHIFT.match(a) or not _SHIFT.match(b):
            raise _bad("ROUTING_SHIFT_INVALID", "A shift needs a unique id, a name and start and end times like 06:00.")
        seen.add(sid)
        out.append({"id": sid[:40], "label": label[:60], "start": a, "end": b})
    if not out:
        raise _bad("ROUTING_SHIFT_INVALID", "A plant needs at least one shift.")
    return out


def check_rule(label: str, kinds: Sequence[str], patterns: Sequence[str]) -> None:
    if not label.strip():
        raise _bad("ROUTING_RULE_INVALID", "Give the rule a name, for example “servo fault F-4xx”.")
    if not kinds and not patterns:
        raise _bad("ROUTING_RULE_INVALID", "A rule needs a kind or at least one fault code pattern.")
    if any(k not in TICKET_KINDS for k in kinds):
        raise _bad("ROUTING_RULE_INVALID", "unknown ticket kind", kinds=list(kinds))


# ---- config (teams, rules, owners, settings) ------------------------------------------------------------------------

def _plant_exists(s: TenantSession, plant_id: UUID) -> None:
    if one_or_none(s, "select 1 as x from plant where id = :p", p=plant_id) is None:
        raise StoreNotFound(f"plant {plant_id} not found")


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def config(s: TenantSession, plant_id: UUID) -> dict[str, Any]:
    """Teams (with members and lead name), ordered rules, machine owners and the plant's settings. Seeds the defaults once."""
    _plant_exists(s, plant_id)
    if one_or_none(s, "select 1 as x from team where plant_id = :p limit 1", p=plant_id) is None:
        seed_defaults(s, plant_id)
    teams = [dict(r._mapping) for r in rows(
        s, "select t.id, t.name, t.lead_id, "
           "(select user_name from team_member m where m.team_id = t.id and m.user_id = t.lead_id) as lead_name, "
           "coalesce((select json_agg(json_build_object('user_id', m.user_id, 'name', m.user_name) order by m.user_name) "
           "from team_member m where m.team_id = t.id), '[]'::json) as members "
           "from team t where t.plant_id = :p order by t.position, t.name", p=plant_id)]
    for t in teams:
        t["members"] = _json(t["members"])
    rules = [dict(r._mapping) for r in rows(
        s, "select id, position, label, kinds, fault_patterns, team_id, source from routing_rule where plant_id = :p order by position", p=plant_id)]
    owners = [dict(r._mapping) for r in rows(
        s, "select id, machine_id, team_id, shift_id, owner_id, owner_name, backup_id, backup_name from machine_owner where plant_id = :p", p=plant_id)]
    st = one_or_none(s, "select escalation_minutes, channels, shifts, unavailable from routing_setting where plant_id = :p", p=plant_id)
    if st is None:
        settings: dict[str, Any] = {"escalation_minutes": 30, "channels": {"email": False, "sms": False, "chat": False},
                                    "shifts": DEFAULT_SHIFTS, "unavailable": []}
    else:
        settings = {"escalation_minutes": st.escalation_minutes, "channels": _json(st.channels), "shifts": _json(st.shifts),
                    "unavailable": list(st.unavailable or [])}
    return {"teams": teams, "rules": rules, "owners": owners, "settings": settings}


def seed_defaults(s: TenantSession, plant_id: UUID) -> None:
    """The six default teams, the default rules and the default settings. Does nothing if the plant already has teams."""
    if one_or_none(s, "select 1 as x from team where plant_id = :p limit 1", p=plant_id) is not None:
        return
    ids: dict[str, UUID] = {}
    for i, name in enumerate(DEFAULT_TEAMS):
        ids[name] = uuid7()
        execute(s, "insert into team (id, tenant_id, plant_id, name, position) values (:id, :t, :p, :n, :i)",
                id=ids[name], t=s.tenant_id, p=plant_id, n=name, i=i)
    for i, (label, kinds, pats, team) in enumerate(DEFAULT_RULES):
        execute(s, "insert into routing_rule (id, tenant_id, plant_id, position, label, kinds, fault_patterns, team_id, source) "
                   "values (:id, :t, :p, :i, :l, :k, :f, :tm, 'Plant default; an admin can change it')",
                id=uuid7(), t=s.tenant_id, p=plant_id, i=i, l=label, k=kinds, f=pats, tm=ids[team])
    execute(s, "insert into routing_setting (tenant_id, plant_id) values (:t, :p) on conflict do nothing", t=s.tenant_id, p=plant_id)


def team_people(s: TenantSession, team_id: UUID) -> list[UUID]:
    """Who is already on a team (brief 371: they may stay when it is saved again)."""
    return [r.user_id for r in rows(s, "select user_id from team_member where team_id = :t union "
                                       "select lead_id from team where id = :t and lead_id is not null", t=team_id)]


def machine_people(s: TenantSession, machine_id: UUID) -> list[UUID]:
    """Who already owns or backs up a machine."""
    return [r.u for r in rows(s, "select owner_id as u from machine_owner where machine_id = :m union "
                                 "select backup_id from machine_owner where machine_id = :m", m=machine_id)
            if r.u is not None]


def save_team(s: TenantSession, plant_id: UUID, *, name: str, team_id: Optional[UUID] = None, lead: Optional[Person] = None,
              members: Sequence[Person] = ()) -> UUID:
    """Add a team, or rename / change the lead and members of one. People can be on several teams."""
    name = (name or "").strip()
    if not name or len(name) > 60:
        raise _bad("ROUTING_TEAM_NAME_INVALID", "A team needs a name of up to 60 characters.")
    _plant_exists(s, plant_id)
    clash = one_or_none(s, "select id from team where plant_id = :p and lower(name) = lower(:n)", p=plant_id, n=name)
    if clash is not None and (team_id is None or clash.id != team_id):
        raise _bad("ROUTING_TEAM_EXISTS", "There is already a team with that name.")
    if team_id is None:
        if one_or_none(s, "select count(*) as n from team where plant_id = :p", p=plant_id).n >= MAX_TEAMS:
            raise _bad("ROUTING_TEAM_LIMIT", f"A plant can have up to {MAX_TEAMS} teams.")
        team_id = uuid7()
        execute(s, "insert into team (id, tenant_id, plant_id, name, lead_id, position) values (:id, :t, :p, :n, :l, "
                   "(select coalesce(max(position), -1) + 1 from team where plant_id = :p))",
                id=team_id, t=s.tenant_id, p=plant_id, n=name, l=lead[0] if lead else None)
    elif execute(s, "update team set name = :n, lead_id = :l where id = :id and plant_id = :p",
                 id=team_id, p=plant_id, n=name, l=lead[0] if lead else None) == 0:
        raise StoreNotFound(f"team {team_id} not found")
    execute(s, "delete from team_member where team_id = :id", id=team_id)
    everyone = {u: (u, n) for u, n in [*members, *([lead] if lead else [])]}
    for uid, uname in everyone.values():
        execute(s, "insert into team_member (team_id, tenant_id, user_id, user_name) values (:tm, :t, :u, :n)",
                tm=team_id, t=s.tenant_id, u=uid, n=uname)
    return team_id


def delete_team(s: TenantSession, team_id: UUID) -> None:
    """Remove a team. Refused while a routing rule still sends to it."""
    n = one_or_none(s, "select count(*) as n from routing_rule where team_id = :id", id=team_id).n
    if n:
        raise _bad("ROUTING_TEAM_IN_USE", f"{n} routing rule{'s' if n != 1 else ''} still send to this team. "
                   "Change or remove them first.", rules=n)
    if execute(s, "delete from team where id = :id", id=team_id) == 0:
        raise StoreNotFound(f"team {team_id} not found")


def save_rules(s: TenantSession, plant_id: UUID, rules: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Replace the plant's rules, in the order given (first match wins)."""
    if len(rules) > MAX_RULES:
        raise _bad("ROUTING_RULE_LIMIT", f"A plant can have up to {MAX_RULES} rules.")
    _plant_exists(s, plant_id)
    for r in rules:
        check_rule(str(r.get("label", "")), r.get("kinds") or [], r.get("fault_patterns") or [])
        if one_or_none(s, "select 1 as x from team where id = :id and plant_id = :p", id=r["team_id"], p=plant_id) is None:
            raise _bad("ROUTING_RULE_INVALID", "Pick the team this rule sends to.")
    execute(s, "delete from routing_rule where plant_id = :p", p=plant_id)
    for i, r in enumerate(rules):
        execute(s, "insert into routing_rule (id, tenant_id, plant_id, position, label, kinds, fault_patterns, team_id, source) "
                   "values (:id, :t, :p, :i, :l, :k, :f, :tm, :src)",
                id=uuid7(), t=s.tenant_id, p=plant_id, i=i, l=str(r["label"]).strip()[:80], k=list(r.get("kinds") or []),
                f=[str(x).strip() for x in (r.get("fault_patterns") or []) if str(x).strip()][:20], tm=r["team_id"],
                src=str(r.get("source") or "Added by an admin")[:200])
    return config(s, plant_id)["rules"]


def set_machine_owner(s: TenantSession, plant_id: UUID, *, machine_id: UUID, team_id: UUID, shift_id: str = "*",
                      owner: Optional[Person] = None, backup: Optional[Person] = None) -> None:
    if one_or_none(s, "select 1 as x from machine where id = :m", m=machine_id) is None:
        raise StoreNotFound(f"machine {machine_id} not found")
    if one_or_none(s, "select 1 as x from team where id = :id and plant_id = :p", id=team_id, p=plant_id) is None:
        raise StoreNotFound(f"team {team_id} not found")
    execute(s, "insert into machine_owner (id, tenant_id, plant_id, machine_id, team_id, shift_id, owner_id, owner_name, backup_id, backup_name) "
               "values (:id, :t, :p, :m, :tm, :sh, :o, :on, :b, :bn) on conflict (machine_id, team_id, shift_id) do update set "
               "owner_id = excluded.owner_id, owner_name = excluded.owner_name, backup_id = excluded.backup_id, "
               "backup_name = excluded.backup_name",
            id=uuid7(), t=s.tenant_id, p=plant_id, m=machine_id, tm=team_id, sh=shift_id, o=owner[0] if owner else None,
            on=owner[1] if owner else None, b=backup[0] if backup else None, bn=backup[1] if backup else None)


def save_settings(s: TenantSession, plant_id: UUID, *, escalation_minutes: Optional[int] = None,
                  channels: Optional[Mapping[str, bool]] = None, shifts: Optional[Sequence[Mapping[str, Any]]] = None,
                  unavailable: Optional[Sequence[UUID]] = None) -> dict[str, Any]:
    _plant_exists(s, plant_id)
    cur = config(s, plant_id)["settings"]
    minutes = cur["escalation_minutes"] if escalation_minutes is None else int(escalation_minutes)
    if not 5 <= minutes <= 480:
        raise _bad("ROUTING_ESCALATION_INVALID", "The escalation window is 5 to 480 minutes.")
    ch = {**cur["channels"], **{k: bool(v) for k, v in (channels or {}).items() if k in ("email", "sms", "chat")}}
    sh = check_shifts(shifts) if shifts is not None else cur["shifts"]
    off = list(unavailable) if unavailable is not None else cur["unavailable"]
    execute(s, "insert into routing_setting (tenant_id, plant_id, escalation_minutes, channels, shifts, unavailable) "
               "values (:t, :p, :m, cast(:c as jsonb), cast(:sh as jsonb), :u) on conflict (tenant_id, plant_id) do update set "
               "escalation_minutes = excluded.escalation_minutes, channels = excluded.channels, shifts = excluded.shifts, "
               "unavailable = excluded.unavailable, updated_at = now()",
            t=s.tenant_id, p=plant_id, m=minutes, c=json.dumps(ch), sh=json.dumps(sh), u=off)
    return config(s, plant_id)["settings"]


# ---- sign-offs ------------------------------------------------------------------------------------------------------

def open_signoffs(s: TenantSession, ticket_id: UUID) -> list[dict[str, Any]]:
    """Sign-offs still waiting on a ticket. ``tickets.set_status`` refuses done and verified while any are open."""
    return [dict(r._mapping) for r in rows(
        s, "select so.id, so.team_id, t.name as team_name, so.label from ticket_signoff so join team t on t.id = so.team_id "
           "where so.ticket_id = :id and so.done_at is null order by so.requested_at", id=ticket_id)]


def request_signoff(s: TenantSession, ticket_id: UUID, team_id: UUID, label: str, by: Person) -> UUID:
    sid = uuid7()
    execute(s, "insert into ticket_signoff (id, tenant_id, ticket_id, team_id, label, requested_by, requested_by_name) "
               "values (:id, :t, :tk, :tm, :l, :u, :n)",
            id=sid, t=s.tenant_id, tk=ticket_id, tm=team_id, l=((label or "").strip() or "Sign-off")[:200], u=by[0], n=by[1])
    return sid


def release_signoff(s: TenantSession, signoff_id: UUID, by: Person, *, admin: bool = False) -> dict[str, Any]:
    """A member of the signing team releases it (an admin always may)."""
    r = one_or_none(s, "select id, team_id, done_at from ticket_signoff where id = :id", id=signoff_id)
    if r is None:
        raise StoreNotFound(f"sign-off {signoff_id} not found")
    if r.done_at is not None:
        return {"id": signoff_id, "released": True}
    member = one_or_none(s, "select 1 as x from team_member where team_id = :tm and user_id = :u", tm=r.team_id, u=by[0])
    lead = one_or_none(s, "select 1 as x from team where id = :tm and lead_id = :u", tm=r.team_id, u=by[0])
    if not admin and member is None and lead is None:
        raise _bad(SIGNOFF_TEAM_ONLY, "Only the signing team can release this.")
    execute(s, "update ticket_signoff set done_at = now(), done_by = :u, done_by_name = :n where id = :id",
            id=signoff_id, u=by[0], n=by[1])
    return {"id": signoff_id, "released": True}


# ---- board and guest links ------------------------------------------------------------------------------------------

def create_link(s: TenantSession, plant_id: UUID, *, kind: str, by: Person, label: str = "", ticket_id: Optional[UUID] = None,
                days: int = 3, now: Optional[datetime] = None) -> dict[str, Any]:
    """Make a board link (one live per plant: the old one is revoked) or a guest link for one ticket. The token is returned once."""
    if kind not in ("board", "guest"):
        raise _bad("ACCESS_LINK_KIND", "kind must be board or guest")
    now = now or datetime.now(timezone.utc)
    _plant_exists(s, plant_id)          # brief 370: a board link took another company's plant
    if kind == "guest":
        if ticket_id is None:
            raise _bad("ACCESS_LINK_TICKET_REQUIRED", "A guest link is for one ticket.")
        t = one_or_none(s, "select restricted from ticket where id = :id and plant_id = :p", id=ticket_id, p=plant_id)
        if t is None:
            raise StoreNotFound(f"ticket {ticket_id} not found")
        if t.restricted:
            raise _bad("ACCESS_LINK_RESTRICTED", "A restricted ticket cannot be shared by link.")
    else:
        execute(s, "update access_link set revoked_at = now() where plant_id = :p and kind = 'board' and revoked_at is null", p=plant_id)
    token = new_token()
    lid = uuid7()
    expires = guest_expiry(now, days) if kind == "guest" else None
    execute(s, "insert into access_link (id, tenant_id, plant_id, kind, ticket_id, label, token_hash, created_by, created_at, expires_at) "
               "values (:id, :t, :p, :k, :tk, :l, :h, :u, :at, :ex)",
            id=lid, t=s.tenant_id, p=plant_id, k=kind, tk=ticket_id if kind == "guest" else None,   # a board has no ticket
            l=(label.strip() or ("Shift board" if kind == "board" else "Guest"))[:60], h=hash_token(token), u=by[0], at=now, ex=expires)
    return {"id": lid, "kind": kind, "token": token, "expires_at": expires}


def revoke_link(s: TenantSession, link_id: UUID) -> None:
    if execute(s, "update access_link set revoked_at = coalesce(revoked_at, now()) where id = :id", id=link_id) == 0:
        raise StoreNotFound(f"link {link_id} not found")


def list_links(s: TenantSession, plant_id: UUID) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in rows(
        s, "select id, kind, ticket_id, label, created_at, expires_at, revoked_at from access_link "
           "where plant_id = :p and revoked_at is null order by created_at desc", p=plant_id)]


def resolve_link(s: ServiceSession, token: str, *, now: Optional[datetime] = None) -> Optional[dict[str, Any]]:
    """Service role, no login: the link a token opens, or None when it is unknown, revoked or expired."""
    if not token or not isinstance(token, str) or not token.startswith(TOKEN_PREFIX) or len(token) > 100:
        return None
    r = one_or_none(s, "select id, tenant_id, plant_id, kind, ticket_id, label, expires_at, revoked_at from access_link "
                       "where token_hash = :h", h=hash_token(token))
    if r is None:
        return None
    link = dict(r._mapping)
    return link if link_state(link, now or datetime.now(timezone.utc)) == "ok" else None


def board(s: ServiceSession, tenant_id: UUID, plant_id: UUID) -> list[dict[str, Any]]:
    """Open items for the shift board. Restricted tickets never show on a screen in the hall."""
    return [dict(r._mapping) for r in rows(
        s, "select t.id, t.number, t.title, t.priority, t.status, tm.name as team, m.name as machine, "
           "coalesce((select string_agg(a.user_name, ', ' order by a.user_name) from ticket_assignee a where a.ticket_id = t.id), '') as assignees "
           "from ticket t left join team tm on tm.id = t.team_id left join machine m on m.id = t.machine_id "
           "where t.tenant_id = :t and t.plant_id = :p and t.restricted = false and t.status not in ('done', 'verified') "
           "order by tm.position nulls last, case t.priority when 'urgent' then 0 when 'high' then 1 when 'normal' then 2 else 3 end, "
           "t.number limit 500", t=tenant_id, p=plant_id)]


def guest_ticket(s: ServiceSession, link: Mapping[str, Any]) -> dict[str, Any]:
    """What an outside tech sees: the problem and the comments, never owners, followers or other tickets."""
    t = one_or_none(s, "select number, title, description, status, priority, fault_code, restricted, "
                       "(select name from machine where id = ticket.machine_id) as machine from ticket "
                       "where id = :id and tenant_id = :t", id=link["ticket_id"], t=link["tenant_id"])
    if t is None or t.restricted:
        raise StoreNotFound("ticket not found")
    comments = [dict(r._mapping) for r in rows(
        s, "select id, at, by_name, body from ticket_event where ticket_id = :id and kind = 'comment' and struck_at is null "
           "order by at, id", id=link["ticket_id"])]
    return {"number": t.number, "title": t.title, "description": t.description, "status": t.status, "priority": t.priority,
            "fault_code": t.fault_code, "machine": t.machine, "comments": comments}


def guest_comment(s: ServiceSession, link: Mapping[str, Any], text: str) -> UUID:
    text = (text or "").strip()
    if not text or len(text) > 4000:
        raise _bad("TICKET_COMMENT_INVALID", "A comment is 1 to 4000 characters.")
    eid = uuid7()
    execute(s, "insert into ticket_event (id, tenant_id, ticket_id, kind, text, body, by_user, by_name) "
               "values (:id, :t, :tk, 'comment', 'Comment', :b, null, :n)",
            id=eid, t=link["tenant_id"], tk=link["ticket_id"], b=text, n=f"Guest ({link['label']})"[:120])
    execute(s, "update ticket set updated_at = now() where id = :id", id=link["ticket_id"])
    return eid


# ---- acting on a ticket: route, take, hand back, reassign, hand off, escalate ---------------------------------------
# Same rules as apps/web/features/action-routing/actions.ts. Each one records who and when in the ticket's own timeline.

def _t():
    from . import tickets   # tickets builds on nothing here; imported late so tickets.set_status can import this module
    return tickets


def _load(s: TenantSession, ticket_id: UUID) -> dict[str, Any]:
    r = one_or_none(s, "select t.id, t.plant_id, t.kind, t.status, t.priority, t.fault_code, t.machine_id, t.line_id, t.routing, t.team_id, "
                       "(select name from machine where id = t.machine_id) as machine_name, "
                       "(select string_agg(a.user_id::text, ',') from ticket_assignee a where a.ticket_id = t.id) as assignee_ids "
                       "from ticket t where t.id = :id", id=ticket_id)
    if r is None:
        raise StoreNotFound(f"ticket {ticket_id} not found")
    d = dict(r._mapping)
    d["routing"] = _json(d["routing"])
    d["assignee_ids"] = [x for x in (d.pop("assignee_ids") or "").split(",") if x]
    return d


def _routed(t: dict[str, Any]) -> dict[str, Any]:
    if not t["routing"]:
        raise _bad("ROUTING_NOT_ROUTED", "This ticket has not been routed to a team yet.")
    return t["routing"]


def _is_member(s: TenantSession, team_id: Any, user_id: Any) -> bool:
    return (one_or_none(s, "select 1 as x from team_member where team_id = :t and user_id = :u", t=team_id, u=user_id) is not None
            or one_or_none(s, "select 1 as x from team where id = :t and lead_id = :u", t=team_id, u=user_id) is not None)


def _is_lead(s: TenantSession, team_id: Any, user_id: Any) -> bool:
    return one_or_none(s, "select 1 as x from team where id = :t and lead_id = :u", t=team_id, u=user_id) is not None


def _write(s: TenantSession, ticket_id: UUID, routing: dict[str, Any], *, team: Optional[Mapping[str, Any]] = None) -> None:
    if team is not None:
        execute(s, "update ticket set routing = cast(:r as jsonb), team_id = :tm, team = :n, updated_at = now() where id = :id",
                r=json.dumps(routing, default=str), tm=team["id"], n=team["name"][:80], id=ticket_id)
    else:
        execute(s, "update ticket set routing = cast(:r as jsonb), updated_at = now() where id = :id", r=json.dumps(routing, default=str), id=ticket_id)


def _give(s: TenantSession, ticket_id: UUID, by: Person, person: Optional[Person]) -> None:
    _t().set_assignees(s, ticket_id, by, [person] if person else [])


def _fresh(res: Mapping[str, Any], now: datetime, **keep: Any) -> dict[str, Any]:
    p = res["person"]
    return {"team_id": str(res["team"]["id"]), "team_name": res["team"]["name"], "rule_id": str(res["rule"]["id"]) if res["rule"] else None,
            "reason": res["reason"], "routed_at": now.isoformat(), "shift_id": res["shift"]["id"] if res["shift"] else None,
            "offered_at": now.isoformat(), "origin": [str(p[0]), p[1]] if p else None, "target": [str(p[0]), p[1]] if p else None,
            "target_role": res["role"], "accepted_by": None, "accepted_at": None, "declined": [], "escalation_level": 0,
            "escalations": [], "return_to": keep.get("return_to")}


def route_ticket(s: TenantSession, ticket_id: UUID, by: Person, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """Route a ticket: team, person and reason. A quality hold also needs Quality to release it before it can close."""
    now = now or datetime.now(timezone.utc)
    t = _load(s, ticket_id)
    cfg = config(s, t["plant_id"])
    res = route(cfg, kind=t["kind"], fault_code=t["fault_code"], machine_id=t["machine_id"], machine_name=t["machine_name"], at=now)
    if res is None:
        raise _bad("ROUTING_NO_TEAMS", "This plant has no teams yet.")
    _write(s, ticket_id, _fresh(res, now), team=res["team"])
    _give(s, ticket_id, by, res["person"])
    _t()._event(s, ticket_id, "assign", f"Routed to {res['team']['name']}", by, body=res["reason"])
    if t["kind"] == "quality_hold" and not open_signoffs(s, ticket_id):
        request_signoff(s, ticket_id, res["team"]["id"], "Quality release of the held parts", by)
    return _t().get(s, ticket_id)


def take(s: TenantSession, ticket_id: UUID, by: Person, *, admin: bool = False, now: Optional[datetime] = None) -> dict[str, Any]:
    """A member of the team takes an item nobody has accepted."""
    now = now or datetime.now(timezone.utc)
    t = _load(s, ticket_id)
    r = _routed(t)
    if r.get("accepted_at") and t["assignee_ids"] and str(by[0]) not in t["assignee_ids"]:
        raise _bad("ROUTING_ALREADY_ACCEPTED", f"{(r.get('accepted_by') or ['', 'Someone'])[1]} has already accepted it. Ask a lead to reassign it.")
    if not admin and not _is_member(s, r["team_id"], by[0]):
        raise _bad("ROUTING_NOT_ON_TEAM", f"Only {r['team_name']} can take this item.")
    _give(s, ticket_id, by, by)
    _write(s, ticket_id, {**r, "target": [str(by[0]), by[1]], "accepted_by": [str(by[0]), by[1]], "accepted_at": now.isoformat()})
    _t()._event(s, ticket_id, "assign", f"{by[1]} took it for {r['team_name']}", by)
    return _t().get(s, ticket_id)


def hand_back(s: TenantSession, ticket_id: UUID, by: Person, reason: str, *, admin: bool = False, now: Optional[datetime] = None) -> dict[str, Any]:
    """Hand it back with a reason: it returns to the team's queue and routing offers it to the next person."""
    now = now or datetime.now(timezone.utc)
    why = (reason or "").strip()
    if not why:
        raise _bad("ROUTING_REASON_REQUIRED", "Say why you are handing it back.")
    t = _load(s, ticket_id)
    r = _routed(t)
    holder = t["assignee_ids"][0] if t["assignee_ids"] else None
    if holder is None or (holder != str(by[0]) and not admin and not _is_lead(s, r["team_id"], by[0])):
        raise _bad("ROUTING_NOT_YOURS", "Only the person holding it, or a lead, can hand it back.")
    declined = sorted({*r.get("declined", []), holder})
    cfg = config(s, t["plant_id"])
    team = next(x for x in cfg["teams"] if str(x["id"]) == str(r["team_id"]))
    shift = shift_at(cfg["settings"]["shifts"], now)
    person, role = pick_person(cfg["owners"], team, t["machine_id"], shift, cfg["settings"]["unavailable"], declined)
    text_ = reason_text(team["name"], person, role, t["machine_name"], shift, None).split(" · rule:")[0] + f" · handed back"
    _give(s, ticket_id, by, person)
    _write(s, ticket_id, {**r, "reason": text_, "origin": [str(person[0]), person[1]] if person else None,
                          "target": [str(person[0]), person[1]] if person else None, "target_role": role, "accepted_by": None,
                          "accepted_at": None, "offered_at": now.isoformat(), "declined": declined, "escalation_level": 0})
    _t()._event(s, ticket_id, "assign", f"{by[1]} handed it back", by, body=f"Reason: {why}")
    return _t().get(s, ticket_id)


def reassign(s: TenantSession, ticket_id: UUID, to: Person, by: Person, reason: str, *, admin: bool = False,
             now: Optional[datetime] = None) -> dict[str, Any]:
    """A team lead (or an admin) gives it to someone on the team, with a reason."""
    now = now or datetime.now(timezone.utc)
    t = _load(s, ticket_id)
    r = _routed(t)
    if not admin and not _is_lead(s, r["team_id"], by[0]):
        raise _bad("ROUTING_LEAD_ONLY", f"Only the {r['team_name']} lead can assign this.")
    if not (reason or "").strip():
        raise _bad("ROUTING_REASON_REQUIRED", "Say why you are reassigning it.")
    if not _is_member(s, r["team_id"], to[0]):
        raise _bad("ROUTING_NOT_ON_TEAM", f"{to[1]} is not on {r['team_name']}.")
    _give(s, ticket_id, by, to)
    _write(s, ticket_id, {**r, "origin": [str(to[0]), to[1]], "target": [str(to[0]), to[1]], "target_role": None, "accepted_by": None,
                          "accepted_at": None, "offered_at": now.isoformat(), "escalation_level": 0,
                          "reason": f"{r['team_name']} · {to[1].split(' ')[0]} (assigned by {by[1].split(' ')[0]})"})
    _t()._event(s, ticket_id, "assign", f"{by[1]} reassigned it to {to[1]}", by, body=f"Reason: {reason.strip()}")
    return _t().get(s, ticket_id)


def hand_off(s: TenantSession, ticket_id: UUID, team_id: UUID, by: Person, *, mode: str = "send", label: str = "", note: str = "",
             now: Optional[datetime] = None) -> dict[str, Any]:
    """"Needs Quality sign-off" (mode signoff) or "Send to Rework" (mode send): it moves to that team's queue with its history."""
    if mode not in ("signoff", "send"):
        raise _bad("ROUTING_HANDOFF_MODE", "mode must be signoff or send")
    now = now or datetime.now(timezone.utc)
    t = _load(s, ticket_id)
    r = _routed(t)
    cfg = config(s, t["plant_id"])
    to = next((x for x in cfg["teams"] if str(x["id"]) == str(team_id)), None)
    if to is None:
        raise StoreNotFound(f"team {team_id} not found")
    if str(to["id"]) == str(r["team_id"]):
        raise _bad("ROUTING_SAME_TEAM", f"It is already with {to['name']}.")
    shift = shift_at(cfg["settings"]["shifts"], now)
    person, role = pick_person(cfg["owners"], to, t["machine_id"], shift, cfg["settings"]["unavailable"])
    why = "sign-off asked by " if mode == "signoff" else "sent by "
    res = {"team": to, "rule": None, "shift": shift, "person": person, "role": role,
           "reason": reason_text(to["name"], person, role, t["machine_name"], shift, None).split(" · rule:")[0] + f" · {why}{r['team_name']}"}
    keep = {"return_to": (r.get("return_to") or {"team_id": r["team_id"], "team_name": r["team_name"]}) if mode == "signoff" else r.get("return_to")}
    _write(s, ticket_id, _fresh(res, now, **keep), team=to)
    _give(s, ticket_id, by, person)
    if mode == "signoff":
        request_signoff(s, ticket_id, to["id"], label or f"{to['name']} sign-off", by)
    _t()._event(s, ticket_id, "assign", f"Needs {to['name']} sign-off: {label.strip() or to['name'] + ' sign-off'}" if mode == "signoff" else f"Sent to {to['name']}", by, body=res["reason"])
    if (note or "").strip():
        _t()._event(s, ticket_id, "comment", "Comment", by, body=f"Note for {to['name']}: {note.strip()}"[:4000])
    return _t().get(s, ticket_id)


def release_and_return(s: TenantSession, signoff_id: UUID, by: Person, *, admin: bool = False, now: Optional[datetime] = None) -> dict[str, Any]:
    """Release a sign-off. When the item came from another team and nothing else is waiting on this one, it goes back there."""
    now = now or datetime.now(timezone.utc)
    so = one_or_none(s, "select ticket_id, team_id, label from ticket_signoff where id = :id", id=signoff_id)
    if so is None:
        raise StoreNotFound(f"sign-off {signoff_id} not found")
    release_signoff(s, signoff_id, by, admin=admin)
    t = _load(s, so.ticket_id)
    r = t["routing"] or {}
    _t()._event(s, so.ticket_id, "system", f"Released: {so.label}", by)
    if r.get("return_to") and not any(str(x["team_id"]) == str(r["team_id"]) for x in open_signoffs(s, so.ticket_id)):
        cfg = config(s, t["plant_id"])
        back = next((x for x in cfg["teams"] if str(x["id"]) == str(r["return_to"]["team_id"])), None)
        if back is not None:
            shift = shift_at(cfg["settings"]["shifts"], now)
            person, role = pick_person(cfg["owners"], back, t["machine_id"], shift, cfg["settings"]["unavailable"])
            res = {"team": back, "rule": None, "shift": shift, "person": person, "role": role,
                   "reason": reason_text(back["name"], person, role, t["machine_name"], shift, None).split(" · rule:")[0] + " · back after sign-off"}
            _write(s, so.ticket_id, _fresh(res, now), team=back)
            _give(s, so.ticket_id, by, person)
            _t()._event(s, so.ticket_id, "assign", f"Back with {back['name']} after the sign-off", by, body=res["reason"])
    return _t().get(s, so.ticket_id)


def escalate_due(s: TenantSession, plant_id: UUID, *, now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Escalate every open high or urgent item nobody accepted in time. Returns what moved, for the in-app notices."""
    now = now or datetime.now(timezone.utc)
    cfg = config(s, plant_id)
    out: list[dict[str, Any]] = []
    for row in rows(s, "select id from ticket where plant_id = :p and routing is not null and status not in ('done', 'verified') "
                       "and priority in ('urgent', 'high') and routing->>'accepted_at' is null limit 500", p=plant_id):
        t = _load(s, row.id)
        owner = one_or_none(s, "select owner_id, owner_name, number from ticket where id = :id", id=t["id"])
        num = owner.number if owner else ""
        line_owner = (owner.owner_id, owner.owner_name) if owner else None
        step = next_escalation(cfg, t, line_owner, now)
        if step is None:
            continue
        r = t["routing"]
        label = "the line owner" if step["role"] == "line_owner" else f"the {step['role']}"
        who = step["to"]
        system: Person = (None, "Racklore")  # type: ignore[assignment]
        _give(s, t["id"], system, who)
        _write(s, t["id"], {**r, "target": [str(who[0]), who[1]], "escalation_level": step["level"],
                            "escalations": [*r.get("escalations", []), {"level": step["level"], "at": now.isoformat(), "to": [str(who[0]), who[1]], "role": step["role"]}],
                            "reason": f"{r['reason']} · escalated to {label}: {who[1].split(' ')[0]}"})
        minutes = cfg["settings"]["escalation_minutes"] * step["level"]
        _t()._event(s, t["id"], "system", f"Not accepted in {minutes} minutes: escalated to {label}, {who[1]}", system)
        execute(s, "insert into ticket_notice (id, tenant_id, ticket_id, user_id, text) values (:id, :t, :tk, :u, :tx)",
                id=uuid7(), t=s.tenant_id, tk=t["id"], u=who[0], tx=f"Escalated to you, not accepted in time: #{num}"[:300])
        out.append({"ticket_id": t["id"], "level": step["level"], "role": step["role"], "to": who})
    return out


# ---- who may change the setup ---------------------------------------------------------------------------------------

def is_admin(s: TenantSession) -> bool:
    """Tenant owner or admin (the same check RLS uses)."""
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    return bool(r and r.ok)


def require_admin(s: TenantSession, action: str = "change teams, routing and links") -> None:
    from .tenants import TenantForbidden
    if not is_admin(s):
        raise TenantForbidden(f"Only owners and admins can {action}", details={"action": action})


# ---- the escalation job (brief 203) ---------------------------------------------------------------------------------

def escalation_plants(s: "ServiceSession", limit: int = 5000) -> list[tuple[UUID, UUID, UUID]]:
    """(tenant, plant, a tenant admin to act as) for every plant with an open, routed, high or urgent item nobody accepted.
    The worker has no signed-in user: the admin is only the identity row-level security needs (restricted tickets stay
    readable); every history line and notice it writes is by "Racklore"."""
    return [(r.tenant_id, r.plant_id, r.admin_id) for r in rows(
        s, "select x.tenant_id, x.plant_id, (select m.user_id from tenant_member m where m.tenant_id = x.tenant_id "
           "and m.role in ('owner', 'admin') order by (m.role = 'owner') desc, m.user_id limit 1) as admin_id "
           "from (select distinct t.tenant_id, t.plant_id from ticket t where t.routing is not null "
           "and t.status not in ('done', 'verified') and t.priority in ('urgent', 'high') and t.routing->>'accepted_at' is null) x "
           "where exists (select 1 from tenant_member m where m.tenant_id = x.tenant_id and m.role in ('owner', 'admin')) "
           "order by x.tenant_id, x.plant_id limit :n", n=max(1, min(int(limit), 5000)))]


def escalate_plant(s: TenantSession, plant_id: UUID, *, now: Optional[datetime] = None) -> Optional[list[dict[str, Any]]]:
    """``escalate_due`` for one plant, one run at a time: None when another run holds the plant (it is skipped, not queued).
    Running it again at the same moment changes nothing: each item moves up only when its next level is due."""
    got = one_or_none(s, "select pg_try_advisory_xact_lock(hashtextextended(:p, 203)) as ok", p=str(plant_id))
    if got is None or not got.ok:
        return None
    return escalate_due(s, plant_id, now=now)
