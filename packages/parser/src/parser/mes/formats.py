"""Header synonyms for generic MES exports, and kind detection (downtime log vs production counts).

Headers are compared after lower-casing and dropping everything but letters and digits, so
"Start Time", "start_time" and "START-TIME" are the same column. Per field, the synonyms are tried
in priority order; a column mapping (field -> header) overrides any of them.
"""
from __future__ import annotations

import re
from typing import Optional

from .model import Kind


def header_key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


_MACHINE = ("machine", "machinename", "machineid", "equipment", "equipmentname", "equipmentid", "asset",
            "assetname", "assetid", "assetnumber", "assetno", "workcenter", "workcentre", "station", "resource")
_LINE = ("line", "linename", "lineid", "productionline", "area", "cell")
# Stop-log headers of real exports (brief 163; Evocon-style: "Stop", "Stop Location", "Stop group", "Product code").
_STOP_LOCATION = ("stoplocation", "location", "downtimelocation")

DOWNTIME_SYNONYMS: dict[str, tuple[str, ...]] = {
    "start": ("starttime", "start", "startdatetime", "startedat", "begin", "begintime", "downtimestart",
              "stopstart", "stopstarttime", "eventstart", "from"),
    "end": ("endtime", "end", "enddatetime", "endedat", "finish", "finishtime", "downtimeend", "stopend",
            "stopendtime", "eventend", "to"),
    "duration_minutes": ("durationmin", "durationminutes", "durationmins", "downtimeminutes", "downtimemin",
                         "stopdurationmin", "stopdurationminutes", "stopduration", "minutes", "duration"),
    "machine_ref": _MACHINE + _STOP_LOCATION,
    "line_ref": _LINE,
    "reason_code": ("reasoncode", "stopcode", "downtimecode", "faultcode", "losscode", "code"),
    "reason_text": ("reason", "reasontext", "reasondescription", "stopreason", "downtimereason", "stop",
                    "description", "cause", "comment"),
    "planned": ("planned", "plannedunplanned", "isplanned", "downtimetype", "stoptype", "category", "type"),
    "reason_group": ("stopgroup", "reasongroup", "reasoncategory", "stopcategory", "downtimegroup", "lossgroup"),
    "product": ("productcode", "product", "productid", "productno", "productnumber", "sku", "article",
                "articlecode"),
}

PRODUCTION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "date": ("date", "productiondate", "shiftdate", "day"),
    "shift": ("shift", "shiftname", "shiftid", "crew"),
    "start": ("shiftstart", "starttime", "start", "startdatetime", "from"),
    "end": ("shiftend", "endtime", "end", "enddatetime", "to"),
    "shift_minutes": ("shiftminutes", "shiftlength", "shiftlengthmin", "plannedminutes", "plannedtime",
                      "plannedtimemin", "plannedproductiontime", "scheduledminutes"),
    "machine_ref": _MACHINE,
    "line_ref": _LINE,
    "good": ("good", "goodcount", "goodparts", "goodunits", "goodqty", "goodquantity", "yield"),
    "scrap": ("scrap", "scrapcount", "scrapqty", "reject", "rejects", "rejectcount", "bad", "badcount",
              "badparts", "defects"),
    "total": ("total", "totalcount", "totalparts", "totalqty", "produced", "output", "count"),
    "ideal_cycle_seconds": ("idealcycletimes", "idealcycletime", "idealcycletimesec", "idealcycletimeseconds",
                            "idealcycleseconds", "idealcycle", "idealct", "cycletimeideal", "standardcycletime"),
    "ideal_rate_per_hour": ("ratedspeedperhour", "ratedspeed", "idealrateperhour", "idealrate", "idealrateh",
                            "unitsperhour", "uph"),
    # What the plant's own system reported per period (brief 161), shown beside Racklore's numbers.
    "plant_availability": ("availability", "plantavailability", "reportedavailability", "availabilitypct",
                           "availabilitypercent"),
    "plant_performance": ("performance", "plantperformance", "reportedperformance", "performancepct",
                          "performancepercent"),
    "plant_quality": ("quality", "plantquality", "reportedquality", "qualitypct", "qualitypercent", "qualityrate"),
    "plant_oee": ("oee", "plantoee", "reportedoee", "oeepct", "oeepercent"),
    "ideal_cycle_basis": ("idealcyclebasis", "idealcyclesource"),
}

DOWNTIME_FIELDS = tuple(DOWNTIME_SYNONYMS)
PRODUCTION_FIELDS = tuple(PRODUCTION_SYNONYMS)
FIELDS: dict[str, tuple[str, ...]] = {"downtime": DOWNTIME_FIELDS, "production": PRODUCTION_FIELDS}
SYNONYMS: dict[str, dict[str, tuple[str, ...]]] = {"downtime": DOWNTIME_SYNONYMS,
                                                   "production": PRODUCTION_SYNONYMS}

def detect_kind(headers: list[str]) -> Optional[Kind]:
    """`production` when the headers carry part counts, `downtime` when they carry a stop start and
    an end, duration or reason; otherwise None (then pick the kind and map the columns)."""
    keys = {header_key(h) for h in headers if h}
    counts = set(PRODUCTION_SYNONYMS["good"]) | set(PRODUCTION_SYNONYMS["total"])
    if keys & counts:
        return "production"
    has = lambda f: bool(keys & set(DOWNTIME_SYNONYMS[f]))  # noqa: E731
    if has("start") and (has("end") or has("duration_minutes") or has("reason_code") or has("reason_text")):
        return "downtime"
    return None


# Planned / unplanned flag words, compared lower-case. "Unplanned" words are checked first, so
# "not planned" never reads as planned. Empty means unplanned: the conservative reading for availability.
_UNPLANNED = ("unplanned", "not planned", "unscheduled", "breakdown", "failure", "fault", "no", "n", "false",
              "0", "u", "")
_PLANNED = ("planned", "scheduled", "changeover", "setup", "cip", "break", "yes", "y", "true", "1", "p")


def parse_planned(text: str) -> bool:
    t = text.strip().lower()
    if t in _UNPLANNED or t.startswith(("unplanned", "not planned", "unscheduled")):
        return False
    if t in _PLANNED or t.startswith(("planned", "scheduled")):
        return True
    raise ValueError(f"planned flag {text.strip()!r} is not planned or unplanned (use Planned/Unplanned or Y/N)")


# OEE wording of stop types (brief 163). "Not included" is checked before "included".
_NOT_IN_OEE = re.compile(r"\b(not\s+included\s+in|excluded\s+from|not\s+in|not\s+counted\s+in|outside)\s+(the\s+)?oee\b")
_IN_OEE = re.compile(r"\b(included\s+in|counted\s+in|in)\s+(the\s+)?oee\b")


def stop_class(text: str) -> tuple[bool, bool]:
    """(planned, oee_loss) from a stop type label. Fixed rules, as Evocon and many MES exports word it:

    * "Planned - Not included in OEE" -> planned, not an OEE loss (breaks, no-order time: shortens planned time);
    * "Planned - Included in OEE"     -> planned, and an OEE loss (cleaning, changeovers: counted as lost time);
    * unplanned (any wording)          -> unplanned, and an OEE loss.
    Without OEE wording the loss follows the planned flag. Raises ValueError like ``parse_planned``."""
    planned = parse_planned(text)
    if not planned:
        return False, True
    t = re.sub(r"[\s_\-–—()/:,]+", " ", text.strip().lower())
    if _NOT_IN_OEE.search(t):
        return True, False
    if _IN_OEE.search(t):
        return True, True
    return True, False
