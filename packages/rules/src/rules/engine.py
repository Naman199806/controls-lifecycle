"""evaluate_replacement: the only place that may call a replacement compatible.

Each applicable rule yields a Finding. Combination, most severe first:
  any not_compatible             -> not_compatible
  any needs_review               -> needs_review
  any compatible (series rule)   -> compatible
  successor + firmware satisfied -> compatible   (successor alone is not proof)
  anything else, or no rule      -> needs_review (never compatible by default)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

from parser.core.device import Device

from .firmware import FirmwareParseError, parse_firmware
from .loader import LoadedRule, RuleSet, default_rules
from .models import (
    CandidatePart,
    Citation,
    Context,
    FirmwareRequirementRule,
    KeyingRule,
    SeriesSubstitutionRule,
    SuccessorLinkRule,
    Verdict,
    normalize_keying,
)

Outcome = Literal["not_compatible", "needs_review", "compatible", "satisfied", "successor", "neutral"]


@dataclass(frozen=True)
class Finding:
    outcome: Outcome
    reason: str
    loaded: LoadedRule


def _label(catalog: str, series: Optional[str]) -> str:
    return f"{catalog}/{series}" if series else catalog


def _same_vendor(rule_vendor: str, *vendors: Optional[str]) -> bool:
    want = rule_vendor.strip().casefold()
    return all(v is None or v.strip().casefold() == want for v in vendors)


def _check_min(actual: Optional[str], minimum: str, what: str) -> tuple[Outcome, str] | None:
    """None when the minimum is met, otherwise (outcome, reason)."""
    if actual is None:
        return "needs_review", f"{what} is unknown; rule requires >= {minimum}"
    try:
        ok = parse_firmware(actual) >= parse_firmware(minimum)
    except FirmwareParseError:
        return "needs_review", f"{what} {actual!r} is not a readable revision; rule requires >= {minimum}"
    if not ok:
        return "not_compatible", f"{what} {actual} is below the required {minimum}"
    return None


def _series_substitution(
    r: SeriesSubstitutionRule, d: Device, c: CandidatePart, ctx: Context
) -> tuple[Outcome, str] | None:
    if not (d.catalog_number == c.catalog_number == r.catalog):
        return None
    if d.series != r.from_series or c.series not in r.to_series:
        return None
    move = f"{_label(r.catalog, d.series)} -> {_label(r.catalog, c.series)}"
    if r.min_controller_firmware:
        fail = _check_min(ctx.controller_firmware, r.min_controller_firmware, "controller firmware")
        if fail:
            return fail[0], f"{move}: {fail[1]}"
    if r.min_candidate_firmware:
        fail = _check_min(c.firmware, r.min_candidate_firmware, "candidate firmware")
        if fail:
            return fail[0], f"{move}: {fail[1]}"
    return "compatible", f"{move} is a documented series substitution"


def _firmware_requirement(
    r: FirmwareRequirementRule, d: Device, c: CandidatePart, ctx: Context
) -> tuple[Outcome, str] | None:
    if c.catalog_number != r.catalog or (r.series and c.series != r.series):
        return None
    part = _label(r.catalog, r.series)
    fail = _check_min(ctx.controller_firmware, r.min_controller_firmware, "controller firmware")
    if fail:
        return fail[0], f"{part} requires controller firmware >= {r.min_controller_firmware}: {fail[1]}"
    return "satisfied", (
        f"{part} requires controller firmware >= {r.min_controller_firmware}; "
        f"controller has {ctx.controller_firmware}"
    )


def _fw_differs(a: Optional[str], b: Optional[str]) -> bool:
    if a is None or b is None:
        return a != b
    try:
        return parse_firmware(a) != parse_firmware(b)
    except FirmwareParseError:
        return a.strip() != b.strip()


def _keying(
    r: KeyingRule, d: Device, c: CandidatePart, ctx: Context
) -> tuple[Outcome, str] | None:
    if normalize_keying(d.keying) != r.keying:
        return None
    if r.catalog is not None and d.catalog_number != r.catalog:
        return None
    changes = []
    if c.catalog_number != d.catalog_number:
        changes.append(f"catalog {d.catalog_number} -> {c.catalog_number}")
    if c.series != d.series:
        changes.append(f"series {d.series or '?'} -> {c.series or '?'}")
    if _fw_differs(d.firmware, c.firmware):
        changes.append(f"firmware {d.firmware or '?'} -> {c.firmware or '?'}")
    if not changes:
        return None
    what = f"installed keying is {d.keying!r} and {', '.join(changes)}"
    if r.on_change == "needs_review":
        return "needs_review", f"{what}: confirm the keying setting accepts the new module"
    if r.on_change == "not_compatible":
        return "not_compatible", f"{what}: keying will reject the module"
    if r.on_change == "allow":
        return "neutral", f"{what}: keying does not check identity"
    # allow_newer
    unknown = d.series is None or c.series is None or d.firmware is None or c.firmware is None
    if unknown or c.catalog_number != d.catalog_number:
        return "needs_review", f"{what}: cannot confirm the candidate is the same module, same or newer"
    try:
        older_fw = parse_firmware(c.firmware) < parse_firmware(d.firmware)
    except FirmwareParseError:
        return "needs_review", f"{what}: firmware not readable"
    if c.series < d.series or older_fw:
        return "needs_review", f"{what}: candidate is older than installed, keying may reject it"
    return "neutral", f"{what}: keying accepts same-or-newer revisions"


def _successor(
    r: SuccessorLinkRule, d: Device, c: CandidatePart, ctx: Context
) -> tuple[Outcome, str] | None:
    if d.catalog_number != r.catalog or c.catalog_number != r.successor_catalog:
        return None
    return "successor", (
        f"{r.successor_catalog} is the documented successor of {r.catalog}; "
        "a successor is not proof of drop-in replacement"
    )


_HANDLERS = {
    "series_substitution": _series_substitution,
    "firmware_requirement": _firmware_requirement,
    "keying": _keying,
    "successor_link": _successor,
}


def _combine(findings: list[Finding]) -> tuple[str, Optional[str]]:
    outcomes = {f.outcome for f in findings}
    if "not_compatible" in outcomes:
        return "not_compatible", None
    if "needs_review" in outcomes:
        return "needs_review", None
    if "compatible" in outcomes:
        return "compatible", None
    if "successor" in outcomes and "satisfied" in outcomes:
        return "compatible", None
    if "successor" in outcomes:
        return "needs_review", "Successor link only: no series or firmware rule confirms drop-in."
    return "needs_review", "Requirements checked, but no rule establishes compatibility."


def evaluate_replacement(
    installed: Device,
    candidate: CandidatePart,
    context: Context | None = None,
    *,
    rules: RuleSet | None = None,
) -> Verdict:
    context = context or Context()
    rules = default_rules() if rules is None else rules
    findings: list[Finding] = []
    for loaded in rules.rules:
        rule = loaded.rule
        if not _same_vendor(rule.vendor, installed.vendor, candidate.vendor):
            continue
        hit = _HANDLERS[rule.kind](rule, installed, candidate, context)
        if hit is not None:
            findings.append(Finding(hit[0], hit[1], loaded))

    if not findings:
        return Verdict(
            result="needs_review",
            reasons=[
                f"No rule covers replacing {_label(installed.catalog_number, installed.series)} "
                f"with {_label(candidate.catalog_number, candidate.series)}; defaulting to needs_review."
            ],
        )

    result, note = _combine(findings)
    reasons = [f"[{f.loaded.rule.id}] {f.reason}" for f in findings]
    if note:
        reasons.append(note)
    return Verdict(
        result=result,
        reasons=reasons,
        rule_ids=[f.loaded.rule.id for f in findings],
        citations=[
            Citation(
                rule_id=f.loaded.rule.id,
                source_url=str(f.loaded.rule.source_url),
                source_note=f.loaded.rule.source_note,
                synthetic=f.loaded.synthetic,
            )
            for f in findings
        ],
    )
