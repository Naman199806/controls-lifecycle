"""Free-text need -> proposed structured requirement for part and sensor selection (brief 79).

The model proposes requirement fields, each with the exact words of the user's text it read them from.
Deterministic post-checks drop any field whose quote is not in the text, whose number is not in its
quote, or whose value does not validate. A fixed keyword reader fills fields the model missed and is
the whole answer when no provider is configured. A person confirms or edits every field; spec fit is
then decided by ``rules.selection``. Nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

import re
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from ai.core.llm import LLMClient, Message
from ai.core.structured import complete_json
from rules.selection import REQUIREMENT_FIELDS, Requirement

FEATURE = "selection_requirement"
MAX_TEXT = 2000
LABEL = "AI suggestion · needs review: check every field before matching"
NOTE = "Each field quotes the words it came from. Edit anything that is wrong; fixed rules then check spec fit."

FIELD_HELP = {
    "sensing": "one of photoelectric, inductive, capacitive, ultrasonic, laser_distance, diffuse, "
               "background_suppression, retroreflective, retroreflective_clear, through_beam, time_of_flight",
    "clear_objects": "true when the target is clear or transparent (PET, glass, film)",
    "sensing_range_mm": "distance from sensor to target, in mm",
    "object_speed_m_s": "conveyor or object speed, in m/s",
    "object_gap_mm": "gap between consecutive objects, in mm",
    "max_response_ms": "required switching response time, in ms (only if stated)",
    "output": "one of pnp, npn, push_pull, io_link, analog_current (4-20 mA), analog_voltage (0-10 V), relay",
    "supply_type": "DC or AC",
    "supply_v": "supply voltage in volts",
    "connector": "one of m8, m12, m8_3, m8_4, m12_4, m12_5, cable",
    "ip_rating": "one of IP65, IP66, IP67, IP68, IP69K",
    "washdown": "true when high-pressure or caustic washdown is mentioned",
    "ambient_min_c": "lowest ambient temperature, °C",
    "ambient_max_c": "highest ambient temperature, °C",
    "mounting": "one of m8_barrel, m12_barrel, m18_barrel, m30_barrel, rectangular_small, rectangular_medium",
}
assert set(FIELD_HELP) == set(REQUIREMENT_FIELDS), "FIELD_HELP must cover every Requirement field"

SYSTEM_PROMPT = (
    "You turn an engineer's description of a sensor or part need into structured requirement fields.\n"
    "Rules:\n"
    "- Only propose a field the text actually states. Never guess or add typical values.\n"
    "- For each field give `quote`: the exact words copied from the text that state it.\n"
    "- Convert units to the field's unit (m -> mm, cm -> mm).\n"
    "- You never say whether any part is compatible, suitable or safe to install; you only fill fields.\n"
    "Fields:\n" + "\n".join(f"- {k}: {v}" for k, v in FIELD_HELP.items())
)


class SelectionTextError(ValueError):
    """The description is empty or too long. Routes validate first and answer 422.

    Integration note: becomes an ``AppError`` with code ``AI_SELECTION_TEXT_INVALID`` once the lead lists
    it in docs/error-codes.md.
    """
    code = "AI_SELECTION_TEXT_INVALID"

    @property
    def message(self) -> str:
        return str(self)


Value = Union[bool, int, float, str]


class _ProposedField(BaseModel):
    name: str
    value: Value
    quote: str


class _Reply(BaseModel):
    fields: list[_ProposedField] = Field(default_factory=list)
    notes: Optional[str] = None


class FieldProposal(BaseModel):
    name: str
    value: Value
    quote: str = Field(description="The words of the user's text this field was read from")
    origin: Literal["ai", "rule"]


class DroppedField(BaseModel):
    name: str
    value: str
    reason: str


class RequirementProposal(BaseModel):
    text: str
    requirement: Requirement
    fields: list[FieldProposal]
    dropped: list[DroppedField]
    ai_status: Literal["used", "failed", "not_configured"]
    model: Optional[str] = None
    label: str = LABEL
    note: str = NOTE


# ---- deterministic checks ------------------------------------------------------------------

def _norm(s: str) -> str:
    return " ".join(s.lower().split())


_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")


def _numbers(s: str) -> list[float]:
    return [float(n.replace(",", ".")) for n in _NUM.findall(s.replace("–", "-"))]


def _number_in_quote(value: float, quote: str) -> bool:
    for n in _numbers(quote):
        for f in (1, 1000, 10, 0.001):
            if abs(n * f - value) < 1e-6 or abs(-n * f - value) < 1e-6:  # "-20 to 60": "-" may be a dash
                return True
    return False


def _coerce(name: str, value: Value) -> Any:
    """Validate one field on its own; returns the cleaned value or raises ValidationError."""
    return getattr(Requirement(**{name: value}), name)


def _accept(fields: list[FieldProposal], text: str, dropped: list[DroppedField]) -> list[FieldProposal]:
    out: list[FieldProposal] = []
    seen: set[str] = set()
    haystack = _norm(text)
    for f in fields:
        raw = str(f.value)
        if f.name not in REQUIREMENT_FIELDS:
            dropped.append(DroppedField(name=f.name, value=raw, reason="not a requirement field"))
            continue
        if f.name in seen:
            dropped.append(DroppedField(name=f.name, value=raw, reason="duplicate field, kept the first"))
            continue
        if not f.quote.strip() or _norm(f.quote) not in haystack:
            dropped.append(DroppedField(name=f.name, value=raw, reason="quote is not in the text"))
            continue
        try:
            value = _coerce(f.name, f.value)
        except ValidationError:
            dropped.append(DroppedField(name=f.name, value=raw, reason="invalid value for this field"))
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool) and not _number_in_quote(value, f.quote):
            dropped.append(DroppedField(name=f.name, value=raw, reason="number is not in the quoted words"))
            continue
        seen.add(f.name)
        out.append(FieldProposal(name=f.name, value=value, quote=f.quote.strip(), origin=f.origin))
    return out


# ---- fixed keyword reader ------------------------------------------------------------------

_I = re.IGNORECASE
_PRINCIPLES = [  # most specific first
    (r"background[\s-]*suppression|\bbgs\b", "background_suppression"),
    (r"through[\s-]*beam|thru[\s-]*beam", "through_beam"),
    (r"retro[\s-]*reflective|reflector", "retroreflective"),
    (r"time[\s-]*of[\s-]*flight|laser\s+distance|\btof\b", "time_of_flight"),
    (r"\bdiffuse\b", "diffuse"),
    (r"\binductive\b|\bprox(?:imity)?\b", "inductive"),
    (r"\bcapacitive\b", "capacitive"),
    (r"\bultrasonic\b", "ultrasonic"),
    (r"\bphoto[\s-]*(?:electric|eye)\b", "photoelectric"),
]
_OUTPUTS = [
    (r"io[\s-]*link", "io_link"), (r"\bpnp\b", "pnp"), (r"\bnpn\b", "npn"), (r"push[\s-]*pull", "push_pull"),
    (r"4\s*(?:-|to|…)\s*20\s*ma", "analog_current"), (r"0\s*(?:-|to)\s*10\s*v\b", "analog_voltage"),
    (r"\brelay\b", "relay"),
]


def read_requirement_rules(text: str) -> list[FieldProposal]:
    """A fixed keyword reader. Every field quotes the matched words; nothing is guessed."""
    out: list[FieldProposal] = []

    def add(name: str, value: Value, quote: str) -> None:
        if all(f.name != name for f in out):
            out.append(FieldProposal(name=name, value=value, quote=quote.strip(), origin="rule"))

    for pat, val in _PRINCIPLES:
        if m := re.search(pat, text, _I):
            add("sensing", val, m.group(0))
            break
    if m := re.search(r"\b(?:clear|transparent|pet|glass)\b(?:[\w\s-]{0,20}?\b(?:bottles?|vials?|jars?|film|objects?|containers?)\b)?",
                      text, _I):
        add("clear_objects", True, m.group(0))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*m/s", text, _I):
        add("object_speed_m_s", float(m.group(1)), m.group(0))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*mm\s+gap|gap\s+(?:of\s+)?(\d+(?:\.\d+)?)\s*mm", text, _I):
        add("object_gap_mm", float(m.group(1) or m.group(2)), m.group(0))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(mm|cm|m)\s+(?:range|distance|away|sensing)"
                      r"|(?:range|distance)\s+(?:of\s+)?(\d+(?:\.\d+)?)\s*(mm|cm|m)\b", text, _I):
        n, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        add("sensing_range_mm", float(n) * {"mm": 1, "cm": 10, "m": 1000}[unit.lower()], m.group(0))
    if m := re.search(r"response(?:\s+time)?\s*(?:of|under|below|<=?|≤)?\s*(\d+(?:\.\d+)?)\s*ms"
                      r"|(\d+(?:\.\d+)?)\s*ms\s+response", text, _I):
        add("max_response_ms", float(m.group(1) or m.group(2)), m.group(0))
    for pat, val in _OUTPUTS:
        if m := re.search(pat, text, _I):
            add("output", val, m.group(0))
            break
    if m := re.search(r"(\d+(?:\.\d+)?)\s*v\s*(dc|ac)\b|(\d+(?:\.\d+)?)\s*v(dc|ac)\b", text, _I):
        volts, kind = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        add("supply_v", float(volts), m.group(0))
        add("supply_type", kind.upper(), m.group(0))
    elif m := re.search(r"(\d+(?:\.\d+)?)\s*v\b(?!\s*(?:-|to))", text, _I):
        add("supply_v", float(m.group(1)), m.group(0))
    if m := re.search(r"\bm(8|12|18|30)\s*(?:barrel|thread|housing|tube)", text, _I):
        add("mounting", f"m{m.group(1)}_barrel", m.group(0))
    if m := re.search(r"\bm(8|12)\b(?!\s*(?:barrel|thread|housing|tube))(?:\s*(\d)[\s-]*pin)?", text, _I):
        add("connector", f"m{m.group(1)}" + (f"_{m.group(2)}" if m.group(2) else ""), m.group(0))
    elif re.search(r"\bcable\b|flying\s+lead", text, _I):
        m = re.search(r"\bcable\b|flying\s+lead", text, _I)
        add("connector", "cable", m.group(0))
    if m := re.search(r"\bip\s*(69k|6[5-8])\b", text, _I):
        add("ip_rating", "IP" + m.group(1).upper(), m.group(0))
    if m := re.search(r"wash[\s-]*down", text, _I):
        add("washdown", True, m.group(0))
    if m := re.search(r"(-?\d+)\s*(?:°\s*c)?\s*(?:to|\.\.)\s*\+?(-?\d+)\s*°\s*c", text, _I):
        add("ambient_min_c", float(m.group(1)), m.group(0))
        add("ambient_max_c", float(m.group(2)), m.group(0))
    accepted = _accept(out, text, [])
    return accepted


# ---- entry point ---------------------------------------------------------------------------

def propose_requirement(llm: Optional[LLMClient], text: str) -> RequirementProposal:
    """Propose requirement fields from free text. Never raises on a provider problem: it falls back."""
    text = (text or "").strip()
    if not text:
        raise SelectionTextError("Describe what the part or sensor must do.")
    if len(text) > MAX_TEXT:
        raise SelectionTextError(f"Keep the description under {MAX_TEXT} characters.")

    dropped: list[DroppedField] = []
    ai_fields: list[FieldProposal] = []
    model: Optional[str] = None
    status: Literal["used", "failed", "not_configured"] = "not_configured"
    if llm is not None:
        try:
            reply, resp = complete_json(llm, [Message("user", f"Describe as requirement fields:\n\n{text}")],
                                        _Reply, system=SYSTEM_PROMPT, max_tokens=1024)
            model = resp.model or None
            status = "used"
            ai_fields = _accept([FieldProposal(name=f.name, value=f.value, quote=f.quote, origin="ai")
                                 for f in reply.fields], text, dropped)
        except Exception:  # noqa: BLE001 - any provider or output problem degrades to the keyword reader
            status = "failed"

    have = {f.name for f in ai_fields}
    fields = ai_fields + [f for f in read_requirement_rules(text) if f.name not in have]

    # Combined checks (e.g. min above max): drop the later field and say why.
    while True:
        try:
            req = Requirement(**{f.name: f.value for f in fields})
            break
        except ValidationError:
            last = next(f for f in reversed(fields) if f.name in ("ambient_min_c", "ambient_max_c"))
            fields = [f for f in fields if f is not last]
            dropped.append(DroppedField(name=last.name, value=str(last.value), reason="conflicts with another field"))

    return RequirementProposal(text=text, requirement=req, fields=fields, dropped=dropped, ai_status=status,
                               model=model)
