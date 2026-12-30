"""Every number the product shows at the end, against the plant's own log (truth.py). Reads the API as a person's
screen would, and the database only to know which readings are held and over which time rows were built."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

import truth as T
from plant import CONNECTIONS, GONE, MACHINES, PlantSim

SLACK = timedelta(seconds=60)          # how late the last rows may be built after the plant's last reading


def _rows(database_url: str, sql: str, *args: Any) -> list[tuple]:
    import psycopg

    with psycopg.connect(database_url) as conn:
        return conn.execute(sql, args).fetchall()


def stored(database_url: str, cid: str) -> set[tuple[str, datetime]]:
    return {(a, ts) for a, ts in _rows(database_url, "select address, ts from connection_signal_all where "
                                                     "connection_id = %s", cid)}


def gaps(database_url: str, cid: str) -> list[T.Window]:
    return T.merged(_rows(database_url, "select started_at, ended_at from connection_gap where connection_id = %s", cid))


def check(database_url: str, api: Any, line_id: str, plant: PlantSim, connections: Mapping[str, str],
          machine_ids: Mapping[str, str]) -> dict[str, Any]:
    """``connections``: rehearsal letter -> connection id. ``machine_ids``: M01.. -> machine id."""
    log = plant.readings()
    asked = datetime.now(timezone.utc)                 # an open gap on the answer reaches at least to here
    kpis = api.call("GET", f"/lines/{line_id}/kpis", params={"days": 1})
    shown_gaps = [(_ts(g["start"]), _ts(g["end"])) for g in kpis["gaps"]]
    checks: list[T.Check] = []
    per_conn_gaps: dict[str, list[T.Window]] = {}
    held: dict[str, set] = {}
    until: dict[str, datetime] = {}
    for conn, cid in connections.items():
        per_conn_gaps[conn] = gaps(database_url, cid)
        held[conn] = stored(database_url, cid)
        health = api.call("GET", f"/connections/{cid}")["health"]
        if health.get("status") == "down" and held[conn]:   # not read since its last value: the KPIs must say so
            last_held = max(ts for _a, ts in held[conn])
            per_conn_gaps[conn] = T.merged([*per_conn_gaps[conn], (last_held, asked)])
        (end,), = _rows(database_url, "select max(ended_at) from production_run where connection_id = %s", cid)
        until[conn] = end or datetime.min.replace(tzinfo=timezone.utc)
        mine = [r for r in log if r.conn == conn]
        lost = T.lost_outside_gaps(mine, held[conn], {conn: per_conn_gaps[conn]})
        checks.append(T.Check(f"connection {conn}: every reading is held or inside a shown gap", not lost,
                              f"{len(mine)} published", f"{len(lost)} missing outside a gap" + (
                                  f", first {lost[0].address} at {lost[0].ts:%H:%M:%S}" if lost else "")))
        for a, b in per_conn_gaps[conn]:
            covered = not T.outside(a, b, shown_gaps)
            checks.append(T.Check(f"connection {conn}: gap {a:%H:%M:%S}-{b:%H:%M:%S} is shown with the KPIs",
                                  covered, "a gap", "shown" if covered else "not shown"))
        last = max(r.ts for r in mine)
        want_to = last if conn != GONE[0] else plant.t0 + timedelta(seconds=GONE[1])
        checks.append(T.Check(f"connection {conn}: numbers are built up to the plant's last reading",
                              want_to - timedelta(seconds=5) <= until[conn] <= want_to + SLACK,
                              f"{want_to:%H:%M:%S}", f"{until[conn]:%H:%M:%S}"))

    shown = {m["key"]: m for m in kpis["by_machine"]}
    since: dict[str, datetime] = {}
    events = dict(_rows(database_url, "select machine_id::text, count(*) from downtime_event where line_id = %s and "
                                      "not planned and connection_id is not null group by 1", line_id))   # live rows: the plant's log has no more
    totals = {"observed": 0.0, "down": 0.0, "good": 0, "reject": 0, "ideal": 0.0}
    for m in MACHINES:
        mid, conn = machine_ids[m.key], m.conn
        mine = [r for r in log if r.machine == m.key]
        read = [r.ts for r in mine if r.role != "fault_code" and (r.address, r.ts) in held[conn]]
        if not read:
            checks.append(T.Check(f"{m.name}: has readings", False, len(mine), 0))
            continue
        since[m.key] = min(read)
        t = T.machine(mine, since=since[m.key], until=until[conn], gaps=per_conn_gaps[conn],
                      ideal_cycle_s=m.ideal_cycle_s)
        got = shown.get(mid)
        checks += T.compare(m.name, t, {**got["inputs"], **{k: got[k] for k in (
            "availability", "performance", "quality", "oee")}} if got else {})
        checks.append(T.Check(f"{m.name} stops", t.stops == events.get(mid, 0), t.stops, events.get(mid, 0)))
        totals["observed"] += t.observed_minutes
        totals["down"] += t.down_minutes
        totals["good"] += t.good
        totals["reject"] += t.reject
        totals["ideal"] += m.ideal_cycle_s * (t.good + t.reject) / 60

    line = kpis["current"]
    run = totals["observed"] - totals["down"]
    total = totals["good"] + totals["reject"]
    want = T.MachineTruth(totals["good"], totals["reject"], 0, totals["down"], totals["observed"],
                          run / totals["observed"] if totals["observed"] else None,
                          totals["ideal"] / run if run else None, totals["good"] / total if total else None,
                          (totals["ideal"] / totals["observed"]) * (totals["good"] / total)
                          if totals["observed"] and total else None)
    checks += T.compare("line", want, {**line["inputs"], **{k: line[k] for k in (
        "availability", "performance", "quality", "oee")}})
    facts = {"since": since, "until": {m.key: until[m.conn] for m in MACHINES if m.key in since},
             "gaps": {m.key: per_conn_gaps[m.conn] for m in MACHINES}}
    checks += _weekly_review(api, line_id, log, facts) + _handovers(api, line_id, log, facts)
    checks += _not_read(api, line_id, per_conn_gaps)
    return {"checks": [c.to_json() for c in checks], "gaps": {c: [(a.isoformat(), b.isoformat()) for a, b in g]
                                                              for c, g in per_conn_gaps.items()},
            "published": len(log), "connections": {c: CONNECTIONS[c][1] for c in connections}}


def _minutes(what: str, want: float, got: Any) -> T.Check:
    return T.Check(what, got is not None and abs(want - float(got)) <= 0.15, round(want, 1), got)


def _weekly_review(api: Any, line_id: str, log: list, facts: dict) -> list[T.Check]:
    """This week's review: the shift is the only live data in it."""
    now = datetime.now(timezone.utc)
    got = api.call("GET", f"/lines/{line_id}/weekly-review", params={"week": now.date().isoformat()})["report"]
    stops, minutes = T.stops_in(log, now - timedelta(days=1), now, together=True, **facts)
    return [T.Check("weekly review stops", got.get("stops") == stops, stops, got.get("stops")),
            _minutes("weekly review unplanned minutes", minutes, got.get("unplanned_minutes"))]


