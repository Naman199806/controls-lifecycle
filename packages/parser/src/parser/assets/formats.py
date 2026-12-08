"""Header profiles for the equipment-master exports we read, and format detection from headers.

Headers are compared after lower-casing and dropping everything but letters and digits, so
"ManufSerialNo." and "MANUF_SERIAL_NO" are the same column. Each profile lists, per field, the
headers to try in priority order. Synthetic examples of every format live in the parser tests.
Work-order exports (WONUM, Order) are never detected as asset registers.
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
    day_first: bool = False                    # how a/b/yyyy dates are read
    exclude: tuple[str, ...] = ("wonum", "order", "workordercode")   # work-order exports


MAXIMO = Profile(
    name="maximo", label="IBM Maximo (ASSET)",
    signature=(("assetnum",), ("siteid", "assettype", "manufacturer", "serialnum", "parent", "location",
                               "description")),
    columns={
        "external_id": ("assetnum",),
        "description": ("description",),
        "manufacturer": ("manufacturer", "vendor"),
        "model": ("modelnum", "model", "itemnum"),
        "serial": ("serialnum",),
        "location": ("location",),
        "parent": ("parent",),
        "criticality": ("priority", "criticality"),
        "install_year": ("installdate",),
        "category": ("assettype", "classstructureid", "classification"),
    },
)

SAP_PM = Profile(
    name="sap_pm", label="SAP PM equipment list (IE05 / IH08)",
    signature=(("equipment",), ("manufacturer", "modelnumber", "manufserialno", "functionalloc",
                                "functionallocation", "objecttype", "abcindicator", "superordequip")),
    columns={
        "external_id": ("equipment",),
        "description": ("descriptionoftechnicalobject", "description", "equipmentdescription"),
        "manufacturer": ("manufacturer",),
        "model": ("modelnumber", "model"),
        "serial": ("manufserialno", "manufacturerserialnumber", "serialnumber"),
        "location": ("functionalloc", "functionallocation", "location", "plantsection"),
        "parent": ("superordequip", "superordinateequipment", "superordequipment"),
        "criticality": ("abcindicator", "abcindic", "criticality"),
        "install_year": ("constructyear", "constructionyear", "startupdate", "startup"),
        "category": ("objecttype", "technicalobjecttype"),
    },
    day_first=True,
)

FIIX = Profile(
    name="fiix", label="Fiix assets",
    signature=(("code", "assetcode"), ("make",), ("name", "assetname")),
    columns={
        "external_id": ("code", "assetcode"),
        "description": ("name", "assetname", "description"),
        "manufacturer": ("make",),
        "model": ("model",),
        "serial": ("serialnumber",),
        "location": ("location", "facility", "site"),
        "parent": ("parentasset", "parent", "parentcode"),
        "criticality": ("priority", "criticality"),
        "install_year": ("yearinstalled", "installdate", "dateinservice"),
        "category": ("assetcategory", "category"),
    },
)

GENERIC = Profile(name="generic", label="Generic CSV or Excel (column mapping)", signature=(), columns={})

PROFILES: dict[str, Profile] = {p.name: p for p in (MAXIMO, SAP_PM, FIIX, GENERIC)}
DETECT_ORDER = (MAXIMO, SAP_PM, FIIX)

GENERIC_FIELDS = ("external_id", "description", "manufacturer", "model", "serial", "location", "parent",
                  "criticality", "install_year", "category")
REQUIRED_FIELDS = ("external_id",)
DESCRIBING_FIELDS = ("description", "manufacturer", "model")

# Header words a generic file commonly uses, per field (keys), for a suggested mapping.
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "external_id": ("assetid", "assetnumber", "assetno", "id", "tag", "tagno", "code", "equipmentid",
                    "equipmentno", "number"),
    "description": ("description", "name", "assetname", "what", "equipment", "machine", "title"),
    "manufacturer": ("manufacturer", "make", "brand", "vendor", "oem", "maker"),
    "model": ("model", "modelno", "modelnumber", "type", "partnumber", "catalognumber"),
    "serial": ("serial", "serialno", "serialnumber", "sn"),
    "location": ("location", "area", "line", "site", "department", "hall", "building"),
    "parent": ("parent", "parentid", "parentasset", "partof"),
    "criticality": ("criticality", "crit", "priority", "abc", "importance"),
    "install_year": ("year", "installyear", "installed", "yearinstalled", "installdate", "commissioned"),
    "category": ("category", "class", "assettype", "kind", "group"),
}


def _fits(profile: Profile, keys: set[str]) -> bool:
    if not profile.signature or any(k in keys for k in profile.exclude):
        return False
    return all(any(k in keys for k in group) for group in profile.signature)


def detect_format(headers: list[str]) -> Optional[str]:
    """The CMMS export these headers come from, or None (then use `generic` with a mapping)."""
    keys = {header_key(h) for h in headers if h}
    for profile in DETECT_ORDER:
        if _fits(profile, keys):
            return profile.name
    return None


def fits(profile_name: str, headers: list[str]) -> bool:
    return _fits(PROFILES[profile_name], {header_key(h) for h in headers if h})


def suggest_mapping(headers: list[str]) -> dict[str, str]:
    """A starting column mapping for a generic file: field -> header, each header used once."""
    by_key: dict[str, str] = {}
    for h in headers:
        if h and header_key(h) and header_key(h) not in by_key:
            by_key[header_key(h)] = h
    out: dict[str, str] = {}
    for fld in GENERIC_FIELDS:
        for k in _SYNONYMS[fld]:
            h = by_key.get(k)
            if h is not None and h not in out.values():
                out[fld] = h
                break
    return out
