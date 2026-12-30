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
_PROD, _MAINT, _QUAL, _CTRL = "production", "maintenance", "quality", "controls"
_PE, _CI, _NPI = "process_engineering", "continuous_improvement", "npi"
_EVERY = "Everyday work: every department uses it."
_OWN = "Your own things; the server only ever returns yours."
_FACT = "A shared plant fact: every department can read it; the departments named work in it."
_TOOL = "A specialist tool: only the departments named use it. Others can ask a plant admin."

#: Route patterns: ``[x]`` is one path segment, a trailing ``/*`` covers everything below. The most specific wins.
#: Brief 246: three tiers per department. ``open`` is a department's own work; ``read`` is the shared plant facts
#: (lines, machines, line book, reports, weekly review); everything else is ``none`` (specialist tools of another department).
PAGES: tuple[Page, ...] = (
    _p("home", "Home", _EVERY, ["/"]),
    _p("me", "Me", _OWN, ["/me", "/welcome/*"]),
    _p("my-scorecard", "My scorecard", _OWN, ["/me/scorecard", "/me/scorecard/wins", "/me/scorecard/papercuts"]),
    _p("my-contribution", "My contribution", _OWN),
    _p("my-goals", "My goals", _OWN),
    _p("my-alerts", "My alerts", _OWN, ["/me/alerts"]),
    _p("my-settings", "My settings", _OWN,
       ["/settings/notifications", "/settings/lines", "/settings/focus"]),
    _p("my-work", "My work", _EVERY, ["/my-work"]),
    _p("tickets", "Tickets", "Every department's work arrives as tickets.", ["/tickets/*"]),
    _p("work-orders", "Work orders", "Work orders are one ticket kind.", ["/work-orders/*"]),
    _p("department-queue", "Department queue", "Every department has its own work queue."),
    _p("projects", "Projects", "Leadership, production, process engineering, improvement and launch run projects; others read them.",
       ["/projects/*", "/lines/[id]/projects/*"], open=(*_LEADERSHIP, _PROD, _PE, _CI, _NPI), read=EVERYONE),
    _p("book", "Line book", "Production, quality, controls, process engineering and launch work from the line book; others read it.",
       ["/book/*", "/lines/[id]/book", "/machines/[id]/book", "/lines/[id]/hub/*"],
       open=(_PROD, _QUAL, _CTRL, _PE, _NPI), read=EVERYONE),
    _p("machines", "Machines", "Maintenance, controls, process engineering and launch work on machines; others read the list.",
       ["/machines/*"], open=(_MAINT, _CTRL, _PE, _NPI), read=EVERYONE),
    _p("my-line", "Line pages", "Every line's pages are shared plant facts; what may be changed there is checked on each action.",
       ["/lines/[id]/*"], open=(_PROD,), read=EVERYONE),
    _p("my-lines", "My lines", "Production and quality follow their lines; others read the list.", ["/my-lines/*"],
       open=(_PROD, _QUAL), read=EVERYONE),
    _p("lines", "Plants and lines", "Plants and lines are shared plant facts; leadership sets them up.",
       ["/lines", "/lines/new", "/plants/*"], open=_LEADERSHIP, read=EVERYONE),
    _p("plant-overview", "Plant overview", "Plant numbers are shared plant facts.", open=_LEADERSHIP, read=EVERYONE),
    _p("company", "Company", "Company and plant numbers are shared plant facts.", ["/company", "/company/portfolio"],
       open=_LEADERSHIP, read=EVERYONE),
    _p("my-machines", "My machines", "Maintenance looks after machines; any machine page is readable by everyone.",
       open=(_MAINT,), read=EVERYONE),
    _p("plant", "Plant", "Leadership and managers run the plant; others can follow it.", ["/plant/*"],
       open=(*_LEADERSHIP, "*:manager"), read=EVERYONE),
    _p("departments", "Departments", "Everyone can see which departments exist; leadership works across them.",
       ["/departments"], open=_LEADERSHIP, read=EVERYONE),
    _p("department", "Another department's pages", "A department's own chain and plant leadership.",
       ["/departments/[id]/*"], open=_LEADERSHIP),
    _p("team", "My team", "For people who lead others.", ["/team", "/team/projects", "/team/[id]"],
       open=("*:lead",), widen=False),
    _p("one-pagers", "Team one-pagers", "For people who lead others, while the contribution record is on (229).",
       ["/team/one-pagers"], open=("*:lead",), widen=False),
    _p("people", "People", "A person's pages open to them and the chain above them.", ["/people/[id]/*"], widen=False),
    _p("floor", "Floor view", "Production and maintenance work from the floor view; others read it.", ["/floor", "/floor/*"],
       open=(_PROD, _MAINT), read=EVERYONE),
    _p("rounds", "Operator rounds", "Production and quality walk the rounds; others read them.",
       ["/floor/rounds", "/lines/[id]/rounds"], open=(_PROD, _QUAL), read=EVERYONE),
    _p("changeovers", "Changeovers", "Production and process engineering own changeovers; others read them.",
       ["/floor/changeover", "/lines/[id]/changeovers"], open=(_PROD, _PE), read=EVERYONE),
    _p("walkdown", "Walkdown", "Floor-facing departments walk down; others read the results.", ["/walkdown/*"],
       open=(_PROD, _QUAL, _CI, _NPI), read=EVERYONE),
    _p("incidents", "Incidents", "Maintenance and quality work incidents; others read them.", ["/incidents/*"],
       open=(_MAINT, _QUAL), read=EVERYONE),
    _p("pm", "PM", "Maintenance owns PM plans; others read them.", ["/lines/[id]/pm"], open=(_MAINT,), read=EVERYONE),
    _p("capture", "Capture a fix", "Anyone on the floor can capture a fix.", ["/capture"],
       open=(_PROD, _MAINT, _QUAL), read=EVERYONE),
    _p("weekly-review", "Weekly review", "Line leads and above run the review; others read it.", ["/lines/[id]/review"],
       open=(*_LEADERSHIP, _PROD, _QUAL, _CI, "*:lead"), read=EVERYONE),
    _p("review", "Review", "Everyone reviews what is waiting on them.", ["/review", "/workspace/*"]),
    _p("alerts", "Alerts", _EVERY, ["/alerts/*"]),
    _p("reports", "Reports", "Leadership, quality, improvement and launch use reports; others read them.", ["/reports/*"],
       open=(*_LEADERSHIP, _QUAL, _CI, _NPI), read=EVERYONE),
    _p("goals", "Goals", _EVERY, ["/goals"]),
    _p("kpi-library", "KPI library", "Definitions are shared; managers, process engineering and improvement edit them (206).",
       ["/settings/kpis/*"], open=("*:manager", _CI, _PE), read=EVERYONE),
    _p("select", "Find a part", "Maintenance picks parts; others read.", ["/select"],
       open=(_MAINT,), read=EVERYONE),
    _p("parts", "Parts", "Maintenance manages parts; others read.", open=(_MAINT,), read=EVERYONE),
    _p("spares", "Spares", "Maintenance owns spares; production, controls and leadership read them.", ["/spares"],
       open=(_MAINT,), read=(*_LEADERSHIP, _PROD, _CTRL)),
    _p("installed-base", "Installed base", "Maintenance and controls keep it; leadership, production, engineering and launch read it.",
       ["/installed-base", "/devices/*"], open=(_MAINT, _CTRL), read=(*_LEADERSHIP, _PROD, _PE, _NPI)),
    _p("sourcing", "Sourcing", _TOOL, ["/sourcing/*", "/lines/[id]/sourcing"],
       open=(_MAINT,), read=(*_LEADERSHIP, _CTRL)),
    _p("add-data", "Add data", _TOOL, ["/add-data/*", "/upload", "/import/*"], open=(_CTRL,)),
    _p("go-live", "Go live", "Controls and leadership run go-live; others can follow it.", ["/go-live/*"],
       open=(*_LEADERSHIP, _CTRL), read=EVERYONE),
    _p("connect-data", "Connect data", "Controls connects the plant's data; other departments use what it brings.",
       ["/lines/[id]/data", "/settings/integrations/connections"], open=(_CTRL,)),
    _p("data-health", "Data health", "Controls keeps data flowing; others can check it.", ["/lines/[id]/data-health"],
       open=(_CTRL,), read=EVERYONE),
    _p("what-changed", "What changed", "PLC changes are controls' work; other departments that run machines can read them.",
       ["/lines/[id]/changes/*"], open=(_CTRL,), read=(*_LEADERSHIP, _PROD, _MAINT, _PE, _NPI)),
    _p("ideas", "Ideas", "Improvement collects ideas; others read them.", open=(_CI,), read=EVERYONE),
    _p("results", "Results", "Improvement verifies results; others read them.", open=(_CI,), read=EVERYONE),
    _p("launches", "Launches", "Launch teams run launches; others read them.", open=(_NPI,), read=EVERYONE),
    _p("launch-issues", "Launch issues and PPAP", "Launch teams own launch issues and PPAP items; others read them.",
       open=(_NPI,), read=EVERYONE),
    _p("eng-changes", "Engineering changes", "Process engineering owns engineering changes; others read them.",
       open=(_PE,), read=EVERYONE),
    _p("fault-history", "Fault history", "Maintenance keeps the fault history; others read it.",
       open=(_MAINT,), read=EVERYONE),
    _p("settings", "Settings", "Company setup: plant managers and admins (206 plant settings).", ["/settings/*"],
       open=("plant_leadership:manager",), read=("*:manager",)),
    _p("permissions", "Permissions", "Only admins change who can do what (206).", ["/settings/permissions",
       "/settings/security", "/settings/access"], open=("admin",), read=("plant_leadership:manager",), widen=False),
    _p("audit", "Audit log and links", "Only admins read the audit log and manage links (206).",
       ["/settings/audit", "/settings/links"], open=("admin",), widen=False),
    _p("org", "Org chart", "Admins edit it; leads and above see their own chain (223).", ["/settings/org"],
       open=("admin",), read=("*:lead", *_LEADERSHIP), widen=False),
    _p("admin", "Admin", "Racklore setup, admins only.", ["/admin/*"], open=("admin",), widen=False),
    _p("hmi", "HMI screens", _TOOL, ["/hmi"], open=(_CTRL,)),
    _p("screen", "Line screen", "A read-only TV screen by the line; its screen token is the access, every role may open it (251).",
       ["/screen/*"], open=("admin",), read=EVERYONE, widen=False),
    _p("voice", "Voice notes", "Production and quality dictate notes; others read them.", ["/voice/*"],
       open=(_PROD, _QUAL), read=EVERYONE),
    _p("use-cases", "Use cases", "For leadership and continuous improvement; it is not other departments' work.",
       ["/use-cases/*"], open=(*_LEADERSHIP, _CI)),
    _p("roi", "ROI", "For leadership and continuous improvement; it is not other departments' work.", ["/roi"],
       open=(*_LEADERSHIP, _CI)),
    _p("cad", "Fixtures and brackets", _TOOL, ["/cad/*"], open=(_CTRL,), read=(_MAINT, _PE)),
    _p("migrate", "Move from another system", _TOOL, ["/migrate/*"], open=(_CTRL,)),
)
BY_KEY = {p.key: p for p in PAGES}

