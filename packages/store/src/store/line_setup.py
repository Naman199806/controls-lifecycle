"""Add a line, step by step (brief 196): the wizard's saved state, stations in flow order, machines per station.

* ``line_setup``: basics (products, shift pattern, ideal rate, planned stops) and people (owner, maintenance lead),
  the furthest step reached (leave and resume) and when it was finished.
* ``line_station``: stations in flow order, at most one bottleneck. Renaming or reordering updates the row, so the
  station keeps its id and everything attached to it.
* ``station_machine``: which station a machine sits in, plus its setup details (catalog number, serial, install
  year, criticality class A/B/C). The machine itself stays in ``machine``: its history, stops and work orders
  never move.

The first half of this module is pure (ordering, validation, checklist) and is tested without a database.
Read-only toward plant systems; nothing here decides whether a part is compatible or safe to install.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from . import lines as lines_repo
from . import machines as machines_repo
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

SHIFT_PATTERNS = ("1x8", "2x8", "3x8", "continuous", "custom")
CLASSES = ("A", "B", "C")
CLASS_TO_CRITICALITY = {"A": 5, "B": 3, "C": 1}
CRITICALITY_TO_CLASS = {5: "A", 4: "A", 3: "B", 2: "C", 1: "C"}
MAX_STATIONS = 100
MAX_MACHINES_PER_LINE = 500
MAX_PRODUCTS = 20
MAX_STOPS = 20
MAX_RATE = 100000.0
PEOPLE_KEYS = ("owner", "maintenance_lead")
STEPS = ("basics", "stations", "machines", "people", "check")


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _text(v: Any, field_name: str, limit: int, *, required: bool = False) -> Optional[str]:
    t = " ".join(str(v or "").split())
    if not t:
        if required:
            raise _bad(field_name, f"{field_name.replace('_', ' ')} is required")
        return None
    if len(t) > limit:
        raise _bad(field_name, f"{field_name.replace('_', ' ')} must be at most {limit} characters", limit=limit)
    return t


# ---- pure logic ----------------------------------------------------------------------------------------------

def move_item(ids: list[str], item: str, to_index: int) -> list[str]:
    """``ids`` with ``item`` moved to ``to_index`` (clamped). Unknown item: unchanged copy."""
    out = list(ids)
    if item not in out:
        return out
    out.remove(item)
    out.insert(max(0, min(to_index, len(out))), item)
    return out


def class_to_criticality(klass: Optional[str]) -> Optional[int]:
    """Criticality 1-5 the rest of the app uses, from the wizard's A/B/C. None stays None."""
    if klass is None:
        return None
    if klass not in CLASSES:
        raise _bad("criticality_class", "criticality must be A, B or C", allowed=list(CLASSES))
    return CLASS_TO_CRITICALITY[klass]


def validate_basics(raw: dict[str, Any]) -> dict[str, Any]:
    """Clean the step-1 form. Everything is optional (save as you go); what is sent must be sane."""
    out: dict[str, Any] = {}
    if "products" in raw:
        seen: dict[str, str] = {}
        for p in raw.get("products") or []:
            t = _text(p, "products", 120)
            if t:
                seen.setdefault(t.lower(), t)
        if len(seen) > MAX_PRODUCTS:
            raise _bad("products", f"at most {MAX_PRODUCTS} products", limit=MAX_PRODUCTS)
        out["products"] = list(seen.values())
    if "shift_pattern" in raw:
        sp = raw.get("shift_pattern")
        if sp not in (None, "") and sp not in SHIFT_PATTERNS:
            raise _bad("shift_pattern", "unknown shift pattern", allowed=list(SHIFT_PATTERNS))
        out["shift_pattern"] = sp or None
    if "ideal_rate_per_min" in raw:
        r = raw.get("ideal_rate_per_min")
        if r in (None, ""):
            out["ideal_rate_per_min"] = None
        else:
            try:
                rate = float(r)
            except (TypeError, ValueError):
                raise _bad("ideal_rate_per_min", "ideal rate must be a number (units per minute)") from None
            if not 0 < rate <= MAX_RATE:
                raise _bad("ideal_rate_per_min", f"ideal rate must be above 0 and at most {MAX_RATE:g} units/min")
            out["ideal_rate_per_min"] = rate
    if "planned_stops" in raw:
        stops = []
        for st in raw.get("planned_stops") or []:
            name = _text((st or {}).get("name"), "planned_stops", 80, required=True)
            try:
                minutes = float((st or {}).get("minutes_per_shift"))
            except (TypeError, ValueError):
                raise _bad("planned_stops", f"minutes per shift for {name!r} must be a number") from None
            if not 0 <= minutes <= 480:
                raise _bad("planned_stops", f"minutes per shift for {name!r} must be between 0 and 480")
            stops.append({"name": name, "minutes_per_shift": minutes})
        if len(stops) > MAX_STOPS:
            raise _bad("planned_stops", f"at most {MAX_STOPS} planned stops", limit=MAX_STOPS)
        out["planned_stops"] = stops
    return out


