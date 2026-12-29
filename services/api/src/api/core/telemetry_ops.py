"""We know before the plant does (brief 291): collector heartbeats, SLOs, alerts, our ops page, a public status page.

POST /collector/heartbeat      an edge collector reports every 60 s: version, buffer depth, last tag time, clock offset
                               (API key scope ``ingest:write``; the tenant is the key's tenant)
GET  /admin/ops                every site's collector health, data freshness, the SLOs and the alerts firing (admin scope)
GET  /public/status/{tenant}   up | degraded | down for one tenant and nothing else (no sign-in; the tenant id is the key)

Rules and thresholds are in ``telemetry_rules.py``, delivery in ``telemetry_alerts.py``. The monitor re-evaluates every
``OPS_MONITOR_INTERVAL_S`` seconds (default 30; 0 = only when a page is opened) because a silent site sends nothing to react
to. It starts with the first heartbeat, so a deployment with no collector runs no thread.

State is in the process, like the metrics registry and ``/admin/health``; with several API instances each one alerts on the
heartbeats it received (see the PR's integration notes for a shared store). Read-only toward the plant.
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .. import key_lines
from ..db import tenant_db
from ..plant_pc import PlantPcIn, record as record_pc
from .auth import require
from .telemetry_alerts import AlertManager, repeat_after, sinks_from_env
from .telemetry_rules import (
    Alert, HeartbeatStore, SiteBeat, SloTracker, site_alerts, site_status, slo_alerts, slo_summary, tenant_status, utcnow,
)

log = logging.getLogger("api.ops")

HEARTBEAT_INTERVAL_S = 60
router = APIRouter(tags=["ops"])
ADMIN = Depends(require("admin"))
INGEST = Depends(require("ingest:write"))


class OpsMonitor:
    """Heartbeats + SLO counts + the alert manager, evaluated together."""

    def __init__(self) -> None:
        self.heartbeats = HeartbeatStore()
        self.slo = SloTracker()
        self.alerts = AlertManager(sinks_from_env(), repeat_after())
        self.clock: Callable[[], datetime] = utcnow          # one clock for request counts, heartbeats and evaluation (tests move it)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def current_alerts(self, now: datetime) -> list[Alert]:
        out: list[Alert] = []
        for beat in self.heartbeats.all():
            out.extend(site_alerts(beat, now))
        out.extend(slo_alerts(self.slo, now))
        return out

    def platform_alerts(self, now: datetime) -> list[Alert]:
        return slo_alerts(self.slo, now)

    def evaluate(self, now: Optional[datetime] = None) -> list[Alert]:
        """Evaluate every rule and notify what changed. Returns the alerts firing now."""
        now = now or self.clock()
        with self._lock:
            self.heartbeats.forget_old(now)
            current = self.current_alerts(now)
            self.alerts.update(current, now)
        return current

    def ensure_monitor(self) -> None:
        interval = _interval()
        if interval <= 0 or (self._thread and self._thread.is_alive()):
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, args=(interval,), name="ops-monitor", daemon=True)
            self._thread.start()

    def _loop(self, interval: float) -> None:
        while not self._stop.wait(interval):
            try:
                self.evaluate()
            except Exception:                       # the monitor must outlive one bad evaluation
                log.exception("ops monitor evaluation failed")

    def stop(self) -> None:
        self._stop.set()

    def reset(self) -> None:
        self.stop()
        self.heartbeats.clear()
        self.slo.clear()
        self.alerts = AlertManager(sinks_from_env(), repeat_after())
        self.clock = utcnow


def _interval() -> float:
    try:
        return float(os.environ.get("OPS_MONITOR_INTERVAL_S", "30"))
    except ValueError:
        return 30.0


OPS = OpsMonitor()


def reset_ops() -> OpsMonitor:
    """A clean monitor (tests)."""
    OPS.reset()
    return OPS


def record_request(route: str, status: int, seconds: float) -> None:
    """Called by the metrics middleware for every finished request."""
    OPS.slo.record(route, status, seconds, OPS.clock())


def get_ops_now() -> datetime:
    """Overridable in tests; ``OPS.clock`` moves every part together."""
    return OPS.clock()


@contextmanager
def ops_session() -> Iterator[Any]:
    """Service session: tenant names come from every tenant (platform admins only). Overridable in tests."""
    import store
    from ..db import get_engine

    with store.service_session(get_engine()) as ss:
        yield ss


def tenant_names(session: Any) -> dict[str, str]:
    """tenant id -> name. Overridable in tests (default: plain SQL)."""
    from sqlalchemy import text

    conn = session.conn if hasattr(session, "conn") else session
    return {str(r["id"]): r["name"] for r in conn.execute(text("select id, name from tenant")).mappings().all()}


def _hear_pc(principal: Any, site: str, body: PlantPcIn, now: datetime) -> None:
    """Brief 367: keep the PC facts and tell our side about a new or fixed problem. Never costs the heartbeat."""
    try:
        with pc_session(principal) as (store_pc, session):
            events = record_pc(store_pc, session, str(principal.tenant_id), site, body, now)
    except Exception as e:  # noqa: BLE001 - no database, or a key without an owner: the heartbeat still counts
        log.warning("the plant PC facts were not kept", extra={"error": type(e).__name__})
        return
    for alert, state in events:
        OPS.alerts.send_once(alert, state, now)


@contextmanager
def pc_session(principal: Any) -> Iterator[tuple[Any, Any]]:
    """The store module and a tenant session. Overridable in tests."""
    from store import collector_pc
    from ..db import tenant_db

    with tenant_db(principal) as s:
        yield collector_pc, s


# ---- shapes -------------------------------------------------------------------------------------------------------

class OpsHeartbeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: str = Field("default", min_length=1, max_length=80, pattern=r"^[\w .\-/]+$")
    version: str = Field(max_length=40)
    buffer_depth: int = Field(ge=0, le=10**12)
    buffer_capacity: int = Field(ge=1, le=10**12)
    last_tag_time: Optional[AwareDatetime] = None
    clock_offset_s: Optional[float] = Field(None, allow_inf_nan=False, ge=-10**7, le=10**7)   # our clock minus the collector's
    sent_at: Optional[AwareDatetime] = None
    holds_hours: Optional[float] = Field(None, allow_inf_nan=False, ge=0, le=10**6)   # how long an outage it can buffer
    pc: Optional[PlantPcIn] = None                  # brief 367: the plant PC's own facts; older collectors send none


class OpsHeartbeatOut(BaseModel):
    ok: bool = True
    server_time: datetime
    interval_s: int = HEARTBEAT_INTERVAL_S


class OpsAlertOut(BaseModel):
    key: str
    kind: str
    severity: Literal["page", "warn"]
    message: str
    tenant_id: Optional[str]
    site: Optional[str]
    since: Optional[datetime]


class OpsSiteOut(BaseModel):
    tenant_id: str
    tenant: str
    site: str
    status: Literal["up", "degraded", "down"]
    version: str
    last_heartbeat: datetime
    last_tag_time: Optional[datetime]
    data_age_s: Optional[float]
    buffer_depth: int
    buffer_capacity: int
    buffer_fraction: float
    clock_offset_s: Optional[float]
    alerts: list[str]


class OpsSloOut(BaseModel):
    window_days: int
    requests: int
    availability: Optional[float]
    availability_target: float
    availability_budget_left: Optional[float]
    p95_seconds: Optional[float]
    p95_over_range: bool
    p95_target_seconds: float
    latency_budget_left: Optional[float]
    slow_share: Optional[float]


class OpsRouteErrorOut(BaseModel):
    route: str
    requests: int
    client_errors: int
    server_errors: int


class OpsStatusOut(BaseModel):
    generated_at: datetime
    status: Literal["ok", "warn", "bad"]
    sites: list[OpsSiteOut]
    slo: OpsSloOut
    alerts: list[OpsAlertOut]
    route_errors: list[OpsRouteErrorOut]
    sinks: list[str]


class OpsPublicStatusOut(BaseModel):
    status: Literal["up", "degraded", "down"]
    checked_at: datetime


# ---- routes -------------------------------------------------------------------------------------------------------

def _ops_alert_out(a: Alert) -> OpsAlertOut:
    return OpsAlertOut(key=a.key, kind=a.kind, severity=a.severity, message=a.message, tenant_id=a.tenant_id, site=a.site,
                    since=a.since)


@router.post("/collector/heartbeat", response_model=OpsHeartbeatOut)
def collector_heartbeat(body: OpsHeartbeatIn, principal=INGEST, now: datetime = Depends(get_ops_now)) -> OpsHeartbeatOut:
    if not principal.has_scope("ingest:write"):    # belt and braces: the dependency already checked
        raise HTTPException(403, "Not allowed to perform this action")
    if key_lines.lines(principal) is not None:    # brief 371: a tied key speaks for its own plant PC only
        with tenant_db(principal) as s:
            if not key_lines.site(s, principal, body.site):
                raise HTTPException(404, "Collector not found")
    offset = body.clock_offset_s
    if offset is None and body.sent_at is not None:
        offset = round((now - body.sent_at).total_seconds(), 1)
    OPS.heartbeats.record(SiteBeat(
        tenant_id=str(principal.tenant_id), site=body.site, version=body.version, buffer_depth=body.buffer_depth,
        buffer_capacity=body.buffer_capacity, last_tag_time=body.last_tag_time, clock_offset_s=offset, received_at=now,
        holds_hours=body.holds_hours))
    OPS.ensure_monitor()
    OPS.evaluate(now)           # the beat that fixes a problem clears its alert at once
    if body.pc is not None:
        _hear_pc(principal, body.site, body.pc, now)
    return OpsHeartbeatOut(server_time=now)


@router.get("/admin/ops", response_model=OpsStatusOut)
def admin_ops(principal=ADMIN, now: datetime = Depends(get_ops_now)) -> OpsStatusOut:
    if not principal.has_scope("admin"):          # belt and braces: Racklore staff only
        raise HTTPException(403, "Not allowed to perform this action")
    current = OPS.evaluate(now)
    beats = OPS.heartbeats.all()
    try:
        with ops_session() as session:
            names = tenant_names(session)
    except Exception:                              # names are a convenience: the page works without a database
        log.warning("ops page could not read tenant names")
        names = {}
    sites = []
    for b in beats:
        mine = site_alerts(b, now)
        sites.append(OpsSiteOut(
            tenant_id=b.tenant_id, tenant=names.get(b.tenant_id, b.tenant_id), site=b.site, status=site_status(b, now),
            version=b.version, last_heartbeat=b.received_at, last_tag_time=b.last_tag_time,
            data_age_s=None if b.last_tag_time is None else max(0.0, (now - b.last_tag_time).total_seconds()),
            buffer_depth=b.buffer_depth, buffer_capacity=b.buffer_capacity, buffer_fraction=b.buffer_fraction,
            clock_offset_s=b.clock_offset_s, alerts=[a.kind for a in mine]))
    order = {"down": 0, "degraded": 1, "up": 2}
    sites.sort(key=lambda s: (order[s.status], s.tenant, s.site))
    pages = any(a.severity == "page" for a in current)
    return OpsStatusOut(generated_at=now, status="bad" if pages else ("warn" if current else "ok"), sites=sites,
                  slo=OpsSloOut(**slo_summary(OPS.slo, now)), alerts=[_ops_alert_out(a) for a in current],
                  route_errors=[OpsRouteErrorOut(**r) for r in OPS.slo.route_errors()],
                  sinks=[s.name for s in OPS.alerts.sinks])


@router.get("/public/status/{tenant_id}", response_model=OpsPublicStatusOut)
def public_status(tenant_id: UUID, response: Response, now: datetime = Depends(get_ops_now)) -> OpsPublicStatusOut:
    """Public on purpose: no sign-in, and it says only up, degraded or down. No names, numbers, sites or reasons."""
    beats = OPS.heartbeats.for_tenant(str(tenant_id))
    if not beats:
        raise HTTPException(404, "No status for this plant")
    response.headers["Cache-Control"] = "public, max-age=30"
    return OpsPublicStatusOut(status=tenant_status(beats, OPS.platform_alerts(now), now), checked_at=now)
