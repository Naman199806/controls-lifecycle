"""Who can do what (brief 206): the permission matrix, plant security settings and the links that need no login.

The role comes from the JOB an owner or admin gave the person (brief 335), never from the view they chose for
themselves. A member with no job has floor work only (the operator role). Tenant owners and admins pass every check, so
tightening can never lock the plant out of its own settings. For everyone else the answer is a fixed table of
defaults (``ACTIONS``) that an admin can only TIGHTEN: an override removes a role from an action, for the whole plant
or for the members of one team. It can never add a role, and a safety floor (``floor``) keeps the roles a controlled
line-book change always needs. Fixed rules, no AI: nothing here guesses.

Tables (0206): permission_override (deny rows), plant_security (session timeout), and two columns on access_link
(last opened, open count). Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .tenants import JOBS, TenantForbidden, job_setup

ROLES = ("manager", "maintenance", "line_owner", "quality", "controls", "operator")
#: Named after the jobs that carry them (store.tenants), so the invite, this page and the security overview agree.
ROLE_LABEL = {"manager": "Manager", "maintenance": "Technician", "line_owner": "Supervisor or engineer",
              "quality": "Quality", "controls": "Controls", "operator": "Operator"}
NO_JOB_ROLE = "operator"
DOMAINS = ("tickets", "projects", "line_book", "routing", "connections", "plant_settings")
DOMAIN_LABEL = {"tickets": "Tickets", "projects": "Projects", "line_book": "Line book", "routing": "Teams and routing",
                "connections": "Connections", "plant_settings": "Plant settings"}
#: Line-book section types that need approval, as in brief 202.
CONTROLLED_SECTIONS = ("settings", "recipe", "safety", "quality_spec", "sop_steps", "plc_version", "substitution_bom")
SECTION_LABEL = {"settings": "Machine settings and setpoints", "recipe": "Recipes and changeover", "safety": "Safety rules and LOTO points",
                 "quality_spec": "Quality specs and inspection limits", "sop_steps": "SOP steps", "plc_version": "PLC and program versions",
                 "substitution_bom": "Spare substitutions and BOM"}

MAX_OVERRIDES = 400
SESSION_MIN, SESSION_MAX, SESSION_DEFAULT = 15, 1440, 480        # minutes
BOARD_DAYS, GUEST_DAYS, GUEST_MAX_DAYS, BOARD_MAX_DAYS = 30, 7, 14, 365
LINK_KINDS = ("board", "guest")
_ALL = frozenset(ROLES)                          # floor work: every job, the operator included
_STAFF = _ALL - {"operator"}


@dataclass(frozen=True)
class Action:
    key: str
    domain: str
    label: str
    default: frozenset[str]
    floor: frozenset[str] = frozenset()         # roles an override may never remove (the safety rules)


@dataclass(frozen=True)
class Override:
    action: str
    role: str
    team_id: Optional[UUID] = None              # None = the whole plant


def _a(key: str, label: str, roles: Iterable[str], floor: Iterable[str] = ()) -> tuple[str, Action]:
    return key, Action(key, key.split(".", 1)[0], label, frozenset(roles), frozenset(floor))


_M, _MA, _L, _Q, _C, _O = ROLES
_APPROVERS = {
    "settings": ((_C, _L, _M), (_C,)),
    "recipe": ((_L, _Q, _M), (_Q,)),
    "safety": ((_Q, _M, _C), (_Q,)),
    "quality_spec": ((_Q, _M), (_Q,)),
    "sop_steps": ((_MA, _L, _Q, _M), (_Q,)),
    "plc_version": ((_C, _M), (_C,)),
    "substitution_bom": ((_MA, _C, _M), (_MA,)),
}

ACTIONS: dict[str, Action] = dict([
    _a("tickets.create", "Create a ticket", _ALL),
    _a("tickets.comment", "Comment on a ticket", _ALL),
    _a("tickets.create_label", "Create a new ticket label", (_M, _MA, _L, _C)),
    _a("tickets.assign", "Assign or reassign a ticket", (_M, _MA, _L, _C, _O)),
    _a("tickets.close", "Close a ticket", (_M, _MA, _L, _C, _O)),
    _a("tickets.see_restricted", "See restricted tickets", (_M, _Q)),
    _a("projects.edit", "Edit projects", (_M, _L, _C)),
    _a("projects.post_status", "Post a project status", _ALL),
    _a("line_book.edit_general", "Edit general line-book sections", _ALL),
    _a("line_book.propose_change", "Propose a change to a controlled section", _ALL),
    *[_a(f"line_book.approve.{sec}", f"Approve: {SECTION_LABEL[sec]}", roles, floor)
      for sec, (roles, floor) in _APPROVERS.items()],
    _a("routing.edit", "Edit teams, routing rules and owners", (_M,)),
    _a("connections.edit", "Edit live connections", (_M, _C)),
    _a("plant_settings.edit", "Edit plant settings", (_M,)),
    # Brief 328: plant setup, one action per kind of record. Quality keeps the limits it owns; the rest of the setup is
    # the plant manager's, maintenance's, the line owner's and controls'.
    _a("plant_settings.lines", "Set up lines, stations and machines", (_M, _MA, _L, _C)),
    # Brief 353: drawing and publishing are apart, so an admin can let a job draw and send it to someone who may publish.
    _a("plant_settings.publish_layout", "Publish a line's layout", (_M, _MA, _L, _C)),
    _a("plant_settings.maintenance", "Edit maintenance plans and machine records", (_M, _MA, _L, _C)),
    _a("plant_settings.limits", "Set quality limits and baselines", (_M, _L, _Q, _C)),
    _a("plant_settings.spares", "Manage spares, stock and buying", (_M, _MA, _L, _C)),
    _a("plant_settings.import", "Import plant data files", _STAFF),
])

#: Brief 328: what someone who is only an operator or a viewer on their lines may not do. Their floor work (tickets, the
#: line book, project status posts) is not in this set.
SETUP_ACTIONS = frozenset(k for k, a in ACTIONS.items() if a.domain in ("plant_settings", "connections", "routing")) | {"projects.edit"}
#: Line-member roles that are floor work only (line_member, brief 128).
FLOOR_LINE_ROLES = frozenset({"operator", "viewer"})

#: Things only a tenant owner or admin may do. They are not in the matrix: nobody can be given them.
ADMIN_ONLY = ("permissions.edit", "links.manage", "audit.read", "company.settings")
ADMIN_ONLY_LABEL = {"permissions.edit": "Change who can do what", "links.manage": "Manage links that need no login",
                    "audit.read": "Read the audit trail", "company.settings": "Change company settings"}


# ---- pure rules -----------------------------------------------------------------------------------------------------

def role_for_job(job: Optional[str]) -> str:
    """The matrix role a job carries. No job, or one this code does not know, is floor work only."""
    return job_setup(job).permission_role if job in JOBS else NO_JOB_ROLE


def is_floor_only(line_roles: Iterable[str]) -> bool:
    """True for a person who is on lines only as operator or viewer. No line role at all says nothing either way."""
    held = set(line_roles)
    return bool(held) and held <= FLOOR_LINE_ROLES


def is_allowed(action: str, *, role: Optional[str], team_ids: frozenset[UUID] = frozenset(), tenant_admin: bool = False,
               overrides: Sequence[Override] = (), floor_only: bool = False) -> bool:
    """The one answer. Admins pass; an unknown action or role never does; any matching deny override wins."""
    if tenant_admin:
        return action in ACTIONS or action in ADMIN_ONLY
    spec = ACTIONS.get(action)
    if spec is None or role not in spec.default or (floor_only and action in SETUP_ACTIONS):
        return False
    for o in overrides:
        if o.action == action and o.role == role and (o.team_id is None or o.team_id in team_ids):
            return False
    return True


def check_override(action: str, role: str, team_id: Optional[UUID]) -> None:
    spec = ACTIONS.get(action)
    if spec is None:
        raise StoreInvalidInput("Unknown action", details={"field": "action", "action": action})
    if role not in ROLES:
        raise StoreInvalidInput("Unknown role", details={"field": "role", "allowed": list(ROLES)})
    if role not in spec.default:
        raise StoreInvalidInput("That role does not have this permission by default, and permissions can only be tightened.",
                                details={"field": "role", "code": "PERMISSION_CANNOT_LOOSEN"})
    if role in spec.floor:
        raise StoreInvalidInput("This is a safety rule: this role keeps the permission.",
                                details={"field": "role", "code": "PERMISSION_SAFETY_FLOOR"})


def check_override_set(overrides: Sequence[Override]) -> None:
    if len(overrides) > MAX_OVERRIDES:
        raise StoreInvalidInput(f"At most {MAX_OVERRIDES} overrides", details={"field": "overrides"})
    for o in overrides:
        check_override(o.action, o.role, o.team_id)
    for key, spec in ACTIONS.items():                           # the floor also holds for the set as a whole
        gone = {o.role for o in overrides if o.action == key and o.team_id is None}
        if not (spec.default - gone):
            raise StoreInvalidInput("Every action keeps at least one role.", details={"field": "overrides", "action": key})


def matrix_view(overrides: Sequence[Override] = ()) -> list[dict[str, Any]]:
    """One row per action, for the Settings > Permissions table. A cell is tightened when the whole plant lost it;
    ``team_overrides`` lists the team-scoped ones."""
    out = []
    for key, spec in ACTIONS.items():
        roles = {}
        for r in ROLES:
            plant_wide = any(o.action == key and o.role == r and o.team_id is None for o in overrides)
            roles[r] = {"allowed": r in spec.default and not plant_wide, "default": r in spec.default,
                        "tightened": r in spec.default and plant_wide, "locked": r in spec.floor}
        out.append({"action": key, "domain": spec.domain, "label": spec.label, "roles": roles,
                    "team_overrides": [{"role": o.role, "team_id": str(o.team_id)} for o in overrides
                                       if o.action == key and o.team_id is not None]})
    return out


def check_session_timeout(minutes: Any) -> int:
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not SESSION_MIN <= minutes <= SESSION_MAX:
        raise StoreInvalidInput(f"Session timeout is {SESSION_MIN} to {SESSION_MAX} minutes",
                                details={"field": "session_timeout_minutes"})
    return minutes


def default_link_days(kind: str) -> int:
    if kind not in LINK_KINDS:
        raise StoreInvalidInput("kind must be board or guest", details={"field": "kind"})
    return BOARD_DAYS if kind == "board" else GUEST_DAYS


def link_days(kind: str, days: Optional[int]) -> int:
    """Days a new link lives: 30 for a board, 7 for a guest unless asked; guests cap at 14 (brief 200), boards at 365."""
    if days is None:
        return default_link_days(kind)
    cap = GUEST_MAX_DAYS if kind == "guest" else BOARD_MAX_DAYS
    return min(max(1, int(days)), cap)


#: Most privileged first: a person in several identity-provider groups gets the first of these.
JOB_PRIVILEGE = ("manager", "controls", "quality", "engineer", "supervisor", "technician", "operator")
#: Group and SCIM role names understood without any setup: the job itself, and "Plant-Quality", "Line-Owners", ...
IDP_DEFAULT_GROUPS: dict[str, str] = {
    **{j: j for j in JOBS}, **{f"plant-{j}s": j for j in ("manager", "operator", "technician", "supervisor", "engineer")},
    "plant-maintenance": "technician", "line-owners": "supervisor", "plant-quality": "quality",
    "plant-controls": "controls",
}


def map_idp_groups(groups: Iterable[str], mapping: Mapping[str, str] = IDP_DEFAULT_GROUPS) -> Optional[str]:
    """The identity provider's groups or roles -> the person's JOB. Case-insensitive; when several match the most
    privileged wins. None when nothing is mapped. Owner and admin are never given this way."""
    wanted = {k.strip().lower(): v for k, v in mapping.items()}
    hits = {wanted[g.strip().lower()] for g in groups if isinstance(g, str) and g.strip().lower() in wanted}
    hits = {h for h in hits if h in JOB_PRIVILEGE}
    return min(hits, key=JOB_PRIVILEGE.index) if hits else None


def device_type(user_agent: Optional[str]) -> str:
    """phone, tablet, desktop, script or unknown: what an audit row records instead of the raw user agent."""
    ua = (user_agent or "").lower()
    if not ua:
        return "unknown"
    if any(k in ua for k in ("ipad", "tablet")):
        return "tablet"
    if any(k in ua for k in ("iphone", "android", "mobile")):
        return "phone"
    if any(k in ua for k in ("mozilla", "chrome", "safari", "firefox", "edge")):
        return "desktop"
    return "script"


# ---- database -------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Context:
    """What the check needs about the caller: tenant admin?, matrix role, teams."""
    tenant_admin: bool
    role: Optional[str]
    team_ids: frozenset[UUID]
    floor_only: bool = False


def _is_admin(s: TenantSession) -> bool:
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    return bool(r and r.ok)


def require_admin(s: TenantSession, action: str = "change permissions") -> None:
    if not _is_admin(s):
        raise TenantForbidden(f"Only owners and admins can {action}", details={"action": action})


def context(s: TenantSession) -> Context:
    from . import personas
    admin = _is_admin(s)
    try:
        profile = personas.get_profile(s)
        role = None if profile.tenant_role == "viewer" else role_for_job(profile.job)           # a viewer only reads
    except StoreNotFound:
        role = None
    teams = frozenset(r.team_id for r in rows(s, "select team_id from team_member where user_id = :u", u=s.user_id))
    held = rows(s, "select role from line_member where user_id = :u and (until is null or until >= current_date)",
                u=s.user_id)
    return Context(admin, role, teams, is_floor_only(r.role for r in held))


def overrides(s: TenantSession) -> list[Override]:
    return [Override(r.action, r.role, r.team_id) for r in rows(
        s, "select action, role, team_id from permission_override where tenant_id = :t order by action, role, team_id", t=s.tenant_id)]


def check(s: TenantSession, action: str) -> bool:
    c = context(s)
    return is_allowed(action, role=c.role, team_ids=c.team_ids, tenant_admin=c.tenant_admin, overrides=overrides(s),
                      floor_only=c.floor_only)


def allowed_actions(s: TenantSession) -> tuple[Context, list[str]]:
    """The caller's context and every action they may do (the admin-only ones too), for the web to grey out the rest."""
    c, ov = context(s), overrides(s)
    return c, sorted(a for a in (*ACTIONS, *ADMIN_ONLY) if is_allowed(
        a, role=c.role, team_ids=c.team_ids, tenant_admin=c.tenant_admin, overrides=ov, floor_only=c.floor_only))


