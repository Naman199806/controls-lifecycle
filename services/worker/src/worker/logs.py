"""JSON log lines with request_id/tenant_id/job_id from a context. Never log prompts or file contents."""
from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

SERVICE = "worker"
_ctx: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("worker_log_ctx", default={})
logger = logging.getLogger("worker")


def bind(**fields: Any) -> contextvars.Token:
    return _ctx.set({**_ctx.get(), **fields})


def unbind(token: contextvars.Token) -> None:
    _ctx.reset(token)


def log_event(event: str, level: int = logging.INFO, **fields: Any) -> None:
    logger.log(level, event, extra={"fields": {**_ctx.get(), **fields}})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        f = getattr(record, "fields", {})
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "service": SERVICE,
            "request_id": f.get("request_id"),
            "tenant_id": f.get("tenant_id"),
            "event": record.getMessage(),
            "duration_ms": f.get("duration_ms"),
            "code": f.get("code"),
        }
        out.update({k: v for k, v in f.items() if k not in out})
        return json.dumps(out, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    if any(getattr(h, "_worker_json", False) for h in logger.handlers):
        return
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    h._worker_json = True  # type: ignore[attr-defined]
    logger.addHandler(h)
    logger.setLevel(level)