def _handovers(api: Any, line_id: str, log: list, facts: dict) -> list[T.Check]:
    """The handover drafted after the shift, for the shift that was running."""
    now = datetime.now(timezone.utc)
    got = api.call("POST", f"/lines/{line_id}/handovers", json={
        "shift_name": "Rehearsal", "start_at": (now - timedelta(hours=2)).isoformat(), "end_at": now.isoformat()})
    start, end = _ts(got["start_at"]), _ts(got["end_at"])
    stops, minutes = T.stops_in(log, start, end, **facts)
    n = got["numbers"]
    return [T.Check("handover stops", n["stop_count"] == stops, stops, n["stop_count"]),
            _minutes("handover stop minutes", minutes, n["stop_minutes"])]


def _not_read(api: Any, line_id: str, per_conn_gaps: Mapping[str, list]) -> list[T.Check]:
    """Brief 358: every page that shows numbers over a stretch that was not read says so, with the machines."""
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=2)
    handover = api.call("POST", f"/lines/{line_id}/handovers", json={
        "shift_name": "Rehearsal", "start_at": start.isoformat(), "end_at": now.isoformat()})
    pages = {
        "handover": handover.get("not_read"),
        "cockpit": api.call("GET", f"/lines/{line_id}/cockpit").get("not_read"),
        "weekly review": api.call("GET", f"/lines/{line_id}/weekly-review",
                                  params={"week": now.date().isoformat()})["report"].get("not_read"),
    }
    gone = {m.name for m in MACHINES if m.conn == GONE[0]}
    checks: list[T.Check] = []
    for page, said in pages.items():
        shown = [(_ts(g["start"]), _ts(g["end"])) for g in (said or {}).get("gaps", [])]
        left = [(a, b) for gaps_ in per_conn_gaps.values() for a, b in gaps_
                if a >= start and T.outside(a, min(b, now), shown)]
        checks.append(T.Check(f"{page}: says every stretch that was not read", not left, "every gap",
                              f"{len(left)} not said"))
        missing = gone - set((said or {}).get("machines", []))
        checks.append(T.Check(f"{page}: names the machines that were not read", not missing, sorted(gone),
                              sorted((said or {}).get("machines", []))))
    return checks


def _ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def caught_up(database_url: str, plant: PlantSim, connections: Mapping[str, str]) -> bool:
    """Every reading of the connections that are still there has arrived, or is inside a gap already posted."""
    log = plant.readings()
    for conn, cid in connections.items():
        if conn == GONE[0]:
            continue
        if T.lost_outside_gaps([r for r in log if r.conn == conn], stored(database_url, cid),
                               {conn: gaps(database_url, cid)}):
            return False
    return True
