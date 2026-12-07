"""Read-only lookup tools for the maintenance copilot.

Pure functions over an in-memory `PlantContext`. Everything returned is JSON-serializable.
Nothing here decides compatibility: spare matches come from `parser.match_installed_base`
(deterministic rules); these tools only report them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from parser import Device, Match, StoreroomItem, normalize_catalog_number

from ai.core.llm import ToolSpec


@dataclass
class PlantContext:
    devices: list[Device] = field(default_factory=list)
    items: list[StoreroomItem] = field(default_factory=list)
    matches: list[Match] = field(default_factory=list)
    # Plain dicts, e.g. {"device": "Slot3_DI", "routine": "MainRoutine", "rung": 12, "text": "..."}
    logic_refs: list[dict[str, Any]] = field(default_factory=list)

    def find_device(self, name: str) -> Optional[Device]:
        key = name.strip().lower()
        for d in self.devices:
            if d.name.lower() == key:
                return d
        return None

    def match_for(self, name: str) -> Optional[Match]:
        key = name.strip().lower()
        for m in self.matches:
            if m.device_name.lower() == key:
                return m
        return None


def _device_summary(d: Device) -> dict[str, Any]:
    return {"name": d.name, "catalog_number": d.catalog_number, "series": d.series,
            "vendor": d.vendor, "slot": d.slot, "parent": d.parent,
            "is_controller": d.is_controller}


def _spare_info(m: Optional[Match]) -> dict[str, Any]:
    if m is None:
        return {"status": "unknown", "note": "not in the data: no match computed for this device"}
    if m.match_type == "exact":
        return {"status": "exact", "qty_available": m.qty_available, "bins": m.bins}
    if m.match_type == "series_mismatch":
        return {"status": "series_mismatch", "valid_spare": False,
                "note": "not a valid spare: stock exists only in a different series",
                "installed_series": m.series, "stock_series": m.mismatch_series,
                "stock_qty": m.mismatch_qty, "bins": m.mismatch_bins}
    return {"status": "no_spare"}


def list_devices(ctx: PlantContext, filter: str = "") -> dict[str, Any]:
    f = (filter or "").strip().lower()
    out = [_device_summary(d) for d in ctx.devices
           if not f or f in " ".join(str(x or "") for x in
                                     (d.name, d.catalog_number, d.vendor, d.parent)).lower()]
    return {"count": len(out), "devices": out}


def get_device(ctx: PlantContext, name: str) -> dict[str, Any]:
    d = ctx.find_device(name)
    if d is None:
        return {"found": False, "note": f"not in the data: no device named {name!r}"}
    return {"found": True, "device": d.to_dict(), "spare": _spare_info(ctx.match_for(d.name)),
            "logic_references": [r for r in ctx.logic_refs
                                 if str(r.get("device", "")).lower() == d.name.lower()]}


def spares_for(ctx: PlantContext, device_name: str) -> dict[str, Any]:
    d = ctx.find_device(device_name)
    if d is None:
        return {"found": False, "note": f"not in the data: no device named {device_name!r}"}
    return {"found": True, "device": d.name, "catalog_number": d.catalog_number,
            "series": d.series, **_spare_info(ctx.match_for(d.name))}


def find_by_catalog(ctx: PlantContext, catalog_number: str) -> dict[str, Any]:
    base = normalize_catalog_number(catalog_number)
    base_key = base[0] if isinstance(base, tuple) else base
    devs = [d for d in ctx.devices if d.catalog_number == base_key]
    items = [i for i in ctx.items if i.catalog_number == base_key]
    return {"catalog_number": base_key,
            "installed": [_device_summary(d) for d in devs],
            "stock": [{"series": i.series, "qty_on_hand": i.qty_on_hand,
                       "bin_location": i.bin_location, "description": i.description}
                      for i in items]}


def devices_without_spares(ctx: PlantContext) -> dict[str, Any]:
    out = [{"name": m.device_name, "catalog_number": m.catalog_number, "series": m.series,
            "status": m.match_type} for m in ctx.matches if m.match_type != "exact"]
    return {"count": len(out), "devices": out}


def _spec(name: str, desc: str, props: dict[str, Any], required: list[str]) -> ToolSpec:
    return ToolSpec(name, desc, {"type": "object", "properties": props, "required": required,
                                 "additionalProperties": False})


_S = {"type": "string"}
TOOL_SPECS: list[ToolSpec] = [
    _spec("list_devices", "List installed devices, optionally filtered by a substring of name, "
          "catalog number, vendor or parent.", {"filter": _S}, []),
    _spec("get_device", "Full record for one device by name, with spare status and logic references.",
          {"name": _S}, ["name"]),
    _spec("spares_for", "Spare stock for one device. Series mismatches are reported as not a valid spare.",
          {"device_name": _S}, ["device_name"]),
    _spec("find_by_catalog", "Installed devices and stock rows for a catalog number.",
          {"catalog_number": _S}, ["catalog_number"]),
    _spec("devices_without_spares", "Devices with no exact-match spare in stock.", {}, []),
]

_FUNCS: dict[str, Callable[..., dict[str, Any]]] = {
    "list_devices": list_devices, "get_device": get_device, "spares_for": spares_for,
    "find_by_catalog": find_by_catalog, "devices_without_spares": devices_without_spares,
}


def execute_tool(ctx: PlantContext, name: str, args: Any) -> dict[str, Any]:
    """Run a tool by name. Raises KeyError for unknown tools, ValueError for bad input."""
    fn = _FUNCS[name]
    spec = next(s for s in TOOL_SPECS if s.name == name)
    if not isinstance(args, dict):
        raise ValueError("tool input must be an object")
    props = spec.input_schema["properties"]
    extra = set(args) - set(props)
    if extra:
        raise ValueError(f"unexpected argument(s): {sorted(extra)}")
    for req in spec.input_schema["required"]:
        if req not in args:
            raise ValueError(f"missing required argument: {req}")
    for k, v in args.items():
        if not isinstance(v, str):
            raise ValueError(f"argument {k} must be a string")
    return fn(ctx, **args)
