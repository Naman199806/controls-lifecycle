"""Who opens which page (brief 230): role = department + level, and one fixed matrix row per page key.

A role comes from the person's position in the org chart (brief 223). ``admin`` is a flag on top: owners and admins open
everything. The five older roles (brief 183) stay as aliases. Each row says, for every department and level, ``open``,
``read-only`` or ``none``, and why. A plant admin may only WIDEN a row for a role, never narrow it, and some rows cannot
be widened at all. This shapes what people see; the API's scopes and the 206 permission matrix still decide every write.
Fixed rules, no AI, no database.

The web reads the same table from ``apps/web/features/access/matrix.json``; regenerate it after a change with
``python -m rules.access``. A test fails when the two differ.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

DEPARTMENTS = ("plant_leadership", "production", "maintenance", "quality", "controls", "process_engineering",
               "continuous_improvement", "npi")
LEVELS = ("individual", "lead", "manager", "director")
NONE, READ, OPEN = "none", "read-only", "open"
RANK = {NONE: 0, READ: 1, OPEN: 2}

#: The five roles of brief 183 (and the persona spellings) as department + level, so saved prefs keep working.
ALIASES: dict[str, tuple[str, str]] = {
    "manager": ("plant_leadership", "manager"),
    "maintenance": ("maintenance", "individual"),
    "line-owner": ("production", "lead"),
    "line_owner": ("production", "lead"),
    "engineer": ("production", "lead"),
    "quality": ("quality", "individual"),
    "controls": ("controls", "individual"),
}


def legacy_role(department: Optional[str]) -> str:
    """The old role closest to a department: what saved sidebar prefs and older screens are keyed on."""
    return {"plant_leadership": "manager", "maintenance": "maintenance", "quality": "quality",
            "controls": "controls"}.get(department or "", "line-owner")


@dataclass(frozen=True)
class Viewer:
    department: Optional[str] = None            # None: no position in the org chart yet
    level: str = "individual"
    admin: bool = False
    has_reports: bool = False
    contribution_off: bool = False              # the company switch of brief 229


def viewer_for(*, department: Optional[str] = None, level: Optional[str] = None, persona: Optional[str] = None,
               org_configured: bool = False, admin: bool = False, has_reports: bool = False,
               contribution_off: bool = False) -> Viewer:
    """With an org chart, only the position counts (a self-picked persona never widens anything). Without one, the old
    role is the only thing known and stands in as its alias."""
    if not org_configured and persona in ALIASES:
        department, level = ALIASES[persona]
    return Viewer(department if department in DEPARTMENTS else None, level if level in LEVELS else "individual",
                  admin, has_reports, contribution_off)


# ---- the matrix -------------------------------------------------------------------------------------------------------
# A selector is "*" or a department key, optionally ":level" meaning that level or above. "admin" matches nobody here:
# admins open everything anyway, so a row with only "admin" is closed to all others.

EVERYONE = ("*",)


@dataclass(frozen=True)
class Page:
    key: str
    label: str
    why: str
    routes: tuple[str, ...] = ()
    open: tuple[str, ...] = EVERYONE
    read: tuple[str, ...] = field(default=())
    widen: bool = True


def _p(key: str, label: str, why: str, routes: Sequence[str] = (), *, open: Sequence[str] = EVERYONE,  # noqa: A002
       read: Sequence[str] = (), widen: bool = True) -> Page:
    return Page(key, label, why, tuple(routes), tuple(open), tuple(read), widen)


_LEADERSHIP = ("plant_leadership",)
_EVERY = "Everyday work: every department uses it."
_OWN = "Your own things; the server only ever returns yours."
_DATA = "Controls, line leads and managers keep data flowing; others can check it."

#: Route patterns: ``[x]`` is one path segment, a trailing ``/*`` covers everything below. The most specific wins.
PAGES: tuple[Page, ...] = (
    _p("home", "Home", _EVERY, ["/"]),
    _p("me", "Me", _OWN, ["/me", "/welcome/*"]),
    _p("my-scorecard", "My scorecard", _OWN, ["/me/scorecard"]),
    _p("my-contribution", "My contribution", _OWN),
    _p("my-goals", "My goals", _OWN),
    _p("my-alerts", "My alerts", _OWN, ["/me/alerts"]),
    _p("my-settings", "My settings", _OWN,
       ["/settings/notifications", "/settings/lines", "/settings/focus"]),
    _p("my-work", "My work", _EVERY, ["/my-work"]),
    _p("tickets", "Tickets", _EVERY, ["/tickets/*", "/work-orders/*"]),
    _p("department-queue", "Department queue", _EVERY),
    _p("projects", "Projects", _EVERY, ["/projects/*", "/lines/[id]/projects/*"]),
    _p("book", "Line book", _EVERY, ["/book/*", "/lines/[id]/book", "/machines/[id]/book", "/lines/[id]/hub/*"]),
    _p("machines", "Machines", _EVERY, ["/machines/*"]),
    _p("my-line", "Line pages", "Everyone works on a line; what may be changed there is checked on each action.",
       ["/lines/[id]/*"]),
    _p("my-lines", "My lines", "Lists only the lines you own.", ["/my-lines/*"]),
    _p("lines", "Plants and lines", _EVERY, ["/lines", "/lines/new", "/plants/*"]),
    _p("plant-overview", "Plant overview", "Plant numbers are shared with everyone."),
    _p("company", "Company", "Company and plant numbers are shared with everyone.", ["/company"]),
    _p("my-machines", "My machines", "Lists the machines you look after; any machine page is open to everyone."),
    _p("plant", "Plant", "Leadership and managers run the plant; others can follow it.", ["/plant/*"],
       open=(*_LEADERSHIP, "*:manager"), read=EVERYONE),
    _p("departments", "Departments", "Everyone can see which departments exist.", ["/departments"]),
    _p("department", "Another department's pages", "A department's own chain and plant leadership.",
       ["/departments/[id]/*"], open=_LEADERSHIP),
    _p("team", "My team", "For people who lead others.", ["/team", "/team/projects", "/team/[id]"],
       open=("*:lead",), widen=False),
    _p("one-pagers", "Team one-pagers", "For people who lead others, while the contribution record is on (229).",
       ["/team/one-pagers"], open=("*:lead",), widen=False),
    _p("people", "People", "A person's pages open to them and the chain above them.", ["/people/[id]/*"], widen=False),
    _p("floor", "Floor view", _EVERY, ["/floor", "/floor/*"]),
    _p("rounds", "Operator rounds", _EVERY, ["/floor/rounds", "/lines/[id]/rounds"]),
    _p("changeovers", "Changeovers", _EVERY, ["/floor/changeover", "/lines/[id]/changeovers"]),
    _p("walkdown", "Walkdown", _EVERY, ["/walkdown/*"]),
    _p("incidents", "Incidents", _EVERY, ["/incidents/*"]),
    _p("pm", "PM", _EVERY, ["/lines/[id]/pm"]),
    _p("capture", "Capture a fix", _EVERY, ["/capture"]),
    _p("weekly-review", "Weekly review", "Line leads and above run the review; others read it.", ["/lines/[id]/review"],
       open=(*_LEADERSHIP, "production", "continuous_improvement", "*:lead"), read=EVERYONE),
    _p("review", "Review", _EVERY, ["/review", "/workspace/*"]),
    _p("alerts", "Alerts", _EVERY, ["/alerts/*"]),
    _p("reports", "Reports", _EVERY, ["/reports/*"]),
    _p("goals", "Goals", _EVERY, ["/goals"]),
    _p("kpi-library", "KPI library", "Definitions are shared; managers and the improvement leads edit them (206).",
       ["/settings/kpis/*"], open=("*:manager", "continuous_improvement:lead", "process_engineering:lead"), read=EVERYONE),
    _p("select", "Find a part", _EVERY, ["/select"]),
    _p("parts", "Parts", _EVERY),
    _p("spares", "Spares", _EVERY, ["/spares"]),
    _p("installed-base", "Installed base", _EVERY, ["/installed-base", "/devices/*"]),
    _p("sourcing", "Sourcing", _EVERY, ["/sourcing/*", "/lines/[id]/sourcing"]),
    _p("add-data", "Add data", "Anyone can bring a file in; the server checks what it may change.",
       ["/add-data/*", "/upload", "/import/*"]),
    _p("go-live", "Go live", "Leads, controls and leadership run go-live; others can follow it.", ["/go-live/*"],
       open=(*_LEADERSHIP, "controls", "*:lead"), read=EVERYONE),
    _p("connect-data", "Connect data", _DATA, ["/lines/[id]/data", "/settings/integrations/connections"],
       open=(*_LEADERSHIP, "controls", "production:lead", "*:manager"), read=EVERYONE),
    _p("data-health", "Data health", _DATA, ["/lines/[id]/data-health"],
       open=(*_LEADERSHIP, "controls", "production:lead", "*:manager"), read=EVERYONE),
    _p("what-changed", "What changed", _EVERY, ["/lines/[id]/changes/*"]),
    _p("settings", "Settings", "Company setup: plant managers and admins (206 plant settings).", ["/settings/*"],
       open=("plant_leadership:manager",), read=("*:manager",)),
    _p("permissions", "Permissions", "Only admins change who can do what (206).", ["/settings/permissions",
       "/settings/security", "/settings/access"], open=("admin",), read=("plant_leadership:manager",), widen=False),
    _p("audit", "Audit log and links", "Only admins read the audit log and manage links (206).",
       ["/settings/audit", "/settings/links"], open=("admin",), widen=False),
    _p("org", "Org chart", "Admins edit it; leads and above see their own chain (223).", ["/settings/org"],
       open=("admin",), read=("*:lead", *_LEADERSHIP), widen=False),
    _p("admin", "Admin", "Racklore setup, admins only.", ["/admin/*"], open=("admin",), widen=False),
    _p("hmi", "HMI screens", _EVERY, ["/hmi"]),
    _p("voice", "Voice notes", _EVERY, ["/voice/*"]),
    _p("use-cases", "Use cases", _EVERY, ["/use-cases/*"]),
    _p("roi", "ROI", _EVERY, ["/roi"]),
    _p("cad", "Fixtures and brackets", _EVERY, ["/cad/*"]),
    _p("migrate", "Move from another system", _EVERY, ["/migrate/*"]),
)
BY_KEY = {p.key: p for p in PAGES}

#: Pages with no role: sign-in, first run, other audiences, and links whose token is the access.
PUBLIC_ROUTES = (
    "/login", "/auth/*", "/invite/*", "/try/*", "/embed/*", "/it-review/*", "/oem/*", "/onboard", "/onboarding",
    "/unsubscribe", "/design", "/hmi/*", "/tickets/board/*", "/tickets/guest/*", "/floor/t/*",
    "/settings/case-studies/approve/*", "/admin/go-live/target",
)


def _matches(selector: str, v: Viewer) -> bool:
    dept, _, level = selector.partition(":")
    if dept == "admin":
        return False
    if dept != "*" and dept != v.department:
        return False
    return not level or (v.department is not None and LEVELS.index(v.level) >= LEVELS.index(level))


def base_access(page: Page, v: Viewer) -> str:
    """The fixed cell, before admin, grants and the per-person rules."""
    if any(_matches(s, v) for s in page.open):
        return OPEN
    return READ if any(_matches(s, v) for s in page.read) else NONE


@dataclass(frozen=True)
class Grant:
    """One widening by a plant admin. ``level`` None means every level of the department."""
    page_key: str
    department: str
    level: Optional[str]
    access: str


class CannotWiden(ValueError):
    """The widening is not one a plant admin may make."""


def check_grant(g: Grant) -> None:
    page = BY_KEY.get(g.page_key)
    if page is None:
        raise CannotWiden("Unknown page")
    if not page.widen:
        raise CannotWiden(f"{page.label} can't be widened: {page.why}")
    if g.department not in DEPARTMENTS or (g.level is not None and g.level not in LEVELS):
        raise CannotWiden("Unknown department or level")
    if g.access not in (READ, OPEN):
        raise CannotWiden("A page can only be widened to read-only or open, never taken away")
    levels = (g.level,) if g.level else LEVELS
    if not any(RANK[g.access] > RANK[base_access(page, Viewer(g.department, x))] for x in levels):
        raise CannotWiden("That role already has this much access; a change can only widen")


def access_for(key: str, v: Viewer, grants: Iterable[Grant] = ()) -> str:
    """The one answer for a page key. An unknown key is closed to everyone but admins."""
    page = BY_KEY.get(key)
    if v.admin:
        return OPEN
    if page is None or (key == "one-pagers" and v.contribution_off):
        return NONE
    got = base_access(page, v)
    if key in ("team", "one-pagers") and v.has_reports:
        got = OPEN
    for g in grants:
        if (page.widen and g.page_key == key and g.department == v.department and g.level in (None, v.level)
                and RANK.get(g.access, 0) > RANK[got]):
            got = g.access
    return got


def may_open_department(v: Viewer, department: Optional[str], grants: Iterable[Grant] = ()) -> str:
    """A department's own pages: its chain and leadership, else whatever the "department" row (and grants) say."""
    if v.department is not None and v.department == department:
        return OPEN
    return access_for("department", v, grants)