#: What each department's sidebar holds, in order (docs/departments.md). Every key must be open to that department.
#: Everyone also gets Me; leads add My team and My department; admins add Setup. A ``label`` renames the page there.
SIDEBAR: dict[str, tuple[tuple[str, Optional[str]], ...]] = {
    "plant_leadership": (("plant", None), ("departments", None), ("goals", "Goals"), ("weekly-review", None),
                         ("projects", None), ("tickets", None), ("reports", None), ("people", None)),
    "production": (("my-lines", None), ("tickets", None), ("floor", None), ("rounds", None), ("changeovers", None),
                   ("weekly-review", None), ("book", None), ("projects", None)),
    "maintenance": (("my-machines", None), ("work-orders", None), ("pm", None), ("spares", "Spares"), ("fault-history", None),
                    ("machines", None), ("floor", None), ("incidents", None)),
    "quality": (("my-lines", None), ("tickets", None), ("incidents", None), ("rounds", None), ("book", None),
                ("weekly-review", None), ("reports", None)),
    "controls": (("machines", None), ("what-changed", None), ("hmi", None), ("connect-data", None), ("data-health", None),
                 ("tickets", None), ("book", None)),
    "process_engineering": (("book", None), ("eng-changes", None), ("changeovers", None), ("machines", None),
                            ("projects", None), ("kpi-library", None), ("tickets", None)),
    "continuous_improvement": (("projects", None), ("ideas", None), ("weekly-review", None), ("results", None),
                               ("reports", None), ("tickets", None)),
    "npi": (("launches", None), ("launch-issues", None), ("projects", None), ("book", None), ("machines", None),
            ("tickets", None), ("reports", None)),
}

