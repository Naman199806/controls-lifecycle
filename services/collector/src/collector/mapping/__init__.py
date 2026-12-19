"""Live plant connections on the collector (brief 113): local config, store-and-forward buffer, uplink to the
cloud API (HTTPS only) and the connection loop. The adapters themselves are in `collector.sources`.

    python -m collector.mapping test --config line1.toml    # connect, browse, report the result, exit
    python -m collector.mapping run  --config line1.toml    # collect and forward until stopped

See docs/connect/collector.md.
"""
from collector.mapping.buffer import SignalBuffer
from collector.mapping.config import ConnectionConfig, load_connection_config, make_source, parse_connection_config
from collector.mapping.runner import run_connection
from collector.mapping.signal_map import load_signal_map, save_signal_map
from collector.mapping.uplink import FlushResult, SignalMap, Uplink

__all__ = [
    "ConnectionConfig", "FlushResult", "SignalBuffer", "SignalMap", "Uplink", "load_connection_config", "load_signal_map", "save_signal_map",
    "make_source", "parse_connection_config", "run_connection",
]