def _pattern(route: str) -> tuple[re.Pattern[str], int]:
    deep = route.endswith("/*")
    body = route[:-2] if deep else route
    parts = [("[^/]+" if s.startswith("[") else re.escape(s)) for s in body.split("/")[1:] if s]
    rx = "^/" + "/".join(parts) + ("(?:/.*)?$" if deep else "$")
    # More literal segments win, then more segments, then an exact route over a "/*" one.
    literal = sum(1 for p in parts if p != "[^/]+")
    return re.compile(rx), literal * 100 + len(parts) * 10 + (0 if deep else 1)


_ROUTES = [(*_pattern(r), p.key) for p in PAGES for r in p.routes] + [(*_pattern(r), None) for r in PUBLIC_ROUTES]


def page_for_path(path: str) -> Optional[str]:
    """The page key a web path belongs to, or None (public, or not a page)."""
    path = path.rstrip("/") or "/"
    hits = [(score, key) for rx, score, key in _ROUTES if rx.match(path)]
    return max(hits, key=lambda h: h[0])[1] if hits else None


def table() -> list[dict[str, Any]]:
    """One row per page key with every department × level cell: what the web and Settings show."""
    return [{"key": p.key, "label": p.label, "why": p.why, "widen": p.widen, "routes": list(p.routes),
             "cells": {d: {x: base_access(p, Viewer(d, x)) for x in LEVELS} for d in DEPARTMENTS},
             "unplaced": base_access(p, Viewer())} for p in PAGES]


def export() -> str:
    doc = {"departments": list(DEPARTMENTS), "levels": list(LEVELS), "aliases": {k: list(v) for k, v in ALIASES.items()},
           "public": list(PUBLIC_ROUTES), "pages": table()}
    return json.dumps(doc, separators=(",", ":")).replace('{"key"', '\n{"key"') + "\n"


WEB_MATRIX = Path(__file__).resolve().parents[4] / "apps" / "web" / "features" / "access" / "matrix.json"

__all__ = ["ALIASES", "BY_KEY", "CannotWiden", "DEPARTMENTS", "Grant", "LEVELS", "NONE", "OPEN", "PAGES", "PUBLIC_ROUTES",
           "Page", "READ", "Viewer", "access_for", "base_access", "check_grant", "export", "legacy_role",
           "may_open_department", "page_for_path", "table", "viewer_for"]

if __name__ == "__main__":
    WEB_MATRIX.write_text(export(), encoding="utf-8", newline="\n")
    print(f"wrote {WEB_MATRIX}")
