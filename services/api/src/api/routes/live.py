"""Live line status (read-only): what is running, stopped or faulted right now, and why.

GET /lines/{line_id}/live   per machine: current state, since when, stop reason, today's running %,
                            stops today, and the last 30 values of its watched parameters.

Data comes from the live collectors (OPC UA, brief 85; MQTT / Sparkplug B, brief 86) through
`store.live` (current state + downtime events) and `store.process_params` (samples). Every number is
plain arithmetic over stored events: no rules engine verdict, no LLM. Nothing here writes anywhere.

Cheap by design: one machine page (<= 100 machines), one state query, one downtime query for the
window, and per machine one parameter list + at most `params` sample reads of 30 rows each.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["live"])

REFRESH_SECONDS = 10
MAX_MACHINES = 100
MAX_PARAMS = 8
DEFAULT_PARAMS = 4
POINTS = 30
STALE_AFTER = timedelta(minutes=5)
MAX_DAY_BACK = timedelta(hours=48)
RUNNING_BASIS = ("Share of the window (day start to now) not inside a stopped or faulted event. "
                 "Idle time counts as available, not as running down.")

State = Literal["running", "stopped", "faulted", "idle", "unknown"]
LABELS = {"running": "Running", "stopped": "Stopped", "faulted": "Faulted", "idle": "Idle",
          "unknown": "No live data"}
DOWN_STATES = frozenset({"stopped", "faulted"})


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


# ---- schemas ------------------------------------------------------------------------------

class LiveRef(BaseModel):
    id: UUID
    name: str


class LivePoint(BaseModel):
    ts: datetime
    value: float


class LiveParameter(BaseModel):
    id: UUID
    name: str
    unit: Optional[str]
    status: str = Field(description="Last SPC status (in_control, drifting, out_of_spec, insufficient_data)")
    lsl: Optional[float]
    usl: Optional[float]
    last_value: Optional[float]
    last_ts: Optional[datetime]
    values: list[LivePoint] = Field(description="Newest values, oldest first (at most 30)")


class LiveMachine(BaseModel):
    id: UUID
    name: str
    href: str
    state: State
    state_label: str = Field(description="State as text (the UI never relies on colour alone)")
    since: Optional[datetime] = Field(description="When the current state started")
    duration_seconds: Optional[int] = Field(description="Time in the current state")
    reason_code: Optional[str] = Field(description="Stop / fault reason code (null while running)")
    reason_text: Optional[str]
    source: Optional[Literal["opcua", "mqtt"]] = Field(description="Collector that reported the state")
    last_seen: Optional[datetime] = Field(description="Last sample or event from a collector")
    stale: bool = Field(description=f"No data for more than {int(STALE_AFTER.total_seconds() // 60)} minutes")
    running_pct_today: Optional[float] = Field(description="0..1, see running_basis; null without live data")
    downtime_minutes_today: Optional[float]
    stops_today: int
    parameters: list[LiveParameter]
    not_known: bool = False      # brief 363: its state is in the values the collector is still sending


class LiveCounts(BaseModel):
    running: int
    stopped: int
    faulted: int
    idle: int
    unknown: int


class LiveLineOut(BaseModel):
    line: LiveRef
    as_of: datetime
    day_start: datetime
    refresh_seconds: int = Field(description="How often a client should poll")
    live_connected: bool = Field(description="False until the live store (collector upload API) is available")
    counts: LiveCounts
    running_basis: str
    machines: list[LiveMachine]


# ---- helpers (pure) -------------------------------------------------------------------------

def _day_start(raw: Optional[str], now: datetime) -> datetime:
    if raw is None:
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        d = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, "day_start must be an ISO 8601 date-time (the plant's local midnight)") from None
    d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    if d > now or now - d > MAX_DAY_BACK:
        raise HTTPException(422, "day_start must be within the last 48 hours")
    return d


def downtime_minutes(intervals: list[tuple[datetime, Optional[datetime]]], start: datetime,
                     end: datetime) -> tuple[float, int]:
    """Minutes of [start, end] covered by the union of intervals (open = until end), and how many touch it."""
    clipped = sorted((max(a, start), min(b or end, end)) for a, b in intervals if a < end and (b is None or b > start))
    clipped = [(a, b) for a, b in clipped if b > a]
    total, cur_a, cur_b = 0.0, None, None
    for a, b in clipped:
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                total += (cur_b - cur_a).total_seconds()
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        total += (cur_b - cur_a).total_seconds()
    return round(total / 60.0, 2), len(clipped)


def _live_store() -> Any:
    import store

    live = getattr(store, "live", None)
    return live if live is not None and hasattr(live, "machine_states") else None


def _parameters(s: Any, machine_id: UUID, n: int) -> list[LiveParameter]:
    if n <= 0:
        return []
    from store import process_params

    params = [p for p in process_params.list_parameters(s, machine_id, limit=50).items if p.last_ts is not None]
    params.sort(key=lambda p: (p.last_ts, p.name), reverse=True)
    out = []
    for p in params[:n]:
        pts = process_params.load_samples(s, p.id, limit=POINTS)
        out.append(LiveParameter(id=p.id, name=p.name, unit=p.unit, status=p.status, lsl=p.lsl, usl=p.usl,
                                 last_value=pts[-1][1] if pts else p.last_value,
                                 last_ts=pts[-1][0] if pts else p.last_ts,
                                 values=[LivePoint(ts=t, value=v) for t, v in pts]))
    return out


# ---- route ----------------------------------------------------------------------------------

NOT_KNOWN_LABEL = "Not known yet"                        # brief 363: the backlog has not arrived, the old state is not now




@router.get("/lines/{line_id}/live", response_model=LiveLineOut)
def line_live(line_id: UUID,
              params: int = Query(default=DEFAULT_PARAMS, ge=0, le=MAX_PARAMS,
                                  description="Watched parameters per machine (newest data first)"),
              day_start: Optional[str] = Query(default=None, description="Start of 'today' (ISO 8601, the plant's "
                                                                         "local midnight); default 00:00 UTC"),
              principal=Depends(require("plant:read"))) -> LiveLineOut:
    import store

    now = _now()
    start = _day_start(day_start, now)
    live = _live_store()
    with tenant_db(principal) as s:
        line = store.lines.get(s, line_id)                 # 404 for another tenant's line
        machines = list(store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items)
        ids = [m.id for m in machines]
        states = live.machine_states(s, ids) if live is not None and ids else {}
        downs = live.downtime_between(s, ids, start, now) if live is not None and ids else []
        params_by = {m.id: _parameters(s, m.id, params) for m in machines}
        ask = getattr(live, "not_known", None)
        not_known = ask(s, ids) if ask is not None and ids else set()

    by_machine: dict[str, list[tuple[datetime, Optional[datetime]]]] = {}
    for d in downs:
        if d.state in DOWN_STATES:
            by_machine.setdefault(str(d.machine_id), []).append((d.started_at, d.ended_at))
    window_min = max((now - start).total_seconds() / 60.0, 0.0)

    out: list[LiveMachine] = []
    for m in machines:
        st = states.get(m.id) or states.get(str(m.id))
        params_out = params_by[m.id]
        if st is None:
            last = max((p.last_ts for p in params_out if p.last_ts), default=None)
            out.append(LiveMachine(id=m.id, name=m.name, href=f"/machines/{m.id}", state="unknown",
                                   state_label=NOT_KNOWN_LABEL if m.id in not_known else LABELS["unknown"], since=None, duration_seconds=None, reason_code=None,
                                   reason_text=None, source=None, last_seen=last,
                                   stale=last is None or now - last > STALE_AFTER, running_pct_today=None,
                                   downtime_minutes_today=None, stops_today=0, parameters=params_out,
                                   not_known=m.id in not_known))
            continue
        state = st.state if st.state in LABELS else "unknown"
        down, stops = downtime_minutes(by_machine.get(str(m.id), []), start, now)
        seen = max([x for x in (st.last_seen, st.since, *(p.last_ts for p in params_out)) if x], default=None)
        pct = round(max(window_min - down, 0.0) / window_min, 4) if window_min > 0 else None
        out.append(LiveMachine(
            id=m.id, name=m.name, href=f"/machines/{m.id}", state=state, state_label=LABELS[state], since=st.since,
            duration_seconds=max(int((now - st.since).total_seconds()), 0),
            reason_code=st.reason_code if state != "running" else None,
            reason_text=st.reason_text if state != "running" else None,
            source=st.source if st.source in ("opcua", "mqtt") else None, last_seen=seen,
            stale=seen is None or now - seen > STALE_AFTER, running_pct_today=pct, downtime_minutes_today=down,
            stops_today=stops, parameters=params_out))

    counts = {k: 0 for k in LABELS}
    for m in out:
        counts[m.state] += 1
    return LiveLineOut(line=LiveRef(id=line.id, name=line.name), as_of=now, day_start=start,
                       refresh_seconds=REFRESH_SECONDS, live_connected=live is not None,
                       counts=LiveCounts(**counts), running_basis=RUNNING_BASIS, machines=out)


__all__ = ["downtime_minutes", "router"]
