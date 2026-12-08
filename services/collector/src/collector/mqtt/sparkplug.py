"""Sparkplug B payload schema and decoding (read side only).

The message types mirror `sparkplug_b.proto` from the Eclipse Sparkplug specification 3.0
(package org.eclipse.tahu.protobuf, field numbers unchanged). The schema is built in code from a
FileDescriptorProto so no generated `_pb2` file or `protoc` step is needed. Only the parts a
subscriber needs are declared (Payload, Metric, MetaData, PropertySet); DataSet and Template values
are skipped by protobuf as unknown fields and treated as "not a number".

Topic namespace (spec 4.1): spBv1.0/<group_id>/<message_type>/<edge_node_id>[/<device_id>]
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError

from collector.mqtt.errors import MqttPayloadError

NAMESPACE = "spBv1.0"
MESSAGE_TYPES = frozenset({"NBIRTH", "NDEATH", "DBIRTH", "DDEATH", "NDATA", "DDATA", "NCMD", "DCMD", "STATE"})
COMMAND_TYPES = frozenset({"NCMD", "DCMD"})   # host -> edge writes. This collector never sends them.
MAX_PAYLOAD_BYTES = 1_000_000
MAX_METRICS = 10_000

# Sparkplug B data types (spec 6.4.16)
INT8, INT16, INT32, INT64 = 1, 2, 3, 4
UINT8, UINT16, UINT32, UINT64 = 5, 6, 7, 8
FLOAT, DOUBLE, BOOLEAN, STRING, DATETIME, TEXT = 9, 10, 11, 12, 13, 14

_F = descriptor_pb2.FieldDescriptorProto
_OPT, _REP = _F.LABEL_OPTIONAL, _F.LABEL_REPEATED


def _field(msg, name: str, number: int, ftype: int, label: int = _OPT, type_name: str | None = None,
           oneof: int | None = None) -> None:
    f = msg.field.add(name=name, number=number, type=ftype, label=label)
    if type_name:
        f.type_name = type_name
    if oneof is not None:
        f.oneof_index = oneof


def _build_payload_class():
    fd = descriptor_pb2.FileDescriptorProto(name="collector_sparkplug_b.proto",
                                            package="org.eclipse.tahu.protobuf", syntax="proto2")
    payload = fd.message_type.add(name="Payload")
    pfx = ".org.eclipse.tahu.protobuf.Payload."

    meta = payload.nested_type.add(name="MetaData")
    for name, num, t in (("is_multi_part", 1, _F.TYPE_BOOL), ("content_type", 2, _F.TYPE_STRING),
                         ("size", 3, _F.TYPE_UINT64), ("seq", 4, _F.TYPE_UINT64),
                         ("file_name", 5, _F.TYPE_STRING), ("file_type", 6, _F.TYPE_STRING),
                         ("md5", 7, _F.TYPE_STRING), ("description", 8, _F.TYPE_STRING)):
        _field(meta, name, num, t)

    pv = payload.nested_type.add(name="PropertyValue")
    _field(pv, "type", 1, _F.TYPE_UINT32)
    _field(pv, "is_null", 2, _F.TYPE_BOOL)
    pv.oneof_decl.add(name="value")
    for name, num, t in (("int_value", 3, _F.TYPE_UINT32), ("long_value", 4, _F.TYPE_UINT64),
                         ("float_value", 5, _F.TYPE_FLOAT), ("double_value", 6, _F.TYPE_DOUBLE),
                         ("boolean_value", 7, _F.TYPE_BOOL), ("string_value", 8, _F.TYPE_STRING)):
        _field(pv, name, num, t, oneof=0)

    ps = payload.nested_type.add(name="PropertySet")
    _field(ps, "keys", 1, _F.TYPE_STRING, _REP)
    _field(ps, "values", 2, _F.TYPE_MESSAGE, _REP, pfx + "PropertyValue")

    metric = payload.nested_type.add(name="Metric")
    for name, num, t in (("name", 1, _F.TYPE_STRING), ("alias", 2, _F.TYPE_UINT64),
                         ("timestamp", 3, _F.TYPE_UINT64), ("datatype", 4, _F.TYPE_UINT32),
                         ("is_historical", 5, _F.TYPE_BOOL), ("is_transient", 6, _F.TYPE_BOOL),
                         ("is_null", 7, _F.TYPE_BOOL)):
        _field(metric, name, num, t)
    _field(metric, "metadata", 8, _F.TYPE_MESSAGE, type_name=pfx + "MetaData")
    _field(metric, "properties", 9, _F.TYPE_MESSAGE, type_name=pfx + "PropertySet")
    metric.oneof_decl.add(name="value")
    for name, num, t in (("int_value", 10, _F.TYPE_UINT32), ("long_value", 11, _F.TYPE_UINT64),
                         ("float_value", 12, _F.TYPE_FLOAT), ("double_value", 13, _F.TYPE_DOUBLE),
                         ("boolean_value", 14, _F.TYPE_BOOL), ("string_value", 15, _F.TYPE_STRING),
                         ("bytes_value", 16, _F.TYPE_BYTES)):
        _field(metric, name, num, t, oneof=0)

    for name, num, t in (("timestamp", 1, _F.TYPE_UINT64), ("seq", 3, _F.TYPE_UINT64),
                         ("uuid", 4, _F.TYPE_STRING), ("body", 5, _F.TYPE_BYTES)):
        _field(payload, name, num, t)
    _field(payload, "metrics", 2, _F.TYPE_MESSAGE, _REP, pfx + "Metric")

    pool = descriptor_pool.DescriptorPool()
    pool.Add(fd)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("org.eclipse.tahu.protobuf.Payload"))


Payload = _build_payload_class()   # protobuf message class; tests use it to build synthetic payloads


@dataclass(frozen=True)
class Topic:
    group_id: str
    message_type: str
    edge_node_id: str
    device_id: Optional[str]

    @property
    def node_key(self) -> tuple[str, str]:
        return (self.group_id, self.edge_node_id)


def parse_topic(topic: str) -> Optional[Topic]:
    """A Sparkplug B topic, or None for anything else (including STATE and malformed topics)."""
    parts = topic.split("/")
    if len(parts) not in (4, 5) or parts[0] != NAMESPACE:
        return None
    _, group, mtype, node, *rest = parts
    if mtype not in MESSAGE_TYPES or mtype == "STATE" or not group or not node:
        return None
    device = rest[0] if rest else None
    if mtype.startswith("D") != (device is not None) or device == "":
        return None
    return Topic(group, mtype, node, device)


@dataclass(frozen=True)
class Metric:
    name: Optional[str]
    alias: Optional[int]
    timestamp: Optional[datetime]
    datatype: Optional[int]
    value: Any            # float | int | bool | str | None
    is_null: bool
    is_historical: bool


@dataclass(frozen=True)
class DecodedPayload:
    timestamp: Optional[datetime]
    seq: Optional[int]
    metrics: list[Metric]


def _ts(ms: int) -> Optional[datetime]:
    if not ms:
        return None
    try:
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _signed(v: int, bits: int) -> int:
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def _metric_value(m: Any) -> Any:
    which = m.WhichOneof("value")
    if which is None:
        return None
    v = getattr(m, which)
    dt = m.datatype
    if which == "int_value":     # spec 3.0: signed types are carried as two's complement in uint32
        return _signed(v, {INT8: 8, INT16: 16, INT32: 32}[dt]) if dt in (INT8, INT16, INT32) else v
    if which == "long_value":
        return _signed(v, 64) if dt == INT64 else v
    if which == "float_value":   # round-trip through float32 so 21.5 stays 21.5
        return struct.unpack("<f", struct.pack("<f", v))[0]
    if which == "bytes_value":
        return None
    return v


def decode(data: bytes) -> DecodedPayload:
    """Decode an NBIRTH / DBIRTH / NDATA / DDATA / NDEATH / DDEATH payload."""
    if len(data) > MAX_PAYLOAD_BYTES:
        raise MqttPayloadError(f"Sparkplug payload too large ({len(data)} bytes)", details={"bytes": len(data)})
    msg = Payload()
    try:
        msg.ParseFromString(data)
    except DecodeError as e:
        raise MqttPayloadError("Sparkplug payload is not valid protobuf", details={"bytes": len(data)}) from e
    if len(msg.metrics) > MAX_METRICS:
        raise MqttPayloadError(f"Sparkplug payload has too many metrics ({len(msg.metrics)})")
    metrics = [Metric(name=m.name if m.HasField("name") else None,
                      alias=m.alias if m.HasField("alias") else None,
                      timestamp=_ts(m.timestamp), datatype=m.datatype if m.HasField("datatype") else None,
                      value=None if m.is_null else _metric_value(m), is_null=m.is_null,
                      is_historical=m.is_historical)
               for m in msg.metrics]
    return DecodedPayload(timestamp=_ts(msg.timestamp), seq=msg.seq if msg.HasField("seq") else None,
                          metrics=metrics)


def as_number(value: Any) -> Optional[float]:
    """A finite float for a sample, or None (strings, bytes, NaN and infinities are not samples)."""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    return None


__all__ = ["COMMAND_TYPES", "DecodedPayload", "MESSAGE_TYPES", "Metric", "NAMESPACE", "Payload", "Topic",
           "as_number", "decode", "parse_topic"]
