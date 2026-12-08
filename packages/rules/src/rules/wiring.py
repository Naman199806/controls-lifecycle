"""Retrofit pack (brief 84): wiring sketch, bill of materials and PLC change note for one new sensor.

Deterministic. A sensor (from the brief 79 spec catalog or typed in) goes to new terminals and then to a
card channel found by ``rules.spare_io``. Wire colours follow the sensor's standard pinout; the PNP/NPN
and supply checks cite IEC 61131-2 plus both datasheets. The sketch renders as SVG here; the API renders
the same data as a printable PDF page.

Everything is a draft for a qualified electrician, checked against the machine's electrical drawings.
The PLC change note is documentation only: nothing here generates a download or writes to a controller.
No LLM calls here, ever.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional
from xml.sax.saxutils import escape

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from parser import normalize_catalog_number

from . import selection
from .loader import DATA_DIR, RuleDataError
from .spare_io import CardOut, ChannelOut, output_fits

POLICY_VERSION = "retrofit-1.0.0"
POLICY_SOURCE = f"Retrofit policy {POLICY_VERSION} (packages/rules/src/rules/wiring.py)"
ACCESSORY_FILE = DATA_DIR / "retrofit_accessories.yml"
HEADER = "Draft for a qualified electrician. Verify against the machine's electrical drawings."

SRC_IEC_61131_2 = "IEC 61131-2 (digital input types: a sinking input pairs with a PNP/current-sourcing sensor)"
SRC_IEC_61131_9 = "IEC 61131-9 (IO-Link: in SIO mode the device switches PNP on C/Q, pin 4)"
SRC_IEC_60947_5_2 = "IEC 60947-5-2 (proximity switches: wire colours BN +, BU 0 V, BK output, WH second output)"
SRC_IEC_61076_2_101 = "IEC 61076-2-101 (M12 A-coded connector pin numbering)"
TERMINAL_PREFIX = "X-NEW"
TERMINAL_NOTE = "Terminal numbers are placeholders: use the next free terminals shown on the machine's drawing."
FUSING_NOTE = ("Take +24 V from a fused or circuit-breaker protected 24 V DC distribution point shown on the "
               "machine's drawings. The fuse terminal in the bill of materials is for when no protected point is "
               "free; size the fuse to the drawing and the sensor's current, not to this sketch.")
ANALOG_PIN_NOTE = "Analog output pin differs between makers: check the sensor datasheet before wiring."

Output = selection.Output
SensorConnector = Literal["m8_3", "m8_4", "m12_4", "m12_5", "cable"]
_TAG = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
_SWITCHING_ORDER = ("pnp", "npn", "push_pull", "io_link", "relay", "analog_current", "analog_voltage")


class RetrofitInputError(ValueError):
    """A request the pack cannot be built for (used channel, unknown sensor, bad tag name). Routes answer 422.

    Integration note: becomes an ``AppError`` with code ``RULES_RETROFIT_INVALID`` once the lead lists it in
    docs/error-codes.md.
    """
    code = "RULES_RETROFIT_INVALID"

    @property
    def message(self) -> str:
        return str(self)


# ---- sensor ---------------------------------------------------------------------------------

class SensorSpec(BaseModel):
    """The sensor to add: from the spec catalog (brief 79) or typed in by the engineer."""
    model_config = ConfigDict(extra="forbid")

    catalog_number: str = Field(min_length=1, max_length=80)
    manufacturer: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=200)
    output: Output
    outputs: tuple[Output, ...] = ()
    supply_v: tuple[float, float] = (10.0, 30.0)
    connector: SensorConnector = "m12_4"
    mounting: Optional[selection.Mounting] = None
    lifecycle_status: str = "Unknown"
    lead_time_days: Optional[int] = Field(default=None, ge=0)
    source: str = Field(default="Typed in by the engineer", max_length=500)
    from_catalog: bool = False

    @field_validator("supply_v", mode="before")
    @classmethod
    def _range(cls, v):
        v = list(v)
        if len(v) != 2 or v[0] > v[1] or v[0] <= 0:
            raise ValueError("supply_v must be [min, max] volts with 0 < min <= max")
        return float(v[0]), float(v[1])


def sensor_from_catalog(catalog_number: str, output: Optional[str] = None,
                        catalog: Optional[selection.SpecCatalog] = None) -> SensorSpec:
    catalog = catalog or selection.default_spec_catalog()
    key = normalize_catalog_number(catalog_number)[0]
    part = next((p for p in catalog.parts if normalize_catalog_number(p.catalog_number)[0] == key), None)
    if part is None:
        raise RetrofitInputError(f"{catalog_number} is not in the sensor spec catalog: type its details in instead.")
    if output is not None and output not in part.outputs:
        raise RetrofitInputError(f"{part.catalog_number} has no {output} output (it has {', '.join(part.outputs)}).")
    chosen = output or next(o for o in _SWITCHING_ORDER if o in part.outputs)
    return SensorSpec(catalog_number=part.catalog_number, manufacturer=part.manufacturer,
                      description=part.description, output=chosen, outputs=part.outputs, supply_v=part.supply_v,
                      connector=part.connector, mounting=part.mounting, lifecycle_status=part.lifecycle_status,
                      lead_time_days=part.lead_time_days, source=part.source, from_catalog=True)


# ---- checks ---------------------------------------------------------------------------------

class Check(BaseModel):
    rule: Literal["signal", "supply", "channel"]
    label: str
    passed: bool
    detail: str
    source: str


_OUT_LABEL = {"pnp": "PNP", "npn": "NPN", "push_pull": "push-pull", "io_link": "IO-Link (SIO, PNP)",
              "relay": "relay contact", "analog_current": "4-20 mA", "analog_voltage": "0-10 V"}


def _lc(label: str) -> str:
    """Lower-case the first letter only, so 'PNP' and 'NPN' keep their case."""
    return label[:1].lower() + label[1:]


def _volts(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*V", text)
    return float(m.group(1)) if m else None


def check_signal(card: CardOut, sensor: SensorSpec) -> list[Check]:
    """PNP/NPN (or analog) fit against the card, and the card voltage against the sensor's supply range."""
    out_label = _OUT_LABEL.get(sensor.output, sensor.output)
    ok = output_fits_card(card, sensor.output)
    src = f"{SRC_IEC_61131_2}; card datasheet {card.source}; sensor datasheet {sensor.source}"
    if sensor.output == "io_link":
        src = f"{SRC_IEC_61131_9}; {src}"
    if card.signal in ("DO", "AO"):
        detail = f"{card.name} is an output card: a sensor needs an input channel."
    elif card.signal == "AI" and sensor.output not in ("analog_current", "analog_voltage"):
        detail = f"A {out_label} switching output needs a digital input, not an analog card."
    elif card.signal == "DI" and sensor.output in ("analog_current", "analog_voltage"):
        detail = f"A {out_label} analog output needs an analog input card."
    elif card.signal == "AI":
        detail = (f"{out_label} fits {_lc(card.wiring_label)}." if ok
                  else f"{out_label} does not fit {_lc(card.wiring_label)}: set or choose a matching channel type.")
    elif ok and card.wiring == "sink_source":
        common = "0 V" if sensor.output in ("pnp", "io_link") else "+24 V"
        detail = f"{out_label} fits a sink/source card: wire this group's common to {common}."
    elif ok:
        detail = f"{out_label} output fits a {_lc(card.wiring_label)}."
    else:
        need = "sinking (PNP)" if sensor.output in ("pnp", "io_link") else "sourcing (NPN)"
        detail = (f"{out_label} output will not switch a {_lc(card.wiring_label)}: "
                  f"use a {need} card or the sensor's other output type.")
    checks = [Check(rule="signal", label="Output type vs card", passed=ok, detail=detail, source=src)]

    v = _volts(card.voltage)
    lo, hi = sensor.supply_v
    v_ok = v is not None and lo <= v <= hi
    checks.append(Check(rule="supply", label="Supply voltage", passed=v_ok,
                        detail=(f"Card circuit {card.voltage}; sensor accepts {lo:g}-{hi:g} V."
                                if v is not None else f"Card voltage {card.voltage!r} not readable."),
                        source=f"card datasheet {card.source}; sensor datasheet {sensor.source}"))
    return checks