def replace_overrides(s: TenantSession, new: Sequence[Override]) -> list[Override]:
    """Admin: the plant's deny rows become exactly ``new``. Returns the stored set. The caller writes the audit row."""
    require_admin(s, "change permissions")
    check_override_set(new)
    for o in new:
        if o.team_id is not None and one_or_none(s, "select 1 from team where id = :i", i=o.team_id) is None:
            raise StoreNotFound(f"team {o.team_id} not found")
    execute(s, "delete from permission_override where tenant_id = :t", t=s.tenant_id)
    for o in dict.fromkeys(new):
        execute(s, "insert into permission_override (tenant_id, action, role, team_id, created_by) values (:t, :a, :r, :tm, :u)",
                t=s.tenant_id, a=o.action, r=o.role, tm=o.team_id, u=s.user_id)
    return overrides(s)


def get_security(s: TenantSession, plant_id: UUID) -> dict[str, Any]:
    r = one_or_none(s, "select session_timeout_minutes, updated_at from plant_security where plant_id = :p", p=plant_id)
    return {"plant_id": plant_id, "session_timeout_minutes": r.session_timeout_minutes if r else SESSION_DEFAULT,
            "updated_at": r.updated_at if r else None}


def set_security(s: TenantSession, plant_id: UUID, *, session_timeout_minutes: int) -> dict[str, Any]:
    require_admin(s, "change the session timeout")
    minutes = check_session_timeout(session_timeout_minutes)
    if one_or_none(s, "select 1 from plant where id = :p", p=plant_id) is None:
        raise StoreNotFound(f"plant {plant_id} not found")
    execute(s, "insert into plant_security (plant_id, tenant_id, session_timeout_minutes, updated_by) values (:p, :t, :m, :u) "
               "on conflict (plant_id) do update set session_timeout_minutes = excluded.session_timeout_minutes, "
               "updated_by = excluded.updated_by, updated_at = now()", p=plant_id, t=s.tenant_id, m=minutes, u=s.user_id)
    return get_security(s, plant_id)


