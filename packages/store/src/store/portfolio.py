"""Every plant at a glance (brief 301): what the portfolio page reads, and the pure like-for-like comparison.

Read-only toward plant systems; no model decides anything. Lines and plants are compared, never people: nothing here
reads or returns a person. Everything under tenant RLS.

The comparison rules (pure, below ``compare``):
* A line is ranked only when it is on the current KPI library definition, has data, has trusted data and its data is
  fresh. Otherwise it is *marked* with the reason and left out of the ranking and the plant figures, never hidden.
* A plant's OEE is the formula over the summed parts of its comparable lines (availability = sum run / sum planned,
  performance = sum ideal / sum run, quality = sum good / sum total; brief 273), never an average of percentages.
* Ties share a rank (1, 1, 3).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import rows
from .session import TenantSession

MAX_LINES = 200                                        # one request; more is reported as truncated
WEEK_WINDOWS = (4, 13)
STALE_AFTER = timedelta(hours=48)                      # no reading, run or stop for two days
CRITICAL_PRIORITIES = ("urgent",)                      # ticket.priority that counts as critical work
PART_KEYS = ("planned_production_minutes", "run_minutes", "ideal_minutes", "good_count", "total_count")


# ---- reads -----------------------------------------------------------------------------------------------------------

def critical_open(s: TenantSession, line_ids: Sequence[UUID]) -> dict[str, int]:
    """Open critical tickets per line. Restricted tickets are not counted, as in the weekly review (212)."""
    if not line_ids:
        return {}
    got = rows(s, "select line_id, count(*) as n from ticket where line_id = any(:ids) and not restricted "
                  "and priority = any(:pri) and status not in ('done', 'verified') group by line_id",
               ids=list(line_ids), pri=list(CRITICAL_PRIORITIES))
    return {str(r.line_id): int(r.n) for r in got}


def last_data(s: TenantSession, line_ids: Sequence[UUID]) -> dict[str, datetime]:
    """The newest production row, stop or live reading per line (its machines' live sources included)."""
    if not line_ids:
        return {}
    got = rows(s, """
        select line_id, max(at) as at from (
          select line_id, max(coalesce(ended_at, started_at)) as at from production_run
            where line_id = any(:ids) group by line_id
          union all
          select line_id, max(coalesce(ended_at, started_at)) from downtime_event
            where line_id = any(:ids) group by line_id
          union all
          select m.line_id, max(ls.last_seen) from live_source ls join machine m on m.id = ls.machine_id
            where m.line_id = any(:ids) group by m.line_id
        ) x where at is not null group by line_id""", ids=list(line_ids))
    return {str(r.line_id): r.at for r in got}


def definitions(s: TenantSession, line_ids: Sequence[UUID]) -> dict[str, str]:
    """The KPI definition each line's newest stored OEE week was computed with (``parts.definition_id``).

    A line with no stamp is absent: ``compare`` treats it as being on the current definition, which is what every
    value computed by the live library is."""
    if not line_ids:
        return {}
    got = rows(s, "select distinct on (owner_id) owner_id, parts ->> 'definition_id' as d from kpi_value "
                  "where kpi_key = 'oee' and owner_kind = 'line' and grain = 'week' and owner_id = any(:ids) "
                  "order by owner_id, period_start desc", ids=list(line_ids))
    return {str(r.owner_id): r.d for r in got if r.d}


# ---- the comparison (pure) -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LineIn:
    """One line's facts for the portfolio, as the API gathered them. ``weeks`` is oldest first, this week last."""
    line_id: str
    line_name: str
    plant_id: str
    plant_name: str
    sample: bool
    has_data: bool
    trust_reasons: tuple[str, ...]
    oee: Optional[float]                               # ratio 0..1 of the latest finished week
    weeks: tuple[Optional[float], ...]                 # OEE ratio per week, up to 13
    week_parts: tuple[Mapping[str, float], ...]        # the OEE inputs of each of ``weeks`` (PART_KEYS)
    top_loss: Optional[tuple[str, float]]              # (label, stop minutes) of the biggest loss of the week
    critical_open: int
    last_data_at: Optional[datetime]
    definition_id: Optional[str]                       # None: the current library definition


@dataclass(frozen=True)
class Mark:
    kind: str                                          # definition | stale | untrusted | no_data
    reason: str


@dataclass(frozen=True)
class LineOut:
    base: LineIn
    marks: tuple[Mark, ...]
    rank: Optional[int]
    freshness: str                                     # fresh | stale | none

    @property
    def comparable(self) -> bool:
        return not self.marks


@dataclass(frozen=True)
class PlantOut:
    plant_id: str
    plant_name: str
    lines: tuple[LineOut, ...]
    oee: Optional[float]
    weeks: tuple[Optional[float], ...]
    rank: Optional[int]
    top_loss: Optional[tuple[str, float]]
    critical_open: int
    last_data_at: Optional[datetime]
    marks: tuple[Mark, ...] = field(default_factory=tuple)

    @property
    def ranked_lines(self) -> int:
        return sum(1 for x in self.lines if x.comparable)


def _ago(then: datetime, now: datetime) -> str:
    gap = now - then
    if gap < timedelta(hours=1):
        return "less than an hour ago"
    if gap < timedelta(days=2):
        return f"{int(gap.total_seconds() // 3600)} hours ago"
    return f"{gap.days} days ago"


def freshness(last: Optional[datetime], now: datetime) -> str:
    if last is None:
        return "none"
    return "stale" if now - last > STALE_AFTER else "fresh"


def line_marks(f: LineIn, *, current_definition: str, now: datetime) -> tuple[Mark, ...]:
    """Why a line is not ranked. Empty means it is compared like for like."""
    marks: list[Mark] = []
    if not f.has_data:
        marks.append(Mark("no_data", "No data for the week"))
    elif f.trust_reasons:
        marks.append(Mark("untrusted", "Data not yet trusted: " + "; ".join(f.trust_reasons)))
    if f.definition_id is not None and f.definition_id != current_definition:
        marks.append(Mark("definition", f"Different KPI definition ({f.definition_id}, the library is on {current_definition})"))
    state = freshness(f.last_data_at, now)
    if state == "stale" and f.last_data_at is not None:
        marks.append(Mark("stale", f"Stale data: the last reading was {_ago(f.last_data_at, now)}"))
    elif state == "none" and f.has_data:
        marks.append(Mark("stale", "Stale data: no reading found for this line"))
    return tuple(marks)


def _parts_oee(parts: Sequence[Mapping[str, float]]) -> Optional[float]:
    got = [p for p in parts if p]
    planned = sum(p.get("planned_production_minutes", 0.0) for p in got)
    run = sum(p.get("run_minutes", 0.0) for p in got)
    ideal = sum(p.get("ideal_minutes", 0.0) for p in got)
    good = sum(p.get("good_count", 0.0) for p in got)
    total = sum(p.get("total_count", 0.0) for p in got)
    if planned <= 0 or run <= 0 or total <= 0:
        return None
    return round((run / planned) * (ideal / run) * (good / total), 6)


def _series(lines: Sequence[LineIn], span: int) -> tuple[Optional[float], ...]:
    """The OEE of these lines over each of the last ``span`` weeks, oldest first, from their summed parts."""
    out = []
    for back in range(span, 0, -1):
        out.append(_parts_oee([f.week_parts[len(f.week_parts) - back] for f in lines if len(f.week_parts) >= back]))
    return tuple(out)


def _rank(values: Sequence[tuple[str, Optional[float]]]) -> dict[str, int]:
    """Competition ranking, highest first: 1, 1, 3. None is not ranked."""
    got = sorted(((k, v) for k, v in values if v is not None), key=lambda kv: (-kv[1], kv[0]))
    out: dict[str, int] = {}
    for i, (k, v) in enumerate(got):
        out[k] = out[got[i - 1][0]] if i and got[i - 1][1] == v else i + 1
    return out


def _top_loss(lines: Sequence[LineIn]) -> Optional[tuple[str, float]]:
    totals: dict[str, float] = {}
    for f in lines:
        if f.top_loss:
            totals[f.top_loss[0]] = totals.get(f.top_loss[0], 0.0) + f.top_loss[1]
    if not totals:
        return None
    label, minutes = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    return label, round(minutes, 1)


def compare(lines: Sequence[LineIn], *, current_definition: str, now: datetime, weeks: int) -> tuple[list[PlantOut], list[LineOut]]:
    """Plants and lines with ranks, marks and figures over ``weeks`` (4 or 13) weeks. Plants sorted by name, lines by
    plant then rank (unranked last, by name)."""
    marked = [LineOut(f, line_marks(f, current_definition=current_definition, now=now), None,
                      freshness(f.last_data_at, now)) for f in lines]
    ranks = _rank([(x.base.line_id, x.base.oee) for x in marked if x.comparable])
    marked = [LineOut(x.base, x.marks, ranks.get(x.base.line_id), x.freshness) for x in marked]

    plants: dict[str, list[LineOut]] = {}
    for x in marked:
        plants.setdefault(x.base.plant_id, []).append(x)

    drafts = []
    for pid, mine in plants.items():
        ok = [x for x in mine if x.comparable]
        series = _series([x.base for x in ok], weeks)
        current = _parts_oee([x.base.week_parts[-1] for x in ok if x.base.week_parts]) if ok else None
        marks = ()
        if not ok:
            marks = (Mark("no_comparable", "No line of this plant can be compared yet"),)
        elif len(ok) < len(mine):
            marks = (Mark("partial", f"{len(mine) - len(ok)} of {len(mine)} lines left out of the plant figure"),)
        drafts.append((pid, mine, current, series, marks))
    plant_ranks = _rank([(pid, cur) for pid, _, cur, _, _ in drafts])
    out = []
    for pid, mine, current, series, marks in sorted(drafts, key=lambda d: (d[1][0].base.plant_name, d[0])):
        seen = [x.base.last_data_at for x in mine if x.base.last_data_at]
        out.append(PlantOut(plant_id=pid, plant_name=mine[0].base.plant_name, lines=tuple(mine), oee=current, weeks=series,
                            rank=plant_ranks.get(pid), top_loss=_top_loss([x.base for x in mine if x.comparable]),
                            critical_open=sum(x.base.critical_open for x in mine), last_data_at=max(seen) if seen else None,
                            marks=marks))
    ordered = sorted(marked, key=lambda x: (x.base.plant_name, x.rank is None, x.rank or 0, x.base.line_name, x.base.line_id))
    return out, ordered


def change_points(values: Sequence[Optional[float]], window: int) -> Optional[float]:
    """OEE points gained (+) or lost (-) from the first to the last week of the last ``window`` weeks; None if either
    end has no value."""
    tail = list(values)[-window:]
    if len(tail) < 2 or tail[0] is None or tail[-1] is None:
        return None
    return round((tail[-1] - tail[0]) * 100, 1)


def csv_cell(value: Any) -> str:
    """One CSV field. A name that starts with = + - @ would run as a formula in a spreadsheet: it gets a leading '."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"'


__all__ = ["CRITICAL_PRIORITIES", "LineIn", "LineOut", "MAX_LINES", "Mark", "PART_KEYS", "PlantOut", "STALE_AFTER",
           "WEEK_WINDOWS", "change_points", "compare", "critical_open", "csv_cell", "definitions", "freshness",
           "last_data", "line_marks"]
