"""Plant and department hubs (brief 234): the links between the two hierarchies. Read-only; fixed rules, no AI.

GET /plant-hub?plant_id=   the plants, each line with its machines, owners and their departments, the departments with
                           the lines they own, the plant leadership KPIs (224) and whose goals belong to the plant (225).
                           Without ``plant_id``: every plant.

Numbers are not computed here: line and plant figures stay with 219, KPIs with 224, goals with 225, people with 223.
Line ownership is shown to everyone who can read the plant (like a name on the machine); whether the viewer may open
that person is ``org.can_see`` (223), decided here. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from typing import Any, Iterator, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from rules import kpi_library as lib

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["plant-hub"])
LEADERSHIP = "plant_leadership"


class PlantHubRef(BaseModel):
    id: str
    name: str


class PlantHubOwner(BaseModel):
    user_id: str
    name: str
    department_id: Optional[str]
    department_key: Optional[str]
    department_name: Optional[str]
    can_open: bool                                   # 223 can_see: may the viewer open this person's page


class PlantHubLine(BaseModel):
    line_id: str
    name: str
    plant_id: str
    plant_name: str
    machines: list[PlantHubRef]
    owners: list[PlantHubOwner]                           # empty: nobody owns this line (Health lists it)


class PlantHubDepartment(BaseModel):
    id: str
    key: str
    name: str
    line_ids: list[str]                              # lines owned by someone in the department


class PlantHubKpi(BaseModel):
    plant_id: str
    kpi_key: str
    name: str
    unit: str
    period_start: date
    value: Optional[float]
    status: str                                      # live | partial | no_data
    feed_hint: str


class PlantHubOut(BaseModel):
    me: str
    plants: list[PlantHubRef]
    current_plant_id: Optional[str]                  # where /plant goes: the viewer's plant, else the first
    lines: list[PlantHubLine]
    departments: list[PlantHubDepartment]
    kpis: list[PlantHubKpi]
    goal_owner_ids: list[str]                        # the plants, their departments, teams and people


def assemble(org: Any, places: dict[str, list[dict[str, Any]]], values: dict[str, list[Any]], me: str,
             plant_id: Optional[str] = None) -> dict[str, Any]:
    """Pure: the org chart (223) and the places (names) joined both ways. ``values``: plant id -> KPI values (224)."""
    plants = [{"id": p["id"], "name": p["name"]} for p in places["plants"]]
    names = {p["id"]: p["name"] for p in plants}
    scope = [plant_id] if plant_id else list(names)
    depts = {d.id: d for d in org.departments}
    machines: dict[str, list[dict[str, str]]] = {}
    for m in places["machines"]:
        machines.setdefault(m["line_id"], []).append({"id": m["id"], "name": m["name"]})

    def owner(user_id: str) -> dict[str, Any]:
        person, dept = org.people.get(user_id), org.department_of(user_id)
        return {"user_id": user_id, "name": (person and (person.name or person.email)) or "Unnamed",
                "department_id": dept.id if dept else None, "department_key": dept.key if dept else None,
                "department_name": dept.name if dept else None, "can_open": org.can_see(me, user_id)}

    lines = [{"line_id": x["id"], "name": x["name"], "plant_id": x["plant_id"], "plant_name": names.get(x["plant_id"], ""),
              "machines": machines.get(x["id"], []), "owners": [owner(u) for u in org.owners_of("line", x["id"])]}
             for x in places["lines"] if x["plant_id"] in scope]
    owned: dict[str, list[str]] = {}
    for line in lines:
        for o in line["owners"]:
            if o["department_key"] and line["line_id"] not in owned.setdefault(o["department_key"], []):
                owned[o["department_key"]].append(line["line_id"])
    departments = [{"id": d.id, "key": d.key, "name": d.name, "line_ids": owned.get(d.key, [])}
                   for d in org.departments if d.scope == "company" and not d.hidden]

    kpis = []
    for pid in scope:
        for v in values.get(pid, []):
            d = lib.get_def(v.kpi_key)
            if d is not None:
                kpis.append({"plant_id": pid, "kpi_key": v.kpi_key, "name": d.name, "unit": d.unit,
                             "period_start": v.period_start, "value": v.value, "status": v.status,
                             "feed_hint": v.feed_hint})

    people = [p.person_id for p in org.positions if p.person_id and p.plant_id in scope]
    ids = scope + [d.id for d in depts.values() if d.plant_id in scope] + people
    ids += [t["id"] for t in places.get("teams", []) if t["plant_id"] in scope]

    home = next((p.plant_id for p in org.positions if p.person_id == me and p.plant_id in names), None)
    return {"me": me, "plants": plants, "current_plant_id": home or (plants[0]["id"] if plants else None),
            "lines": lines, "departments": departments, "kpis": kpis, "goal_owner_ids": list(dict.fromkeys(ids))}


class SqlSource:
    """One tenant session per request."""

    def __init__(self, s: Any):
        from store import org

        self.s, self.org = s, org.Org(s)

    def places(self) -> dict[str, list[dict[str, Any]]]:
        from store import org

        return org.directory(self.s)

    def values(self, plant_id: str) -> list[Any]:
        from store import kpi_values

        return kpi_values.latest(self.s, department=(LEADERSHIP, plant_id))


@contextmanager
def _source(principal: Any) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield SqlSource(s)


@router.get("/plant-hub", response_model=PlantHubOut)
def plant_hub(plant_id: Optional[UUID] = None, principal=Depends(require("plant:read"))) -> PlantHubOut:
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(403, "These views are for signed-in people.")
    with _source(principal) as src:
        places = src.places()
        pid = str(plant_id) if plant_id else None
        known = [p["id"] for p in places["plants"]]
        if pid and pid not in known:                 # another company's plant looks like one that does not exist
            raise HTTPException(404, "Plant not found")
        values = {p: src.values(p) for p in ([pid] if pid else known)}
        return PlantHubOut(**assemble(src.org, places, values, str(principal.user_id), pid))


__all__ = ["router"]