# ---- links that need no login ---------------------------------------------------------------------------------------

def link_status(row: Mapping[str, Any], now: datetime) -> str:
    if row.get("revoked_at"):
        return "revoked"
    if row.get("expires_at") and row["expires_at"] <= now:
        return "expired"
    return "active"


def list_links(s: TenantSession, *, include_inactive: bool = False, limit: int = 200,
               now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Every board and guest link of the tenant in one list: who made it, when, when it expires, last opened."""
    require_admin(s, "see links")
    now = now or datetime.now(timezone.utc)
    out = []
    for r in rows(s, "select l.id, l.plant_id, l.kind, l.ticket_id, l.label, l.created_by, l.created_at, l.expires_at, l.revoked_at, "
                     "l.last_opened_at, l.open_count, p.name as plant_name, t.number as ticket_number, t.title as ticket_title, "
                     "(select user_name from team_member m where m.user_id = l.created_by limit 1) as created_by_name "
                     "from access_link l join plant p on p.id = l.plant_id left join ticket t on t.id = l.ticket_id "
                     "where l.tenant_id = :t order by l.created_at desc limit :n", t=s.tenant_id, n=min(max(1, limit), 500)):
        d = dict(r._mapping)
        d["status"] = link_status(d, now)
        if include_inactive or d["status"] == "active":
            out.append(d)
    return out


def revoke_link(s: TenantSession, link_id: UUID) -> dict[str, Any]:
    require_admin(s, "revoke links")
    r = one_or_none(s, "update access_link set revoked_at = coalesce(revoked_at, now()) where id = :i "
                       "returning id, kind, label, plant_id, ticket_id", i=link_id)
    if r is None:
        raise StoreNotFound(f"link {link_id} not found")
    return dict(r._mapping)


def apply_default_expiry(s: TenantSession, link_id: UUID, kind: str, days: Optional[int] = None,
                         now: Optional[datetime] = None) -> Optional[datetime]:
    """A board link gets its 30-day expiry (the 200 store makes boards that never expire). Guest expiry is set at creation."""
    if kind != "board":
        return None
    when = (now or datetime.now(timezone.utc)) + timedelta(days=link_days("board", days))
    execute(s, "update access_link set expires_at = :e where id = :i and kind = 'board'", e=when, i=link_id)
    return when


def touch_link(s: Any, link_id: UUID) -> None:
    """Service role, no login: note that a link was just opened (last opened + count)."""
    execute(s, "update access_link set last_opened_at = now(), open_count = open_count + 1 where id = :i", i=link_id)


__all__ = ["IDP_DEFAULT_GROUPS", "JOB_PRIVILEGE", "NO_JOB_ROLE", "ACTIONS", "ADMIN_ONLY", "ADMIN_ONLY_LABEL", "Action", "CONTROLLED_SECTIONS", "Context", "DOMAINS",
           "FLOOR_LINE_ROLES", "Override", "ROLES", "SETUP_ACTIONS", "allowed_actions", "is_floor_only",
           "apply_default_expiry", "check", "check_override", "check_override_set", "check_session_timeout", "context",
           "default_link_days", "device_type", "get_security", "is_allowed", "link_days", "link_status", "list_links",
           "map_idp_groups", "matrix_view", "overrides", "replace_overrides", "require_admin", "revoke_link",
           "role_for_job", "set_security", "touch_link"]
