"""Pilot health for the internal team (brief 279): errors, synthetic checks and per-tenant health on one page.

GET  /admin/health            error groups, the latest synthetic runs and one health row per tenant (platform admins only)
POST /admin/health/synthetic  the synthetic checker (``ops/synthetic``) reports one run; kept bounded and scrubbed
POST /telemetry/web           the web app reports browser errors and page timings (any signed-in user; scrubbed again here)

Errors are captured with their request id and scrubbed (``core/scrub.py``) before they are stored. Self-hosted and
provider-agnostic: no paid service. Read-only toward the plant: the tenant rows only read our own copies.
State is in the process like the metrics registry (see the PR's integration notes for a shared store).
"""
from __future__ import annotations

import threading
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..core import error_reports
from ..core.request_id import get_request_id
from ..core.scrub import scrub_path, scrub_text
from ..core.tenant_health import load_rows, tenant_health
from ..core.tenant_stats import TENANT_STATS
from ..db import get_engine
from ..deps import require

router = APIRouter(tags=["admin-health"])
ADMIN = Depends(require("admin"))
READ = Depends(require("plant:read"))
MAX_SYNTHETIC_RUNS = 50
SHOWN_RUNS = 10
SHOWN_GROUPS = 50

_runs: deque = deque(maxlen=MAX_SYNTHETIC_RUNS)
_runs_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_health_now() -> datetime:
    """Overridable in tests."""
    return _now()


@contextmanager
def health_session() -> Iterator[Any]:
    """Service session: this reads across tenants (platform admins only). Overridable in tests."""
    import store

    with store.service_session(get_engine()) as ss:
        yield ss


def tenant_rows(session: Any) -> list[dict]:
    """The tenants and their connection rows. Overridable in tests (default: plain SQL)."""
    return load_rows(session)


def _need_admin(principal: Any) -> None:
    """Belt and braces: the dependency already checked the scope; a platform admin holds `admin`."""
    if not principal.has_scope("admin"):
        raise HTTPException(403, "Not allowed to perform this action")


def reset_runs() -> None:
    with _runs_lock:
        _runs.clear()


# ---- shapes -------------------------------------------------------------------------------------------------------

class ErrorGroupOut(BaseModel):
    fingerprint: str
    source: Literal["api", "web"]
    error_type: str
    route: str
    message: str
    code: Optional[str]
    count: int
    first_seen: datetime
    last_seen: datetime
    request_ids: list[str]
    tenant_count: int


class PartOut(BaseModel):
    status: Literal["ok", "warn", "bad", "unknown"]
    line: str


class SlowPageOut(BaseModel):
    route: str
    kind: Literal["api", "web"]
    p95_ms: float
    samples: int
    slow: bool


class TenantConnectionsOut(BaseModel):
    on: int
    fresh: int
    stale: int
    down: int
    newest_seen: Optional[datetime]


class TenantRetentionOut(BaseModel):
    raw_days: Optional[int]                    # the company's setting; null when it could not be read
    oldest_reading: Optional[datetime]         # oldest raw reading held, imported history files aside
    default_rows: int                          # rows sitting in the default partition


class TenantHealthOut(BaseModel):
    tenant_id: str
    name: str
    status: Literal["ok", "warn", "bad"]
    parts: dict[str, PartOut]
    retention: TenantRetentionOut
    connections: TenantConnectionsOut
    collector_last_seen: Optional[datetime]
    requests: int
    error_rate: float
    slowest: list[SlowPageOut]
    error_reports: int


class SyntheticCheckOut(BaseModel):
    name: str
    ok: bool
    detail: str
    ms: float


class SyntheticRunOut(BaseModel):
    at: datetime
    ok: bool
    checks: list[SyntheticCheckOut]
    alerted: bool


class AdminHealthOut(BaseModel):
    generated_at: datetime
    status: Literal["ok", "warn", "bad"]
    error_total: int
    errors: list[ErrorGroupOut]
    synthetic: list[SyntheticRunOut]
    synthetic_stale: bool
    tenants: list[TenantHealthOut]


class SyntheticCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=80)
    ok: bool
    detail: str = Field("", max_length=300)
    ms: float = Field(0, ge=0, le=600_000)


class SyntheticRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checks: list[SyntheticCheckIn] = Field(max_length=20)
    alerted: bool = False


class WebErrorIn(BaseModel):
    model_config = ConfigDict(extra="ignore")  # unknown fields are dropped, never stored
    name: str = Field("Error", max_length=80)
    message: str = Field("", max_length=1000)
    path: str = Field("/", max_length=500)
    request_id: Optional[str] = Field(None, max_length=64)


class WebTimingIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    path: str = Field(max_length=500)
    ms: float = Field(ge=0, le=600_000)


class WebTelemetryIn(BaseModel):
    errors: list[WebErrorIn] = Field(default_factory=list, max_length=10)
    timings: list[WebTimingIn] = Field(default_factory=list, max_length=20)


class WebTelemetryOut(BaseModel):
    accepted: int


# ---- routes -------------------------------------------------------------------------------------------------------

SYNTHETIC_STALE_AFTER_S = 15 * 60  # the checker runs every 5 minutes: three missed runs is a problem in itself


@router.get("/admin/health", response_model=AdminHealthOut)
def admin_health(principal=ADMIN, now: datetime = Depends(get_health_now)) -> AdminHealthOut:
    _need_admin(principal)
    with _runs_lock:
        runs = list(_runs)[-SHOWN_RUNS:][::-1]
    with health_session() as session:
        rows = tenant_rows(session)
    tenants = []
    for r in rows:
        tid = str(r["tenant"]["id"])
        tenants.append(tenant_health(r["tenant"], r["connections"], r["collector_last_seen"], r["has_collector"],
                                     TENANT_STATS.summary(tid), error_reports.ERROR_LOG.count_for_tenant(tid), now,
                                     retention=r.get("retention")))
    order = {"bad": 0, "warn": 1, "ok": 2}
    tenants.sort(key=lambda t: (order[t["status"]], t["name"]))
    stale = not runs or (now - runs[0]["at"]).total_seconds() > SYNTHETIC_STALE_AFTER_S
    failing = bool(runs) and not runs[0]["ok"]
    statuses = {t["status"] for t in tenants}
    status = "bad" if "bad" in statuses or failing else ("warn" if "warn" in statuses or stale else "ok")
    return AdminHealthOut(
        generated_at=now, status=status, error_total=error_reports.ERROR_LOG.total(),
        errors=[ErrorGroupOut(**g) for g in error_reports.ERROR_LOG.groups(SHOWN_GROUPS)],
        synthetic=[SyntheticRunOut(**r) for r in runs], synthetic_stale=stale, tenants=tenants)


@router.post("/admin/health/synthetic", response_model=SyntheticRunOut, status_code=201)
def report_synthetic_run(body: SyntheticRunIn, principal=ADMIN, now: datetime = Depends(get_health_now)) -> SyntheticRunOut:
    _need_admin(principal)
    checks = [{"name": scrub_text(c.name, 80), "ok": c.ok, "detail": scrub_text(c.detail, 300), "ms": c.ms}
              for c in body.checks]
    run = {"at": now, "ok": all(c["ok"] for c in checks) and bool(checks), "checks": checks, "alerted": body.alerted}
    with _runs_lock:
        _runs.append(run)
    return SyntheticRunOut(**run)


@router.post("/telemetry/web", response_model=WebTelemetryOut, status_code=202)
def web_telemetry(body: WebTelemetryIn, principal=READ) -> WebTelemetryOut:
    """Browser errors and page timings. Fields are fixed; free text is scrubbed again here, whatever the client did."""
    for e in body.errors:
        error_reports.capture_web_error(name=e.name, message=e.message, path=e.path,
                                        request_id=e.request_id or get_request_id(), tenant_id=principal.tenant_id)
    for t in body.timings:
        TENANT_STATS.record(principal.tenant_id, error_reports.route_template(scrub_path(t.path)), 200, t.ms / 1000.0,
                            kind="web")
    return WebTelemetryOut(accepted=len(body.errors) + len(body.timings))
