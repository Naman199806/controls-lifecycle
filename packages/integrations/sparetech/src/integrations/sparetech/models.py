"""Records the SPARETECH adapter hands to the rest of the app, and how intent metadata maps to them."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional, Protocol

from parser import normalize_catalog_number

from .endpoints import DOC_URL
from .errors import SparetechRequestError

#: Our field -> the metadata attribute (the organisation's export mapping) it is read from.
#: Defaults are the attribute names in SPARETECH's documented sample (MANU, ART_NUM, DESC). The docs name
#: no classification or lifecycle attribute, so those stay unset until an admin maps one from /schema/export.
DEFAULT_FIELD_MAP: dict[str, Optional[str]] = {"manufacturer": "MANU", "part_number": "ART_NUM", "description": "DESC",
                                               "classification": None, "lifecycle": None}
FIELDS = tuple(DEFAULT_FIELD_MAP)
MAX_VALUE = 300
_FOLD = re.compile(r"[^a-z0-9]+")


def check_field_map(raw: Optional[Mapping[str, Any]]) -> dict[str, Optional[str]]:
    out = dict(DEFAULT_FIELD_MAP)
    for k, v in (raw or {}).items():
        if k not in FIELDS:
            raise SparetechRequestError(f"unknown field {k!r}", details={"field": "field_map", "allowed": list(FIELDS)})
        if v in (None, ""):
            out[k] = None
            continue
        if not isinstance(v, str) or len(v) > 100 or any(c in v for c in "\r\n\t"):
            raise SparetechRequestError("a mapped attribute must be a short name from your export schema",
                                        details={"field": "field_map", "key": k})
        out[k] = v.strip()
    if not out["part_number"]:
        raise SparetechRequestError("map the manufacturer part number attribute; parts are matched on it",
                                    details={"field": "field_map", "key": "part_number"})
    return out


def fold(text: Optional[str]) -> str:
    return _FOLD.sub("", (text or "").lower())


@dataclass(frozen=True)
class MaterialRecord:
    """One cleaned material, as SPARETECH's latest intent for it describes it."""
    ref: str                                   # "<catalog number>|<folded manufacturer>"
    catalog_number: str                        # normalize_catalog_number base
    series: Optional[str]
    part_number: str                           # as SPARETECH has it
    manufacturer: Optional[str] = None
    description: Optional[str] = None
    classification: Optional[str] = None
    lifecycle: Optional[str] = None            # SPARETECH's own words, shown cited; never our verdict
    material_number: Optional[str] = None
    plant: Optional[str] = None
    intent_kind: str = "creation"
    intent_id: str = ""
    intent_status: Optional[str] = None
    created_at: Optional[datetime] = None
    source_url: str = DOC_URL

    @property
    def citation(self) -> str:
        day = self.created_at.date().isoformat() if self.created_at else "date not given"
        return f"SPARETECH Sync API, {self.intent_kind} intent {self.intent_id} ({day})"

    def attributes(self) -> dict[str, Any]:
        return {k: v for k, v in {
            "manufacturer": self.manufacturer, "part_number": self.part_number, "catalog_number": self.catalog_number,
            "series": self.series, "description": self.description, "classification": self.classification,
            "lifecycle": self.lifecycle, "material_number": self.material_number, "plant": self.plant,
            "intent_kind": self.intent_kind, "intent_id": self.intent_id, "intent_status": self.intent_status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "citation": self.citation, "source_url": self.source_url}.items() if v not in (None, "")}


def _value(meta: Mapping[str, Any], key: Optional[str]) -> Optional[str]:
    if not key:
        return None
    for k in (key, f"[{key}]", key.strip("[]")):
        v = meta.get(k)
        if v not in (None, ""):
            return str(v).strip()[:MAX_VALUE] or None
    return None


def record_from_intent(kind: str, intent: Mapping[str, Any], field_map: Mapping[str, Optional[str]],
                       created_at: Optional[datetime]) -> Optional[MaterialRecord]:
    """A record from one intent, or None when it carries no part number to match on."""
    meta = intent.get("metadata")
    if not isinstance(meta, Mapping):
        return None
    pn = _value(meta, field_map.get("part_number"))
    if not pn:
        return None
    base, series = normalize_catalog_number(pn)
    if not base:
        return None
    mfr = _value(meta, field_map.get("manufacturer"))
    return MaterialRecord(
        ref=f"{base}|{fold(mfr)}"[:200], catalog_number=base, series=series, part_number=pn, manufacturer=mfr,
        description=_value(meta, field_map.get("description")),
        classification=_value(meta, field_map.get("classification")),
        lifecycle=_value(meta, field_map.get("lifecycle")),
        material_number=(str(intent.get("materialNumber")).strip() or None) if intent.get("materialNumber") else None,
        plant=(str(intent.get("plant")).strip() or None) if intent.get("plant") else None,
        intent_kind=kind, intent_id=str(intent.get("id") or ""), intent_status=intent.get("status"),
        created_at=created_at)


def merge(old: MaterialRecord, new: MaterialRecord) -> MaterialRecord:
    """A later intent's values win; a field it leaves empty keeps the earlier value."""
    keep = {k: getattr(old, k) for k in ("manufacturer", "description", "classification", "lifecycle",
                                         "material_number", "plant") if getattr(new, k) in (None, "")}
    return MaterialRecord(**{**new.__dict__, **keep})


@dataclass
class SparetechSnapshot:
    records: list[MaterialRecord] = field(default_factory=list)
    intents_read: dict[str, int] = field(default_factory=dict)
    schema: list[str] = field(default_factory=list)
    cursor: Optional[str] = None               # newest createdAt date seen (ISO date), for created.gt
    skipped: int = 0                           # intents without a part number to match on
    requests: int = 0


class SparetechSource(Protocol):
    """The adapter interface. `SparetechClient` reads the Sync API; `FakeSparetechServer` serves tests."""

    def schema_export(self) -> list[str]: ...

    def snapshot(self, since: Optional[str] = None) -> SparetechSnapshot: ...


__all__ = ["DEFAULT_FIELD_MAP", "FIELDS", "MaterialRecord", "SparetechSnapshot", "SparetechSource",
           "check_field_map", "fold", "merge", "record_from_intent"]
