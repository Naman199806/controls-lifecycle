"""Add a line, step by step (brief 196): the wizard's saved state, stations in flow order, machines per station.

GET    /lines/{id}/setup                  basics, people, furthest step, stations with their machines, machines not on
                                          a station, and the check-step list of what is set and what is missing
PUT    /lines/{id}/setup/basics           step 1 (and the line's name); saves what is sent, remembers the step
PUT    /lines/{id}/setup/people           step 4 (owner, maintenance lead)
PUT    /lines/{id}/setup/stations         step 2: the whole ordered list; listed stations keep their id
POST   /lines/{id}/setup/machines         step 3: add a machine to a station (vendor in full, catalog number normalized)
PATCH  /machines/{id}/setup               change a machine's details or move it to another station
POST   /lines/{id}/setup/finish           step 5: needs a station and a machine
POST   /lines/{id}/setup/import           asset-list rows (station, machine, vendor, ...) or the sample packaging line
POST   /plants/{id}/lines/setup           a new line: empty, or copied from another line as a template
GET    /line-setups/unfinished            lines started and not finished, to continue

Machines stay rows in ``machine`` (history, stops and work orders stay attached). Read-only toward plant systems.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from parser import normalize_catalog_number
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["line-setup"])

Klass = Literal["A", "B", "C"]
SHORT_VENDORS = {
    "rockwell": "Rockwell Automation", "allen-bradley": "Rockwell Automation", "allen bradley": "Rockwell Automation",
    "ab": "Rockwell Automation", "rockwell automation": "Rockwell Automation",
    "siemens": "Siemens", "siemens ag": "Siemens",
    "mitsubishi": "Mitsubishi Electric", "mitsubishi electric": "Mitsubishi Electric",
}


def full_vendor(v: Optional[str]) -> Optional[str]:
    """Vendor names are full names ("Rockwell Automation"); known short forms are expanded, others kept as typed."""
    t = " ".join((v or "").split())
    return SHORT_VENDORS.get(t.lower(), t) or None


def clean_catalog(v: Optional[str]) -> Optional[str]:
    return (normalize_catalog_number(v)[0] or None) if v and v.strip() else None


class BasicsIn(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    products: Optional[list[str]] = None
    shift_pattern: Optional[str] = None
    ideal_rate_per_min: Optional[float] = None
    planned_stops: Optional[list[dict[str, Any]]] = None
    step: Optional[int] = Field(None, ge=1, le=5)


class PeoplePersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    user_id: Optional[UUID] = None


class PeopleIn(BaseModel):
    owner: Optional[PeoplePersonIn] = None
    maintenance_lead: Optional[PeoplePersonIn] = None
    step: Optional[int] = Field(None, ge=1, le=5)


class StationBody(BaseModel):
    id: Optional[UUID] = None
    name: str = Field(min_length=1, max_length=120)
    is_bottleneck: bool = False
    buffer_after: Optional[int] = Field(None, ge=0, le=100000)


class StationsIn(BaseModel):
    stations: list[StationBody] = Field(max_length=100)
    step: Optional[int] = Field(None, ge=1, le=5)


class MachineBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    station_id: UUID
    vendor: Optional[str] = Field(None, max_length=200)
    model: Optional[str] = Field(None, max_length=200)
    category: Optional[str] = Field(None, max_length=40)
    catalog_number: Optional[str] = Field(None, max_length=120)
    serial: Optional[str] = Field(None, max_length=120)
    install_year: Optional[int] = Field(None, ge=1900, le=2100)
    criticality_class: Optional[Klass] = None


class MachinePatch(BaseModel):
    """Only the fields sent change; null clears vendor, model, catalog number, serial, install year, criticality."""
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    station_id: Optional[UUID] = None
    vendor: Optional[str] = Field(None, max_length=200)
    model: Optional[str] = Field(None, max_length=200)
    category: Optional[str] = Field(None, max_length=40)
    catalog_number: Optional[str] = Field(None, max_length=120)
    serial: Optional[str] = Field(None, max_length=120)
    install_year: Optional[int] = Field(None, ge=1900, le=2100)
    criticality_class: Optional[Klass] = None


class ImportRow(BaseModel):
    station: str = Field(min_length=1, max_length=120)
    machine: str = Field(min_length=1, max_length=200)
    vendor: Optional[str] = Field(None, max_length=200)
    model: Optional[str] = Field(None, max_length=200)
    category: Optional[str] = Field(None, max_length=40)
    catalog_number: Optional[str] = Field(None, max_length=120)
    serial: Optional[str] = Field(None, max_length=120)
    install_year: Optional[int] = Field(None, ge=1900, le=2100)
    criticality_class: Optional[Klass] = None
    bottleneck: bool = False


class ImportIn(BaseModel):
    rows: list[ImportRow] = Field(default_factory=list, max_length=500)
    sample: bool = Field(False, description="Fill the line from the sample packaging line (labelled sample)")


class NewLineIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    copy_from_line_id: Optional[UUID] = Field(None, description="Copy stations and machines from this line as a template")


class SetupMachineOut(BaseModel):
    id: UUID
    name: str
    station_id: Optional[UUID]
    position: int
    vendor: Optional[str]
    model: Optional[str]
    category: str
    catalog_number: Optional[str]
    serial: Optional[str]
    install_year: Optional[int]
    criticality_class: Optional[str]


class StationOut(BaseModel):
    id: UUID
    name: str
    position: int
    is_bottleneck: bool
    buffer_after: Optional[int]
    machines: list[SetupMachineOut]


class CheckOut(BaseModel):
    key: str
    label: str
    done: bool
    step: str
    detail: str
    required: bool


class SetupOut(BaseModel):
    line_id: UUID
    line_name: str
    plant_id: UUID
    basics: dict[str, Any]
    people: dict[str, Any]
    step: int
    sample: bool
    finished_at: Optional[datetime]
    stations: list[StationOut]
    unassigned: list[SetupMachineOut]
    checklist: list[CheckOut]
    ready: bool = Field(description="True when Finish is allowed (a station and a machine exist)")


class ImportOut(BaseModel):
    added: int
    setup: SetupOut


class UnfinishedOut(BaseModel):
    line_id: UUID
    name: str
    step: int


def _machine(m) -> SetupMachineOut:
    return SetupMachineOut(id=m.id, name=m.name, station_id=m.station_id, position=m.position, vendor=m.vendor,
                      model=m.model, category=m.category, catalog_number=m.catalog_number, serial=m.serial,
                      install_year=m.install_year, criticality_class=m.criticality_class)


def setup_out(x) -> SetupOut:
    return SetupOut(
        line_id=x.line_id, line_name=x.line_name, plant_id=x.plant_id, basics=x.basics, people=x.people, step=x.step,
        sample=x.sample, finished_at=x.finished_at,
        stations=[StationOut(id=s.id, name=s.name, position=s.position, is_bottleneck=s.is_bottleneck,
                             buffer_after=s.buffer_after, machines=[_machine(m) for m in s.machines]) for s in x.stations],
        unassigned=[_machine(m) for m in x.unassigned],
        checklist=[CheckOut(key=c.key, label=c.label, done=c.done, step=c.step, detail=c.detail, required=c.required)
                   for c in x.checklist],
        ready=all(c.done for c in x.checklist if c.required),
    )


@router.get("/lines/{line_id}/setup", response_model=SetupOut)
def get_setup(line_id: UUID, principal=Depends(require("plant:read"))) -> SetupOut:
    from store import line_setup

    with tenant_db(principal) as s:
        return setup_out(line_setup.get_setup(s, line_id))


@router.put("/lines/{line_id}/setup/basics", response_model=SetupOut)
def put_basics(line_id: UUID, body: BasicsIn, principal=Depends(require("plant:write"))) -> SetupOut:
    from store import line_setup

    sent = body.model_dump(exclude_unset=True)
    step, name = sent.pop("step", None), sent.pop("name", None)
    with tenant_db(principal) as s:
        return setup_out(line_setup.save_basics(s, line_id, sent, name=name, step=step))


@router.put("/lines/{line_id}/setup/people", response_model=SetupOut)
def put_people(line_id: UUID, body: PeopleIn, principal=Depends(require("plant:write"))) -> SetupOut:
    from store import line_setup

    sent = body.model_dump(exclude_unset=True, mode="json")
    step = sent.pop("step", None)
    with tenant_db(principal) as s:
        return setup_out(line_setup.save_people(s, line_id, sent, step=step))


@router.put("/lines/{line_id}/setup/stations", response_model=SetupOut)
def put_stations(line_id: UUID, body: StationsIn, principal=Depends(require("plant:write"))) -> SetupOut:
    from store import line_setup

    items = [line_setup.StationIn(name=x.name, id=x.id, is_bottleneck=x.is_bottleneck, buffer_after=x.buffer_after)
             for x in body.stations]
    with tenant_db(principal) as s:
        return setup_out(line_setup.save_stations(s, line_id, items, step=body.step))


@router.post("/lines/{line_id}/setup/machines", status_code=201, response_model=SetupMachineOut)
def post_machine(line_id: UUID, body: MachineBody, principal=Depends(require("plant:write"))) -> SetupMachineOut:
    from store import line_setup

    m = line_setup.MachineIn(name=body.name, station_id=body.station_id, vendor=full_vendor(body.vendor),
                             model=body.model, category=body.category, catalog_number=clean_catalog(body.catalog_number),
                             serial=body.serial, install_year=body.install_year, criticality_class=body.criticality_class)
    with tenant_db(principal) as s:
        return _machine(line_setup.add_machine(s, line_id, m))


@router.patch("/machines/{machine_id}/setup", response_model=SetupMachineOut)
def patch_machine(machine_id: UUID, body: MachinePatch, principal=Depends(require("plant:write"))) -> SetupMachineOut:
    from store import line_setup

    sent = body.model_dump(exclude_unset=True)
    if "vendor" in sent:
        sent["vendor"] = full_vendor(sent["vendor"])
    if "catalog_number" in sent:
        sent["catalog_number"] = clean_catalog(sent["catalog_number"])
    for k in ("name", "station_id"):
        if k in sent and sent[k] is None:
            raise HTTPException(status_code=422, detail=f"{k} cannot be cleared")
    with tenant_db(principal) as s:
        return _machine(line_setup.update_machine(s, machine_id, **sent))


@router.post("/lines/{line_id}/setup/finish", response_model=SetupOut)
def post_finish(line_id: UUID, principal=Depends(require("plant:write"))) -> SetupOut:
    from store import line_setup

    with tenant_db(principal) as s:
        return setup_out(line_setup.finish(s, line_id))


def _rows(body: ImportIn) -> list[dict[str, Any]]:
    if body.sample:
        from store import line_setup

        return [{**r, "vendor": full_vendor(r["vendor"]), "catalog_number": clean_catalog(r.get("catalog_number"))}
                for r in line_setup.SAMPLE_ROWS]
    out = []
    for r in body.rows:
        d = r.model_dump()
        d["vendor"], d["catalog_number"] = full_vendor(d["vendor"]), clean_catalog(d["catalog_number"])
        out.append(d)
    return out


@router.post("/lines/{line_id}/setup/import", response_model=ImportOut)
def post_import(line_id: UUID, body: ImportIn, principal=Depends(require("plant:write"))) -> ImportOut:
    """Add stations and machines from an asset list (the web reads the CSV/Excel), or the sample packaging line."""
    from store import line_setup

    rows = _rows(body)
    if not rows:
        raise HTTPException(status_code=422, detail="no rows to import")
    with tenant_db(principal) as s:
        got, added = line_setup.import_rows(s, line_id, rows, sample=body.sample)
        return ImportOut(added=added, setup=setup_out(got))


@router.post("/plants/{plant_id}/lines/setup", status_code=201, response_model=SetupOut)
def post_new_line(plant_id: UUID, body: NewLineIn, principal=Depends(require("plant:write"))) -> SetupOut:
    """Start a line for the wizard: empty, or copied from another line (a template; the template is not changed)."""
    from store import line_setup, plants

    with tenant_db(principal) as s:
        plants.get(s, plant_id)
        if body.copy_from_line_id:
            return setup_out(line_setup.copy_line(s, body.copy_from_line_id, plant_id, body.name))
        return setup_out(line_setup.start_line(s, plant_id, body.name))


@router.get("/line-setups/unfinished", response_model=list[UnfinishedOut])
def get_unfinished(plant_id: Optional[UUID] = Query(None), principal=Depends(require("plant:read"))) -> list[UnfinishedOut]:
    from store import line_setup

    with tenant_db(principal) as s:
        return [UnfinishedOut(line_id=i, name=n, step=st) for i, n, st in line_setup.unfinished(s, plant_id)]