def output_fits_card(card: CardOut, output: str) -> bool:
    return output_fits(card.signal, card.wiring, output)


# ---- sketch ---------------------------------------------------------------------------------

class Wire(BaseModel):
    pin: Optional[int] = Field(description="Connector pin; None for a flying-lead cable")
    colour: str
    colour_code: str
    purpose: Literal["Supply +", "Supply 0 V", "Signal", "Not used"]
    terminal: Optional[str] = Field(description="New terminal (placeholder number); None when the core is parked")
    destination: str
    note: str = ""


class WiringSketch(BaseModel):
    header: str = HEADER
    sensor_label: str
    card_label: str
    address: str
    wires: list[Wire]
    power_note: str
    fusing_note: str = FUSING_NOTE
    terminal_note: str = TERMINAL_NOTE
    notes: list[str]
    citations: list[str]


# (pin, colour, code) per connector. M12/M8 4-pin and 5-pin per IEC 61076-2-101 / IEC 60947-5-2.
_PINS: dict[str, list[tuple[Optional[int], str, str]]] = {
    "m12_4": [(1, "brown", "BN"), (2, "white", "WH"), (3, "blue", "BU"), (4, "black", "BK")],
    "m12_5": [(1, "brown", "BN"), (2, "white", "WH"), (3, "blue", "BU"), (4, "black", "BK"), (5, "grey", "GY")],
    "m8_4": [(1, "brown", "BN"), (2, "white", "WH"), (3, "blue", "BU"), (4, "black", "BK")],
    "m8_3": [(1, "brown", "BN"), (3, "blue", "BU"), (4, "black", "BK")],
    "cable": [(None, "brown", "BN"), (None, "blue", "BU"), (None, "black", "BK")],
}


