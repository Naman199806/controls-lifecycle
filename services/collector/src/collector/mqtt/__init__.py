"""MQTT / Sparkplug B live-data collector (subscribe-only).

Plain JSON topics (topic -> tag map) and Sparkplug B edge nodes (NBIRTH / DBIRTH / NDATA / DDATA /
NDEATH / DDEATH) become samples and machine-state events, uploaded to POST /collector/samples and
POST /collector/events. Never publishes; never sends Sparkplug NCMD / DCMD. See docs/integrations/mqtt.md.

Run: python -m collector.mqtt --config mqtt.toml
"""
from __future__ import annotations

from collector.mqtt.collector import MqttCollector
from collector.mqtt.config import MqttConfig, load_mqtt_config, normalize_state, parse_mqtt_config, subscriptions
from collector.mqtt.errors import MqttPayloadError, MqttReadOnlyViolation
from collector.mqtt.mapper import LiveMapper, Output, Sample, StateEvent
from collector.mqtt.upload import HttpLiveUploader, LiveBatcher

__all__ = ["HttpLiveUploader", "LiveBatcher", "LiveMapper", "MqttCollector", "MqttConfig", "MqttPayloadError",
           "MqttReadOnlyViolation", "Output", "Sample", "StateEvent", "load_mqtt_config", "normalize_state",
           "parse_mqtt_config", "subscriptions"]
