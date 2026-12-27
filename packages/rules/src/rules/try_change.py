"""Brief 347: "what if this stopped less?" asked at one machine.

No simulation here: every number comes from rules.line_sim. This module holds the fixed rules around it: whether the
data is enough to give a number at all, which of the engine's changes a plain choice means, which values were assumed,
and whether a later measurement fell inside the estimate. The same input always gives the same answer; no LLM.
These are planning estimates; nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

from typing import Any, Literal, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field

from .line_sim import CLEAR_BOTTLENECK, Change, LineModel, LineSimInputError, StopMode

MIN_PRODUCTION_DAYS = 5     # one working week of counts
MIN_STOPS = 5               # fewer occurrences do not give a stop rate and a duration worth repeating
TRY_SOURCE = (
    f"Racklore planning rule (brief 347): no estimate from fewer than {MIN_PRODUCTION_DAYS} production days or "
    f"{MIN_STOPS} stops of the kind asked about. The simulation is rules.line_sim.")
_SHOWN = 0.05               # an OEE change under this many points prints as 0.0

Kind = Literal["fewer_stops", "shorter_stop", "more_buffer"]
Verdict = Literal["gain", "unclear", "none", "loss"]
Judged = Literal["not_measured", "other_kpi", "inside", "below", "above"]


class Ask(BaseModel):
    """One plain choice about one machine."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Kind
    station: str
    reason: Optional[str] = None
    percent: int = Field(default=50, ge=1, le=100)
    parts: int = Field(default=500, ge=1, le=100_000)


class Note(BaseModel):
    """A fact for the screen to word in the reader's language."""
    model_config = ConfigDict(frozen=True)

    code: str
    params: dict[str, str | int | float] = Field(default_factory=dict)


def _note(code: str, **params: Any) -> Note:
    return Note(code=code, params=params)


def _index(model: LineModel, key: str) -> int:
    for i, s in enumerate(model.stations):
        if s.key == key:
            return i
    raise LineSimInputError(f"no station {key!r} on this line model", details={"field": "station"})


def find_stop(stops: list[StopMode], reason: Optional[str]) -> Optional[StopMode]:
    if reason is None:                              # the engine lists a station's stops with the most minutes first
        return next((m for m in stops if m.observed_events > 0), None)
    want = reason.strip().casefold()
    return next((m for m in stops
                 if want in ((m.reason_code or "").strip().casefold(), m.label.strip().casefold())), None)


def readiness(model: LineModel, ask: Ask, *, production_days: int) -> tuple[Optional[StopMode], list[Note]]:
    """The stop the question is about, and everything that is missing. Anything missing means: give no number."""
    i = _index(model, ask.station)
    station = model.stations[i]
    mode = find_stop(station.stops, ask.reason)
    missing: list[Note] = []
    if model.actual is None or model.actual.oee is None:
        missing.append(_note("no_production_counts"))
    elif production_days < MIN_PRODUCTION_DAYS:
        missing.append(_note("few_production_days", have=production_days, need=MIN_PRODUCTION_DAYS))
    if mode is None or mode.observed_events == 0:
        missing.append(_note("no_stops", machine=station.name))
    elif mode.observed_events < MIN_STOPS:
        missing.append(_note("few_stops", have=mode.observed_events, need=MIN_STOPS, reason=mode.label))
    for s in model.stations:
        if s.sources.get("cycle_seconds", "").startswith("default"):
            missing.append(_note("no_cycle_time", machine=s.name))
    if ask.kind == "more_buffer" and i >= len(model.buffers):
        missing.append(_note("no_buffer_after", machine=station.name))
    return mode, missing


def changes_for(model: LineModel, ask: Ask, mode: StopMode) -> list[Change]:
    i = _index(model, ask.station)
    if ask.kind == "more_buffer":
        return [Change(kind="buffer", buffer_index=i, capacity=model.buffers[i] + ask.parts)]
    return [Change(kind="reduce_stop", station=ask.station, reason_code=mode.reason_code or mode.label,
                   reduction=ask.percent / 100, target="frequency" if ask.kind == "fewer_stops" else "duration")]


def assumed(model: LineModel, *, saved_version: Optional[int], kind: Optional[Kind] = None) -> list[Note]:
    """Every value the answer rests on that nobody measured at that machine."""
    out = [_note("draft_model") if saved_version is None else _note("saved_model", version=saved_version)]
    if kind == "more_buffer":                       # rules.line_sim starts every buffer half full
        out.append(_note("buffers_start_half_full"))
    if model.buffers:
        out.append(_note("buffers_entered") if any(model.buffers) else _note("buffers_none"))
    for code, where, test in (
        ("cycle_from_line", "cycle_seconds", lambda t: t.startswith("data: the line's")),
        ("cycle_from_performance", "cycle_seconds", lambda t: "/ performance" in t),
        ("scrap_zero", "scrap_rate", lambda t: t.startswith("default")),
    ):
        names = [s.name for s in model.stations if test(s.sources.get(where, ""))]
        if names:
            out.append(_note(code, machines=", ".join(names)))
    if any(m.startswith("Planned production minutes") for m in model.missing):
        out.append(_note("week_placeholder", minutes=model.planned_minutes_per_week))
    return out


def gain_verdict(p10: float, p90: float) -> Verdict:
    """What an OEE change range (points) lets us say."""
    if p90 <= -_SHOWN:
        return "loss"
    if p90 < _SHOWN:
        return "none"
    return "gain" if p10 >= _SHOWN else "unclear"


def next_holder(station: str, after: tuple[str, str, float]) -> Optional[tuple[str, str]]:
    """The other machine that would clearly limit the line after the change, if there is one."""
    key, name, share = after
    return (key, name) if key != station and share >= CLEAR_BOTTLENECK else None


def judge(p10: float, p90: float, impact: Optional[Mapping[str, Any]]) -> Judged:
    """Where the measured OEE change (rules.project_impact) fell against the estimate's P10 to P90."""
    if not impact or impact.get("label") == "not_enough_data" or impact.get("delta_points") is None:
        return "not_measured"
    if impact.get("kpi") != "oee":
        return "other_kpi"
    d = float(impact["delta_points"])
    return "below" if d < p10 else "above" if d > p90 else "inside"