def _wires(card: CardOut, channel: ChannelOut, sensor: SensorSpec, prefix: str) -> list[Wire]:
    analog = sensor.output in ("analog_current", "analog_voltage")
    pins = _PINS[sensor.connector]
    codes = [c for _, _, c in pins]
    signal_code = "WH" if analog and "WH" in codes else "BK"
    dest_signal = f"{card.name} · {channel.address}"
    out: list[Wire] = []
    n = 0
    order = {"BN": 0, "BU": 1, signal_code: 2}
    for pin, colour, code in sorted(pins, key=lambda p: (order.get(p[2], 9), p[0] or 0)):
        if code == "BN":
            n += 1
            out.append(Wire(pin=pin, colour=colour, colour_code=code, purpose="Supply +", terminal=f"{prefix}:{n}",
                            destination="+24 V DC (fused, from the machine's control supply)"))
        elif code == "BU":
            n += 1
            out.append(Wire(pin=pin, colour=colour, colour_code=code, purpose="Supply 0 V", terminal=f"{prefix}:{n}",
                            destination="0 V DC (same supply as the card's common)"))
        elif code == signal_code:
            n += 1
            note = ANALOG_PIN_NOTE if analog else ""
            out.append(Wire(pin=pin, colour=colour, colour_code=code, purpose="Signal", terminal=f"{prefix}:{n}",
                            destination=dest_signal, note=note))
        else:
            out.append(Wire(pin=pin, colour=colour, colour_code=code, purpose="Not used", terminal=None,
                            destination="Not connected", note="Insulate and park the core."))
    return out


# ---- bill of materials ----------------------------------------------------------------------

class Accessory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    catalog_number: str
    manufacturer: str
    description: str
    lifecycle_status: str
    source: str = Field(pattern=r"^https?://")
    cad_template: Optional[str] = None
    cad_size: Optional[str] = None


class AccessoryCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    synthetic: bool
    cables: dict[str, Accessory]
    terminals: dict[Literal["feed_through", "fused"], Accessory]
    brackets: dict[str, Accessory]


def load_accessories(path: Path = ACCESSORY_FILE) -> AccessoryCatalog:
    try:
        return AccessoryCatalog.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise RuleDataError(f"invalid retrofit accessory file {Path(path).name}: {exc}") from exc


@lru_cache(maxsize=1)
def default_accessories() -> AccessoryCatalog:
    return load_accessories()


class BomLine(BaseModel):
    item: Literal["sensor", "cable", "bracket", "terminal_fused", "terminal"]
    catalog_number: str
    manufacturer: str
    description: str
    qty: int
    on_shelf_qty: int
    shelf_locations: list[str]
    lifecycle_status: str
    lifecycle_from: Literal["plant record", "datasheet", "typed"]
    lifecycle_source: str
    lead_time_days: Optional[int] = None
    make_option: Optional[str] = Field(default=None, description="Link to the bracket generator (brief 83)")
    note: str = ""
    source: str


def _key(c: str) -> str:
    return normalize_catalog_number(c)[0]