def validate_people(raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in PEOPLE_KEYS:
        if k in raw:
            v = raw.get(k)
            if v is None:
                out[k] = None
                continue
            name = _text((v or {}).get("name"), k, 120, required=True)
            uid = (v or {}).get("user_id")
            if uid is not None:
                try:
                    uid = str(UUID(str(uid)))
                except ValueError:
                    raise _bad(k, "user_id must be a UUID") from None
            out[k] = {"name": name, "user_id": uid}
    return out


@dataclass(frozen=True)
class StationIn:
    name: str
    id: Optional[UUID] = None
    is_bottleneck: bool = False
    buffer_after: Optional[int] = None


def validate_stations(items: list[StationIn]) -> list[StationIn]:
    """Names trimmed, unique (ignoring case), at most one bottleneck, buffers 0 or more. Order is kept."""
    if len(items) > MAX_STATIONS:
        raise _bad("stations", f"at most {MAX_STATIONS} stations", limit=MAX_STATIONS)
    out, names, ids = [], set(), set()
    for it in items:
        name = _text(it.name, "name", 120, required=True)
        key = name.lower()
        if key in names:
            raise _bad("name", f"two stations are called {name!r}")
        names.add(key)
        if it.id is not None:
            if it.id in ids:
                raise _bad("id", "a station is listed twice")
            ids.add(it.id)
        if it.buffer_after is not None and not 0 <= int(it.buffer_after) <= 100000:
            raise _bad("buffer_after", "buffer must be between 0 and 100000 units")
        out.append(StationIn(name=name, id=it.id, is_bottleneck=bool(it.is_bottleneck), buffer_after=it.buffer_after))
    if sum(1 for s in out if s.is_bottleneck) > 1:
        raise _bad("is_bottleneck", "a line has one bottleneck (constraint) station")
    return out


@dataclass(frozen=True)
class MachineRow:
    id: UUID
    name: str
    station_id: Optional[UUID]
    position: int = 0
    vendor: Optional[str] = None
    model: Optional[str] = None
    category: str = "other"
    catalog_number: Optional[str] = None
    serial: Optional[str] = None
    install_year: Optional[int] = None
    criticality_class: Optional[str] = None


@dataclass(frozen=True)
class StationRow:
    id: UUID
    name: str
    position: int
    is_bottleneck: bool = False
    buffer_after: Optional[int] = None
    machines: tuple[MachineRow, ...] = ()


@dataclass(frozen=True)
class CheckItem:
    key: str
    label: str
    done: bool
    step: str
    detail: str = ""
    required: bool = False


@dataclass(frozen=True)
class Setup:
    line_id: UUID
    line_name: str
    plant_id: UUID
    basics: dict[str, Any]
    people: dict[str, Any]
    step: int
    sample: bool
    finished_at: Optional[datetime]
    stations: tuple[StationRow, ...] = ()
    unassigned: tuple[MachineRow, ...] = ()
    checklist: tuple[CheckItem, ...] = field(default=())


def checklist(basics: dict[str, Any], people: dict[str, Any], stations: tuple[StationRow, ...] | list[StationRow],
              unassigned: tuple[MachineRow, ...] | list[MachineRow]) -> tuple[CheckItem, ...]:
    """What is set and what is missing, each tied to the step that fixes it. ``required`` blocks Finish."""
    machines = [m for s in stations for m in s.machines]
    incomplete = [m for m in machines if not (m.vendor and m.model and m.criticality_class)]
    empty = [s for s in stations if not s.machines]
    stops = basics.get("planned_stops") or []
    return (
        CheckItem("products", "Product(s)", bool(basics.get("products")), "basics",
                  ", ".join(basics.get("products") or []) or "Add at least one product"),
        CheckItem("shifts", "Shift pattern", bool(basics.get("shift_pattern")), "basics",
                  str(basics.get("shift_pattern") or "Choose a shift pattern")),
        CheckItem("rate", "Ideal rate", basics.get("ideal_rate_per_min") is not None, "basics",
                  f"{basics['ideal_rate_per_min']:g} units/min" if basics.get("ideal_rate_per_min") is not None
                  else "Set the ideal rate in units per minute"),
        CheckItem("planned_stops", "Planned stops", bool(stops), "basics",
                  ", ".join(f"{x['name']} {x['minutes_per_shift']:g} min" for x in stops) or "Add breaks and changeovers"),
        CheckItem("stations", "Stations in flow order", bool(stations), "stations",
                  f"{len(stations)} stations" if stations else "Add at least one station", required=True),
        CheckItem("bottleneck", "Bottleneck marked", any(s.is_bottleneck for s in stations), "stations",
                  next((s.name for s in stations if s.is_bottleneck), "Mark the constraint station")),
        CheckItem("machines", "Machines on stations", bool(machines), "machines",
                  f"{len(machines)} machines" if machines else "Add at least one machine", required=True),
        CheckItem("empty_stations", "Every station has a machine", bool(stations) and not empty, "machines",
                  "All stations have machines" if stations and not empty
                  else ", ".join(s.name for s in empty) or "Add stations first"),
        CheckItem("unassigned", "No machine left without a station", not unassigned, "machines",
                  "All machines are on a station" if not unassigned
                  else f"{len(unassigned)} not on a station: " + ", ".join(m.name for m in unassigned[:5])),
        CheckItem("machine_details", "Vendor, model and criticality on every machine", bool(machines) and not incomplete,
                  "machines", "Complete" if machines and not incomplete
                  else f"{len(incomplete)} machines need details: " + ", ".join(m.name for m in incomplete[:5])),
        CheckItem("owner", "Line owner", bool((people.get("owner") or {}).get("name")), "people",
                  (people.get("owner") or {}).get("name") or "Choose the line owner"),
        CheckItem("maintenance_lead", "Maintenance lead", bool((people.get("maintenance_lead") or {}).get("name")),
                  "people", (people.get("maintenance_lead") or {}).get("name") or "Choose the maintenance lead"),
    )


# ---- sample packaging line ------------------------------------------------------------------------------------

SAMPLE_BASICS = {
    "products": ["500 ml still water", "1 l still water"], "shift_pattern": "2x8", "ideal_rate_per_min": 600.0,
    "planned_stops": [{"name": "Breaks", "minutes_per_shift": 30}, {"name": "Changeover", "minutes_per_shift": 20}],
}
# (station, machine, vendor, model, catalog_number, serial, install_year, class, category, bottleneck)
SAMPLE_ROWS: tuple[dict[str, Any], ...] = (
    {"station": "Depalletizer", "machine": "Depalletizer 1", "vendor": "Krones AG", "model": "Modulpal", "catalog_number": None,
     "serial": "SAMPLE-0001", "install_year": 2016, "criticality_class": "C", "category": "material_handling"},
    {"station": "Filler", "machine": "Filler 1", "vendor": "Krones AG", "model": "Modulfill", "catalog_number": None,
     "serial": "SAMPLE-0002", "install_year": 2014, "criticality_class": "A", "category": "packaging", "bottleneck": True},
    {"station": "Filler", "machine": "Filler PLC", "vendor": "Rockwell Automation", "model": "ControlLogix L61",
     "catalog_number": "1756-L61", "serial": "SAMPLE-0003", "install_year": 2014, "criticality_class": "A",
     "category": "plc_cell"},
    {"station": "Capper", "machine": "Capper 1", "vendor": "Sidel Group", "model": "Capper", "catalog_number": None,
     "serial": "SAMPLE-0004", "install_year": 2014, "criticality_class": "B", "category": "packaging"},
    {"station": "Labeler", "machine": "Labeler 1", "vendor": "Krones AG", "model": "Contiroll", "catalog_number": None,
     "serial": "SAMPLE-0005", "install_year": 2018, "criticality_class": "B", "category": "packaging"},
    {"station": "Case packer", "machine": "Case packer 1", "vendor": "Sidel Group", "model": "Cermex", "catalog_number": None,
     "serial": "SAMPLE-0006", "install_year": 2018, "criticality_class": "B", "category": "packaging"},
    {"station": "Palletizer", "machine": "Palletizer 1", "vendor": "Krones AG", "model": "Modulpal", "catalog_number": None,
     "serial": "SAMPLE-0007", "install_year": 2018, "criticality_class": "C", "category": "robot_cell"},
)


# ---- database ------------------------------------------------------------------------------------------------

def _json(v: Any) -> Any:
    if isinstance(v, str):
        import json
        return json.loads(v)
    return v or {}


def _machine_row(r: Any) -> MachineRow:
    return MachineRow(id=r.id, name=r.name, station_id=r.station_id, position=r.position or 0, vendor=r.oem,
                      model=r.model, category=r.category or "other", catalog_number=r.catalog_number,
                      serial=r.serial, install_year=r.install_year,
                      criticality_class=r.criticality_class or (CRITICALITY_TO_CLASS.get(r.criticality) if r.criticality else None))


_MACHINE_SQL = """select m.id, m.name, m.oem, m.model, m.category, m.criticality, sm.station_id, sm.position,
                         sm.catalog_number, sm.serial, sm.install_year, sm.criticality_class
                  from machine m left join station_machine sm on sm.machine_id = m.id
                  where m.line_id = :l order by sm.position nulls last, m.name, m.id limit :n"""


def get_setup(s: TenantSession, line_id: UUID) -> Setup:
    line = lines_repo.get(s, line_id)
    row = one_or_none(s, "select basics, people, step, sample, finished_at from line_setup where line_id = :l", l=line_id)
    st = [(r.id, r.name, r.position, r.is_bottleneck, r.buffer_after)
          for r in rows(s, "select id, name, position, is_bottleneck, buffer_after from line_station "
                           "where line_id = :l order by position, id limit :n", l=line_id, n=MAX_STATIONS)]
    ms = [_machine_row(r) for r in rows(s, _MACHINE_SQL, l=line_id, n=MAX_MACHINES_PER_LINE)]
    by_station: dict[UUID, list[MachineRow]] = {}
    unassigned = []
    for m in ms:
        (by_station.setdefault(m.station_id, []) if m.station_id else unassigned).append(m)
    stations = tuple(StationRow(id=i, name=n, position=p, is_bottleneck=b, buffer_after=buf,
                                machines=tuple(by_station.get(i, []))) for i, n, p, b, buf in st)
    basics = _json(row.basics) if row else {}
    people = _json(row.people) if row else {}
    return Setup(line_id=line.id, line_name=line.name, plant_id=line.plant_id, basics=basics, people=people,
                 step=int(row.step) if row else 1, sample=bool(row.sample) if row else False,
                 finished_at=row.finished_at if row else None, stations=stations, unassigned=tuple(unassigned),
                 checklist=checklist(basics, people, stations, unassigned))


def _ensure_row(s: TenantSession, line_id: UUID) -> None:
    require_visible(s, "line", line_id)
    execute(s, "insert into line_setup (line_id, tenant_id) values (:l, :t) on conflict (line_id) do nothing",
            l=line_id, t=s.tenant_id)


def _set_step(s: TenantSession, line_id: UUID, step: Optional[int]) -> None:
    if step is None:
        return
    if not 1 <= step <= 5:
        raise _bad("step", "step must be 1 to 5")
    execute(s, "update line_setup set step = greatest(step, :n), updated_at = now() where line_id = :l", n=step, l=line_id)


def save_basics(s: TenantSession, line_id: UUID, raw: dict[str, Any], *, name: Optional[str] = None,
                step: Optional[int] = None) -> Setup:
    import json
    clean = validate_basics(raw)
    _ensure_row(s, line_id)
    if name is not None:
        new = _text(name, "name", 200, required=True)
        execute(s, "update line set name = :n where id = :l", n=new, l=line_id)
    if clean:
        execute(s, "update line_setup set basics = basics || cast(:b as jsonb), updated_at = now() where line_id = :l",
                b=json.dumps(clean), l=line_id)
    _set_step(s, line_id, step)
    return get_setup(s, line_id)


def save_people(s: TenantSession, line_id: UUID, raw: dict[str, Any], *, step: Optional[int] = None) -> Setup:
    import json
    clean = validate_people(raw)
    _ensure_row(s, line_id)
    if clean:
        execute(s, "update line_setup set people = people || cast(:p as jsonb), updated_at = now() where line_id = :l",
                p=json.dumps(clean), l=line_id)
    _set_step(s, line_id, step)
    return get_setup(s, line_id)


def save_stations(s: TenantSession, line_id: UUID, items: list[StationIn], *, step: Optional[int] = None) -> Setup:
    """Replace the station list: listed stations keep their id (rename / reorder), new ones are created, omitted ones
    are removed, but only when they have no machines (move those first)."""
    clean = validate_stations(items)
    _ensure_row(s, line_id)
    have = {r.id: r for r in rows(s, "select id from line_station where line_id = :l", l=line_id)}
    for it in clean:
        if it.id is not None and it.id not in have:
            raise StoreNotFound(f"station {it.id} not found", details={"table": "line_station", "id": str(it.id)})
    keep = {it.id for it in clean if it.id}
    for sid in have:
        if sid in keep:
            continue
        busy = one_or_none(s, "select count(*) as n from station_machine where station_id = :i", i=sid).n
        if busy:
            raise _bad("stations", "a station with machines cannot be removed: move its machines first",
                       station_id=str(sid))
        execute(s, "delete from line_station where id = :i", i=sid)
    # clear the bottleneck first so the one-per-line index never sees two while the list is rewritten
    execute(s, "update line_station set is_bottleneck = false where line_id = :l", l=line_id)
    for pos, it in enumerate(clean):
        if it.id is None:
            execute(s, "insert into line_station (id, tenant_id, line_id, name, position, is_bottleneck, buffer_after) "
                       "values (:i, :t, :l, :n, :p, :b, :buf)", i=uuid7(), t=s.tenant_id, l=line_id, n=it.name, p=pos,
                    b=it.is_bottleneck, buf=it.buffer_after)
        else:
            execute(s, "update line_station set name = :n, position = :p, is_bottleneck = :b, buffer_after = :buf, "
                       "updated_at = now() where id = :i", n=it.name, p=pos, b=it.is_bottleneck, buf=it.buffer_after, i=it.id)
    _set_step(s, line_id, step)
    return get_setup(s, line_id)


@dataclass(frozen=True)
class MachineIn:
    name: str
    station_id: UUID
    vendor: Optional[str] = None
    model: Optional[str] = None
    category: Optional[str] = None
    catalog_number: Optional[str] = None
    serial: Optional[str] = None
    install_year: Optional[int] = None
    criticality_class: Optional[str] = None


def _check_details(catalog: Optional[str], serial: Optional[str], year: Optional[int], klass: Optional[str]) -> tuple:
    if year is not None and not 1900 <= int(year) <= 2100:
        raise _bad("install_year", "install year must be between 1900 and 2100")
    if klass is not None and klass not in CLASSES:
        raise _bad("criticality_class", "criticality must be A, B or C", allowed=list(CLASSES))
    return (_text(catalog, "catalog_number", 120), _text(serial, "serial", 120), None if year is None else int(year), klass)


def _put_details(s: TenantSession, machine_id: UUID, station_id: UUID, d: tuple) -> None:
    nxt = one_or_none(s, "select coalesce(max(position) + 1, 0) as n from station_machine where station_id = :i", i=station_id).n
    execute(s, """insert into station_machine (machine_id, tenant_id, station_id, position, catalog_number, serial,
                                               install_year, criticality_class)
                  values (:m, :t, :st, :p, :c, :se, :y, :k)
                  on conflict (machine_id) do update set station_id = excluded.station_id,
                    position = case when station_machine.station_id = excluded.station_id then station_machine.position
                                    else excluded.position end,
                    catalog_number = excluded.catalog_number, serial = excluded.serial,
                    install_year = excluded.install_year, criticality_class = excluded.criticality_class,
                    updated_at = now()""",
            m=machine_id, t=s.tenant_id, st=station_id, p=nxt, c=d[0], se=d[1], y=d[2], k=d[3])


def _require_station(s: TenantSession, line_id: UUID, station_id: UUID) -> None:
    if one_or_none(s, "select 1 from line_station where id = :i and line_id = :l", i=station_id, l=line_id) is None:
        raise StoreNotFound(f"station {station_id} not found", details={"table": "line_station", "id": str(station_id)})


def add_machine(s: TenantSession, line_id: UUID, m: MachineIn) -> MachineRow:
    d = _check_details(m.catalog_number, m.serial, m.install_year, m.criticality_class)
    _ensure_row(s, line_id)
    _require_station(s, line_id, m.station_id)
    made = machines_repo.create(s, line_id, _text(m.name, "name", 200, required=True),
                                criticality=class_to_criticality(m.criticality_class), category=m.category,
                                oem=m.vendor, model=m.model)
    _put_details(s, made.id, m.station_id, d)
    return _one_machine(s, made.id)


def _one_machine(s: TenantSession, machine_id: UUID) -> MachineRow:
    r = one_or_none(s, _MACHINE_SQL.replace("where m.line_id = :l", "where m.id = :l").replace("limit :n", "limit 1"),
                    l=machine_id, n=1)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return _machine_row(r)


_UNSET: Any = object()


def update_machine(s: TenantSession, machine_id: UUID, **fields: Any) -> MachineRow:
    """Change a machine's name, vendor, model, station and setup details. Only the fields sent change."""
    cur = _one_machine(s, machine_id)
    line_id = machines_repo.get(s, machine_id).line_id
    f = {k: fields.get(k, _UNSET) for k in ("name", "vendor", "model", "category", "station_id", "catalog_number",
                                           "serial", "install_year", "criticality_class")}
    sets = {}
    if f["name"] is not _UNSET:
        sets["name"] = f["name"]
    if f["vendor"] is not _UNSET:
        sets["oem"] = f["vendor"]
    if f["model"] is not _UNSET:
        sets["model"] = f["model"]
    if f["category"] is not _UNSET and f["category"] is not None:
        sets["category"] = f["category"]
    klass = cur.criticality_class if f["criticality_class"] is _UNSET else f["criticality_class"]
    if f["criticality_class"] is not _UNSET:
        sets["criticality"] = class_to_criticality(klass)
    if sets:
        machines_repo.update(s, machine_id, **sets)
    station = cur.station_id if f["station_id"] is _UNSET else f["station_id"]
    if station is not None:
        _require_station(s, line_id, station)
        pick = lambda key, old: old if f[key] is _UNSET else f[key]  # noqa: E731
        d = _check_details(pick("catalog_number", cur.catalog_number), pick("serial", cur.serial),
                           pick("install_year", cur.install_year), klass)
        _put_details(s, machine_id, station, d)
    return _one_machine(s, machine_id)


def finish(s: TenantSession, line_id: UUID) -> Setup:
    """Mark setup finished. Needs a station and a machine; everything else is a warning shown on the check step."""
    cur = get_setup(s, line_id)
    missing = [c.label for c in cur.checklist if c.required and not c.done]
    if missing:
        raise _bad("finish", "setup is not ready to finish: " + ", ".join(missing), missing=missing)
    execute(s, "update line_setup set finished_at = coalesce(finished_at, now()), step = 5, updated_at = now() "
               "where line_id = :l", l=line_id)
    return get_setup(s, line_id)


def import_rows(s: TenantSession, line_id: UUID, items: list[dict[str, Any]], *, sample: bool = False) -> tuple[Setup, int]:
    """Add stations and machines from asset-list rows (station, machine, vendor, model, catalog_number, serial,
    install_year, criticality_class, category). Stations are matched by name (ignoring case) and created in order
    of first appearance. Returns the setup and how many machines were added."""
    if len(items) > MAX_MACHINES_PER_LINE:
        raise _bad("rows", f"at most {MAX_MACHINES_PER_LINE} machines per import", limit=MAX_MACHINES_PER_LINE)
    _ensure_row(s, line_id)
    cur = get_setup(s, line_id)
    ids = {x.name.lower(): x.id for x in cur.stations}
    pos = len(cur.stations)
    added = 0
    for n, it in enumerate(items, start=1):
        sname = _text(it.get("station"), "station", 120, required=True)
        mname = _text(it.get("machine"), "machine", 200, required=True)
        key = sname.lower()
        if key not in ids:
            if len(ids) >= MAX_STATIONS:
                raise _bad("rows", f"at most {MAX_STATIONS} stations", limit=MAX_STATIONS)
            sid = uuid7()
            execute(s, "insert into line_station (id, tenant_id, line_id, name, position, is_bottleneck) "
                       "values (:i, :t, :l, :n, :p, false)", i=sid, t=s.tenant_id, l=line_id, n=sname, p=pos)
            ids[key], pos = sid, pos + 1
        try:
            add_machine(s, line_id, MachineIn(
                name=mname, station_id=ids[key], vendor=it.get("vendor"), model=it.get("model"),
                category=it.get("category") or None, catalog_number=it.get("catalog_number"), serial=it.get("serial"),
                install_year=it.get("install_year"), criticality_class=it.get("criticality_class")))
        except StoreInvalidInput as e:
            raise StoreInvalidInput(f"row {n}: {e}", details={**(e.details or {}), "row": n}) from e
        if it.get("bottleneck"):
            execute(s, "update line_station set is_bottleneck = false where line_id = :l", l=line_id)
            execute(s, "update line_station set is_bottleneck = true where id = :i", i=ids[key])
        added += 1
    if sample:
        import json
        execute(s, "update line_setup set sample = true, basics = basics || cast(:b as jsonb) where line_id = :l",
                b=json.dumps(SAMPLE_BASICS), l=line_id)
    _set_step(s, line_id, 3)
    return get_setup(s, line_id), added


def copy_line(s: TenantSession, source_line_id: UUID, plant_id: UUID, name: str) -> Setup:
    """A new line from an existing one as a template: basics, stations (bottleneck, buffers) and machines (name,
    vendor, model, catalog number, category, criticality). Serials, install years, people, history and work orders
    are not copied; the template line is not changed."""
    src = get_setup(s, source_line_id)
    new = lines_repo.create(s, plant_id, _text(name, "name", 200, required=True))
    _ensure_row(s, new.id)
    import json
    execute(s, "update line_setup set basics = cast(:b as jsonb), step = 3 where line_id = :l",
            b=json.dumps(src.basics), l=new.id)
    for st in src.stations:
        sid = uuid7()
        execute(s, "insert into line_station (id, tenant_id, line_id, name, position, is_bottleneck, buffer_after) "
                   "values (:i, :t, :l, :n, :p, :b, :buf)", i=sid, t=s.tenant_id, l=new.id, n=st.name, p=st.position,
                b=st.is_bottleneck, buf=st.buffer_after)
        for m in st.machines:
            add_machine(s, new.id, MachineIn(name=m.name, station_id=sid, vendor=m.vendor, model=m.model,
                                             category=m.category, catalog_number=m.catalog_number,
                                             criticality_class=m.criticality_class))
    return get_setup(s, new.id)


def start_line(s: TenantSession, plant_id: UUID, name: str) -> Setup:
    """A new empty line with its setup row, ready for step 1."""
    new = lines_repo.create(s, plant_id, _text(name, "name", 200, required=True))
    _ensure_row(s, new.id)
    return get_setup(s, new.id)


def unfinished(s: TenantSession, plant_id: Optional[UUID] = None) -> list[tuple[UUID, str, int]]:
    """Lines whose setup was started and not finished: (line id, name, step), for a "continue setup" link."""
    sql = ("select l.id, l.name, ls.step from line_setup ls join line l on l.id = ls.line_id "
           "where ls.finished_at is null" + (" and l.plant_id = :p" if plant_id else "") + " order by ls.updated_at desc limit 50")
    return [(r.id, r.name, int(r.step)) for r in rows(s, sql, **({"p": plant_id} if plant_id else {}))]
