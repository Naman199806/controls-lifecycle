"""Case study metrics (brief 136): which of a pilot's results a public case study may show.

The rule, fixed and cited (``CASE_STUDY_SOURCE``):

* Only MEASURED results are shown: counts and times read from the plant's own records (CMMS work orders, MES
  production counts) or a result a person at the plant confirmed. Estimates are never shown: an avoided stop is a
  counterfactual, and money is a measured quantity priced at an assumed cost per hour.
* Every shown result carries its DATA WINDOW (first and last day, at least ``MIN_WINDOW_DAYS``) and its SOURCE record.
  A before/after result carries the before window too.
* Median time to fix needs at least ``MIN_REPAIRS_EACH_SIDE`` closed corrective repairs on each side; fewer and the
  median is not shown (one long repair would swing it).
* An OEE change comes from a done project's ``rules.project_impact`` result; "not enough data" is not a number.
* The words of the study (title, summary) may only use numbers a shown metric carries (value, before, after, the
  window's day count or year), and an anonymized study must not name the plant or its lines.
* Only an approved study, from a tenant that is not a demo, with at least one shown metric and an approval record,
  may be published.

No LLM, no randomness, no I/O. This decides what a marketing page may say; it never says a part is compatible or
safe to install.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

from pydantic import BaseModel, ConfigDict, model_validator

RULE_VERSION = "case-study-1"
MIN_WINDOW_DAYS = 7
MIN_REPAIRS_EACH_SIDE = 5
MAX_SHOWN = 12
MIN_NAME_CHARS = 3
CASE_STUDY_SOURCE = (
    "Racklore case study rule " + RULE_VERSION + ": a case study shows only measured results (CMMS work orders, MES "
    "production counts, or a result a person at the plant confirmed), each with its data window of at least "
    f"{MIN_WINDOW_DAYS} days and its source record. Estimates, avoided-stop counterfactuals and money priced at an "
    f"assumed cost per hour are never shown. Median time to fix needs {MIN_REPAIRS_EACH_SIDE} closed corrective repairs "
    "on each side; OEE change follows rules.project_impact (minimum 10 production days each side).")

Basis = Literal["measured", "estimate"]
KEYS = ("faults_solved", "median_time_to_fix", "repeat_stops", "discontinued_parts", "oee_change")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Window(_Frozen):
    """Inclusive first and last day of the data a number was measured on."""
    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> "Window":
        if self.end < self.start:
            raise ValueError("a data window ends on or after its start")
        return self

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


class CaseMetric(_Frozen):
    key: str
    label: str
    value: float
    unit: str
    basis: Basis
    window: Optional[Window]
    source: str
    before: Optional[float] = None
    after: Optional[float] = None
    before_window: Optional[Window] = None
    evidence: tuple[str, ...] = ()
    note: str = ""


class Exclusion(_Frozen):
    key: str
    label: str
    reason: str


class Selection(_Frozen):
    shown: list[CaseMetric]
    excluded: list[Exclusion]
    source: str = CASE_STUDY_SOURCE
    rule_version: str = RULE_VERSION


# ---- the rule -----------------------------------------------------------------------------------------

def check_metric(m: CaseMetric) -> Optional[str]:
    """None when the metric may be shown, else the reason it may not."""
    if m.basis != "measured":
        return "an estimate, not a measurement; case studies show measured results only"
    if m.window is None:
        return "no data window; every shown number says when it was measured"
    if m.window.days < MIN_WINDOW_DAYS:
        return f"data window shorter than {MIN_WINDOW_DAYS} days"
    if not m.source.strip():
        return "no source record"
    for v in (m.value, m.before, m.after):
        if v is not None and not math.isfinite(v):
            return "not a finite number"
    if (m.before is None) != (m.after is None):
        return "a before/after result needs both sides"
    if m.before is None and m.value < 0:
        return "a count cannot be negative"
    if m.before is not None:
        if m.before_window is None:
            return "a before/after result needs its before window"
        if m.before_window.days < MIN_WINDOW_DAYS:
            return f"before window shorter than {MIN_WINDOW_DAYS} days"
    return None


def select_metrics(candidates: Iterable[CaseMetric | Exclusion]) -> Selection:
    """The metrics a study may show, in order, each key once, and every left-out candidate with its reason."""
    shown: list[CaseMetric] = []
    excluded: list[Exclusion] = []
    seen: set[str] = set()
    for c in candidates:
        if isinstance(c, Exclusion):
            excluded.append(c)
            continue
        reason = check_metric(c)
        if reason is None and c.key in seen:
            reason = "already shown from another record"
        if reason is None and len(shown) >= MAX_SHOWN:
            reason = f"a one-page study shows at most {MAX_SHOWN} results"
        if reason is None:
            shown.append(c)
            seen.add(c.key)
        else:
            excluded.append(Exclusion(key=c.key, label=c.label, reason=reason))
    return Selection(shown=shown, excluded=excluded)


# ---- the metrics ---------------------------------------------------------------------------------------

def median(values: Sequence[float]) -> float:
    if not values:
        raise ValueError("median of nothing")
    v = sorted(float(x) for x in values)
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else (v[mid - 1] + v[mid]) / 2


def _r(x: float) -> float:
    return round(float(x), 2)


def faults_solved(count: int, *, window: Window, source: str, evidence: Sequence[str] = ()) -> CaseMetric:
    """Corrective work orders on the line closed inside the pilot window (read from the CMMS)."""
    return CaseMetric(key="faults_solved", label="Faults solved", value=int(count), unit="faults", basis="measured",
                      window=window, source=source, evidence=tuple(evidence)[:20],
                      note="Corrective work orders closed during the pilot, from the plant's CMMS.")


def median_time_to_fix(before_hours: Sequence[float], after_hours: Sequence[float], *, before_window: Window,
                       after_window: Window, source: str) -> CaseMetric | Exclusion:
    """Median hours from a corrective work order opening to closing, before the pilot and during it."""
    label = "Median time to fix"
    nb, na = len(before_hours), len(after_hours)
    if nb < MIN_REPAIRS_EACH_SIDE or na < MIN_REPAIRS_EACH_SIDE:
        return Exclusion(key="median_time_to_fix", label=label,
                         reason=f"fewer than {MIN_REPAIRS_EACH_SIDE} closed repairs on a side ({nb} before, {na} after)")
    b, a = _r(median(before_hours)), _r(median(after_hours))
    return CaseMetric(key="median_time_to_fix", label=label, value=_r(a - b), unit="hours", basis="measured",
                      window=after_window, before_window=before_window, before=b, after=a, source=source,
                      note=f"Median of {nb} repairs before and {na} after, from the plant's CMMS work orders.")


_RESULT_KEYS = {"parts_found": ("discontinued_parts", "Discontinued parts found"),
                "repeat_fault_fixed": ("repeat_stops", "Repeat stops fixed")}
_ESTIMATE_KINDS = ("stop_avoided",)
_ESTIMATE_UNITS = ("usd",)


def pilot_result_metric(*, kind: str, value: float, unit: str, summary: str, window: Window, source: str,
                        evidence: Sequence[str] = ()) -> CaseMetric:
    """A pilot result a person confirmed (brief 107). Avoided stops and money are estimates."""
    key, label = _RESULT_KEYS.get(kind, (f"result_{kind}", summary[:120] or kind.replace("_", " ")))
    basis: Basis = "estimate" if kind in _ESTIMATE_KINDS or unit in _ESTIMATE_UNITS else "measured"
    return CaseMetric(key=key, label=label, value=_r(value), unit=unit, basis=basis, window=window, source=source,
                      evidence=tuple(evidence)[:20], note=summary[:300])


def _d(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def oee_change(impact: Mapping[str, Any], *, source: str) -> CaseMetric | Exclusion:
    """OEE points before vs after from a ``rules.project_impact`` result (its side ends are exclusive)."""
    label = "OEE change"
    if impact.get("kpi") != "oee":
        return Exclusion(key="oee_change", label=label, reason="the project measured another KPI")
    if impact.get("label") == "not_enough_data" or impact.get("delta_points") is None:
        why = impact.get("reason") or "fewer than 10 production days on a side"
        return Exclusion(key="oee_change", label=label, reason=f"not enough data ({why})")
    bef, aft = impact.get("before") or {}, impact.get("after") or {}
    try:
        bw = Window(start=_d(bef["start"]), end=_d(bef["end"]) - timedelta(days=1))
        aw = Window(start=_d(aft["start"]), end=_d(aft["end"]) - timedelta(days=1))
    except (KeyError, ValueError):
        return Exclusion(key="oee_change", label=label, reason="no data window on the project result")
    b, a = bef.get("value"), aft.get("value")
    if b is None or a is None:
        return Exclusion(key="oee_change", label=label, reason="no OEE value on a side")
    return CaseMetric(key="oee_change", label=label, value=_r(impact["delta_points"]), unit="points",
                      basis="measured", window=aw, before_window=bw, before=_r(b), after=_r(a), source=source,
                      note=f"OEE from MES production counts; change labelled {impact.get('label')} by the fixed "
                           "before/after rule.")


# ---- words ---------------------------------------------------------------------------------------------

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _norm(n: str) -> str:
    n = n.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n or "0"


def _fmt(x: float) -> str:
    return _norm(f"{abs(float(x)):.2f}")


def numbers_in(text: str) -> list[str]:
    return [m.group(0).rstrip(",.") for m in _NUM.finditer(text or "")]


def allowed_numbers(metrics: Iterable[CaseMetric]) -> set[str]:
    out: set[str] = set()
    for m in metrics:
        for v in (m.value, m.before, m.after):
            if v is not None and math.isfinite(v):
                out.add(_fmt(v))
        if m.before and m.after is not None and m.before != 0:            # "cut by 60%"
            out.add(_fmt(round(abs(m.before - m.after) / abs(m.before) * 100)))
        for w in (m.window, m.before_window):
            if w is not None:
                out |= {str(w.days), str(w.start.year), str(w.end.year)}
    return out


def unbacked_numbers(text: str, metrics: Iterable[CaseMetric]) -> list[str]:
    """Numbers written in ``text`` that no shown metric carries. Empty = fine."""
    ok = allowed_numbers(metrics)
    return [n for n in numbers_in(text) if _norm(n) not in ok]


def name_leaks(text: str, names: Iterable[Optional[str]]) -> list[str]:
    """Plant or line names (3+ characters) that appear in ``text`` as whole words, any case."""
    out = []
    for n in names:
        n = (n or "").strip()
        if len(n) < MIN_NAME_CHARS:
            continue
        if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text or "", flags=re.IGNORECASE):
            out.append(n)
    return out


def publish_blocker(*, status: str, demo_data: bool, metrics: int, approved: bool) -> Optional[str]:
    """None when the study may be published, else why not."""
    if demo_data:
        return "a study from demo data cannot be published"
    if status != "approved":
        return f"only an approved study can be published (this one is {status.replace('_', ' ')})"
    if not approved:
        return "no approval record from the plant"
    if metrics < 1:
        return "a study needs at least one measured result"
    return None


# ---- from a pilot's raw facts ----------------------------------------------------------------------

BASELINE_DAYS = 90


def before_window(baseline: Mapping[str, Any], start: date) -> Window:
    """The pilot's baseline window (since/until when captured before the start), else the 90 days before it."""
    try:
        since, until = _d(baseline["since"]), _d(baseline["until"])
        if since <= until < start:
            return Window(start=since, end=until)
    except (KeyError, ValueError, TypeError):
        pass
    return Window(start=start - timedelta(days=BASELINE_DAYS), end=start - timedelta(days=1))


