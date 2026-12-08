"""Spare PLC I/O finder (brief 84): which channel on which card is free for a new sensor.

Deterministic. Cards come from the imported hardware tree (L5X, AML, GX Works), channel counts and
wiring type from ``data/io_modules.yml``, and use from the program: logic references and alias tags
(L5X only, via ``parser.analyze_logic``). A channel is "free" only when tag data exists for the card
and nothing references it; whole-word access, an inhibited card or missing tag data make every
unreferenced channel "verify on site". Nothing is ever guessed free.

Read-only: this reads exports. It never connects to or writes to a controller. No LLM calls here.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from parser import Device, normalize_catalog_number

from .loader import DATA_DIR, RuleDataError

if TYPE_CHECKING:  # pragma: no cover
    from parser.formats.rockwell_logic import LogicMap

POLICY_VERSION = "spare-io-1.0.0"
POLICY_SOURCE = f"Spare I/O policy {POLICY_VERSION} (packages/rules/src/rules/spare_io.py)"
MODULE_FILE = DATA_DIR / "io_modules.yml"  # .yml: the rules loader globs *.yaml as rule files
NOTE = ("Free means no tag, alias or logic reference in the imported program. Check the terminal for an "
        "existing wire before use. Anything else is marked verify on site, never guessed free.")

Signal = Literal["DI", "DO", "AI", "AO"]
Wiring = Literal["sinking", "sourcing", "sink_source", "current", "voltage", "current_voltage"]
Status = Literal["free", "used", "verify"]

WIRING_LABELS = {
    "sinking": "Sinking input (pair with PNP sensors)",
    "sourcing": "Sourcing input (pair with NPN sensors)",
    "sink_source": "Sink/source input (common decides: 0 V for PNP, +24 V for NPN)",
    "current": "Analog current",
    "voltage": "Analog voltage",
    "current_voltage": "Analog current or voltage",
}
_OUTPUT_LABELS = {"sinking": "Sinking output (switches to 0 V)", "sourcing": "Sourcing output (switches +24 V)"}

REASON_NO_TAGS = ("No tag or alias data for this controller (only L5X exports carry it): check the drawings "
                  "and the card's LEDs on site.")
REASON_INHIBITED = "Card is inhibited in the program: check whether it is installed and wired before use."
REASON_WORD = "The program reads or writes the whole {direction} word of this card, so any channel may be in use."


# ---- module data ---------------------------------------------------------------------------

class ModuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    catalog_number: str = Field(min_length=1)
    vendor: str = Field(min_length=3)
    description: str
    signal: Signal
    channels: int = Field(ge=1, le=256)
    voltage: str
    supply_v: tuple[float, float]
    wiring: Wiring
    address: Literal["rockwell", "plain"]
    source: str = Field(pattern=r"^https?://")

    @field_validator("supply_v", mode="before")
    @classmethod
    def _range(cls, v):
        v = list(v)
        if len(v) != 2 or v[0] > v[1]:
            raise ValueError(f"supply_v must be [min, max], got {v!r}")
        return float(v[0]), float(v[1])

    @model_validator(mode="after")
    def _wiring_fits_signal(self):
        digital = self.wiring in ("sinking", "sourcing", "sink_source")
        if digital != (self.signal in ("DI", "DO")):
            raise ValueError(f"{self.catalog_number}: wiring {self.wiring!r} does not fit signal {self.signal}")
        return self

    @property
    def wiring_label(self) -> str:
        if self.signal == "DO":
            return _OUTPUT_LABELS.get(self.wiring, self.wiring)
        return WIRING_LABELS[self.wiring]


class ModuleCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    synthetic: bool
    modules: tuple[ModuleSpec, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self):
        seen: set[str] = set()
        for m in self.modules:
            key = _key(m.catalog_number)
            if key in seen:
                raise ValueError(f"duplicate catalog number {m.catalog_number!r}")
            seen.add(key)
        return self

    def find(self, catalog_number: str) -> Optional[ModuleSpec]:
        key = _key(catalog_number)
        return next((m for m in self.modules if _key(m.catalog_number) == key), None)


def _key(catalog: str) -> str:
    return normalize_catalog_number(catalog or "")[0]


def load_module_catalog(path: Path = MODULE_FILE) -> ModuleCatalog:
    try:
        return ModuleCatalog.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise RuleDataError(f"invalid I/O module file {Path(path).name}: {exc}") from exc


@lru_cache(maxsize=1)
def default_module_catalog() -> ModuleCatalog:
    return load_module_catalog()


# ---- inputs --------------------------------------------------------------------------------

class Card(BaseModel):
    """A module from the imported hardware tree."""
    name: str
    catalog_number: str
    parent: Optional[str] = None
    slot: Optional[int] = None
    vendor: str = ""
    inhibited: bool = False


class ChannelUse(BaseModel):
    card: str
    direction: Literal["I", "O"]
    channel: int
    by: str = Field(description="What uses it: a logic location or an alias tag")


class WordAccess(BaseModel):
    card: str
    direction: Literal["I", "O"]
    by: str


class IoUsage(BaseModel):
    """What the program uses. ``has_tag_data`` is False when the export carries no tags (AML, GX Works)."""
    has_tag_data: bool
    source: str
    uses: list[ChannelUse] = Field(default_factory=list)
    word_access: list[WordAccess] = Field(default_factory=list)


def cards_from_devices(devices: Iterable[Device]) -> list[Card]:
    """Every module that is not the controller itself."""
    return [Card(name=d.name, catalog_number=d.raw_catalog_number or d.catalog_number, parent=d.parent,
                 slot=d.slot, vendor=d.vendor or "", inhibited=bool(d.inhibited))
            for d in devices if not d.is_controller]


_CHANNEL_PATTERNS = (
    re.compile(r"^\.Data\[(\d+)\]\.(\d+)$"),       # word.bit
    re.compile(r"^\.Data\.(\d+)$"),                # bit of the data word
    re.compile(r"^\.Pt(\d+)(?:Data|\.Data)$"),     # point-style members
    re.compile(r"^\.Ch(\d+)(?:Data|\.Data)$"),     # analog channel members
)
_WORD = re.compile(r"^(?:\.Data(?:\[\d+\])?)?$")
_ADDR = re.compile(r"^([A-Za-z_]\w*)(?::(\d+))?:([IOC])((?:\.\w+|\[\d+\])*)$")


def channel_of(member: str) -> Optional[int]:
    """Channel number from a member path like '.Data.5', '.Data[1].3', '.Pt05.Data' or '.Ch2Data'."""
    m = _CHANNEL_PATTERNS[0].match(member)
    if m:
        return int(m.group(1)) * 32 + int(m.group(2))
    for pat in _CHANNEL_PATTERNS[1:]:
        m = pat.match(member)
        if m:
            return int(m.group(1))
    return None


def _module_for(name: str, slot: Optional[str], devices: list[Device]) -> Optional[str]:
    key = name.casefold()
    if slot is not None:
        return next((d.name for d in devices if (d.parent or "").casefold() == key and d.slot == int(slot)), None)
    return next((d.name for d in devices if not d.is_controller and d.name.casefold() == key), None)


def _record(addr: str, card: Optional[str], by: str, uses: list[ChannelUse], words: list[WordAccess]) -> None:
    m = _ADDR.match(addr.strip())
    if not m or card is None or m.group(3) == "C":
        return
    direction, member = m.group(3), m.group(4)
    ch = channel_of(member)
    if ch is not None:
        uses.append(ChannelUse(card=card, direction=direction, channel=ch, by=by))
    elif _WORD.match(member):
        words.append(WordAccess(card=card, direction=direction, by=by))
    # Other members (.Fault, .Ready, ...) are status or device data, not a channel.


def usage_from_logic(lm: "LogicMap") -> IoUsage:
    """Channel use from an L5X logic map: every logic reference plus every alias tag that points at a card."""
    uses: list[ChannelUse] = []
    words: list[WordAccess] = []
    for r in lm.references:
        where = f"{r.program}/{r.routine} {r.kind} {r.number}"
        by = f"{where} (via {r.via_alias})" if r.via_alias else where
        _record(r.resolved, r.module, by, uses, words)
    for t in lm.tags:
        if t.tag_type != "Alias" or not t.alias_for:
            continue
        m = _ADDR.match(t.alias_for.strip())
        if m:
            _record(t.alias_for, _module_for(m.group(1), m.group(2), lm.devices), f"Alias {t.name}", uses, words)
    return IoUsage(has_tag_data=True, source=f"L5X program {lm.controller_name}", uses=uses, word_access=words)


# ---- results -------------------------------------------------------------------------------

class ChannelOut(BaseModel):
    channel: int
    address: str
    status: Status
    used_by: list[str] = Field(default_factory=list)
    reason: str


class CardOut(BaseModel):
    name: str
    catalog_number: str
    vendor: str
    description: str
    parent: Optional[str]
    slot: Optional[int]
    signal: Signal
    channels: int
    voltage: str
    supply_v: tuple[float, float]
    wiring: Wiring
    wiring_label: str
    address_style: Literal["rockwell", "plain"]
    evidence: Literal["tags", "none"] = Field(description="tags: channel use read from the program; none: no tag data")
    used: int
    free: int
    verify: int
    channel_list: list[ChannelOut]
    source: str = Field(description="Card datasheet (channel count and wiring type)")


class UnknownModule(BaseModel):
    name: str
    catalog_number: str
    reason: str = "Not in the I/O module list (not an I/O card, or not on file yet): channels not listed."


class ChannelRef(BaseModel):
    card: str
    channel: int
    address: str
    status: Status


class SpareIoCounts(BaseModel):
    cards: int
    free: int
    used: int
    verify: int


class SpareIoReport(BaseModel):
    policy_version: str
    data_version: str
    synthetic_data: bool
    source: str = Field(description="Where channel use was read from")
    cards: list[CardOut]
    unknown_modules: list[UnknownModule]
    suggested: Optional[ChannelRef] = Field(description="First free channel that fits the request")
    first_verify: Optional[ChannelRef] = Field(description="First verify-on-site channel that fits, when none is free")
    counts: SpareIoCounts
    note: str = NOTE


def address_for(card: Card, spec: ModuleSpec, channel: int) -> str:
    """The tag address a person would alias (Rockwell) or a plain card + channel label."""
    if spec.address == "rockwell":
        direction = "I" if spec.signal in ("DI", "AI") else "O"
        base = f"{card.parent}:{card.slot}" if card.parent and card.slot is not None else card.name
        member = f"Ch{channel}Data" if spec.signal in ("AI", "AO") else f"Data.{channel}"
        return f"{base}:{direction}.{member}"
    return f"{card.name} channel {channel}"


def output_fits(signal: Signal, wiring: Wiring, output: Optional[str]) -> bool:
    """Whether a sensor output type can drive a card channel (IEC 61131-2). ``rules.wiring`` cites the rule."""
    if output is None:
        return signal in ("DI", "AI")
    if output in ("analog_current", "analog_voltage"):
        if signal != "AI":
            return False
        need = "current" if output == "analog_current" else "voltage"
        return wiring in (need, "current_voltage")
    if signal != "DI":
        return False
    if output in ("pnp", "io_link"):          # IO-Link sensors switch PNP on C/Q in SIO mode
        return wiring in ("sinking", "sink_source")
    if output == "npn":
        return wiring in ("sourcing", "sink_source")
    return output in ("push_pull", "relay")


def _sort_key(c: Card):
    return (c.parent or "", c.slot if c.slot is not None else 10**6, c.name)


def find_spare_io(cards: Iterable[Card], usage: Optional[IoUsage], catalog: Optional[ModuleCatalog] = None, *,
                  want: Optional[Signal] = None, sensor_output: Optional[str] = None) -> SpareIoReport:
    """Every channel of every known card with free / used / verify, plus the first free one that fits."""
    catalog = catalog or default_module_catalog()
    has_tags = usage is not None and usage.has_tag_data
    by_card: dict[tuple[str, str], dict[int, list[str]]] = {}
    words: dict[tuple[str, str], list[str]] = {}
    if usage is not None:
        for u in usage.uses:
            by_card.setdefault((u.card.casefold(), u.direction), {}).setdefault(u.channel, []).append(u.by)
        for w in usage.word_access:
            words.setdefault((w.card.casefold(), w.direction), []).append(w.by)

    out: list[CardOut] = []
    unknown: list[UnknownModule] = []
    suggested = first_verify = None
    for card in sorted(cards, key=_sort_key):
        spec = catalog.find(card.catalog_number)
        if spec is None:
            unknown.append(UnknownModule(name=card.name, catalog_number=card.catalog_number))
            continue
        direction = "I" if spec.signal in ("DI", "AI") else "O"
        used_map = by_card.get((card.name.casefold(), direction), {})
        word_by = words.get((card.name.casefold(), direction), [])
        channels: list[ChannelOut] = []
        for ch in range(spec.channels):
            addr = address_for(card, spec, ch)
            users = list(dict.fromkeys(used_map.get(ch, [])))
            if users:
                status, reason = "used", "Referenced in the program."
            elif not has_tags:
                status, reason = "verify", REASON_NO_TAGS
            elif card.inhibited:
                status, reason = "verify", REASON_INHIBITED
            elif word_by:
                status = "verify"
                reason = (REASON_WORD.format(direction="input" if direction == "I" else "output")
                          + f" ({', '.join(dict.fromkeys(word_by))})")
            else:
                status, reason = "free", "No tag, alias or logic reference in the imported program."
            channels.append(ChannelOut(channel=ch, address=addr, status=status, used_by=users, reason=reason))
        if want is None and sensor_output is None:
            fits = spec.signal in ("DI", "AI")            # a new sensor is an input
        else:
            fits = ((want is None or spec.signal == want)
                    and (sensor_output is None or output_fits(spec.signal, spec.wiring, sensor_output)))
        for c in channels:
            if fits and suggested is None and c.status == "free":
                suggested = ChannelRef(card=card.name, channel=c.channel, address=c.address, status="free")
            if fits and first_verify is None and c.status == "verify":
                first_verify = ChannelRef(card=card.name, channel=c.channel, address=c.address, status="verify")
        out.append(CardOut(
            name=card.name, catalog_number=card.catalog_number, vendor=card.vendor or spec.vendor,
            description=spec.description, parent=card.parent, slot=card.slot, signal=spec.signal,
            channels=spec.channels, voltage=spec.voltage, supply_v=spec.supply_v, wiring=spec.wiring,
            wiring_label=spec.wiring_label, address_style=spec.address, evidence="tags" if has_tags else "none",
            used=sum(c.status == "used" for c in channels), free=sum(c.status == "free" for c in channels),
            verify=sum(c.status == "verify" for c in channels), channel_list=channels, source=spec.source))

    return SpareIoReport(
        policy_version=POLICY_VERSION, data_version=catalog.version, synthetic_data=catalog.synthetic,
        source=usage.source if usage is not None else "No program with tag data on file",
        cards=out, unknown_modules=unknown, suggested=suggested,
        first_verify=first_verify if suggested is None else None,
        counts=SpareIoCounts(cards=len(out), free=sum(c.free for c in out), used=sum(c.used for c in out),
                      verify=sum(c.verify for c in out)))


__all__ = [
    "MODULE_FILE", "NOTE", "POLICY_SOURCE", "POLICY_VERSION", "WIRING_LABELS", "Card", "CardOut", "ChannelOut",
    "ChannelRef", "ChannelUse", "SpareIoCounts", "IoUsage", "ModuleCatalog", "ModuleSpec", "SpareIoReport",
    "UnknownModule", "WordAccess", "address_for", "cards_from_devices", "channel_of", "default_module_catalog",
    "find_spare_io", "load_module_catalog", "output_fits", "usage_from_logic",
]
