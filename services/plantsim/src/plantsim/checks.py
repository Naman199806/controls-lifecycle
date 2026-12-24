"""The checks every scenario runs against what the API actually stored (see plantsim.compare for the matching rules)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from plantsim.compare import (Check, StoredStop, TrueStop, availability, check_availability, check_count, check_stops)
from plantsim.line import GroundTruth
from plantsim.scenario import LIVE, Scenario

GAP_FAULTS = ("link_drop", "flapping_link", "plc_restart", "collector_restart", "buffer_full")
MEMORY_GROWTH_MB = 250.0      # one process holds the simulated servers too; each simulated server restart costs ~20 MB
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


def stored_stops(api, ch, splits: Optional[list] = None) -> list[StoredStop]:
    """The stops the API stored for this connection.

    Known API issue F1 (brief 194 findings): a stop that is open when one upload is rebuilt is closed at that moment, and the
    next upload starts its window at the hour edge, so a stop that crosses an hour is stored as two pieces with the minutes
    between them missing. The pieces are joined here and counted in `splits`, and the scenario reports the count as a finding,
    so the rig stays green on a defect somebody else owns while the defect stays visible.

    A stop that runs across a stretch the product recorded as not read is stored on both sides of it, with nothing in
    between (brief 336). Those two pieces are one stop here; a hole with no recorded gap over it is not joined."""
    out: list[StoredStop] = []
    unread = api.gaps(ch.cid)
    slack = timedelta(seconds=1)
    for e in api.stops(ch.cid, ch.machine_id):
        prev = out[-1] if out else None
        on_edge = e.started_at.minute == 0 and e.started_at.second == 0 and e.started_at.microsecond == 0
        if prev and prev.reason_code == e.reason_code and any(
                a - slack <= prev.end and e.started_at <= b + slack for a, b in unread):
            out[-1] = StoredStop(prev.start, e.ended_at, e.reason_code, prev.state)
        elif prev and prev.reason_code == e.reason_code and (
                prev.end == e.started_at or (on_edge and timedelta(0) < e.started_at - prev.end <= timedelta(hours=1))):
            if prev.end != e.started_at and splits is not None:
                splits.append(f"{prev.start.strftime('%H:%M:%S')} {prev.reason_code or 'idle'}: stored {prev.start.strftime('%H:%M:%S')}"
                              f"-{prev.end.strftime('%H:%M:%S')} and {e.started_at.strftime('%H:%M:%S')}-{e.ended_at.strftime('%H:%M:%S')}")
            out[-1] = StoredStop(prev.start, e.ended_at, e.reason_code, prev.state)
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
    for f in sc.of("plc_restart", "link_drop", "flapping_link", "collector_restart", "buffer_full"):
        if channel in f.channels() or f.type in ("collector_restart", "buffer_full"):
            total += (f.minutes + TICK_S / 60 * 2) * rate
    for f in sc.of("tag_rename"):                       # counters stop at the rename: the rest of the shift is not counted
        if f.get("tag", "GoodCount") == "GoodCount":
            total += truth.totals["good"] - truth.counts_at(truth.start + timedelta(minutes=f.at_min))[0] + TICK_S / 60 * rate
    return int(total)


def live_checks(sc: Scenario, truth: GroundTruth, ev: Evidence) -> list[Check]:
    out: list[Check] = []
    for kind, ch in ev.live.items():
        gaps = gap_windows(sc, truth, kind)
        shift_s = 0.0
        for f in sc.of("clock_skew"):
            if f.get("who", "plc") == "plc":
                shift_s = float(f.get("skew_minutes", 3)) * 60
        splits: list = []
        stored = stored_stops(ev.api, ch, splits)
        tol = float(sc.expect.get("tolerance_s", 5.0))
        out.append(check_stops(f"{kind}: no lost or duplicate stops", true_stops(truth), stored, gaps=gaps,
                               shift_s=shift_s, tol_s=tol))
        truth_av = availability([(s.start, s.end) for s in truth.stops], truth.start, truth.end, gaps)
        stored_av = availability([(s.start - timedelta(seconds=shift_s), s.end - timedelta(seconds=shift_s))
                                  for s in stored], truth.start, truth.end, gaps)
        if splits:
            out.append(Check(f"{kind}: known API issue F1, stop split at an hour edge", True,
                             f"{len(splits)} stop(s) stored in two pieces with minutes missing between them: {splits[0]}",
                             "stops crossing an hour edge are stored in two pieces (finding F1; the pieces are joined above)"))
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
            "stale": stale, "stale_all": h.get("stale", []), "warnings": h.get("warnings", []), "clock": h.get("clock_drift_seconds"),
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
            shown = bool(after) and bool(after["stale_all"])
            out.append(Check(f"{kind}: health shows the stale tag", shown,
                             f"{len(after.get('stale_all', []))} tag(s) with no value for over 10 minutes, e.g. "
                             f"{(after.get('stale_all') or ['-'])[0][-24:]}" if after else "no probe"))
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
