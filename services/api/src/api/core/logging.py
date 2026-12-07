"""JSON-lines logging with redaction, plus a per-request access log middleware."""
from __future__ import annotations

import json
import logging
import re
import sys
import time
from datetime import datetime, timezone

from .request_id import request_id_var, tenant_id_var

SERVICE = "api"
_SENSITIVE = re.compile(r"key|token|secret|password|authorization", re.I)
_RESERVED = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}
REDACTED = "[REDACTED]"


def redact(value):
    if isinstance(value, dict):
        return {k: (REDACTED if _SENSITIVE.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": SERVICE,
            "request_id": request_id_var.get(),
            "tenant_id": tenant_id_var.get(),
            "event": record.getMessage(),
            "duration_ms": None,
            "code": None,
        }
        for k, v in record.__dict__.items():
            if k not in _RESERVED and not k.startswith("_"):
                data[k] = REDACTED if _SENSITIVE.search(k) else redact(v)
        if record.exc_info and record.exc_info[0]:
            data["exc_type"] = record.exc_info[0].__name__  # type only: no trace/internals in logs
        return json.dumps(data, default=str)


def configure_logging(level: str = "INFO", stream=None) -> logging.Logger:
    logger = logging.getLogger(SERVICE)
    logger.setLevel(level)
    logger.propagate = False
    for h in list(logger.handlers):
        if getattr(h, "_api_json", False):
            logger.removeHandler(h)
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler._api_json = True  # type: ignore[attr-defined]
    logger.addHandler(handler)
    return logger


access_logger = logging.getLogger(f"{SERVICE}.access")


class AccessLogMiddleware:
    """One log line per request. Must sit inside RequestIdMiddleware."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start = time.perf_counter()
        status = {"v": 500}
        code = {"v": None}

        async def send_wrap(message):
            if message["type"] == "http.response.start":
                status["v"] = message["status"]
                for k, v in message.get("headers", []):
                    if k == b"x-error-code":
                        code["v"] = v.decode()
            await send(message)

        try:
            await self.app(scope, receive, send_wrap)
        finally:
            access_logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status["v"],
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                    "code": code["v"],
                },
            )
