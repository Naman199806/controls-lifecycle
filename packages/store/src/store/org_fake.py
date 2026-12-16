"""An in-memory org chart with a labelled SAMPLE company (brief 223): 2 plants, the 8 departments, about 40 people and a
few dotted lines. Same functions as ``store.org.Org``. No database. Not from any real plant.

Ids are readable: users ``u-<email name>``, positions ``p-<email name>``, departments ``dept-<key>``, plants
``plant-akron`` / ``plant-dayton``, lines ``line-a1``..., projects ``proj-...``.
"""
from __future__ import annotations

from .org import DEPARTMENTS, Department, DottedLine, OrgSnapshot, Ownership, Person, Position

PLANT_AKRON, PLANT_DAYTON = "plant-akron", "plant-dayton"

# email name, person (None = vacant seat), title, department, plant, level, reports to
_PEOPLE: tuple[tuple[str, str | None, str, str, str | None, str, str | None], ...] = (
    ("dana.ortiz", "Dana Ortiz", "VP operations", "plant_leadership", None, "director", None),
    ("sam.reyes", "Sam Reyes", "Plant manager, Akron", "plant_leadership", "a", "director", "dana.ortiz"),
    ("lee.park", "Lee Park", "Plant manager, Dayton", "plant_leadership", "d", "director", "dana.ortiz"),
    ("ci.lead", "Noor Haddad", "Continuous improvement manager", "continuous_improvement", None, "manager", "dana.ortiz"),
    ("npi.lead", "Priya Nair", "Launch manager", "npi", None, "manager", "dana.ortiz"),
    ("prod.akron", "Chris Boyd", "Production manager", "production", "a", "manager", "sam.reyes"),
    ("maint.akron", "Morgan Diaz", "Maintenance manager", "maintenance", "a", "manager", "sam.reyes"),
    ("qual.akron", "Avery Kim", "Quality manager", "quality", "a", "manager", "sam.reyes"),
    ("ctrl.akron", "Riley Chen", "Controls lead", "controls", "a", "lead", "sam.reyes"),
    ("proc.akron", "Jordan Blake", "Process engineering lead", "process_engineering", "a", "lead", "sam.reyes"),
    ("sup.filler", "Taylor Moss", "Line lead, Filler line 1", "production", "a", "lead", "prod.akron"),
    ("sup.pack", "Casey Lund", "Line lead, Packaging line 2", "production", "a", "lead", "prod.akron"),
    ("op.one", "Alex Gray", "Operator", "production", "a", "individual", "sup.filler"),
    ("op.two", "Jamie Fox", "Operator", "production", "a", "individual", "sup.filler"),
    ("op.three", "Robin Sato", "Operator", "production", "a", "individual", "sup.pack"),
    ("tech.one", "Devon Price", "Maintenance technician", "maintenance", "a", "individual", "maint.akron"),
    ("tech.two", "Harper Cole", "Maintenance technician", "maintenance", "a", "individual", "maint.akron"),
    ("planner.akron", "Quinn Ade", "Reliability engineer", "maintenance", "a", "individual", "maint.akron"),
    ("qe.one", "Skyler Ng", "Quality engineer", "quality", "a", "individual", "qual.akron"),
    ("insp.one", "Parker Voss", "Quality inspector", "quality", "a", "individual", "qual.akron"),
    ("ctrl.tech", "Emerson Hale", "Controls engineer", "controls", "a", "individual", "ctrl.akron"),
    ("proc.eng", "Rowan Ives", "Process engineer", "process_engineering", "a", "individual", "proc.akron"),
    ("ci.eng", "Sage Whit", "CI engineer", "continuous_improvement", "a", "individual", "ci.lead"),
    ("npi.eng", "Ellis Ward", "NPI engineer", "npi", "a", "individual", "npi.lead"),
    ("prod.dayton", "Frankie Lowe", "Production manager", "production", "d", "manager", "lee.park"),
    ("maint.dayton", "Hollis Ray", "Maintenance manager", "maintenance", "d", "manager", "lee.park"),
    ("qual.dayton", "Indy Marsh", "Quality manager", "quality", "d", "manager", "lee.park"),
    ("ctrl.dayton", "Kit Brandt", "Controls engineer", "controls", "d", "individual", "lee.park"),
    ("proc.dayton", "Lane Ost", "Process engineer", "process_engineering", "d", "individual", "lee.park"),
    ("sup.extr", "Marlow Finn", "Line lead, Extruders", "production", "d", "lead", "prod.dayton"),
    ("op.four", "Nico Vale", "Operator", "production", "d", "individual", "sup.extr"),
    ("op.five", "Oakley Dunn", "Operator", "production", "d", "individual", "sup.extr"),
    ("op.six", "Peyton Roe", "Operator", "production", "d", "individual", "sup.extr"),
    ("tech.three", "Reese Calder", "Maintenance technician", "maintenance", "d", "individual", "maint.dayton"),
    ("tech.four", "Shiloh Penn", "Maintenance technician", "maintenance", "d", "individual", "maint.dayton"),
    ("qe.two", "Tatum Lisle", "Quality engineer", "quality", "d", "individual", "qual.dayton"),
    ("insp.two", "Val Munro", "Quality inspector", "quality", "d", "individual", "qual.dayton"),
    ("ci.dayton", "Wren Ashby", "CI engineer", "continuous_improvement", "d", "individual", "ci.lead"),
    ("npi.dayton", "Yael Stone", "NPI engineer", "npi", "d", "individual", "npi.lead"),
    ("vacant.qe", None, "Supplier quality engineer", "quality", "a", "individual", "qual.akron"),
)

_DOTTED = (
    ("tech.one", "line", "line-a1"), ("tech.two", "line", "line-a2"), ("tech.three", "line", "line-d1"),
    ("qe.one", "project", "proj-cap-launch"), ("ctrl.tech", "line", "line-a1"), ("ci.eng", "area", "Packaging hall"),
)
_OWNS = (
    ("sup.filler", "line", "line-a1"), ("sup.pack", "line", "line-a2"), ("sup.extr", "line", "line-d1"),
    ("maint.akron", "machine", "machine-a1-filler"), ("ctrl.akron", "area", "Controls, Akron"),
    ("qe.one", "process", "Incoming quality, Akron"), ("npi.lead", "launch", "Cap launch"),
    ("ci.eng", "area", "Packaging hall"), ("sam.reyes", "department", "dept-plant_leadership"),
)
_PLANTS = {"a": PLANT_AKRON, "d": PLANT_DAYTON, None: None}


class FakeOrg(OrgSnapshot):
    """``FakeOrg()`` is the sample company. The admin is Dana Ortiz."""

    def __init__(self) -> None:
        super().__init__(
            departments=[Department(f"dept-{k}", k, n, "company", None, False) for k, n in DEPARTMENTS],
            positions=[Position(f"p-{slug}", f"u-{slug}" if name else None, title, f"dept-{dept}", _PLANTS[plant],
                                level, f"p-{boss}" if boss else None)
                       for slug, name, title, dept, plant, level, boss in _PEOPLE],
            dotted=[DottedLine(f"p-{s}", k, t) for s, k, t in _DOTTED],
            ownerships=[Ownership(f"p-{s}", k, t) for s, k, t in _OWNS],
            people={f"u-{slug}": Person(f"u-{slug}", name, f"{slug}@sample.example")
                    for slug, name, *_ in _PEOPLE if name},
            project_owners={"proj-cap-launch": "u-npi.lead"},
            admins={"u-dana.ortiz"},
        )


__all__ = ["FakeOrg", "PLANT_AKRON", "PLANT_DAYTON"]
