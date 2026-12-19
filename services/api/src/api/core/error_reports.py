"""Error reports for a live pilot (brief 279): captured with the request id, scrubbed, grouped, bounded.

Self-hosted and provider-agnostic: nothing leaves the process, nothing is paid for. The admin page
(``GET /admin/health``) reads this log. ``SENTRY_DSN`` (see ``telemetry.setup_sentry``) can still run beside it.

What is kept per report: where it came from (api or web), the request id, the tenant id, the route template,
the error type and a scrubbed, cut message. Never: a body, a header, a cookie, a query string, a stack frame
variable, a user name or an e-mail address (``scrub.py``, tested).

The log lives in the process (like the metrics registry): a replica shows its own reports. ``ErrorLog`` is the
seam for a shared store (see the PR's integration notes).
"""
from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from .request_id import request_id_var, tenant_id_var
from .scrub import scrub_path, scrub_text

MAX_GROUPS = 200
KEEP_REQUEST_IDS = 5
MAX_RECENT = 100
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_NUMBER = re.compile(r"\b\d+\b")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def route_template(path: Any) -> str:
    """A page or API path with ids folded: /lines/<uuid>/hub -> /lines/:id/hub (so reports group, not scatter)."""
    p = scrub_path(path) or "unmatched"
    parts = ["" if not seg else (":id" if _UUID.fullmatch(seg) or seg.isdigit() else seg) for seg in p.split("/")]
    return "/".join(parts) or "/"


def normalize_message(message: str) -> str:
    """Strip ids and numbers so the same bug with different ids groups together."""
    return _NUMBER.sub("#", _UUID.sub("<id>", message))[:200]


def fingerprint(source: str, error_type: str, route: str, where: str) -> str:
    raw = "|".join((source, error_type, route, where))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


@dataclass
class ErrorGroup:
    fingerprint: str
    source: str  # api | web
    error_type: str
    route: str
    message: str
    code: Optional[str]
    count: int = 0
    first_seen: datetime = field(default_factory=_now)
    last_seen: datetime = field(default_factory=_now)
    request_ids: deque = field(default_factory=lambda: deque(maxlen=KEEP_REQUEST_IDS))
    tenants: set = field(default_factory=set)

    def as_dict(self) -> dict:
        return {"fingerprint": self.fingerprint, "source": self.source, "error_type": self.error_type,
                "route": self.route, "message": self.message, "code": self.code, "count": self.count,
                "first_seen": self.first_seen, "last_seen": self.last_seen,
                "request_ids": list(self.request_ids), "tenant_count": len(self.tenants)}


class ErrorLog:
    """Bounded, thread-safe, grouped by fingerprint. Oldest group (by last_seen) is dropped past MAX_GROUPS."""

    def __init__(self, max_groups: int = MAX_GROUPS, now: Callable[[], datetime] = _now):
        self._groups: "OrderedDict[str, ErrorGroup]" = OrderedDict()
        self._by_tenant: dict[str, int] = {}
        self._lock = threading.Lock()
        self._max = max_groups
        self._now = now

    def add(self, *, source: str, error_type: str, route: str, message: str, where: str = "",
            code: Optional[str] = None, request_id: Optional[str] = None, tenant_id: Optional[str] = None) -> str:
        """Record one report; returns its fingerprint. Every text field is scrubbed here, whatever the caller did."""
        error_type = scrub_text(error_type, 80) or "Error"
        route = route_template(route)
        message = scrub_text(message, 300)
        fp = fingerprint(source, error_type, route, where or normalize_message(message))
        rid = request_id if request_id and _REQUEST_ID.fullmatch(request_id) else None
        now = self._now()
        with self._lock:
            g = self._groups.get(fp)
            if g is None:
                g = ErrorGroup(fp, source, error_type, route, message, scrub_text(code, 60) if code else None,
                               first_seen=now)
                self._groups[fp] = g
            g.count += 1
            g.last_seen = now
            if rid:
                g.request_ids.append(rid)
            if tenant_id:
                g.tenants.add(str(tenant_id)[:64])
                self._by_tenant[str(tenant_id)[:64]] = self._by_tenant.get(str(tenant_id)[:64], 0) + 1
            self._groups.move_to_end(fp)
            while len(self._groups) > self._max:
                self._groups.popitem(last=False)
        return fp

    def groups(self, limit: int = 50, source: Optional[str] = None) -> list[dict]:
        with self._lock:
            # the dict is kept in recency order (move_to_end on every report), so newest first needs no clock
            items = [g.as_dict() for g in reversed(self._groups.values()) if source in (None, g.source)]
        return items[:limit]

    def total(self) -> int:
        with self._lock:
            return sum(g.count for g in self._groups.values())

    def count_for_tenant(self, tenant_id: str) -> int:
        with self._lock:
            return self._by_tenant.get(str(tenant_id), 0)

    def clear(self) -> None:
        with self._lock:
            self._groups.clear()
            self._by_tenant.clear()


ERROR_LOG = ErrorLog()


def reset_error_log() -> ErrorLog:
    """Fresh log (tests)."""
    global ERROR_LOG
    ERROR_LOG = ErrorLog()
    return ERROR_LOG


def _top_frame(exc: BaseException) -> str:
    tb = exc.__traceback__
    where = ""
    while tb is not None:  # innermost frame: file name and function only (never variables)
        where = f"{tb.tb_frame.f_code.co_filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{tb.tb_frame.f_code.co_name}"
        tb = tb.tb_next
    return where


def capture_exception(exc: BaseException, *, route: str = "unmatched", code: Optional[str] = None) -> str:
    """An API error (a 5xx or an unhandled exception), tagged with this request's id and tenant."""
    return ERROR_LOG.add(source="api", error_type=type(exc).__name__, route=route, message=str(exc),
                         where=_top_frame(exc), code=code or getattr(exc, "code", None),
                         request_id=request_id_var.get(), tenant_id=tenant_id_var.get())


def capture_web_error(*, name: str, message: str, path: str, request_id: Optional[str] = None,
                      tenant_id: Optional[str] = None) -> str:
    """A browser error posted by ``apps/web/lib/telemetry``. Only fields we named; scrubbed again here."""
    return ERROR_LOG.add(source="web", error_type=name or "Error", route=path, message=message,
                         request_id=request_id, tenant_id=tenant_id)


__all__ = ["ERROR_LOG", "ErrorLog", "capture_exception", "capture_web_error", "fingerprint", "normalize_message",
           "reset_error_log", "route_template"]
