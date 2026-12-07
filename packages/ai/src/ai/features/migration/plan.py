"""Deterministic ranking, deterministic fallback plan, LLM plan and its post-check."""

from __future__ import annotations

import dataclasses
import json
import logging
import re
from typing import Any, Iterable, Optional

from parser import Device, normalize_catalog_number
from pydantic import BaseModel, ConfigDict, Field
from rules import Verdict

from ai.core.llm import LLMClient, Message

log = logging.getLogger(__name__)

_ORDER = {"compatible": 0, "needs_review": 1, "not_compatible": 2}
_MAX_REFS_IN_PROMPT = 50

SYSTEM_PROMPT = """\
You write migration plans for industrial automation engineers replacing an obsolete device.
The rules engine has ALREADY decided each candidate's verdict. You never decide compatibility.

Rules:
- Use each candidate's verdict exactly as given: compatible, needs_review or not_compatible.
- Never call a candidate compatible, safe, drop-in or approved unless its verdict is compatible.
  For other candidates write their verdict token (needs_review / not_compatible) verbatim.
- Mention one candidate per sentence.
- Recommend the first option in the ranked list. Explain why using its verdict reasons and cite
  rule ids and source URLs verbatim from the data. Do not invent rules, sources or part numbers.
- If no candidate is compatible, say that no candidate is cleared by the rules engine.
- Output Markdown with exactly these sections, in order:
  ## Summary
  ## Recommended option
  ## Program changes to check   (list program / routine / rung or line from program_refs)
  ## Spares and stocking
  ## Risks and open questions
"""


class MigrationCandidate(BaseModel):
    """A candidate replacement with the verdict the rules engine already produced."""

    model_config = ConfigDict(extra="forbid")

    catalog_number: str
    verdict: Verdict


class RankedOption(BaseModel):
    candidate: str
    verdict: Verdict
    spares: int = 0
    program_refs: list[dict[str, Any]] = Field(default_factory=list)


class MigrationPlan(BaseModel):
    ranked: list[RankedOption]
    plan_markdown: str
    warnings: list[str] = Field(default_factory=list)
    ai_used: bool = False


# ---------------------------------------------------------------- ranking


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _spares_for(base: str, series: Optional[str], matches: Iterable[Any]) -> int:
    total = 0
    for m in matches:
        raw = _get(m, "catalog_number") or ""
        m_base, m_series = normalize_catalog_number(str(raw))
        explicit = _get(m, "series")
        if explicit:
            m_series = str(explicit).strip().upper()
        if m_base != base:
            continue
        if series and m_series and m_series != series:
            continue
        try:
            total += max(int(_get(m, "qty_available", 0) or 0), 0)
        except (TypeError, ValueError):
            continue
    return total


def rank_candidates(
    installed: Device,
    candidates: Iterable[MigrationCandidate],
    logic_refs: Iterable[dict[str, Any]] = (),
    matches: Iterable[Any] = (),
) -> list[RankedOption]:
    """Rank: compatible > needs_review > not_compatible, then most spares, then fewest refs.

    ``program_refs`` are the logic references to the installed module. A like-for-like
    candidate (same base catalog number as the installed device) keeps the module
    definition, so it gets no program references to check.
    """
    refs = [r for r in logic_refs if _get(r, "module") == installed.name]
    matches = list(matches)
    installed_base, _ = normalize_catalog_number(installed.catalog_number)
    out: list[RankedOption] = []
    for c in candidates:
        base, series = normalize_catalog_number(c.catalog_number)
        out.append(
            RankedOption(
                candidate=c.catalog_number,
                verdict=c.verdict,
                spares=_spares_for(base, series, matches),
                program_refs=[] if base == installed_base else [dict(r) for r in refs],
            )
        )
    out.sort(key=lambda o: (_ORDER[o.verdict.result], -o.spares, len(o.program_refs), o.candidate))
    return out


# ---------------------------------------------------------------- post-check

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")
_COMPATIBLE = re.compile(r"\bcompatible\b", re.IGNORECASE)
_NEGATION = re.compile(r"(\bnot\b|\bno\b|\bnever\b|\bcannot\b|n't\b)[^.]{0,25}$", re.IGNORECASE)


