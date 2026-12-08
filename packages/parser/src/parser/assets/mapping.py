"""Asset rows -> machine plans, deterministically. No LLM, no randomness, same input same plan.

* Manufacturer: an exact alias table (full vendor names, e.g. "Allen-Bradley" -> "Rockwell
  Automation"). Legal suffixes (GmbH, Inc., AG, ...) are ignored. Unknown text is never guessed.
* Category: keyword rules over the export's own category text first, then the description, then a
  short list of single-product-line vendors. Keys come from data/taxonomy/equipment.yml (v1); a test
  keeps MACHINE_CATEGORIES equal to that file.
* Line: the row's location, else the nearest ancestor's location (parent chain), else none.
* Parent: kept when the parent id is another row of the same file; cycles are broken at the
  later row with a warning.

A row is "clean" when manufacturer, model and category all resolve. Anything else keeps what did
resolve and is offered to AI normalisation (ai.features.asset_normalize), whose proposals wait in
the review queue for a person.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .model import AssetRow

MACHINE_CATEGORIES = (
    "plc_cell", "robot_cell", "vision_system", "motion_drive",
    "compressor", "pump", "hydraulic_unit", "pneumatics", "hvac_chiller", "boiler", "electrical_distribution",
    "cnc_machine", "servo_press", "injection_molding", "ultrasonic_welder", "welding", "powder_coating",
    "packaging", "conveyor", "material_handling",
    "power_tools", "test_measurement", "lab_instrument", "other",
)
MAX_NAME = 200

# ---- manufacturers ------------------------------------------------------------------------

# Full name -> aliases (compared lower-case, punctuation folded to spaces, legal suffix dropped).
_VENDORS: dict[str, tuple[str, ...]] = {
    "Rockwell Automation": ("rockwell automation", "rockwell", "allen bradley", "ab", "a b"),
    "Siemens": ("siemens",),
    "Mitsubishi Electric": ("mitsubishi electric", "mitsubishi", "melco"),
    "Atlas Copco": ("atlas copco",),
    "FANUC": ("fanuc", "fanuc america", "fanuc robotics"),
    "Mitutoyo": ("mitutoyo",),
    "Keyence": ("keyence",),
    "ABB": ("abb",),
    "KUKA": ("kuka", "kuka roboter"),
    "Yaskawa": ("yaskawa", "yaskawa electric", "motoman", "yaskawa motoman"),
    "Kaeser Kompressoren": ("kaeser", "kaeser kompressoren"),
    "Ingersoll Rand": ("ingersoll rand", "ingersoll-rand"),
    "Grundfos": ("grundfos",),
    "Schneider Electric": ("schneider electric", "schneider", "telemecanique", "square d"),
    "Omron": ("omron",),
    "Cognex": ("cognex",),
    "Festo": ("festo",),
    "SMC": ("smc",),
    "Bosch Rexroth": ("bosch rexroth", "rexroth"),
    "Bosch": ("bosch", "robert bosch"),
    "Parker Hannifin": ("parker hannifin", "parker"),
    "Haas Automation": ("haas", "haas automation"),
    "DMG MORI": ("dmg mori", "dmg", "mori seiki"),
    "Yamazaki Mazak": ("mazak", "yamazaki mazak"),
    "Okuma": ("okuma",),
    "ENGEL": ("engel", "engel austria"),
    "ARBURG": ("arburg",),
    "Husky": ("husky", "husky injection molding systems"),
    "Branson": ("branson", "branson ultrasonics", "emerson branson"),
    "Herrmann Ultraschall": ("herrmann", "herrmann ultraschall", "herrmann ultrasonics"),
    "Nordson": ("nordson",),
    "Lincoln Electric": ("lincoln electric", "lincoln"),
    "Miller Electric": ("miller electric", "miller"),
    "Fronius": ("fronius",),
    "Trane": ("trane",),
    "Carrier": ("carrier",),
    "Daikin": ("daikin",),
    "Demag": ("demag", "demag cranes"),
    "Konecranes": ("konecranes",),
    "Desoutter": ("desoutter", "desoutter tools"),
    "Carl Zeiss": ("zeiss", "carl zeiss"),
    "Hexagon": ("hexagon", "hexagon metrology"),
    "Mettler Toledo": ("mettler toledo", "mettler"),
    "Fluke": ("fluke",),
    "SICK": ("sick",),
    "Pepperl+Fuchs": ("pepperl fuchs", "pepperl and fuchs", "p f"),
    "ifm electronic": ("ifm", "ifm electronic"),
    "Danfoss": ("danfoss",),
    "SEW-EURODRIVE": ("sew", "sew eurodrive"),
    "Lenze": ("lenze",),
    "Beckhoff": ("beckhoff", "beckhoff automation"),
    "B&R Industrial Automation": ("b r", "b and r", "b r automation", "b r industrial automation"),
    "Universal Robots": ("universal robots", "ur"),
    "Stäubli": ("staubli", "stäubli"),
    "Epson": ("epson", "seiko epson"),
    "Eaton": ("eaton",),
    "Emerson": ("emerson",),
    "Hitachi": ("hitachi",),
    "Sullair": ("sullair",),
    "Quincy Compressor": ("quincy", "quincy compressor"),
}
_SUFFIXES = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "llc", "gmbh",
             "ag", "se", "sa", "spa", "bv", "nv", "kg", "plc", "oy", "as", "ab", "kk", "group", "america",
             "usa", "us", "deutschland", "international", "austria", "japan", "&", "and", "cokg"}
_ALIAS: dict[str, str] = {a: full for full, aliases in _VENDORS.items() for a in aliases}


def _fold(text: str) -> str:
    return " ".join(re.sub(r"[^0-9a-zäöüß]+", " ", text.lower()).split())


def canonical_manufacturer(text: Optional[str]) -> Optional[str]:
    """Full vendor name for a manufacturer as written, or None when it is not a known alias."""
    if not text:
        return None
    words = _fold(text).split()
    while words:
        hit = _ALIAS.get(" ".join(words))
        if hit:
            return hit
        if len(words) > 1 and words[-1] in _SUFFIXES:
            words.pop()
            continue
        return None
    return None


# ---- categories ---------------------------------------------------------------------------

# Ordered: the first rule that matches wins, so specific rules come before broad ones
# ("ultrasonic welder" before "welder", "conveyor drive" before "drive"). Patterns are
# searched in lower-case text; German words cover SAP exports written in German.
_RULES: tuple[tuple[str, str], ...] = (
    ("ultrasonic_welder", r"ultrasonic|ultraschall"),
    ("injection_molding", r"injection mou?ld|mou?lding machine|spritzgie(ss|ß)"),
    ("servo_press", r"\bpress(es)?\b|\bpresse\b"),
    ("robot_cell", r"robot|roboter"),
    ("welding", r"\bweld(er|ers|ing)?\b|schwei(ss|ß)"),
    ("powder_coating", r"powder coat|\bpaint|spray booth|lackier"),
    ("compressor", r"compressor|kompressor|air dryer|drucklufttrockner|compressed air"),
    ("pump", r"\bpumps?\b|\bpumpe\b"),
    ("hydraulic_unit", r"hydraulic (power )?unit|\bhpu\b|hydraulikaggregat"),
    ("pneumatics", r"pneumatic"),
    ("hvac_chiller", r"chiller|cooling tower|k(ü|ue)hlturm|\bhvac\b|air handl|\bahu\b|k(ä|ae)ltemaschine"),
    ("boiler", r"boiler|steam generator|dampfkessel|\bkessel\b"),
    ("electrical_distribution", r"switchgear|\bmcc\b|motor control cent|\bups\b|transformer|switchboard|"
                                r"distribution panel|schaltanlage"),
    ("cnc_machine", r"\bcnc\b|lathe|machining cent|milling machine|grinding machine|drehmaschine|fr(ä|ae)s"),
    ("packaging", r"packag|case packer|wrapper|palleti[sz]er|labell?er|cartoner|verpackung"),
    ("conveyor", r"conveyor|f(ö|oe)rderband|f(ö|oe)rderer"),
    ("material_handling", r"\bcrane\b|hoist|forklift|lift truck|\bagv\b|kran\b|stapler"),
    ("vision_system", r"\bvision\b|camera|kamera"),
    ("power_tools", r"nutrunner|torque tool|power tool|screwdriver|schrauber"),
    ("test_measurement", r"\bcmm\b|gauge|\bgage\b|caliper|micrometer|measuring|tester\b|test stand|"
                         r"oscilloscope|multimeter|messger(ä|ae)t|messmaschine"),
    ("lab_instrument", r"spectromet|microscope|\blab(oratory)?\b|labor"),
    ("motion_drive", r"\bservo\b|\bdrive\b|\bvfd\b|inverter|\bmotor\b|antrieb|umrichter"),
    ("plc_cell", r"\bplc\b|control panel|control cabinet|schaltschrank|\bsps\b"),
)
_COMPILED = tuple((cat, re.compile(pat)) for cat, pat in _RULES)

# Vendors whose industrial range is one category. Source: each vendor's own product range.
_VENDOR_CATEGORY = {
    "Mitutoyo": "test_measurement", "Kaeser Kompressoren": "compressor", "Sullair": "compressor",
    "Quincy Compressor": "compressor", "ENGEL": "injection_molding", "ARBURG": "injection_molding",
    "Husky": "injection_molding", "Branson": "ultrasonic_welder", "Herrmann Ultraschall": "ultrasonic_welder",
    "Universal Robots": "robot_cell", "Cognex": "vision_system", "Grundfos": "pump", "Fronius": "welding",
    "Lincoln Electric": "welding", "Miller Electric": "welding", "Haas Automation": "cnc_machine",
    "DMG MORI": "cnc_machine", "Okuma": "cnc_machine", "Yamazaki Mazak": "cnc_machine",
    "Desoutter": "power_tools", "Demag": "material_handling", "Konecranes": "material_handling",
}


def _rule_for(text: str) -> Optional[tuple[str, str]]:
    low = text.lower()
    for cat, rx in _COMPILED:
        m = rx.search(low)
        if m:
            return cat, m.group(0)
    return None


def categorize(category_raw: Optional[str], description: Optional[str],
               manufacturer: Optional[str]) -> tuple[Optional[str], str]:
    """(category key or None, plain-words reason). `manufacturer` is the canonical full name."""
    for what, text in (("category", category_raw), ("description", description)):
        if text:
            hit = _rule_for(text)
            if hit:
                return hit[0], f"{what} {text!r} matches the {hit[0]} rule ({hit[1]!r})"
    if manufacturer and manufacturer in _VENDOR_CATEGORY:
        cat = _VENDOR_CATEGORY[manufacturer]
        return cat, f"{manufacturer} makes {cat} equipment only"
    return None, "no category rule matches the category, description or manufacturer"


# ---- plans --------------------------------------------------------------------------------

@dataclass(frozen=True)
class AssetPlan:
    row: AssetRow
    name: str                               # machine name: description, else the asset id
    line_name: Optional[str]                # None -> the importer's "Unassigned" line
    line_reason: str
    parent_external_id: Optional[str]       # only when the parent is another row of the same file
    manufacturer: Optional[str]             # full vendor name, or None
    model: Optional[str]
    category: str                           # a MACHINE_CATEGORIES key ('other' when unresolved)
    category_reason: str
    clean: bool                             # manufacturer, model and category all resolved
    review_reasons: tuple[str, ...] = ()    # why the row is offered to AI normalisation
    warnings: tuple[str, ...] = ()
    ai_text: str = ""                       # the raw text an AI proposal may use as evidence

    @property
    def needs_ai(self) -> bool:
        return not self.clean and bool(self.ai_text)


def _ai_text(r: AssetRow) -> str:
    parts = [("description", r.description), ("manufacturer", r.manufacturer_raw), ("model", r.model_raw),
             ("category", r.category_raw)]
    return " | ".join(f"{k}: {v}" for k, v in parts if v)


def plan_assets(rows: Iterable[AssetRow]) -> list[AssetPlan]:
    """One plan per row, in input order."""
    rows = list(rows)
    by_id = {r.external_id: r for r in rows}
    order = {r.external_id: i for i, r in enumerate(rows)}

    # Parents inside the file; break cycles at the later row (by file order).
    parent: dict[str, Optional[str]] = {}
    warnings: dict[str, list[str]] = {r.external_id: [] for r in rows}
    for r in rows:
        if r.parent and r.parent not in by_id:
            warnings[r.external_id].append(f"parent {r.parent!r} is not in this file; imported without a parent")
        parent[r.external_id] = r.parent if r.parent in by_id else None
    for r in sorted(rows, key=lambda x: order[x.external_id]):
        seen, cur = {r.external_id}, parent[r.external_id]
        while cur is not None:
            if cur in seen:
                # the cycle closes here; cut the link of the latest row on it
                cycle, x = [cur], parent[cur]
                while x != cur:
                    cycle.append(x)
                    x = parent[x]
                last = max(cycle, key=lambda x: order[x])
                parent[last] = None
                warnings[last].append("parent link removed: it would make a cycle")
                break
            seen.add(cur)
            cur = parent[cur]

    def line_of(ext: str) -> tuple[Optional[str], str]:
        r = by_id[ext]
        if r.location:
            return r.location, "location column"
        cur, hops = parent[ext], 0
        while cur is not None and hops < len(rows):
            if by_id[cur].location:
                return by_id[cur].location, f"location of parent {cur!r}"
            cur, hops = parent[cur], hops + 1
        return None, "no location in the row or its parents"

    plans = []
    for r in rows:
        mfr = canonical_manufacturer(r.manufacturer_raw)
        model = r.model_raw or None
        cat, cat_reason = categorize(r.category_raw, r.description, mfr)
        reasons = []
        if mfr is None:
            reasons.append("manufacturer missing" if not r.manufacturer_raw
                           else f"manufacturer {r.manufacturer_raw!r} is not a known vendor name")
        if model is None:
            reasons.append("model missing")
        if cat is None:
            reasons.append("category not resolved by a rule")
        line, line_reason = line_of(r.external_id)
        name = (r.description or r.external_id)[:MAX_NAME]
        plans.append(AssetPlan(
            row=r, name=name, line_name=line, line_reason=line_reason, parent_external_id=parent[r.external_id],
            manufacturer=mfr, model=model, category=cat or "other", category_reason=cat_reason,
            clean=not reasons, review_reasons=tuple(reasons), warnings=tuple(warnings[r.external_id]),
            ai_text=_ai_text(r)))
    return plans


__all__ = ["AssetPlan", "MACHINE_CATEGORIES", "canonical_manufacturer", "categorize", "plan_assets"]
