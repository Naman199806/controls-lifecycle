"""What a collector's API key may call (brief 370).

A collector key carries ``ingest:write`` (and usually ``jobs:read``). Many routes people use to import files need
``ingest:write`` too, so a key taken from a plant PC could change plant data through them. A key that holds no other
scope is now held to the routes the collector itself calls; a key with any further scope is decided by its scopes, as
before. A route the collector starts to use is added here. ``/ingest/file`` reads a file and answers without
storing anything, and collector keys have always been accepted there.

Brief 371: a key may name the lines it serves. Such a key is held to those lines inside each route (api.key_lines),
and a route that cannot be tied to a line is not open to it at all.
"""
from __future__ import annotations

COLLECTOR_SCOPES = frozenset({"ingest:write", "jobs:read"})

COLLECTOR_ROUTES = frozenset(filter(None, (line.strip() for line in """
    POST /collector/samples
    POST /collector/events
    POST /collector/heartbeat
    GET /collector/connections
    GET /connections/{connection_id}/collector/map
    POST /connections/{connection_id}/collector/browse
    POST /connections/{connection_id}/collector/signals
    POST /connections/{connection_id}/collector/gaps
    POST /connections/{connection_id}/collector/health
    GET /collector/watchlist
    GET /collector/alarm-map
    POST /collector/fleet/checkin
    POST /collector/fleet/diagnostics/{request_id}
    GET /collector/releases/latest
    GET /collector/releases/{version}/collector.exe
    POST /ingest/file
    POST /jobs/ingest
    GET /jobs/{job_id}
""".splitlines())))


#: Reads any controller file and answers with what is in it: nothing there belongs to a line.
NOT_FOR_TIED_KEYS = frozenset({"POST /ingest/file"})


def is_collector_key(kind: str, scopes: frozenset[str]) -> bool:
    return kind == "service" and bool(scopes) and scopes <= COLLECTOR_SCOPES


def allowed(method: str, route: str, *, tied: bool = False) -> bool:
    name = f"{'GET' if method == 'HEAD' else method} {route}"
    return name in COLLECTOR_ROUTES and not (tied and name in NOT_FOR_TIED_KEYS)


__all__ = ["COLLECTOR_ROUTES", "COLLECTOR_SCOPES", "NOT_FOR_TIED_KEYS", "allowed", "is_collector_key"]
