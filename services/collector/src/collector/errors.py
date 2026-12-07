"""Typed collector errors (codes are stable strings, see docs/collector.md)."""
from __future__ import annotations

from parser import AppError


class CollectorError(AppError):
    code = "COLLECTOR_ERROR"


class CollectorConfigError(CollectorError):
    code = "COLLECTOR_CONFIG_INVALID"


class CollectorUploadError(CollectorError):
    """Upload failed. retryable=True means 'queue and try again later'."""
    code = "COLLECTOR_UPLOAD_FAILED"
