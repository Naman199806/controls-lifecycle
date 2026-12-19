"""Real-plant connection kit (brief 275): everything to get from "plant IT opened a port" to "mapped, previewed and healthy".

Read-only toward the plant, always. OPC UA: `ReadOnlyOpcua` (browse, read, preview). MQTT: `discover_topics`. Mapping:
`bulk_map`. Health: `stale_reason`, `estimate_skew_seconds`. Support: `build_bundle` (no secrets).
"""
from __future__ import annotations

from .bundle import REDACTED, build_bundle, redact, redact_text, scan_for_secrets
from .errors import (
    MqttAuthRejected, MqttUnreachable, OpcuaSecurityRejected, OpcuaServerCertChanged, OpcuaUnreachable, PatternInvalid,
    PlantkitError, WriteRefused,
)
from .health import ConnectionFacts, Reason, SignalFacts, estimate_skew_seconds, stale_reason
from .models import Sample, Tag
from .mqtt import MqttTarget, SPARKPLUG_DISCOVERY, discover_topics, refused_filter
from .opcua import OpcuaTarget, ReadOnlyOpcua, fingerprint, server_certificate_fingerprint
from .patterns import Proposal, Rule, bulk_map, compile_glob

__all__ = [n for n in dir() if not n.startswith("_") and n != "annotations"]
