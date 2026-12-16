"""Your sidebar (brief 221): per-person pinned pages, and a plant admin's role defaults and locks.

Page keys are opaque here (the web owns the page catalog and hides what a person cannot open); this module bounds the
shape and size. UI shaping only, never a permission. Tables (0221): sidebar_pref (own row only), sidebar_plant
(admins write). Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible
from .errors import StoreInvalidInput
from .permissions import ROLES, require_admin
from .session import TenantSession

MAX_PINS = 12
MAX_LOCKS = 3
MAX_GROUPS = 6
MAX_LABEL = 24
#: A saved list may also hold pages that do not show right now: the locked ones move up and admin pages hide after a
#: role change. They are kept, not lost, so the stored list is a little longer than what shows.
MAX_STORED = MAX_PINS + MAX_LOCKS + 2
_KEY = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


@dataclass(frozen=True)
class PlantSidebar:
    plant_id: Optional[UUID] = None
    defaults: dict[str, list[str]] = field(default_factory=dict)      # matrix role (line_owner, ...) -> page keys
    locked: list[str] = field(default_factory=list)


def _bad(message: str, name: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name})


def _keys(value: Sequence[str], name: str, limit: int) -> list[str]:
    keys = list(value)
    if len(keys) > limit:
        raise _bad(f"At most {limit} pages", name)
    if len(set(keys)) != len(keys) or not all(isinstance(k, str) and _KEY.match(k) for k in keys):
        raise _bad("Page keys must be unique page names", name)
    return keys


def _text(value: Any, name: str) -> str:
    out = value.strip() if isinstance(value, str) else ""
    if not out or len(out) > MAX_LABEL:
        raise _bad(f"Use 1 to {MAX_LABEL} characters", name)
    return out


def check_prefs(pins: Sequence[Mapping[str, Any]], groups: Sequence[str]) -> dict[str, Any]:
    """The clean document to store: Home first, bounded pins, labels and headings."""
    if len(groups) > MAX_GROUPS:
        raise _bad(f"At most {MAX_GROUPS} headings", "groups")
    names = [_text(g, "groups") for g in groups]
    if len({n.lower() for n in names}) != len(names):
        raise _bad("Heading names must be different", "groups")
    keys = _keys([p.get("key") for p in pins], "pins", MAX_STORED)
    if not keys or keys[0] != "home":
        raise _bad("Home is always first", "pins")
    out = []
    for p, key in zip(pins, keys):
        row: dict[str, str] = {"key": key}
        if p.get("label") is not None:
            row["label"] = _text(p["label"], "label")
        if p.get("group") is not None:
            if key == "home" or p["group"] not in names:
                raise _bad("A pin's heading must be one of your headings", "group")
            row["group"] = p["group"]
        out.append(row)
    return {"pins": out, "groups": names}


def check_plant(defaults: Mapping[str, Sequence[str]], locked: Sequence[str]) -> tuple[dict[str, list[str]], list[str]]:
    clean: dict[str, list[str]] = {}
    for role, keys in defaults.items():
        if role not in ROLES:
            raise _bad("Unknown role", "defaults")
        clean[role] = _keys(keys, "defaults", MAX_PINS)
    lock = _keys(locked, "locked", MAX_LOCKS)
    if "home" in lock:
        raise _bad("Home is always there; lock something else", "locked")
    return clean, lock


# ---- database -------------------------------------------------------------------------------------------------------

def get_prefs(s: TenantSession) -> Optional[dict[str, Any]]:
    r = one_or_none(s, "select prefs from sidebar_pref where tenant_id = :t and user_id = :u", t=s.tenant_id, u=s.user_id)
    return dict(r.prefs) if r else None


def save_prefs(s: TenantSession, pins: Sequence[Mapping[str, Any]], groups: Sequence[str]) -> dict[str, Any]:
    doc = check_prefs(pins, groups)
    execute(s, "insert into sidebar_pref (tenant_id, user_id, prefs) values (:t, :u, cast(:p as jsonb)) "
               "on conflict (tenant_id, user_id) do update set prefs = excluded.prefs, updated_at = now()",
            t=s.tenant_id, u=s.user_id, p=json.dumps(doc))
    return doc


def reset_prefs(s: TenantSession) -> None:
    execute(s, "delete from sidebar_pref where tenant_id = :t and user_id = :u", t=s.tenant_id, u=s.user_id)


def my_plant(s: TenantSession) -> Optional[UUID]:
    """The plant whose defaults apply to me: my home line's, else a line I own or work on, else the first plant."""
    r = one_or_none(s, "select l.plant_id from line l where l.id in ("
                       " select home_line_id from member_profile where tenant_id = :t and user_id = :u) limit 1",
                    t=s.tenant_id, u=s.user_id)
    r = r or one_or_none(s, "select l.plant_id from line_owner o join line l on l.id = o.line_id "
                            "where o.tenant_id = :t and o.user_id = :u order by o.role desc, o.created_at limit 1",
                         t=s.tenant_id, u=s.user_id)
    if r:
        return r.plant_id
    first = one_or_none(s, "select id from plant where tenant_id = :t order by name, id limit 1", t=s.tenant_id)
    return first.id if first else None


def get_plant(s: TenantSession, plant_id: Optional[UUID]) -> PlantSidebar:
    if plant_id is None:
        return PlantSidebar()
    require_visible(s, "plant", plant_id)
    r = one_or_none(s, "select defaults, locked from sidebar_plant where plant_id = :p", p=plant_id)
    return PlantSidebar(plant_id, dict(r.defaults), list(r.locked)) if r else PlantSidebar(plant_id)


def set_plant(s: TenantSession, plant_id: UUID, defaults: Mapping[str, Sequence[str]], locked: Sequence[str]) -> PlantSidebar:
    require_admin(s, "set the sidebar for a plant")
    require_visible(s, "plant", plant_id)
    clean, lock = check_plant(defaults, locked)
    execute(s, "insert into sidebar_plant (plant_id, tenant_id, defaults, locked, updated_by) "
               "values (:p, :t, cast(:d as jsonb), cast(:l as jsonb), :u) on conflict (plant_id) do update set "
               "defaults = excluded.defaults, locked = excluded.locked, updated_by = excluded.updated_by, updated_at = now()",
            p=plant_id, t=s.tenant_id, d=json.dumps(clean), l=json.dumps(lock), u=s.user_id)
    return PlantSidebar(plant_id, clean, lock)


__all__ = ["MAX_GROUPS", "MAX_LABEL", "MAX_LOCKS", "MAX_PINS", "MAX_STORED", "PlantSidebar", "check_plant",
           "check_prefs", "get_plant", "get_prefs", "my_plant", "reset_prefs", "save_prefs", "set_plant"]
