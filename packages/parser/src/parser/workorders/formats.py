"""Header profiles for the CMMS exports we read, and format detection from headers.

Headers are compared after lower-casing and dropping everything but letters and digits, so
"Breakdown dur." and "BREAKDOWN_DUR" are the same column. Each profile lists, per field, the
headers to try in priority order. Synthetic examples of every format live in the parser tests.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


def header_key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


@dataclass(frozen=True)
class Profile:
    name: str
    label: str
    signature: tuple[tuple[str, ...], ...]     # every group needs one present header (keys)
    columns: dict[str, tuple[str, ...]]        # field -> header keys, priority order
    downtime_unit: str = "hours"               # unit of the `downtime` column
    day_first: bool = False                    # how a/b/yyyy dates are read
    decimal_comma: bool = False                # "2,5" means 2.5


MAXIMO = Profile(
    name="maximo", label="IBM Maximo",
    signature=(("wonum",),),
    columns={
        "external_id": ("wonum",),
        "opened_at": ("reportdate", "actstart", "schedstart", "targstartdate"),
        "closed_at": ("actfinish", "schedfinish"),
        "asset_ref": ("assetnum", "location"),
        "part_ref": ("itemnum",),
        "description": ("description",),
        "failure_code": ("failurecode", "problemcode"),
        "downtime": ("downtime",),
        "type": ("worktype",),
    },
)

SAP_PM = Profile(
    name="sap_pm", label="SAP PM (IW39 / IW49)",
    signature=(("order",), ("ordertype",), ("equipment", "functionalloc", "functionallocation")),
    columns={
        "external_id": ("order",),
        "opened_at": ("createdon", "malfunctionstart", "basicstartdate", "basicstart"),
        "closed_at": ("actualfinish", "actualfinishdate", "malfunctionend", "refdate"),
        "asset_ref": ("equipment", "functionalloc", "functionallocation"),
        "part_ref": ("material",),
        "description": ("description",),
        "failure_code": ("damagecode", "damage", "causecode"),
        "downtime": ("breakdowndur", "breakdownduration"),
        "type": ("ordertype",),
    },
    day_first=True, decimal_comma=True,
)

FIIX = Profile(
    name="fiix", label="Fiix",
    signature=(("workordercode", "maintenancetype"), ("asset", "assets"), ("datecreated",)),
    columns={
        "external_id": ("workordercode", "code"),
        "opened_at": ("datecreated",),
        "closed_at": ("datecompleted",),
        "asset_ref": ("asset", "assets"),
        "part_ref": ("partnumber", "parts"),
        "description": ("summaryofissue", "description"),
        "failure_code": ("problemcode", "failurecode", "causecode"),
        "downtime": ("downtimehours", "totaldowntimehours"),
        "type": ("maintenancetype",),
    },
)

GENERIC = Profile(name="generic", label="Generic CSV (column mapping)", signature=(), columns={})

PROFILES: dict[str, Profile] = {p.name: p for p in (MAXIMO, SAP_PM, FIIX, GENERIC)}
DETECT_ORDER = (MAXIMO, SAP_PM, FIIX)

# Fields a column mapping may set. downtime_minutes / downtime_hours pick the unit.
GENERIC_FIELDS = ("external_id", "opened_at", "closed_at", "asset_ref", "part_ref", "description",
                  "failure_code", "downtime_minutes", "downtime_hours", "type")
REQUIRED_FIELDS = ("external_id", "opened_at")


def _fits(profile: Profile, keys: set[str]) -> bool:
    return bool(profile.signature) and all(any(k in keys for k in group) for group in profile.signature)


def detect_format(headers: list[str]) -> Optional[str]:
    """The CMMS export these headers come from, or None (then use `generic` with a mapping)."""
    keys = {header_key(h) for h in headers if h}
    for profile in DETECT_ORDER:
        if _fits(profile, keys):
            return profile.name
    return None


def fits(profile_name: str, headers: list[str]) -> bool:
    return _fits(PROFILES[profile_name], {header_key(h) for h in headers if h})


# Work-order type codes and words -> normalised type. Compared upper-case, letters and digits only.
# SAP order types follow the standard IW39 demo set: PM01 corrective, PM02 preventive, PM03 inspection.
_TYPES = {
    "corrective": ("CM", "EM", "BRK", "BD", "CORRECTIVE", "EMERGENCY", "BREAKDOWN", "REPAIR", "FAILURE",
                   "REACTIVE", "UNPLANNED", "PM01"),
    "preventive": ("PM", "PREVENTIVE", "PREVENTATIVE", "PLANNED", "SCHEDULED", "PM02", "PDM",
                   "PREDICTIVE"),
    "inspection": ("INSP", "INS", "INSPECTION", "PM03", "CHECK"),
}
_TYPE_BY_CODE = {code: t for t, codes in _TYPES.items() for code in codes}


def normalise_type(text: str) -> str:
    return _TYPE_BY_CODE.get(re.sub(r"[^A-Z0-9]", "", text.upper()), "other")