#: Pages with no role: sign-in, first run, other audiences, and links whose token is the access.
PUBLIC_ROUTES = (
    "/login", "/auth/*", "/invite/*", "/try/*", "/embed/*", "/it-review/*", "/oem/*", "/onboard", "/onboarding",
    "/unsubscribe", "/unsubscribe/*", "/trust", "/trust/status/*", "/design", "/before-visit", "/before-visit/*", "/hmi/*", "/tickets/board/*", "/tickets/guest/*", "/floor/t/*",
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
           "public": list(PUBLIC_ROUTES),
           "sidebar": {d: [{"key": k, **({"label": l} if l else {})} for k, l in rows] for d, rows in SIDEBAR.items()},
           "pages": table()}
    return json.dumps(doc, separators=(",", ":")).replace('{"key"', '\n{"key"') + "\n"


def counts(department: str, level: str = "individual") -> dict[str, int]:
    v = Viewer(department, level)
    got = [base_access(p, v) for p in PAGES]
    return {OPEN: got.count(OPEN), READ: got.count(READ), NONE: got.count(NONE)}


def audit() -> str:
    """The persona audit table (brief 246): per department at individual and manager level, the sidebar and the tier counts."""
    lines = ["| Department | Level | Sidebar | Open | Read-only | None |", "|---|---|---|---|---|---|"]
    for d in DEPARTMENTS:
        names = ", ".join(l or BY_KEY[k].label for k, l in SIDEBAR[d])
        for level in ("individual", "manager"):
            c = counts(d, level)
            side = names + ("; + My team, My department" if level == "manager" else "")
            lines.append(f"| {d} | {level} | {side} | {c[OPEN]} | {c[READ]} | {c[NONE]} |")
    return "\n".join(lines)


WEB_MATRIX = Path(__file__).resolve().parents[4] / "apps" / "web" / "features" / "access" / "matrix.json"

__all__ = ["ALIASES", "BY_KEY", "CannotWiden", "DEPARTMENTS", "Grant", "LEVELS", "NONE", "OPEN", "PAGES", "PUBLIC_ROUTES",
           "Page", "READ", "SIDEBAR", "Viewer", "access_for", "audit", "base_access", "check_grant", "counts", "export", "legacy_role",
           "may_open_department", "page_for_path", "table", "viewer_for"]

if __name__ == "__main__":
    WEB_MATRIX.write_text(export(), encoding="utf-8", newline="\n")
    print(f"wrote {WEB_MATRIX}")
