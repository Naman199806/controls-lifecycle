"""Brief 386: the reads a signed-in person would be refused, for `refused` on GET /access/me.

A page part that reads one of these is not mounted, so nothing is asked only to be turned down. It shapes what is shown:
every route keeps its own check, which still decides. A read is named by its route template, or by a concrete path when
the answer depends on which plant it is. A read not listed is asked as before.
"""
from __future__ import annotations

from typing import Any, Iterable

from rules import access as R

#: The route wants the `admin` scope: Racklore staff and operator keys, not a plant's own owner.
STAFF = ("/admin/doctor", "/admin/health", "/admin/lois", "/admin/ops", "/admin/pilot-command", "/admin/pilot-health",
         "/admin/pilots", "/admin/pipeline/summary")
#: Brief 392: the company's own keys and connections: its owners and admins, and Racklore staff (the `admin` scope).
COMPANY = ("/api-keys", "/integrations", "/partners", "/v1/webhooks")
#: The route (or the store under it) is for the company's owners and admins.
ADMINS = ("/ai-usage", "/onboarding/change-requests", "/papercuts", "/plants/{plant_id}/access-links",
          "/tenant/deletion-requests", "/tenant/exports", "/tenants/{tenant_id}/invites")
#: Asked by a page, but their route modules may not be switched on (api/registry.py NOT_REGISTERED, or not built).
OPTIONAL = ("/lines/{line_id}/live-alerts", "/lines/{line_id}/live-kpis", "/me/live-alerts/weekly", "/security/self-check")


def refused_reads(principal: Any, facts: Any, grants: Iterable[R.Grant], registered: Iterable[str],
                  views: dict[str, Any] | None) -> list[str]:
    """``views``: what the plant, company and department views would answer (see ``plant_views``); None: not known."""
    from .routes.access import READ_RULES, _decide

    out: set[str] = set(OPTIONAL) - set(registered)
    if not principal.has_scope("admin"):
        out.update(STAFF)
    if not principal.has_scope("oem:read"):
        out.add("/oem/me")
    if not facts.admin:
        out.update(ADMINS)
        if not principal.has_scope("admin"):
            out.update(COMPANY)
    if facts.visible_people is not None:            # not somebody who sees the whole chart
        out.add("/org/health")
    src = _Grants(grants)
    out.update(path for path, rule in READ_RULES.items()
               if rule.startswith("page:") and "{" not in path and not _decide(rule, src, facts, {}))
    for d in R.DEPARTMENTS:
        if not _decide("department:department_key", src, facts, {"department_key": d}):
            out.add(f"/departments/{d}/work")
    if views is not None:
        if not views["company"]:
            out.add("/company/overview")
        if not views["visible"]:
            out.add("/portfolio")
        if views["home"] not in views["leads"]:
            out.add("/my-team/departments")
        out.update(f"/my-team/departments/{d}" for d in views["closed"])
        for plant in views["plants"]:
            if plant not in views["visible"]:
                out.add(f"/plants/{plant}/overview")
            if plant not in views["leads"]:
                out.add(f"/my-team/departments?plant_id={plant}")
    return sorted(out)


def route_paths(routes: Iterable[Any]) -> Iterable[str]:
    """Every route template the app serves. FastAPI keeps included routers lazy: walk into them."""
    for r in routes:
        inner = getattr(r, "effective_candidates", None)
        if inner:
            yield from route_paths(inner())
        else:
            yield getattr(r, "path", "")


class _Grants:
    def __init__(self, grants: Iterable[R.Grant]):
        self._grants = list(grants)

    def grants(self) -> list[R.Grant]:
        return self._grants

    def department_key(self, key: str) -> str:
        return key


def plant_views(s: Any, me: str, admin: bool) -> dict[str, Any]:
    """The same questions the plant overview, company, portfolio and department routes ask, on the caller's session."""
    from rules import my_team
    from fastapi import HTTPException
    from store import permissions, rollup

    from . import rollup_rules
    from .routes.my_team import SqlSource as TeamSource

    plants = dict(rollup.plants(s))
    operations = rollup.is_operations(s)
    visible = rollup_rules.visible_plants(list(plants), is_admin=admin, is_operations=operations,
                                          role=permissions.context(s).role, team_plants=rollup.team_plants(s))
    try:
        reader = TeamSource(s).reader
    except HTTPException:
        reader = None                                        # no org chart: the department views say so themselves
    leads = set(plants) if reader is None else {p for p in plants if my_team.may_see_plant(reader, me, p)}
    home = (reader and my_team.home_plant(reader, me)) or next(iter(sorted(plants, key=plants.get)), None)
    return {"plants": list(plants), "visible": set(visible), "home": home,
            "company": rollup_rules.company_allowed(is_admin=admin, is_operations=operations),
            "leads": leads,
            "closed": [] if reader is None else [str(d.id) for d in reader.departments()
                                                 if d is not None and not my_team.may_see_department(reader, me, str(d.id))]}