def _when(v: Any) -> date:
    return v.date() if hasattr(v, "date") and callable(v.date) else _d(v)


def repairs(orders: Iterable[Any], w: Window) -> list[Any]:
    """Closed corrective work orders opened and closed inside the window (objects with type, opened_at, closed_at)."""
    return [o for o in orders if getattr(o, "type", None) == "corrective" and o.closed_at is not None
            and o.closed_at >= o.opened_at and w.start <= _when(o.opened_at) <= w.end and _when(o.closed_at) <= w.end]


def _hours(o: Any) -> float:
    return (o.closed_at - o.opened_at).total_seconds() / 3600


def metrics_from_facts(*, start: date, end: date, baseline: Mapping[str, Any], orders: Sequence[Any],
                       results: Sequence[Any], projects: Sequence[tuple[Any, Mapping[str, Any]]],
                       line_ref: str) -> Selection:
    """Every candidate the brief lists, then the rule: faults solved and median time to fix (CMMS work orders),
    confirmed pilot results (repeat stops, discontinued parts, ...), and a done project's OEE change."""
    window = Window(start=start, end=end)
    bw = before_window(baseline, start)
    src = f"work_orders:{line_ref}"
    during = repairs(orders, window)
    cands: list[CaseMetric | Exclusion]
    if not orders:                       # no CMMS data is not "zero faults": say nothing
        why = "no CMMS work orders for this line in the before and pilot windows"
        cands = [Exclusion(key="faults_solved", label="Faults solved", reason=why),
                 Exclusion(key="median_time_to_fix", label="Median time to fix", reason=why)]
    else:
        cands = [faults_solved(len(during), window=window, source=src, evidence=[f"work_order:{o.id}" for o in during]),
                 median_time_to_fix([_hours(o) for o in repairs(orders, bw)], [_hours(o) for o in during],
                                    before_window=bw, after_window=window, source=src)]
    for r in results:
        cands.append(pilot_result_metric(kind=r.kind, value=float(r.value), unit=r.unit, summary=r.summary,
                                         window=window, source=f"pilot_result:{r.id}",
                                         evidence=list(getattr(r, "evidence_ids", None) or [])))
    for pid, result in projects:
        if result.get("kpi") == "oee":
            cands.append(oee_change(result, source=f"project:{pid}"))
    return select_metrics(cands)


