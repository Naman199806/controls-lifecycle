"""Live plant sources for brief 113: one read-only interface (connect, browse, read, subscribe) over

    opcua      OPC UA (read-only session; browse + data-change subscription)
    mqtt       MQTT, plain JSON topics and Sparkplug B (subscribe-only client)
    sql        read-only SQL (allow-listed SELECTs)
    pi         AVEVA / OSIsoft PI Web API (GET only)
    canary     Canary historian read API v2 (GET only)
    mes_rest   MES export over REST (Ignition, FactoryTalk, generic; GET only)
    mes_sql    MES export as a SQL view (allow-listed SELECT)

Nothing here can write to a PLC, broker, historian, database or MES (tests/sources/test_no_writes.py).
"""
from collector.sources.base import READ_ONLY_API, Node, Source, Value
from collector.sources.historian import CanarySource, PiWebApiSource
from collector.sources.http import ReadOnlyHttp, ReadOnlyViolation, SourceUnavailable
from collector.sources.mes import MesRestSource, MesSqlSource
from collector.sources.mqtt import MqttSource
from collector.sources.opcua import OpcuaSource
from collector.sources.sql import SqlSignalSource

KINDS = ("opcua", "mqtt", "sql", "pi", "canary", "mes_rest", "mes_sql")
ADAPTERS: dict[str, type[Source]] = {
    "opcua": OpcuaSource, "mqtt": MqttSource, "sql": SqlSignalSource, "pi": PiWebApiSource,
    "canary": CanarySource, "mes_rest": MesRestSource, "mes_sql": MesSqlSource,
}

__all__ = [
    "ADAPTERS", "CanarySource", "KINDS", "MesRestSource", "MesSqlSource", "MqttSource", "Node", "OpcuaSource",
    "PiWebApiSource", "READ_ONLY_API", "ReadOnlyHttp", "ReadOnlyViolation", "Source", "SourceUnavailable",
    "SqlSignalSource", "Value",
]