def _mention_pattern(catalog: str) -> re.Pattern[str]:
    base, series = normalize_catalog_number(catalog)
    pat = re.escape(base).replace(r"\-", r"\s*-\s*")
    if series:
        pat += r"\s*(?:/|\s+series\s+|\s+ser\.?\s+)\s*" + re.escape(series)
    return re.compile(r"(?<![A-Za-z0-9])" + pat + r"(?![A-Za-z0-9])", re.IGNORECASE)


def find_overclaims(text: str, candidates: Iterable[MigrationCandidate | RankedOption]) -> list[str]:
    """Sentences that call a candidate "compatible" when its verdict is not compatible.

    Conservative: a sentence that names a non-compatible candidate and contains the word
    "compatible" without a nearby negation is flagged, even if it means another part.
    """
    bad = []
    for c in candidates:
        cat = c.catalog_number if isinstance(c, MigrationCandidate) else c.candidate
        if c.verdict.result != "compatible":
            bad.append(_mention_pattern(cat))
    if not bad:
        return []
    flagged: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(text):
        if not any(p.search(sentence) for p in bad):
            continue
        for m in _COMPATIBLE.finditer(sentence):
            if not _NEGATION.search(sentence[: m.start()]):
                flagged.append(sentence.strip())
                break
    return flagged


# ---------------------------------------------------------------- plans


def _ref_label(r: dict[str, Any]) -> str:
    kind = r.get("kind") or "rung"
    return f"{r.get('program', '?')} / {r.get('routine', '?')} {kind} {r.get('number', '?')}"


def citations_markdown(ranked: list[RankedOption]) -> str:
    lines = ["## Citations (from rules engine)"]
    any_cit = False
    for o in ranked:
        if not o.verdict.citations:
            continue
        any_cit = True
        lines.append(f"### {o.candidate} ({o.verdict.result})")
        for cit in o.verdict.citations:
            tag = " [synthetic]" if cit.synthetic else ""
            lines.append(f"- `{cit.rule_id}`{tag}: {cit.source_url}")
            lines.append(f"  - {cit.source_note}")
    if not any_cit:
        lines.append("- No rule citations: no rule matched any candidate.")
    return "\n".join(lines)


def deterministic_plan(
    installed: Device,
    ranked: list[RankedOption],
    module_refs: Optional[list[dict[str, Any]]] = None,
) -> str:
    """A plan built only from data. Never calls a non-compatible candidate compatible.

    ``module_refs`` are all logic references to the installed module; they are listed for
    verification when the top option itself needs no program changes.
    """
    name = f"{installed.name} ({installed.raw_catalog_number or installed.catalog_number})"
    best = ranked[0] if ranked else None
    ok = [o for o in ranked if o.verdict.result == "compatible"]
    lines = ["## Summary"]
    lines.append(f"Replacement options for {name}: {len(ranked)} candidate(s), {len(ok)} cleared by the rules engine.")
    lines.append("")
    lines.append("## Recommended option")
    if best is None or best.verdict.result != "compatible":
        lines.append("No candidate is cleared by the rules engine. Engineering review is required before any swap.")
    else:
        rules_txt = ", ".join(f"`{r}`" for r in best.verdict.rule_ids) or "none"
        lines.append(f"**{best.candidate}**: rules engine verdict `compatible` (rules: {rules_txt}).")
        for reason in best.verdict.reasons:
            lines.append(f"- {reason}")
        for cit in best.verdict.citations:
            lines.append(f"- Source `{cit.rule_id}`: {cit.source_url}")
    lines.append("")
    lines.append("Ranked options:")
    for i, o in enumerate(ranked, 1):
        lines.append(
            f"{i}. {o.candidate}: verdict `{o.verdict.result}`, spares on hand {o.spares}, "
            f"program references {len(o.program_refs)}"
        )
    lines.append("")
    lines.append("## Program changes to check")
    refs = best.program_refs if best else []
    if not refs:
        lines.append("- No program changes expected for the top option (module definition kept).")
        if module_refs:
            lines.append(f"- Verify these references to {installed.name} after the swap:")
            refs = module_refs
    for r in refs:
        lines.append(f"- {_ref_label(r)}: `{(r.get('text') or '').strip()}`")
    lines.append("")
    lines.append("## Spares and stocking")
    if best is None:
        lines.append("- No candidates supplied.")
    elif best.spares > 0:
        lines.append(f"- {best.spares} unit(s) of {best.candidate} on hand in the storeroom.")
    else:
        lines.append(f"- None of {best.candidate} on hand: order before the outage and set a min stock level.")
    lines.append("")
    lines.append("## Risks and open questions")
    for o in ranked:
        if o.verdict.result != "compatible":
            lines.append(f"- {o.candidate}: verdict `{o.verdict.result}`; " + "; ".join(o.verdict.reasons))
    lines.append("- Confirm module keying, firmware and the electronic data sheet on site before the swap.")
    return "\n".join(lines)