def _shelf(site: selection.SiteContext, catalog: str) -> tuple[int, list[str]]:
    items = [s for s in site.shelf if s.quantity > 0 and _key(s.catalog_number) == _key(catalog)]
    return sum(s.quantity for s in items), sorted({s.location for s in items if s.location})


def _bom(sensor: SensorSpec, site: selection.SiteContext, acc: AccessoryCatalog) -> list[BomLine]:
    lines: list[BomLine] = []
    qty, locs = _shelf(site, sensor.catalog_number)
    record = next((i for i in site.installed if _key(i.catalog_number) == _key(sensor.catalog_number)
                   and i.lifecycle_status), None)
    if record:
        status, frm, lsrc = record.lifecycle_status, "plant record", record.lifecycle_source_url or "Plant lifecycle record"
    else:
        status, frm, lsrc = sensor.lifecycle_status, ("datasheet" if sensor.from_catalog else "typed"), sensor.source
    lines.append(BomLine(item="sensor", catalog_number=sensor.catalog_number, manufacturer=sensor.manufacturer,
                         description=sensor.description, qty=1, on_shelf_qty=qty, shelf_locations=locs,
                         lifecycle_status=status, lifecycle_from=frm, lifecycle_source=lsrc,
                         lead_time_days=sensor.lead_time_days, source=sensor.source,
                         note="A person confirms the sensor before it is ordered or installed."))

    def add(item, a: Accessory, n: int, make=None, note=""):
        q, ls = _shelf(site, a.catalog_number)
        lines.append(BomLine(item=item, catalog_number=a.catalog_number, manufacturer=a.manufacturer,
                             description=a.description, qty=n, on_shelf_qty=q, shelf_locations=ls,
                             lifecycle_status=a.lifecycle_status, lifecycle_from="datasheet",
                             lifecycle_source=a.source, make_option=make, note=note, source=a.source))

    if sensor.connector in acc.cables:
        add("cable", acc.cables[sensor.connector], 1, note="Length is a default: measure the route.")
    if sensor.mounting and sensor.mounting in acc.brackets:
        b = acc.brackets[sensor.mounting]
        make = None
        if b.cad_template:
            make = f"/cad?template={b.cad_template}" + (f"&size={b.cad_size}" if b.cad_size else "")
        add("bracket", b, 1, make=make, note="Or make one with the bracket generator.")
    add("terminal_fused", acc.terminals["fused"], 1, note="Only when no protected +24 V point is free.")
    add("terminal", acc.terminals["feed_through"], 2, note="0 V and signal.")
    return lines


# ---- PLC change note ------------------------------------------------------------------------

class PlcNote(BaseModel):
    documentation_only: Literal[True] = True
    tag_name: str
    address: str
    text: str


def _tag_name(name: Optional[str], card: CardOut, channel: int) -> str:
    if name is None:
        name = re.sub(r"[^A-Za-z0-9_]", "_", f"New_Sensor_{card.name}_{channel}")
        name = re.sub(r"_+", "_", name).strip("_")[:40]
        if not name or not (name[0].isalpha() or name[0] == "_"):
            name = f"New_Sensor_{channel}"
    name = name.strip()
    if not _TAG.match(name) or "__" in name or name.endswith("_"):
        raise RetrofitInputError("Tag name must start with a letter or _, use letters, digits and single _ only, "
                                 "not end with _, and be at most 40 characters.")
    return name


def _plc_note(card: CardOut, channel: ChannelOut, sensor: SensorSpec, tag: str) -> PlcNote:
    head = ("Documentation only: not a download. Nothing here is sent to a controller.\n"
            "Add by hand in the PLC software after the wiring is checked against the drawings.\n")
    desc = f"{sensor.description or 'Sensor'} {sensor.catalog_number}".strip()
    if sensor.manufacturer:
        desc += f" ({sensor.manufacturer})"
    data_type = "BOOL" if card.signal == "DI" else "INT"
    if card.address_style == "rockwell":
        body = (f"Studio 5000, controller-scoped tag:\n"
                f"  Tag name: {tag}\n  Type: Alias\n  Alias for: {channel.address}\n"
                f"  Description: {desc}\n")
    else:
        tool = ("TIA Portal PLC tag table" if card.vendor == "Siemens"
                else "GX Works device comment" if card.vendor == "Mitsubishi Electric" else "PLC tag table")
        body = (f"{tool}:\n  Name: {tag}\n  Data type: {data_type}\n"
                f"  Address: take from the hardware configuration for {channel.address}\n"
                f"  Comment: {desc}\n")
    return PlcNote(tag_name=tag, address=channel.address, text=head + body)


