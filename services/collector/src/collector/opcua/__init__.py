"""OPC UA live-data collector (brief 85). Read-only toward the PLC / SCADA: read, browse, subscribe.

    python -m collector.opcua run   --config opcua.toml     # collect and upload until stopped
    python -m collector.opcua check --config opcua.toml     # connect, read every mapped node, check read-only
    python -m collector.opcua browse --config opcua.toml --node i=85

See docs/integrations/opcua.md.
"""
from collector.opcua.collector import OpcuaCollector
from collector.opcua.config import LiveConfig, OpcuaConfig, StateMap, TagMap, load_opcua_config, parse_opcua_config
from collector.opcua.readonly import OpcuaUnavailable, ReadOnlySession, Reading
from collector.opcua.run import run_collector
from collector.opcua.states import DEFAULT_RULE, StateRule

__all__ = [
    "DEFAULT_RULE", "LiveConfig", "OpcuaCollector", "OpcuaConfig", "OpcuaUnavailable", "ReadOnlySession",
    "Reading", "StateMap", "StateRule", "TagMap", "load_opcua_config", "parse_opcua_config", "run_collector",
]
