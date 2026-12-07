"""build_report: plain inputs -> RiskReport. Deterministic: no clock, no I/O, no LLM.

Risk points come from ``rules.score_device`` (versioned weights). Replacement candidates are the
documented successors in the rule set, each shown only with ``rules.evaluate_replacement``'s verdict
and the rules it cites. A verdict without a citation is never shown as compatible.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional, Sequence

from parser import Device, Match
from rules import (
    CandidatePart, Context, RuleSet, Verdict, default_risk_weights, evaluate_replacement, score_device,
)

from .model import (
    LIFECYCLE_LABELS, CandidateRow, CitationRow, Cover, DeviceRow, FactorRow, LifecycleFact, MethodNote,
    RiskReport, SourceRow, Summary,
)

SCOPES = ("plant", "machine")
DEFAULT_CRITICALITY = 3
# Worse lifecycle first when scores tie (unknown is not "safe": it sits above active).
STATUS_RANK = {"discontinued": 4, "end_of_life": 3, "active_mature": 2, "unknown": 1, "active": 0}


@dataclass(frozen=True)
class DeviceInput:
    device: Device
    lifecycle: LifecycleFact


@dataclass(frozen=True)
class MachineData:
    name: str
    line_name: str
    criticality: Optional[int]
    downtime_cost_per_hour: Optional[float]
    devices: Sequence[DeviceInput]
    # storeroom matches by device name; None when no storeroom was checked for this report
    matches: Optional[Mapping[str, Match]]


def _display_catalog(d: Device) -> str:
    return f"{d.catalog_number}/{d.series}" if d.series and "/" not in d.catalog_number else d.catalog_number


def _spares(match: Optional[Match], checked: bool) -> tuple[Optional[int], str]:
    if not checked:
        return None, "No storeroom checked"
    if match is None or match.match_type == "no_spare":
        return 0, "No spare in stock"
    if match.match_type == "exact":
        if match.qty_available >= 1:
            return match.qty_available, f"{match.qty_available} exact spare(s)"
        return 0, "Listed, none usable"
    other = ", ".join(s or "?" for s in match.mismatch_series) or "?"
    return 0, f"{match.mismatch_qty} in other series ({other}); check compatibility"


def _same_vendor(rule_vendor: str, device_vendor: str) -> bool:
    return not device_vendor or rule_vendor.strip().casefold() == device_vendor.strip().casefold()


def _candidates(d: Device, rules: RuleSet, controller_fw: Optional[str]) -> tuple[CandidateRow, ...]:
    out: list[CandidateRow] = []
    seen: set[str] = set()
    for loaded in rules.rules:
        r = loaded.rule
        if getattr(r, "kind", None) != "successor_link" or r.catalog != d.catalog_number:
            continue
        if not _same_vendor(r.vendor, d.vendor) or r.successor_catalog in seen:
            continue
        seen.add(r.successor_catalog)
        verdict: Verdict = evaluate_replacement(
            d, CandidatePart(catalog_number=r.successor_catalog, vendor=r.vendor),
            Context(controller_firmware=controller_fw), rules=rules)
        citations = tuple(CitationRow(rule_id=c.rule_id, source_url=c.source_url, source_note=c.source_note,
                                      synthetic=c.synthetic) for c in verdict.citations)
        result = verdict.result
        if result == "compatible" and not citations:
            result = "needs_review"  # never show an uncited "compatible"
        out.append(CandidateRow(catalog_number=r.successor_catalog, verdict=result,
                                reasons=tuple(verdict.reasons), citations=citations))
    return tuple(out)


def _method(spares_checked: bool) -> MethodNote:
    w = default_risk_weights()
    lc = ", ".join(f"{LIFECYCLE_LABELS[k]} {w.lifecycle[k]}" for k in
                   ("discontinued", "end_of_life", "active_mature", "unknown", "active"))
    sp = (f"no spare {w.spares['no_spare']}, spare only in another series {w.spares['series_mismatch']}, "
          f"exact spare on the shelf {w.spares['exact']}")
    mult = ", ".join(f"{k}: x{v:g}" for k, v in sorted(w.criticality_multiplier.items()))
    bands = {b: w.bands[b] for b in ("low", "medium", "high", "critical")}
    paragraphs = [
        "Each device gets a risk score from 0 to 100. The score is a planning signal for spares and "
        "lifecycle exposure. It does not say whether a part is compatible or safe to install.",
        f"Lifecycle status adds points ({lc}). Spare coverage adds points ({sp}).",
        f"Known downtime cost per hour adds up to {max(int(t['points']) for t in w.downtime_cost)} points. "
        f"The subtotal is then multiplied by the machine's criticality ({mult}; 3 when not set) and capped at 100.",
        "Bands: " + ", ".join(f"{b} from {v}" for b, v in bands.items()) + ".",
        "Lifecycle status shows its source and the date it was checked. A device with no checked record "
        "reads Unknown and still adds points: unknown is not treated as safe.",
        "Replacement candidates are documented successors. Each one shows only the rules engine verdict and "
        "the rule it cites; anything a rule does not cover reads Needs review. Verify the cited source "
        "before ordering or installing a part.",
        f"Weights version {w.version}. The same inputs always give the same scores.",
    ]
    if not spares_checked:
        paragraphs.insert(2, "No storeroom was selected for this report, so every device is scored as having "
                             "no spare. Export again with a storeroom to count spares on the shelf.")
    return MethodNote(weights_version=w.version, bands=bands, paragraphs=tuple(paragraphs))


def _sources(rows: Sequence[DeviceRow], weights_version: str) -> tuple[SourceRow, ...]:
    out: list[SourceRow] = []
    seen_lc: set[tuple] = set()
    for r in sorted(rows, key=lambda r: (r.catalog_number, r.device_name)):
        f = r.lifecycle
        if f.source_url is None:
            continue
        key = (r.catalog_number, f.status, f.source_url, f.checked_on)
        if key in seen_lc:
            continue
        seen_lc.add(key)
        out.append(SourceRow(kind="lifecycle", reference=r.catalog_number, url=f.source_url,
                             note=f"Lifecycle status {f.label}", checked_on=f.checked_on))
    cites: dict[str, CitationRow] = {}
    for r in rows:
        for c in r.candidates:
            for cit in c.citations:
                cites.setdefault(cit.rule_id, cit)
    for rid in sorted(cites):
        c = cites[rid]
        note = c.source_note + (" (synthetic rule data)" if c.synthetic and "SYNTHETIC" not in c.source_note else "")
        out.append(SourceRow(kind="rule", reference=rid, url=c.source_url, note=note))
    out.append(SourceRow(kind="weights", reference=weights_version, url=None,
                         note="Risk weights file (rules/data/risk_weights.yml)"))
    return tuple(out)


def build_report(
    *,
    company: str,
    scope: str,
    scope_name: str,
    plant_name: str,
    report_date: date,
    machines: Sequence[MachineData],
    rules: RuleSet,
) -> RiskReport:
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}, got {scope!r}")
    spares_checked = bool(machines) and all(m.matches is not None for m in machines)
    rows: list[DeviceRow] = []
    for m in machines:
        crit = m.criticality or DEFAULT_CRITICALITY
        downtime = float(m.downtime_cost_per_hour) if m.downtime_cost_per_hour is not None else None
        controller_fw = next((di.device.firmware for di in m.devices if di.device.is_controller), None)
        for di in m.devices:
            d = di.device
            match = m.matches.get(d.name) if m.matches is not None else None
            status = di.lifecycle.status if di.lifecycle.status in STATUS_RANK else "unknown"
            score = score_device(d, status, match, crit, downtime)
            on_shelf, note = _spares(match, m.matches is not None)
            rows.append(DeviceRow(
                device_name=d.name, catalog_number=_display_catalog(d), description=di.lifecycle.description,
                vendor=d.vendor, machine=m.name, line=m.line_name, slot=d.slot, lifecycle=di.lifecycle,
                spares_on_shelf=on_shelf, spare_note=note, risk_score=score.score, risk_band=score.band,
                factors=tuple(FactorRow(f.name, f.points, f.reason) for f in score.factors),
                candidates=_candidates(d, rules, controller_fw),
            ))
    rows.sort(key=lambda r: (-r.risk_score, -STATUS_RANK.get(r.lifecycle.status, 1), r.machine, r.device_name))
    top = rows[0] if rows else None
    summary = Summary(
        devices=len(rows),
        end_of_life=sum(r.lifecycle.status == "end_of_life" for r in rows),
        discontinued=sum(r.lifecycle.status == "discontinued" for r in rows),
        no_spare=sum(r.spares_on_shelf == 0 for r in rows),
        top_risk_score=top.risk_score if top else 0,
        top_risk_band=top.risk_band if top else "low",
        spares_checked=spares_checked,
        machines=len(machines),
    )
    method = _method(spares_checked)
    cover = Cover(company=company, scope=scope, scope_name=scope_name, plant_name=plant_name,  # type: ignore[arg-type]
                  report_date=report_date)
    return RiskReport(cover=cover, summary=summary, devices=tuple(rows), method=method,
                      sources=_sources(rows, method.weights_version))


def _slug(text: Optional[str]) -> str:
    ascii_ = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-")[:60].strip("-")


def report_filename(plant_name: str, machine_name: Optional[str], report_date: date, ext: str) -> str:
    """``racklore-risk-<plant>[-<machine>]-<yyyy-mm-dd>.<ext>``, ASCII only (safe in Content-Disposition)."""
    parts = [p for p in (_slug(plant_name), _slug(machine_name)) if p] or ["report"]
    return f"racklore-risk-{'-'.join(parts)}-{report_date.isoformat()}.{ext}"


__all__ = ["DeviceInput", "MachineData", "STATUS_RANK", "build_report", "report_filename"]
