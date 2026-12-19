"""Native PLC drivers (brief 280): read the controller directly, no OPC UA server or broker in front of it.

    rockwell    Logix over EtherNet/IP CIP        siemens     S7comm (S7-300/400/1200/1500)
    modbus      Modbus TCP                        mitsubishi  MC protocol 3E

Read-only by construction (tests/sources/plc/test_no_writes.py). Gentle by default: see `PollBudget`.
"""
from collector.sources.plc.base import PlcSource
from collector.sources.plc.budget import PollBudget, Throttle
from collector.sources.plc.errors import PlcBadAddress, PlcError, PlcProtocolError, PlcUnreachable
from collector.sources.plc.mitsubishi import MitsubishiSource
from collector.sources.plc.modbus import ModbusSource
from collector.sources.plc.rockwell import RockwellSource
from collector.sources.plc.siemens import SiemensSource

PLC_ADAPTERS: dict[str, type[PlcSource]] = {
    "rockwell": RockwellSource, "siemens": SiemensSource, "modbus": ModbusSource, "mitsubishi": MitsubishiSource,
}
PLC_KEYS = {"host", "port", "unit_id", "rack", "slot", "network", "station", "max_requests_per_s",
            "max_tags_per_packet", "max_connections", "timeout_s", "poll_seconds"}
_PROTO_KEYS = {"rockwell": {"slot"}, "siemens": {"rack", "slot"}, "modbus": {"unit_id"}, "mitsubishi": {"network", "station"}}


def make_plc_source(kind: str, spec: dict) -> PlcSource:
    """Build a driver from a config table (`kind`, `host`, optional port, budget keys). Raises ValueError on bad input."""
    if kind not in PLC_ADAPTERS:
        raise ValueError(f"unknown PLC kind {kind!r}; choose one of {', '.join(PLC_ADAPTERS)}")
    allowed = {"host", "port", "max_requests_per_s", "max_tags_per_packet", "max_connections", "timeout_s",
               "poll_seconds"} | _PROTO_KEYS[kind]
    extra = sorted(set(spec) - allowed - {"kind", "name", "tags"})
    if extra:
        raise ValueError(f"unknown {kind} keys: {', '.join(extra)}")
    if not spec.get("host"):
        raise ValueError("host is required")
    budget = PollBudget(**{k: spec[k] for k in ("max_requests_per_s", "max_tags_per_packet", "max_connections") if k in spec})
    kw = {k: spec[k] for k in _PROTO_KEYS[kind] if k in spec}
    return PLC_ADAPTERS[kind](str(spec["host"]), port=spec.get("port"), budget=budget,
                              timeout_s=float(spec.get("timeout_s", 3.0)),
                              poll_seconds=float(spec.get("poll_seconds", 1.0)), **kw)


__all__ = ["MitsubishiSource", "ModbusSource", "PLC_ADAPTERS", "PLC_KEYS", "PlcBadAddress", "PlcError", "PlcProtocolError",
           "PlcSource", "PlcUnreachable", "PollBudget", "RockwellSource", "SiemensSource", "Throttle", "make_plc_source"]
