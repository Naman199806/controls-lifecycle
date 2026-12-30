"""Per-tenant pilot health (brief 279): fixed rules over counts, no AI.

One row per tenant: are the connections fresh, when did the collector last report, how many errors, how fast are
the pages, and are old raw readings removed on time (brief 322). The status is the worst of the parts, and each part says
why in one line so an operator can act.
Read-only toward the plant: everything read is our own copy.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

STALE_AFTER = timedelta(minutes=15)  # an `on` connection with no data for this long is stale
DOWN_AFTER = timedelta(hours=1)  # ... and this long is down
COLLECTOR_OFFLINE_AFTER = timedelta(minutes=30)
ERROR_RATE_WARN = 0.02
ERROR_RATE_BAD = 0.10
MIN_REQUESTS_FOR_RATE = 20  # a rate over a handful of requests is noise
RETENTION_SLACK = timedelta(hours=26)  # the cleanup runs daily; past one missed run plus two hours it is behind

_ORDER = {"ok": 0, "warn": 1, "bad": 2, "unknown": 0}


def connection_state(status: str, last_seen: Optional[datetime], now: datetime) -> str:
    """fresh | stale | down | idle (not switched on) for one connection."""
    if status != "on":
        return "idle"
    if last_seen is None:
        return "down"
    age = now - last_seen
    return "fresh" if age < STALE_AFTER else ("stale" if age < DOWN_AFTER else "down")


@dataclass(frozen=True)
class Part:
    status: str  # ok | warn | bad | unknown
    line: str


def connections_part(rows: list[dict], now: datetime) -> tuple[Part, dict]:
    states = [connection_state(r["status"], r.get("last_seen"), now) for r in rows]
    on = [s for s in states if s != "idle"]
    counts = {"on": len(on), "fresh": on.count("fresh"), "stale": on.count("stale"), "down": on.count("down")}
    seen = [r["last_seen"] for r in rows if r.get("last_seen") and r["status"] == "on"]
    counts["newest_seen"] = max(seen) if seen else None
    if not on:
        return Part("unknown", "No connection switched on."), counts
    if counts["down"]:
        return Part("bad", f"{counts['down']} of {len(on)} connections down (no data for over an hour)."), counts
    if counts["stale"]:
        return Part("warn", f"{counts['stale']} of {len(on)} connections stale (no data for 15 minutes)."), counts
    return Part("ok", f"All {len(on)} connections fresh."), counts


def collector_part(last_seen: Optional[datetime], has_collector: bool, now: datetime) -> Part:
    if not has_collector:
        return Part("unknown", "No collector registered.")
    if last_seen is None or now - last_seen >= COLLECTOR_OFFLINE_AFTER:
        return Part("bad", "Collector offline: nothing received for over 30 minutes."
                    if last_seen else "Collector registered but has never reported.")
    return Part("ok", "Collector reporting.")


def errors_part(stats: dict, error_reports: int) -> Part:
    rate, n = stats["error_rate"], stats["requests"]
    if n >= MIN_REQUESTS_FOR_RATE and rate >= ERROR_RATE_BAD:
        return Part("bad", f"{rate:.0%} of {n} requests failed.")
    if (n >= MIN_REQUESTS_FOR_RATE and rate >= ERROR_RATE_WARN) or error_reports:
        return Part("warn", f"{stats['errors']} failed requests, {error_reports} error reports since the API started.")
    return Part("ok", "No errors reported.")


def pages_part(stats: dict) -> Part:
    slow = [s for s in stats["slowest"] if s["slow"]]
    if slow:
        return Part("warn", f"{slow[0]['route']} is slow (p95 {slow[0]['p95_ms'] / 1000:.1f}s).")
    return Part("ok", "Pages are quick.")


def retention_part(r: Optional[dict], now: datetime) -> Part:
    """``r``: one row of ``store.timeseries.retention_health``. Imported history files are not part of it."""
    if r is None:
        return Part("unknown", "Retention was not read.")
    stray = r["default_rows"]
    live = r.get("live_oldest")                      # only set when past the setting by more than the slack (brief 376)
    if live is not None:
        days = max((now - live).days, 0)
        return Part("bad", f"Retention is behind: oldest live value is {days} days old; the setting is "
                           f"{r['raw_days']} {'day' if r['raw_days'] == 1 else 'days'}.")
    where = f" {stray} {'row' if stray == 1 else 'rows'} in the default partition." if stray else ""
    if r["oldest"] is None:
        return Part("ok", "No raw readings held." + where)
    age = now - r["oldest"]
    days = max(age.days, 0)
    line = (f"oldest raw reading is {days} {'day' if days == 1 else 'days'} old; "
            f"the setting is {r['raw_days']} {'day' if r['raw_days'] == 1 else 'days'}.")
    if age > timedelta(days=r["raw_days"]) + RETENTION_SLACK:
        return Part("bad", "Retention is behind: " + line + where)
    return Part("ok", line[0].upper() + line[1:] + where)


def tenant_health(tenant: dict, connections: list[dict], collector_last_seen: Optional[datetime], has_collector: bool,
                  stats: dict, error_reports: int, now: Optional[datetime] = None,
                  retention: Optional[dict] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    conn, counts = connections_part(connections, now)
    parts = {"connections": conn, "collector": collector_part(collector_last_seen, has_collector, now),
             "errors": errors_part(stats, error_reports), "pages": pages_part(stats),
             "retention": retention_part(retention, now)}
    worst = max(parts.values(), key=lambda p: _ORDER[p.status]).status
    status = "ok" if worst == "unknown" else worst
    return {"tenant_id": str(tenant["id"]), "name": tenant["name"], "status": status,
            "parts": {k: {"status": p.status, "line": p.line} for k, p in parts.items()},
            "connections": counts, "collector_last_seen": collector_last_seen,
            "requests": stats["requests"], "error_rate": stats["error_rate"], "slowest": stats["slowest"],
            "error_reports": error_reports,
            "retention": {"raw_days": retention and retention["raw_days"],
                          "oldest_reading": retention and min(
                              filter(None, (retention["oldest"], retention.get("live_oldest"))), default=None),
                          "default_rows": retention["default_rows"] if retention else 0}}


def retention_health(session: Any) -> list[dict]:
    from store import timeseries

    return timeseries.retention_health(session)


# ---- reads (plain SQL: this brief owns no store module; see the PR's integration notes) ----------------------------

def load_rows(session: Any, limit: int = 200) -> list[dict]:
    """Every tenant with its connections, newest collector contact and retention figures. ``session`` is a store
    ServiceSession."""
    from sqlalchemy import text
    conn = session.conn if hasattr(session, "conn") else session
    tenants = conn.execute(text("select id, name from tenant order by created_at desc limit :n"), {"n": limit}).mappings().all()
    kept = {r["tenant_id"]: r for r in retention_health(session)}
    out = []
    for t in tenants:
        tid = str(t["id"])
        cons = conn.execute(text("select status, last_seen from connection where tenant_id = :t"), {"t": tid}).mappings().all()
        live = conn.execute(text("select count(*) as n, max(last_seen) as seen from live_source where tenant_id = :t"),
                            {"t": tid}).mappings().one()
        out.append({"tenant": {"id": tid, "name": t["name"]}, "connections": [dict(c) for c in cons],
                    "collector_last_seen": live["seen"], "has_collector": bool(live["n"]), "retention": kept.get(tid)})
    return out


__all__ = ["connection_state", "load_rows", "tenant_health"]