def _device_dict(d: Device) -> dict[str, Any]:
    if dataclasses.is_dataclass(d):
        return dataclasses.asdict(d)
    if hasattr(d, "model_dump"):
        return d.model_dump(mode="json")
    return dict(vars(d))


def _prompt(installed: Device, ranked: list[RankedOption], feedback: Optional[str]) -> str:
    data = {
        "installed": _device_dict(installed),
        "ranked": [
            {
                "rank": i,
                "candidate": o.candidate,
                "verdict": o.verdict.model_dump(mode="json"),
                "spares_on_hand": o.spares,
                "program_refs": o.program_refs[:_MAX_REFS_IN_PROMPT],
                "program_refs_total": len(o.program_refs),
            }
            for i, o in enumerate(ranked, 1)
        ],
    }
    text = "Write the migration plan for this data.\n\n" + json.dumps(data, indent=1, default=str)
    if feedback:
        text += "\n\n" + feedback
    return text


def plan_migration(
    llm: Optional[LLMClient],
    installed: Device,
    candidates: Iterable[MigrationCandidate],
    logic_refs: Iterable[dict[str, Any]] = (),
    matches: Iterable[Any] = (),
) -> MigrationPlan:
    """Rank candidates and write the plan. Falls back to the deterministic plan with a
    warning when ``llm`` is None, raises, or over-claims twice."""
    candidates = list(candidates)
    logic_refs = list(logic_refs)
    ranked = rank_candidates(installed, candidates, logic_refs, matches)
    cites = citations_markdown(ranked)
    module_refs = [dict(r) for r in logic_refs if _get(r, "module") == installed.name]

    def fallback(warning: str) -> MigrationPlan:
        md = deterministic_plan(installed, ranked, module_refs) + "\n\n" + cites
        return MigrationPlan(ranked=ranked, plan_markdown=md, warnings=[warning], ai_used=False)

    if llm is None:
        return fallback("AI provider not configured: returned the deterministic plan.")

    feedback: Optional[str] = None
    for attempt in (1, 2):
        try:
            resp = llm.complete(
                [Message(role="user", text=_prompt(installed, ranked, feedback))],
                system=SYSTEM_PROMPT,
                max_tokens=2048,
                temperature=0.0,
            )
        except Exception as exc:  # provider/network errors never break the plan
            log.warning("migration plan: LLM call failed (%s)", type(exc).__name__)
            return fallback("AI call failed: returned the deterministic plan.")
        text = (resp.text or "").strip()
        flagged = find_overclaims(text, ranked)
        if text and not flagged:
            return MigrationPlan(ranked=ranked, plan_markdown=text + "\n\n" + cites, ai_used=True)
        log.info("migration plan: post-check rejected attempt %d (%d sentence(s))", attempt, len(flagged))
        feedback = (
            "Your previous plan was rejected. It called a candidate compatible although the rules "
            "engine verdict is not compatible. Offending sentences:\n"
            + "\n".join(f"- {s}" for s in flagged)
            + "\nRewrite the plan. Use verdict tokens verbatim and one candidate per sentence."
        )
    return fallback("AI plan failed the post-check twice (claimed compatible for a non-compatible "
                    "candidate): returned the deterministic plan.")
