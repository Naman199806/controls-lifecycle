"""The checks every scenario runs against what the API actually stored (see plantsim.compare for the matching rules)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from plantsim.compare import (Check, StoredStop, TrueStop, availability, check_availability, check_count, check_stops)
from plantsim.line import GroundTruth
from plantsim.scenario import LIVE, Scenario

GAP_FAULTS = ("link_drop", "flapping_link", "plc_restart", "collector_restart")
MEMORY_GROWTH_MB = 120.0
TICK_S = 4 * 60


@dataclass
class Evidence:
    api: Any
    live: dict
    probes: list
    rss: list
    workdir: Path
    notes: list = field(default_factory=list)
    files: Optional[Any] = None                 # plantsim.files.FileEvidence
    final_health: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)


def stored_stops(api, ch) -> list[StoredStop]:
    """The stops the API stored for this connection, with touching stops of one reason joined (the API splits nothing,
    but a rebuild window may cut a stop in two)."""
    out: list[StoredStop] = []
    for e in api.stops(ch.cid, ch.machine_id):
        if out and out[-1].end == e.started_at and out[-1].reason_code == e.reason_code:
            out[-1] = StoredStop(out[-1].start, e.ended_at, e.reason_code, out[-1].state)
        else:
            out.append(StoredStop(e.started_at, e.ended_at, e.reason_code))
    return out


def true_stops(truth: GroundTruth) -> list[TrueStop]:
    return [TrueStop(s.start, s.end, s.reason_code) for s in truth.stops]


def gap_windows(sc: Scenario, truth: GroundTruth, channel: str) -> list:
    return sc.windows(truth.start, *GAP_FAULTS, channel=channel)


def count_allowance(sc: Scenario, truth: GroundTruth, channel: str) -> int:
    """Parts made while the counter could not be read: the outage, plus up to one tick before it began."""
    rate = truth.spec.rate_per_min
    total = 0.0
    for f in sc.of("plc_restart", "link_drop", "flapping_link", "collector_restart"):
        if channel in f.channels() or f.type == "collector_restart":
            total += (f.minutes + TICK_S / 60 * 2) * rate
    return int(total)


def live_checks(sc: Scenario, truth: GroundTruth, ev: Evidence) -> list[Check]:
    out: list[Check] = []
    for kind, ch in ev.live.items():
        gaps = gap_windows(sc, truth, kind)
        shift_s = 0.0
        for f in sc.of("clock_skew"):
            if f.get("who", "plc") == "plc":
                shift_s = float(f.get("skew_minutes", 3)) * 60
        stored = stored_stops(ev.api, ch)
        tol = float(sc.expect.get("tolerance_s", 5.0))
        out.append(check_stops(f"{kind}: no lost or duplicate stops", true_stops(truth), stored, gaps=gaps,
                               shift_s=shift_s, tol_s=tol))
        truth_av = availability([(s.start, s.end) for s in truth.stops], truth.start, truth.end, gaps)
        stored_av = availability([(s.start - timedelta(seconds=shift_s), s.end - timedelta(seconds=shift_s))
                                  for s in stored], truth.start, truth.end, gaps)
        out.append(check_availability(f"{kind}: availability", truth_av, stored_av))
        runs = ev.api.runs(ch.cid, ch.machine_id)
        allow = count_allowance(sc, truth, kind) if not sc.expect.get("exact_counts") else 0
        out.append(check_count(f"{kind}: good count", truth.totals["good"], sum(r.good for r in runs),
                               allowed_missing=allow))
        out.append(check_count(f"{kind}: reject count", truth.totals["reject"], sum(r.scrap for r in runs),
                               allowed_missing=int(allow * truth.spec.reject_rate / (1 - truth.spec.reject_rate)) + 1))
        writes = ch.plc.write_attempts if ch.plc else ch.edge.foreign_publishes()
        out.append(Check(f"{kind}: zero write attempts to the plant", not writes,
                         "the collector never wrote" if not writes else f"{len(writes)} write attempt(s): {writes[:3]}"))
        out.append(Check(f"{kind}: collector never crashed", not ch.crashes and not (ch.task and ch.task.done()),
                         f"{ch.collector_runs} run(s), no crash" if not ch.crashes else "; ".join(ch.crashes[:2])))
    if ev.rss:
        growth = max(ev.rss) - ev.rss[0]
        out.append(Check("memory stays flat", growth <= MEMORY_GROWTH_MB,
                         f"process memory {ev.rss[0]:.0f} MB at the start, peak {max(ev.rss):.0f} MB "
                         f"(allowed growth {MEMORY_GROWTH_MB:.0f} MB)"))
    return out


CONTINUOUS = ("Speed",)


def _view(h: dict, ch) -> dict:
    """The health page, looking only at tags a PLC publishes on every scan (an analog value that always moves a little).
    Counters, state and fault-code tags only change when something happens, so the page's "no value for 5 / 10 minutes" rules fire
    on them during any long, healthy run (listed as a finding in the brief 194 PR, not counted here)."""
    if not h:
        return {}
    mine = {ch.address(t) for t in CONTINUOUS}
    gaps = [g for g in h.get("gaps", []) if g["address"] in mine]
    stale = [a for a in h.get("stale", []) if a in mine]
    return {"status": "down" if h["status"] == "down" else ("degraded" if gaps or stale else "ok"), "gaps": gaps,
            "stale": stale, "warnings": h.get("warnings", []), "clock": h.get("clock_drift_seconds"),
            "alert": h.get("alert")}


def _drift(h: dict) -> bool:
    return bool(h) and any("clock" in w for w in h.get("warnings", []))


def health_checks(sc: Scenario, ev: Evidence) -> list[Check]:
    """The health page shows the right warning while the fault lasts and after it, and clears when the fault ends."""
    out: list[Check] = []
    want = sc.health
    by = {(p.channel, p.label): _view(p.health, ev.live[p.channel]) for p in ev.probes if p.health}
    for kind, ch in ev.live.items():
        final = _view(ev.final_health.get(kind, {}), ch)
        raw_final = ev.final_health.get(kind, {})
        during, after, clear = by.get((kind, "during"), {}), by.get((kind, "after"), {}), by.get((kind, "clear"), {})
        if want == "none":
            bad = [(lab, h["status"], len(h["gaps"]), h["stale"]) for lab, h in
                   (("during", during), ("after", after), ("clear", clear), ("end", final)) if h and h["status"] != "ok"]
            out.append(Check(f"{kind}: health stays green", not bad, "ok throughout" if not bad else f"not ok: {bad}"))
            continue
        if want == "gap":
            shown = bool(after) and (after["status"] == "down" or bool(after["gaps"]) or bool(after["stale"]))
            out.append(Check(f"{kind}: health shows the gap", shown,
                             f"after the fault: {after.get('status')}, {len(after.get('gaps', []))} gap(s)"
                             if after else "no probe"))
        elif want == "down":
            shown = bool(during) and during["status"] == "down"
            out.append(Check(f"{kind}: health says connection down", shown,
                             f"during the fault: {during.get('status')} {during.get('alert') or ''}" if during else "no probe"))
        elif want == "stale":
            shown = bool(after) and (bool(after["stale"]) or after["status"] != "ok")
            out.append(Check(f"{kind}: health shows the stale tag", shown,
                             f"{after.get('status')} stale={len(after.get('stale', []))}" if after else "no probe"))
        elif want == "drift":
            out.append(Check(f"{kind}: health shows the clock warning", _drift(raw_final),
                             f"{raw_final.get('status')} {raw_final.get('warnings')}" if raw_final else "no health"))
        if sc.expect.get("health_clears", True) and want in ("gap", "down") and clear:
            out.append(Check(f"{kind}: the warning clears when the fault ends", clear["status"] == "ok",
                             f"75 minutes after: {clear['status']}, {len(clear['gaps'])} gap(s), stale {len(clear['stale'])}"))
    return out


def evaluate(sc: Scenario, truth: GroundTruth, ev: Evidence) -> list[Check]:
    checks = live_checks(sc, truth, ev) if ev.live else []
    checks += health_checks(sc, ev) if ev.live else []
    try:
        from plantsim.files import file_checks
        if ev.files is not None:
            checks += file_checks(sc, truth, ev)
    except ImportError:
        pass
    from plantsim.extra import extra_checks
    checks += extra_checks(sc, truth, ev)
    return checks


__all__ = ["Evidence", "evaluate", "health_checks", "live_checks", "stored_stops", "true_stops"]