def word_problems(*, title: str, summary: str, anonymized: bool, anonymized_label: str,
                  metrics: Sequence[CaseMetric], names: Iterable[str]) -> list[dict[str, Any]]:
    """What stops a study going to the plant: a number no shown metric carries, or (anonymized) a plant name."""
    out: list[dict[str, Any]] = []
    words = {"title": title, "summary": summary}
    for f, text in words.items():
        bad = unbacked_numbers(text or "", metrics)
        if bad:
            out.append({"field": f, "message": f"the number {bad[0]} in the {f} is not a measured result",
                        "numbers": bad})
    if anonymized:
        names = list(names)
        for f, text in {**words, "anonymized_label": anonymized_label}.items():
            leak = name_leaks(text or "", names)
            if leak:
                out.append({"field": f, "message": f"the {f.replace('_', ' ')} names the plant ({leak[0]}); an "
                                                   "anonymized study must not"})
    return out


__all__ = ["CASE_STUDY_SOURCE", "KEYS", "MIN_REPAIRS_EACH_SIDE", "MIN_WINDOW_DAYS", "RULE_VERSION", "CaseMetric",
           "Exclusion", "Selection", "Window", "allowed_numbers", "before_window", "metrics_from_facts", "repairs",
           "word_problems", "check_metric", "faults_solved", "median",
           "median_time_to_fix", "name_leaks", "numbers_in", "oee_change", "pilot_result_metric", "publish_blocker",
           "select_metrics", "unbacked_numbers"]
