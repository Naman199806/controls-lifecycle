"""MQTT collector errors (codes listed in docs/integrations/mqtt.md)."""
from __future__ import annotations

from collector.errors import CollectorError


class MqttPayloadError(CollectorError):
    """A message could not be decoded. Counted and skipped; never stops the collector."""
    code = "COLLECTOR_MQTT_PAYLOAD_INVALID"


class MqttReadOnlyViolation(CollectorError):
    """Something tried to make the collector publish. The collector is subscribe-only."""
    code = "COLLECTOR_MQTT_READ_ONLY"
