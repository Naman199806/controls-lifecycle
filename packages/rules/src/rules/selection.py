"""Part and sensor selection (brief 79): match a structured requirement against spec sheets.

Deterministic. Hard filters (sensing principle, clear objects, range, response time, output, supply,
IP rating / washdown, temperature, lifecycle) decide whether a part meets the stated spec; soft lines
add points (connector, mounting, reserve and margin, washdown material, lifecycle, already on the
shelf, already installed in the plant, lead time). Every line cites the datasheet field it read or
the plant lifecycle record that overrode it.

Meeting the spec is not a statement that a part is right for a machine: a person confirms the part
before it is ordered or installed. No LLM calls here, ever. Spec data lives in
``data/selection/parts.yml`` (synthetic until a real catalog import lands).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from parser import normalize_catalog_number

from .loader import RuleDataError

POLICY_VERSION = "selection-1.0.0"
POLICY_SOURCE = f"Selection policy {POLICY_VERSION} (packages/rules/src/rules/selection.py)"
SPEC_FILE = Path(__file__).resolve().parents[4] / "data" / "selection" / "parts.yml"
NOTE = ("Spec fit only: every line cites the datasheet field it read. Meeting the spec does not make a part "
        "right for a machine; a person confirms the part before it is ordered or installed.")

Category = Literal["photoelectric", "inductive", "capacitive", "ultrasonic", "laser_distance"]
Principle = Literal["diffuse", "background_suppression", "retroreflective", "retroreflective_clear",
                    "through_beam", "inductive", "capacitive", "ultrasonic", "time_of_flight"]
Output = Literal["pnp", "npn", "push_pull", "io_link", "analog_current", "analog_voltage", "relay"]
Connector = Literal["m8_3", "m8_4", "m12_4", "m12_5", "cable"]
ConnectorWanted = Literal["m8", "m12", "m8_3", "m8_4", "m12_4", "m12_5", "cable"]
IpRating = Literal["IP65", "IP66", "IP67", "IP68", "IP69K"]
Mounting = Literal["m8_barrel", "m12_barrel", "m18_barrel", "m30_barrel", "rectangular_small",
                   "rectangular_medium"]
Lifecycle = Literal["Active", "Active Mature", "End of life", "Discontinued"]

CATEGORIES: tuple[str, ...] = Category.__args__  # type: ignore[attr-defined]
PRINCIPLES: tuple[str, ...] = Principle.__args__  # type: ignore[attr-defined]
OUTPUTS: tuple[str, ...] = Output.__args__  # type: ignore[attr-defined]
CONNECTORS: tuple[str, ...] = ConnectorWanted.__args__  # type: ignore[attr-defined]
IP_RATINGS: tuple[str, ...] = IpRating.__args__  # type: ignore[attr-defined]
MOUNTINGS: tuple[str, ...] = Mounting.__args__  # type: ignore[attr-defined]

# IP65..IP68 is a ladder (a higher digit covers the lower); IP69K is its own high-pressure washdown test.
_IP_LADDER = {"IP65": 5, "IP66": 6, "IP67": 7, "IP68": 8}

# Soft points (selection-1.0.0). Changing a number changes the version.
P_CONNECTOR = 15
P_MOUNTING = 10
P_RANGE_RESERVE = 15          # required distance <= 70 % of rated max
P_RANGE_INSIDE = 5
P_RESPONSE_MARGIN = 10        # response <= half the allowed response
P_RESPONSE_INSIDE = 5
P_WASHDOWN_MATERIAL = 10
P_LIFECYCLE = {"Active": 20, "Active Mature": 10, "End of life": 0}
P_LIFECYCLE_MAX = 20
P_SHELF = 15
P_INSTALLED = 10
P_LEAD_SHORT = 5              # <= 14 days
P_LEAD_MEDIUM = 2             # <= 30 days
RANGE_RESERVE = 0.7

_LABEL = {
    "pnp": "PNP", "npn": "NPN", "push_pull": "push-pull", "io_link": "IO-Link", "analog_current": "4-20 mA",
    "analog_voltage": "0-10 V", "relay": "relay", "m8_3": "M8 3-pin", "m8_4": "M8 4-pin", "m12_4": "M12 4-pin",
    "m12_5": "M12 5-pin", "m8": "M8", "m12": "M12", "cable": "cable",
}


def _label(v: str) -> str:
    return _LABEL.get(v, v.replace("_", " "))


class SelectionInputError(ValueError):
    """The requirement states nothing to match on. Routes validate first and answer 422.

    Integration note: becomes an ``AppError`` with code ``RULES_SELECTION_INVALID`` once the lead lists
    it in docs/error-codes.md.
    """
    code = "RULES_SELECTION_INVALID"

    @property
    def message(self) -> str:
        return str(self)


# ---- spec data -----------------------------------------------------------------------------

def _range(v: list[float]) -> tuple[float, float]:
    if len(v) != 2 or v[0] > v[1]:
        raise ValueError(f"range must be [min, max] with min <= max, got {v!r}")
    return float(v[0]), float(v[1])


class PartSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    catalog_number: str = Field(min_length=1)
    manufacturer: str = Field(min_length=3)
    description: str
    category: Category
    principle: Principle
    clear_objects: bool = False
    range_mm: tuple[float, float]
    response_ms: float = Field(gt=0)
    outputs: tuple[Output, ...] = Field(min_length=1)
    supply_type: Literal["DC", "AC", "AC/DC"]
    supply_v: tuple[float, float]
    connector: Connector
    ip: tuple[IpRating, ...] = Field(min_length=1)
    housing: Optional[str] = None
    washdown_material: bool = False
    temp_c: tuple[float, float]
    mounting: Mounting
    lifecycle_status: Lifecycle
    lead_time_days: Optional[int] = Field(default=None, ge=0)
    source: str = Field(pattern=r"^https?://")

    @field_validator("range_mm", "supply_v", "temp_c", mode="before")
    @classmethod
    def _ranges(cls, v):
        return _range(list(v))


class SpecCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    synthetic: bool
    parts: tuple[PartSpec, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self):
        seen: set[str] = set()
        for p in self.parts:
            key = normalize_catalog_number(p.catalog_number)[0]
            if key in seen:
                raise ValueError(f"duplicate catalog number {p.catalog_number!r}")
            seen.add(key)
        return self


def load_spec_catalog(path: Path = SPEC_FILE) -> SpecCatalog:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return SpecCatalog.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise RuleDataError(f"invalid selection spec file {Path(path).name}: {exc}") from exc


@lru_cache(maxsize=1)
def default_spec_catalog() -> SpecCatalog:
    return load_spec_catalog()


# ---- requirement ---------------------------------------------------------------------------

class Requirement(BaseModel):
    """What the engineer needs. Every field is optional; only stated fields are checked."""
    model_config = ConfigDict(extra="forbid")

    sensing: Optional[Literal[Category, Principle]] = Field(
        default=None, description="A sensing principle, or a whole category (e.g. photoelectric)")
    clear_objects: Optional[bool] = Field(default=None, description="Must detect clear objects (PET, glass, film)")
    sensing_range_mm: Optional[float] = Field(default=None, gt=0, le=100000)
    object_speed_m_s: Optional[float] = Field(default=None, gt=0, le=100)
    object_gap_mm: Optional[float] = Field(default=None, gt=0, le=100000)
    max_response_ms: Optional[float] = Field(default=None, gt=0, le=10000)
    output: Optional[Output] = None
    supply_type: Optional[Literal["DC", "AC"]] = None
    supply_v: Optional[float] = Field(default=None, gt=0, le=1000)
    connector: Optional[ConnectorWanted] = None
    ip_rating: Optional[IpRating] = None
    washdown: Optional[bool] = Field(default=None, description="High-pressure washdown: needs IP69K")
    ambient_min_c: Optional[float] = Field(default=None, ge=-100, le=300)
    ambient_max_c: Optional[float] = Field(default=None, ge=-100, le=300)
    mounting: Optional[Mounting] = None

    @field_validator("ip_rating", "supply_type", mode="before")
    @classmethod
    def _upper(cls, v):
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("connector", "output", "mounting", "sensing", mode="before")
    @classmethod
    def _lower(cls, v):
        return v.strip().lower().replace("-", "_").replace(" ", "_") if isinstance(v, str) else v

    @model_validator(mode="after")
    def _temps(self):
        if self.ambient_min_c is not None and self.ambient_max_c is not None and self.ambient_min_c > self.ambient_max_c:
            raise ValueError("ambient_min_c is above ambient_max_c")
        return self

    def is_empty(self) -> bool:
        return all(v is None or v is False for v in self.model_dump().values())


REQUIREMENT_FIELDS: tuple[str, ...] = tuple(Requirement.model_fields)


def derive_max_response_ms(speed_m_s: Optional[float], gap_mm: Optional[float]) -> Optional[float]:
    """Slowest switching response that still sees every gap: half the time the gap takes to pass.

    mm / (m/s) = ms. 50 mm at 2 m/s takes 25 ms, so the sensor must switch within 12.5 ms.
    """
    if not speed_m_s or not gap_mm:
        return None
    return round(gap_mm / speed_m_s / 2, 3)


def _num(x: float) -> str:
    return f"{x:g}"


# ---- results -------------------------------------------------------------------------------

class SpecCheck(BaseModel):
    field: str = Field(description="What was checked, e.g. output, ip, response_ms, connector")
    label: str
    kind: Literal["hard", "soft"]
    passed: bool
    required: str = Field(description="What the requirement asked for")
    actual: str = Field(description="What the datasheet (or plant record) says")
    points: int = 0
    max_points: int = 0
    spec_field: str = Field(description="The spec-sheet field the line read")
    source: str = Field(description="Datasheet URL, plant lifecycle record URL, or the selection policy")


class Derived(BaseModel):
    field: str
    value: float
    text: str
    source: str


class PartResult(BaseModel):
    catalog_number: str
    manufacturer: str
    description: str
    category: str
    principle: str
    meets_spec: bool
    checks: list[SpecCheck]
    score: int
    max_score: int
    on_shelf_qty: int
    shelf_locations: list[str]
    installed_on: list[str]
    lifecycle_status: str
    lifecycle_source: str
    lifecycle_from: Literal["plant record", "datasheet"]
    lead_time_days: Optional[int]
    why: list[str]
    flags: list[str]
    source: str

    @property
    def failed(self) -> list[SpecCheck]:
        return [c for c in self.checks if c.kind == "hard" and not c.passed]


class Excluded(BaseModel):
    catalog_number: str
    manufacturer: str
    description: str
    failed: list[SpecCheck]
    on_shelf_qty: int
    lifecycle_status: str
    lifecycle_from: Literal["plant record", "datasheet"]
    source: str

    @property
    def checks(self) -> list[SpecCheck]:
        return self.failed


class Counts(BaseModel):
    checked: int
    meets_spec: int
    excluded: int


class SelectionResult(BaseModel):
    policy_version: str
    catalog_version: str
    synthetic_catalog: bool
    requirement: Requirement
    effective: Requirement = Field(description="The requirement with derived values filled in")
    derived: list[Derived]
    best: list[PartResult]
    others: list[PartResult] = Field(description="Also meet the spec, ranked below the best")
    on_shelf: list[str] = Field(description="Parts that meet the spec and are already on the plant's shelf")
    excluded: list[Excluded]
    counts: Counts
    note: str = NOTE


# ---- site context --------------------------------------------------------------------------

class ShelfItem(BaseModel):
    catalog_number: str
    quantity: int = Field(ge=0)
    location: Optional[str] = None


class InstalledItem(BaseModel):
    catalog_number: str
    machine_name: str
    lifecycle_status: Optional[str] = None
    lifecycle_source_url: Optional[str] = None

    @field_validator("lifecycle_status", mode="before")
    @classmethod
    def _status(cls, v):
        """Lifecycle records store 'end_of_life'; spec sheets say 'End of life'."""
        if not isinstance(v, str) or not v.strip():
            return None
        key = v.strip().lower().replace("_", " ").replace("-", " ")
        return _LIFECYCLE_NAMES.get(" ".join(key.split()), v.strip())


_LIFECYCLE_NAMES = {"active": "Active", "active mature": "Active Mature", "end of life": "End of life",
                    "discontinued": "Discontinued", "obsolete": "Discontinued"}


class SiteContext(BaseModel):
    """What the plant already has: storeroom stock, the installed base and confirmed lifecycle records."""
    shelf: list[ShelfItem] = Field(default_factory=list)
    installed: list[InstalledItem] = Field(default_factory=list)


def _key(catalog: str) -> str:
    return normalize_catalog_number(catalog)[0]


# ---- matching ------------------------------------------------------------------------------

def _hard_checks(req: Requirement, p: PartSpec) -> list[SpecCheck]:
    out: list[SpecCheck] = []

    def add(field, label, passed, required, actual, spec_field):
        out.append(SpecCheck(field=field, label=label, kind="hard", passed=passed, required=required,
                             actual=actual, spec_field=spec_field, source=p.source))

    if req.sensing:
        ok = req.sensing in (p.category, p.principle)
        add("sensing", "Sensing principle", ok, _label(req.sensing),
            f"{_label(p.category)}, {_label(p.principle)}", "category/principle")
    if req.clear_objects:
        add("clear_objects", "Detects clear objects", p.clear_objects, "Clear objects",
            "Rated for clear objects" if p.clear_objects else "Not rated for clear objects", "clear_objects")
    if req.sensing_range_mm is not None:
        lo, hi = p.range_mm
        add("range_mm", "Sensing range", lo <= req.sensing_range_mm <= hi, f"{_num(req.sensing_range_mm)} mm",
            f"{_num(lo)}-{_num(hi)} mm", "range_mm")
    if req.max_response_ms is not None:
        add("response_ms", "Response time", p.response_ms <= req.max_response_ms,
            f"<= {_num(req.max_response_ms)} ms", f"{_num(p.response_ms)} ms", "response_ms")
    if req.output:
        add("output", "Output", req.output in p.outputs, _label(req.output),
            ", ".join(_label(o) for o in p.outputs), "outputs")
    if req.supply_type or req.supply_v is not None:
        type_ok = req.supply_type is None or req.supply_type in p.supply_type.split("/")
        lo, hi = p.supply_v
        v_ok = req.supply_v is None or lo <= req.supply_v <= hi
        want = " ".join(x for x in (f"{_num(req.supply_v)} V" if req.supply_v is not None else "",
                                     req.supply_type or "") if x)
        add("supply", "Supply voltage", type_ok and v_ok, want, f"{_num(lo)}-{_num(hi)} V {p.supply_type}",
            "supply_v/supply_type")
    if req.ip_rating:
        if req.ip_rating == "IP69K":
            ok = "IP69K" in p.ip
        else:
            ok = any(_IP_LADDER.get(r, 0) >= _IP_LADDER[req.ip_rating] for r in p.ip)
        add("ip", "IP rating", ok, f"{req.ip_rating} or better" if req.ip_rating != "IP69K" else "IP69K",
            ", ".join(p.ip), "ip")
    if req.washdown and req.ip_rating != "IP69K":
        add("ip", "Washdown (IP69K)", "IP69K" in p.ip, "IP69K for washdown", ", ".join(p.ip), "ip")
    if req.ambient_min_c is not None or req.ambient_max_c is not None:
        lo, hi = p.temp_c
        ok = (req.ambient_min_c is None or lo <= req.ambient_min_c) and (req.ambient_max_c is None or req.ambient_max_c <= hi)
        want = f"{_num(req.ambient_min_c) if req.ambient_min_c is not None else '…'} to " \
               f"{_num(req.ambient_max_c) if req.ambient_max_c is not None else '…'} °C"
        add("temperature", "Ambient temperature", ok, want, f"{_num(lo)} to {_num(hi)} °C", "temp_c")
    return out


def _soft_checks(req: Requirement, p: PartSpec, lifecycle: str, lifecycle_source: str,
                 shelf_qty: int, installed: list[str]) -> list[SpecCheck]:
    out: list[SpecCheck] = []

    def add(field, label, points, max_points, required, actual, spec_field, source=p.source):
        out.append(SpecCheck(field=field, label=label, kind="soft", passed=points == max_points, required=required,
                             actual=actual, points=points, max_points=max_points, spec_field=spec_field, source=source))

    if req.connector:
        ok = p.connector == req.connector or p.connector.startswith(req.connector + "_")
        add("connector", "Connector", P_CONNECTOR if ok else 0, P_CONNECTOR, _label(req.connector),
            _label(p.connector), "connector")
    if req.mounting:
        ok = p.mounting == req.mounting
        add("mounting", "Mounting", P_MOUNTING if ok else 0, P_MOUNTING, _label(req.mounting),
            _label(p.mounting), "mounting")
    if req.sensing_range_mm is not None:
        hi = p.range_mm[1]
        pts = P_RANGE_RESERVE if req.sensing_range_mm <= RANGE_RESERVE * hi else P_RANGE_INSIDE
        add("range_reserve", "Range reserve", pts, P_RANGE_RESERVE,
            f"<= {int(RANGE_RESERVE * 100)} % of rated range", f"{_num(req.sensing_range_mm)} of {_num(hi)} mm",
            "range_mm")
    if req.max_response_ms is not None:
        pts = P_RESPONSE_MARGIN if p.response_ms <= req.max_response_ms / 2 else P_RESPONSE_INSIDE
        add("response_margin", "Response margin", pts, P_RESPONSE_MARGIN,
            f"<= {_num(req.max_response_ms / 2)} ms (half the allowed)", f"{_num(p.response_ms)} ms", "response_ms")
    if req.washdown:
        add("washdown_material", "Washdown housing", P_WASHDOWN_MATERIAL if p.washdown_material else 0,
            P_WASHDOWN_MATERIAL, "Stainless 316L or ECOLAB-tested", p.housing or "Not stated", "housing")
    add("lifecycle", "Lifecycle", P_LIFECYCLE.get(lifecycle, 0), P_LIFECYCLE_MAX, "Active", lifecycle,
        "lifecycle_status", lifecycle_source)
    add("on_shelf", "On your shelf", P_SHELF if shelf_qty else 0, P_SHELF, "In the plant's storeroom",
        f"{shelf_qty} on the shelf" if shelf_qty else "None on the shelf", "storeroom", "Plant storeroom stock")
    add("installed", "Already on other machines", P_INSTALLED if installed else 0, P_INSTALLED,
        "Same part already installed", ", ".join(installed) if installed else "Not installed in this plant",
        "installed base", "Plant installed base")
    lead = p.lead_time_days
    lead_pts = 0 if lead is None else P_LEAD_SHORT if lead <= 14 else P_LEAD_MEDIUM if lead <= 30 else 0
    add("lead_time", "Lead time", lead_pts, P_LEAD_SHORT, "<= 14 days",
        "Not known" if lead is None else f"{lead} days", "lead_time_days")
    return out


def _why(p: PartSpec, checks: list[SpecCheck], shelf_qty: int, installed: list[str]) -> list[str]:
    hard = [c for c in checks if c.kind == "hard"]
    lines = []
    if hard:
        lines.append(f"Meets all {len(hard)} stated spec lines ({', '.join(c.label for c in hard)}).")
    if shelf_qty:
        lines.append(f"{shelf_qty} already on the shelf: no order needed to install one.")
    if installed:
        lines.append(f"Already installed on {', '.join(installed)}: same spares and settings as today.")
    for c in checks:
        if c.kind == "soft" and c.field in ("connector", "mounting", "washdown_material") and c.passed:
            lines.append(f"{c.label}: {c.actual}.")
    return lines


def match_parts(requirement: Requirement, catalog: Optional[SpecCatalog] = None,
                site: Optional[SiteContext] = None, *, limit: int = 3) -> SelectionResult:
    """Check every spec sheet against the requirement; best ``limit`` first, then the rest that meet it."""
    if requirement.is_empty():
        raise SelectionInputError("The requirement states nothing to match on.")
    catalog = catalog or default_spec_catalog()
    site = site or SiteContext()

    effective = requirement.model_copy()
    derived: list[Derived] = []
    calc = derive_max_response_ms(requirement.object_speed_m_s, requirement.object_gap_mm)
    if calc is not None:
        gap_ms = requirement.object_gap_mm / requirement.object_speed_m_s
        derived.append(Derived(
            field="max_response_ms", value=calc, source=POLICY_SOURCE,
            text=(f"A {_num(requirement.object_gap_mm)} mm gap at {_num(requirement.object_speed_m_s)} m/s passes in "
                  f"{_num(round(gap_ms, 3))} ms; the sensor must switch within half of it, {_num(calc)} ms.")))
        if requirement.max_response_ms is None or calc < requirement.max_response_ms:
            effective.max_response_ms = calc

    shelf: dict[str, list[ShelfItem]] = {}
    for s in site.shelf:
        if s.quantity > 0:
            shelf.setdefault(_key(s.catalog_number), []).append(s)
    installed: dict[str, list[InstalledItem]] = {}
    for i in site.installed:
        installed.setdefault(_key(i.catalog_number), []).append(i)

    meets: list[PartResult] = []
    excluded: list[Excluded] = []
    for p in catalog.parts:
        key = _key(p.catalog_number)
        items = shelf.get(key, [])
        shelf_qty = sum(s.quantity for s in items)
        locations = sorted({s.location for s in items if s.location})
        inst = installed.get(key, [])
        machines = sorted({i.machine_name for i in inst})
        record = next((i for i in inst if i.lifecycle_status), None)
        if record:
            lifecycle, lc_source, lc_from = record.lifecycle_status, (record.lifecycle_source_url or "Plant lifecycle record"), "plant record"
        else:
            lifecycle, lc_source, lc_from = p.lifecycle_status, p.source, "datasheet"

        checks = _hard_checks(effective, p)
        if lifecycle == "Discontinued":
            checks.append(SpecCheck(field="lifecycle", label="Lifecycle", kind="hard", passed=False,
                                    required="Still sold", actual="Discontinued", spec_field="lifecycle_status",
                                    source=lc_source))
        failed = [c for c in checks if not c.passed]
        if failed:
            excluded.append(Excluded(catalog_number=p.catalog_number, manufacturer=p.manufacturer,
                                     description=p.description, failed=failed, on_shelf_qty=shelf_qty,
                                     lifecycle_status=lifecycle, lifecycle_from=lc_from, source=p.source))
            continue
        checks += _soft_checks(effective, p, lifecycle, lc_source, shelf_qty, machines)
        soft = [c for c in checks if c.kind == "soft"]
        flags = []
        if lifecycle == "End of life":
            flags.append("End of life: buy only with a successor in mind.")
        elif lifecycle == "Active Mature":
            flags.append("Active Mature: a successor may be announced; check before standardising on it.")
        if p.lead_time_days is None:
            flags.append("Lead time not known: ask the distributor.")
        meets.append(PartResult(
            catalog_number=p.catalog_number, manufacturer=p.manufacturer, description=p.description,
            category=p.category, principle=p.principle, meets_spec=True, checks=checks,
            score=sum(c.points for c in soft), max_score=sum(c.max_points for c in soft),
            on_shelf_qty=shelf_qty, shelf_locations=locations, installed_on=machines,
            lifecycle_status=lifecycle, lifecycle_source=lc_source, lifecycle_from=lc_from,
            lead_time_days=p.lead_time_days, why=_why(p, checks, shelf_qty, machines), flags=flags, source=p.source))

    meets.sort(key=lambda r: (-r.score, -r.on_shelf_qty, -len(r.installed_on),
                              r.lead_time_days if r.lead_time_days is not None else 10**6, r.catalog_number))
    excluded.sort(key=lambda e: (len(e.failed), e.catalog_number))
    limit = max(1, limit)
    return SelectionResult(
        policy_version=POLICY_VERSION, catalog_version=catalog.version, synthetic_catalog=catalog.synthetic,
        requirement=requirement, effective=effective, derived=derived, best=meets[:limit], others=meets[limit:],
        on_shelf=[r.catalog_number for r in meets if r.on_shelf_qty],
        excluded=excluded, counts=Counts(checked=len(catalog.parts), meets_spec=len(meets), excluded=len(excluded)))


__all__ = [
    "CATEGORIES", "CONNECTORS", "IP_RATINGS", "MOUNTINGS", "NOTE", "OUTPUTS", "POLICY_VERSION", "PRINCIPLES",
    "REQUIREMENT_FIELDS", "SPEC_FILE", "Counts", "Derived", "Excluded", "InstalledItem", "PartResult", "PartSpec",
    "Requirement", "SelectionInputError", "SelectionResult", "ShelfItem", "SiteContext", "SpecCatalog", "SpecCheck",
    "default_spec_catalog", "derive_max_response_ms", "load_spec_catalog", "match_parts",
]
