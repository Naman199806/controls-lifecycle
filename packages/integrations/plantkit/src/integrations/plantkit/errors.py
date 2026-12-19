"""Typed errors of the plant connection kit. Messages never carry passwords, keys or certificate bodies."""
from __future__ import annotations

from parser.core.errors import AppError


class PlantkitError(AppError):
    code = "PLANTKIT_ERROR"


class OpcuaUnreachable(PlantkitError):
    """Nothing answered (wrong host or port, firewall, server down). Retry with backoff."""
    code = "PLANTKIT_OPCUA_UNREACHABLE"
    retryable = True


class OpcuaSecurityRejected(PlantkitError):
    """The server refused our security mode, user, or client certificate."""
    code = "PLANTKIT_OPCUA_SECURITY_REJECTED"


class OpcuaServerCertChanged(PlantkitError):
    """The server's certificate is not the one we pinned (renewed, replaced, or someone in the middle)."""
    code = "PLANTKIT_OPCUA_SERVER_CERT_CHANGED"


class MqttUnreachable(PlantkitError):
    code = "PLANTKIT_MQTT_UNREACHABLE"
    retryable = True


class MqttAuthRejected(PlantkitError):
    code = "PLANTKIT_MQTT_AUTH_REJECTED"


class WriteRefused(PlantkitError):
    """Something asked this package to change the plant. It never does."""
    code = "PLANTKIT_WRITE_REFUSED"


class PatternInvalid(PlantkitError):
    code = "PLANTKIT_PATTERN_INVALID"