# ---- the pack -------------------------------------------------------------------------------

class RetrofitPack(BaseModel):
    policy_version: str = POLICY_VERSION
    header: str = HEADER
    card: str
    card_catalog_number: str
    channel: ChannelOut
    sensor: SensorSpec
    checks: list[Check]
    signal_ok: bool = Field(description="Every check passed (output type and supply voltage)")
    sketch: WiringSketch
    bom: list[BomLine]
    plc_note: PlcNote
    warnings: list[str]
    accessories_version: str
    synthetic_data: bool


def build_retrofit_pack(card: CardOut, channel: int, sensor: SensorSpec, *,
                        site: Optional[selection.SiteContext] = None, tag_name: Optional[str] = None,
                        machine_name: str = "", accessories: Optional[AccessoryCatalog] = None,
                        terminal_prefix: str = TERMINAL_PREFIX) -> RetrofitPack:
    """Sketch + BOM + PLC note for ``sensor`` on ``card`` channel ``channel``. A used channel is refused."""
    if not 0 <= channel < card.channels:
        raise RetrofitInputError(f"{card.name} has channels 0-{card.channels - 1}, not {channel}.")
    ch = card.channel_list[channel]
    if ch.status == "used":
        raise RetrofitInputError(f"{ch.address} is already used ({'; '.join(ch.used_by)}): choose a free channel.")
    site = site or selection.SiteContext()
    acc = accessories or default_accessories()
    tag = _tag_name(tag_name, card, channel)

    checks = check_signal(card, sensor)
    warnings: list[str] = []
    if ch.status == "verify":
        warnings.append(f"{ch.address}: verify on site before use. {ch.reason}")
    failed = [c for c in checks if not c.passed]
    for c in failed:
        warnings.append(f"Does not fit: {c.detail}")

    wires = _wires(card, ch, sensor, terminal_prefix)
    notes = [TERMINAL_NOTE]
    if any(w.purpose == "Not used" for w in wires):
        notes.append("Unused cores: insulate and park them at the terminal strip.")
    if sensor.output in ("analog_current", "analog_voltage"):
        notes.append("4-wire sensor assumed: connect the channel return (-) to 0 V as the card's wiring diagram shows.")
    sig = next(c for c in checks if c.rule == "signal")
    if sig.passed and card.wiring == "sink_source":
        notes.append(sig.detail)
    lo, hi = sensor.supply_v
    citations = [SRC_IEC_61131_2, SRC_IEC_60947_5_2]
    if sensor.connector.startswith("m12"):
        citations.append(SRC_IEC_61076_2_101)
    if sensor.output == "io_link":
        citations.append(SRC_IEC_61131_9)
    citations += [f"Card datasheet: {card.source}", f"Sensor datasheet: {sensor.source}", POLICY_SOURCE]
    where = f" on {machine_name}" if machine_name else ""
    sketch = WiringSketch(
        sensor_label=f"{sensor.manufacturer + ' ' if sensor.manufacturer else ''}{sensor.catalog_number}",
        card_label=f"{card.name}{where} ({card.catalog_number}, {card.wiring_label})",
        address=ch.address, wires=wires,
        power_note=f"Sensor supply {lo:g}-{hi:g} V DC; card circuit {card.voltage}.",
        notes=notes, citations=citations)
    return RetrofitPack(
        card=card.name, card_catalog_number=card.catalog_number, channel=ch, sensor=sensor, checks=checks,
        signal_ok=not failed, sketch=sketch, bom=_bom(sensor, site, acc), plc_note=_plc_note(card, ch, sensor, tag),
        warnings=warnings, accessories_version=acc.version, synthetic_data=acc.synthetic)


# ---- SVG ------------------------------------------------------------------------------------

WIRE_HEX = {"BN": "#7a4a21", "BU": "#1f5fbf", "BK": "#1b1d21", "WH": "#9aa0a6", "GY": "#6b7280"}
_INK, _MUTED, _LINE, _DANGER, _OK = "#1b1d21", "#5b6170", "#d5d8de", "#b42318", "#067647"


