"""Ops alert rules (brief 291): fixed thresholds over heartbeats and request counts. No AI, no guessing.

Heartbeat rules (one per site, evaluated against ``now``):
    site_silent    no heartbeat for 5 minutes                 -> page
    buffer_high    buffer depth over 50% of its capacity      -> page
    clock_drift    collector clock off by more than 2 s       -> warn

SLOs over 7 days (``SloTracker``): 99.5% of requests are not a 5xx, and p95 latency stays under 500 ms
(equivalent: at most 5% of requests take longer than 500 ms). Burn rate = bad-request ratio / allowed ratio, so 1.0
spends the budget exactly over the window. Two multi-window pairs (the SRE workbook's), each needing the long AND
the short window to agree so a blip that has already ended does not page:
    fast   1 h and 5 min both at 14.4x or more   -> page   (a 30-day budget would be gone in about 2 days)
    slow   6 h and 30 min both at 6x or more     -> warn
A window with fewer than ``MIN_REQUESTS`` requests never alerts: a rate over a handful of requests is noise.

State is in the process, like the metrics registry (see the PR's integration notes for a shared store).
Read-only toward the plant: this only reads what our own collector and our own API report.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

SILENT_AFTER = timedelta(minutes=5)
FORGET_AFTER = timedelta(days=7)          # a site silent this long was most likely decommissioned
BUFFER_FRACTION = 0.5
CLOCK_OFFSET_S = 2.0

AVAILABILITY_TARGET = 0.995
LATENCY_LIMIT_S = 0.5
LATENCY_ALLOWED_SLOW = 0.05               # p95 under 500 ms  <=>  at most 5% of requests over 500 ms
WINDOW = timedelta(days=7)
MIN_REQUESTS = 20
FAST = (timedelta(hours=1), timedelta(minutes=5), 14.4)
SLOW = (timedelta(hours=6), timedelta(minutes=30), 6.0)
MAX_ROUTES = 500
MAX_SITES = 10_000

LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
EXCLUDED_ROUTES = frozenset({"/health", "/ready", "/metrics", "unmatched"})   # probes and scanners are not user traffic

PAGE, WARN = "page", "warn"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Alert:
    key: str                  # stable per cause: the same cause never raises two alerts
    kind: str                 # site_silent | buffer_high | clock_drift | slo_availability_burn | slo_latency_burn
    severity: str             # page | warn
    message: str              # one line, written for the person on call
    tenant_id: Optional[str] = None
    site: Optional[str] = None
    since: Optional[datetime] = None


# ---------------------------------------------------------------- heartbeats

@dataclass
class SiteBeat:
    tenant_id: str
    site: str
    version: str
    buffer_depth: int
    buffer_capacity: int
    last_tag_time: Optional[datetime]
    clock_offset_s: Optional[float]
    received_at: datetime
    first_seen: datetime = field(default_factory=utcnow)
    holds_hours: Optional[float] = None

    @property
    def buffer_fraction(self) -> float:
        return self.buffer_depth / self.buffer_capacity if self.buffer_capacity else 0.0


def site_alerts(beat: SiteBeat, now: datetime) -> list[Alert]:
    """The alerts one site raises right now. A silent site raises only the silence: its other numbers are stale."""
    where = {"tenant_id": beat.tenant_id, "site": beat.site}
    age = now - beat.received_at
    if age >= SILENT_AFTER:
        return [Alert(f"site_silent:{beat.tenant_id}:{beat.site}", "site_silent", PAGE,
                      f"Site {beat.site} has sent no heartbeat for {int(age.total_seconds() // 60)} min "
                      f"(collector stopped, PC off or no outbound HTTPS).", since=beat.received_at + SILENT_AFTER, **where)]
    out: list[Alert] = []
    if beat.buffer_fraction > BUFFER_FRACTION:
        out.append(Alert(f"buffer_high:{beat.tenant_id}:{beat.site}", "buffer_high", PAGE,
                         f"Site {beat.site} buffer is {beat.buffer_fraction:.0%} full "
                         f"({beat.buffer_depth} of {beat.buffer_capacity} values): the uplink is not keeping up."
                         + ("" if beat.holds_hours is None else
                            f" It holds about {beat.holds_hours:.0f} hours at the current rate."),
                         since=beat.received_at, **where))
    if beat.clock_offset_s is not None and abs(beat.clock_offset_s) > CLOCK_OFFSET_S:
        out.append(Alert(f"clock_drift:{beat.tenant_id}:{beat.site}", "clock_drift", WARN,
                         f"Site {beat.site} clock is {abs(beat.clock_offset_s):.1f} s "
                         f"{'behind' if beat.clock_offset_s > 0 else 'ahead of'} ours (limit {CLOCK_OFFSET_S:g} s).",
                         since=beat.received_at, **where))
    return out


def site_status(beat: SiteBeat, now: datetime) -> str:
    """up | degraded | down for one site."""
    alerts = site_alerts(beat, now)
    if any(a.kind == "site_silent" for a in alerts):
        return "down"
    return "degraded" if alerts else "up"


class HeartbeatStore:
    """The newest heartbeat per (tenant, site). Bounded: past MAX_SITES the stalest site is forgotten."""

    def __init__(self) -> None:
        self._beats: dict[tuple[str, str], SiteBeat] = {}
        self._lock = threading.Lock()

    def record(self, beat: SiteBeat) -> SiteBeat:
        key = (beat.tenant_id, beat.site)
        with self._lock:
            old = self._beats.get(key)
            if old is not None:
                beat.first_seen = old.first_seen
            elif len(self._beats) >= MAX_SITES:
                stalest = min(self._beats, key=lambda k: self._beats[k].received_at)
                del self._beats[stalest]
            self._beats[key] = beat
        return beat

    def forget_old(self, now: datetime) -> None:
        with self._lock:
            for k in [k for k, b in self._beats.items() if now - b.received_at > FORGET_AFTER]:
                del self._beats[k]

    def all(self) -> list[SiteBeat]:
        with self._lock:
            return list(self._beats.values())

    def for_tenant(self, tenant_id: str) -> list[SiteBeat]:
        return [b for b in self.all() if b.tenant_id == tenant_id]

    def clear(self) -> None:
        with self._lock:
            self._beats.clear()


# ---------------------------------------------------------------- SLOs

class SloTracker:
    """One-minute buckets for 7 days: requests, 5xx, slow (> 500 ms) and a latency histogram. Also errors per route."""

    def __init__(self) -> None:
        self._buckets: dict[int, list] = {}      # minute -> [total, errors, slow, [histogram counts]]
        self._routes: dict[str, list[int]] = {}  # route template -> [total, 4xx, 5xx]
        self._lock = threading.Lock()

    @staticmethod
    def _minute(at: datetime) -> int:
        return int(at.timestamp() // 60)

    def record(self, route: str, status: int, seconds: float, at: Optional[datetime] = None) -> None:
        if route in EXCLUDED_ROUTES:
            return
        at = at or utcnow()
        m = self._minute(at)
        with self._lock:
            b = self._buckets.get(m)
            if b is None:
                b = self._buckets[m] = [0, 0, 0, [0] * (len(LATENCY_BUCKETS) + 1)]
                cutoff = m - int(WINDOW.total_seconds() // 60)
                for old in [k for k in self._buckets if k < cutoff]:
                    del self._buckets[old]
            b[0] += 1
            b[1] += status >= 500
            b[2] += seconds > LATENCY_LIMIT_S
            b[3][next((i for i, edge in enumerate(LATENCY_BUCKETS) if seconds <= edge), len(LATENCY_BUCKETS))] += 1
            r = self._routes.get(route)
            if r is None and len(self._routes) < MAX_ROUTES:
                r = self._routes[route] = [0, 0, 0]
            if r is not None:
                r[0] += 1
                r[1] += 400 <= status < 500
                r[2] += status >= 500

    def window(self, span: timedelta, now: datetime) -> dict:
        """Totals over the last ``span``: requests, errors, slow and the histogram."""
        lo = self._minute(now - span) + 1
        hi = self._minute(now)
        total = errors = slow = 0
        hist = [0] * (len(LATENCY_BUCKETS) + 1)
        with self._lock:
            for m, b in self._buckets.items():
                if lo <= m <= hi:
                    total += b[0]; errors += b[1]; slow += b[2]
                    hist = [x + y for x, y in zip(hist, b[3])]
        return {"requests": total, "errors": errors, "slow": slow, "hist": hist}

    def route_errors(self, limit: int = 10) -> list[dict]:
        with self._lock:
            rows = [{"route": k, "requests": v[0], "client_errors": v[1], "server_errors": v[2]} for k, v in self._routes.items()
                    if v[1] or v[2]]
        rows.sort(key=lambda r: (-r["server_errors"], -r["client_errors"], r["route"]))
        return rows[:limit]

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._routes.clear()


def p95_seconds(hist: Iterable[int]) -> Optional[float]:
    """Upper edge of the bucket holding the 95th percentile (None without data; inf past the last bucket)."""
    counts = list(hist)
    n = sum(counts)
    if not n:
        return None
    need, seen = 0.95 * n, 0
    for i, c in enumerate(counts):
        seen += c
        if seen >= need:
            return LATENCY_BUCKETS[i] if i < len(LATENCY_BUCKETS) else float("inf")
    return float("inf")


def burn_rate(bad: int, total: int, allowed: float) -> Optional[float]:
    """How many times faster than 'exactly on budget' this window spends it. None when there is too little traffic."""
    if total < MIN_REQUESTS:
        return None
    return (bad / total) / allowed


def slo_summary(tracker: SloTracker, now: datetime) -> dict:
    w = tracker.window(WINDOW, now)
    n = w["requests"]
    availability = (1 - w["errors"] / n) if n else None
    allowed_errors = n * (1 - AVAILABILITY_TARGET)
    allowed_slow = n * LATENCY_ALLOWED_SLOW
    p95 = p95_seconds(w["hist"])
    return {
        "window_days": 7, "requests": n,
        "availability": availability, "availability_target": AVAILABILITY_TARGET,
        "availability_budget_left": (1 - w["errors"] / allowed_errors) if allowed_errors else None,
        "p95_seconds": None if p95 is None else (None if p95 == float("inf") else p95),
        "p95_over_range": p95 == float("inf"), "p95_target_seconds": LATENCY_LIMIT_S,
        "latency_budget_left": (1 - w["slow"] / allowed_slow) if allowed_slow else None,
        "slow_share": (w["slow"] / n) if n else None,
    }


def slo_alerts(tracker: SloTracker, now: datetime) -> list[Alert]:
    out: list[Alert] = []
    for name, field_, allowed, label in (
        ("slo_availability_burn", "errors", 1 - AVAILABILITY_TARGET, "5xx errors"),
        ("slo_latency_burn", "slow", LATENCY_ALLOWED_SLOW, "requests over 500 ms"),
    ):
        for tag, (long_, short, limit), severity in (("fast", FAST, PAGE), ("slow", SLOW, WARN)):
            lw, sw = tracker.window(long_, now), tracker.window(short, now)
            lb, sb = burn_rate(lw[field_], lw["requests"], allowed), burn_rate(sw[field_], sw["requests"], allowed)
            if lb is not None and sb is not None and lb >= limit and sb >= limit:
                hours = long_.total_seconds() / 3600
                out.append(Alert(f"{name}:{tag}", name, severity,
                                 f"{label.capitalize()} are burning the 7-day budget {lb:.1f}x too fast over the last "
                                 f"{hours:g} h (and {sb:.1f}x over the last {int(short.total_seconds() // 60)} min).",
                                 since=now))
                break           # the fast pair already says it: one alert per SLO, the worst pair first
    return out


def tenant_status(beats: list[SiteBeat], platform_alerts: list[Alert], now: datetime) -> str:
    """up | degraded | down for a tenant's public status page: down only when every site is silent."""
    if not beats:
        return "up" if not platform_alerts else "degraded"
    statuses = [site_status(b, now) for b in beats]
    if all(s == "down" for s in statuses):
        return "down"
    if any(s != "up" for s in statuses) or platform_alerts:
        return "degraded"
    return "up"