def _t(x: float, y: float, text: str, size: int = 12, weight: str = "normal", fill: str = _INK,
       anchor: str = "start", mono: bool = False) -> str:
    family = "JetBrains Mono, Consolas, monospace" if mono else "Inter, Arial, sans-serif"
    return (f'<text x="{x:g}" y="{y:g}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}">{escape(text)}</text>')


def render_svg(pack: RetrofitPack) -> str:
    """The sketch as a standalone SVG (no scripts, no external references)."""
    s = pack.sketch
    rows = len(s.wires)
    top = 112
    pitch = 46
    h = top + rows * pitch + 40 + 18 * (len(pack.checks) + 1)
    w = 980
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
             f'role="img" aria-label="Wiring sketch">',
             f'<rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>',
             f'<rect x="16" y="14" width="{w - 32}" height="44" rx="6" fill="#fff4e5" stroke="#f0b860"/>',
             _t(30, 34, pack.header, 14, "bold"),
             _t(30, 51, f"Retrofit pack {pack.policy_version} · {s.terminal_note}", 11, fill=_MUTED),
             _t(40, 92, "Sensor", 12, "bold", _MUTED), _t(430, 92, "New terminals", 12, "bold", _MUTED),
             _t(620, 92, "Goes to", 12, "bold", _MUTED)]
    box_h = rows * pitch
    parts.append(f'<rect x="40" y="{top - 6}" width="230" height="{box_h}" rx="6" fill="#f6f7f9" stroke="{_LINE}"/>')
    parts.append(_t(52, top + 14, s.sensor_label, 12, "bold", mono=True))
    parts.append(_t(52, top + 30, _OUT_LABEL.get(pack.sensor.output, pack.sensor.output) + " · "
                    + pack.sensor.connector.replace("_", " ").upper(), 11, fill=_MUTED))
    for i, wire in enumerate(s.wires):
        y = top + 38 + i * pitch
        colour = WIRE_HEX.get(wire.colour_code, _INK)
        pin = f"pin {wire.pin}" if wire.pin is not None else "core"
        parts.append(f'<circle cx="270" cy="{y}" r="6" fill="{colour}" stroke="{_INK}" stroke-width="1"/>')
        parts.append(_t(196, y + 4, f"{pin} {wire.colour_code}", 11, anchor="end", mono=True))
        if wire.terminal:
            parts.append(f'<line x1="276" y1="{y}" x2="430" y2="{y}" stroke="{colour}" stroke-width="4"/>')
            parts.append(f'<rect x="430" y="{y - 13}" width="120" height="26" rx="4" fill="#ffffff" stroke="{_INK}"/>')
            parts.append(_t(490, y + 4, wire.terminal, 12, "bold", anchor="middle", mono=True))
            parts.append(f'<line x1="550" y1="{y}" x2="620" y2="{y}" stroke="{colour}" stroke-width="4"/>')
            parts.append(_t(628, y - 2, wire.destination, 12, mono=wire.purpose == "Signal"))
            parts.append(_t(628, y + 13, f"{wire.purpose} · {wire.colour}" + (f" · {wire.note}" if wire.note else ""),
                            10, fill=_MUTED))
        else:
            parts.append(f'<line x1="276" y1="{y}" x2="330" y2="{y}" stroke="{colour}" stroke-width="4" '
                         f'stroke-dasharray="6 4"/>')
            parts.append(_t(340, y + 4, f"{wire.purpose}: {wire.note}", 10, fill=_MUTED))
    y = top + box_h + 22
    parts.append(_t(40, y, s.card_label, 11, fill=_MUTED))
    for c in pack.checks:
        y += 18
        mark = "Pass" if c.passed else "Fail"
        parts.append(_t(40, y, f"Rule check · {c.label}: {mark}. {c.detail}", 11, "bold" if not c.passed else "normal",
                        _OK if c.passed else _DANGER))
    y += 18
    parts.append(_t(40, y, s.power_note + " " + "Fuse per the machine's drawings.", 11, fill=_MUTED))
    parts.append("</svg>")
    return "".join(parts)


__all__ = [
    "ACCESSORY_FILE", "FUSING_NOTE", "HEADER", "POLICY_VERSION", "TERMINAL_NOTE", "Accessory", "AccessoryCatalog",
    "BomLine", "Check", "PlcNote", "RetrofitInputError", "RetrofitPack", "SensorSpec", "Wire", "WiringSketch",
    "build_retrofit_pack", "check_signal", "default_accessories", "load_accessories", "render_svg",
    "sensor_from_catalog",
]
