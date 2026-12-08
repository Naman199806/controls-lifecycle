"""Plain-language summary of a PLC program diff (brief 97), citing rung numbers.

Input is the deterministic diff from ``parser.formats.logic_diff`` (its ``to_dict()`` JSON, as kept with each
change). The model only rewords it; it never decides anything. Fixed rules around the model:

* every citation must be one the diff gives (``MainProgram/Faults rung 3``); a summary with none is refused;
* sentences that suggest acting on the PLC (online edits, downloads, forcing, bypassing, reverting or changing
  logic, presets or setpoints) are removed: the product is read-only toward plant systems and a person decides
  what to do through the site's change process;
* without a provider, or when the output fails the checks, the summary is generated from the diff alone and
  labelled so.
"""
from __future__ import annotations

import json
import re
from typing import Any, Literal, Mapping, Optional

from pydantic import BaseModel, Field

from ai.core.llm import LLMClient, Message
from ai.core.structured import StructuredOutputError, complete_json

FEATURE = "plc_diff_summary"
AI_LABEL = "AI summary · needs review"
RULE_LABEL = "Generated from the diff, no AI"
MAX_TOKENS = 900
MAX_RUNGS_IN_PROMPT = 60
MAX_TAGS_IN_PROMPT = 60
MAX_TEXT = 400

SYSTEM_PROMPT = (
    "You summarise what changed between two versions of a PLC program for a maintenance and controls team. "
    "You get a diff computed from the two exported program files: changed, added and removed rungs with "
    "before/after text, changed timer presets and setpoints, I/O configuration and alarm bits. Write a short "
    "plain-language summary of what the changes do, most important first. Cite every rung you mention exactly "
    "as given (for example 'MainProgram/Faults rung 3'). Say what changed, not whether it was right. "
    "Never suggest editing, reverting, downloading or changing the program, presets or setpoints, going online, "
    "forcing I/O or bypassing anything: a person decides that through the site's change process. Never say a "
    "part is compatible or safe to install. If the diff does not say something, do not guess it."
)

READ_ONLY_NOTE = ("Read-only: this compares exported program files. Any change to the PLC goes through your "
                  "site's management-of-change process, never from this page.")

_UNSAFE = re.compile(
    r"\b(?:forc(?:e|ed|es|ing)\b|bypass\w*|jumper\w*|toggl\w*|overrid\w*|defeat\w*|"
    r"go(?:ing)?\s+online|online[\s-]+edit\w*|download\w*\s+(?:it\s+|the\s+\w+\s+)?(?:to|into)\s+the\s+(?:plc|controller)|"
    r"revert\w*|roll(?:ing)?\s+(?:it\s+)?back|restore\s+the\s+(?:old|previous|earlier)|"
    r"(?:you|we|they)\s+(?:should|could|must|can|need\s+to|may\s+want\s+to)\s+(?:\w+\s+)?"
    r"(?:change|edit|set|modify|adjust|raise|lower|increase|decrease|undo|put)|"
    r"(?:should|must)\s+be\s+(?:changed|set|reverted|restored|increased|decreased|raised|lowered)|"
    r"\b(?:try|consider)\s+(?:changing|setting|editing|raising|lowering|increasing|decreasing|adjusting)|"
    r"compatible|safe\s+to\s+install)",
    re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


class _Draft(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)
    highlights: list[str] = Field(default_factory=list, max_length=10)
    citations: list[str] = Field(default_factory=list, max_length=40)


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class DiffSummary(BaseModel):
    label: str
    ai_status: Literal["ok", "not_configured", "invalid_output", "nothing_to_summarise"]
    summary: str
    highlights: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    read_only_note: str = READ_ONLY_NOTE
    dropped: int = Field(default=0, description="Sentences removed by the read-only rules")
    model: Optional[str] = None
    usage: TokenUsage = Field(default_factory=TokenUsage)


def is_unsafe(text: str) -> bool:
    return bool(_UNSAFE.search(text or ""))


def strip_unsafe(text: str) -> tuple[str, int]:
    kept, dropped = [], 0
    for s in _SENTENCE.split((text or "").strip()):
        if not s:
            continue
        if is_unsafe(s):
            dropped += 1
        else:
            kept.append(s)
    return " ".join(kept), dropped


# ---- facts ----------------------------------------------------------------------------------------

def _clip(v: Any) -> Any:
    return v[:MAX_TEXT] if isinstance(v, str) else v


def _shown_rungs(diff: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [r for r in diff.get("rungs", []) if not r.get("noise")]


def _allowed(diff: Mapping[str, Any]) -> set[str]:
    out = {r.get("citation") for r in _shown_rungs(diff)}
    for a in diff.get("alarms", []):
        out.update(a.get("citations", []))
    return {c for c in out if c}


def _facts(diff: Mapping[str, Any]) -> str:
    rungs = [{k: _clip(r.get(k)) for k in ("citation", "change", "before_text", "after_text", "after_comment",
                                           "alarm_related") if r.get(k) not in (None, "", False)}
             for r in _shown_rungs(diff)[:MAX_RUNGS_IN_PROMPT]]
    tags = [{k: _clip(t.get(k)) for k in ("name", "change", "field", "category", "before", "after") if t.get(k)}
            for t in diff.get("tags", [])[:MAX_TAGS_IN_PROMPT] if not t.get("noise")]
    return json.dumps({
        "controller": diff.get("controller_after"), "counts": diff.get("counts", {}),
        "noise_filtered": diff.get("noise", {}), "rungs": rungs, "tags": tags,
        "modules": [{"name": m.get("name"), "change": m.get("change"), "fields": m.get("fields")}
                    for m in diff.get("modules", [])[:30]],
        "alarm_bits": diff.get("alarms", [])[:30], "structure": diff.get("structure", [])[:30],
    }, default=str, indent=1)


# ---- deterministic text ---------------------------------------------------------------------------

def _rule_summary(diff: Mapping[str, Any]) -> tuple[str, list[str], list[str]]:
    c = diff.get("counts", {})
    parts = [f"{c.get('rungs_changed', 0)} rungs changed, {c.get('rungs_added', 0)} added, "
             f"{c.get('rungs_removed', 0)} removed."]
    highlights: list[str] = []
    for t in diff.get("tags", []):
        if t.get("noise") or t.get("category") not in ("preset", "setpoint", "io"):
            continue
        label = {"preset": "preset", "setpoint": "setpoint", "io": "I/O address"}[t["category"]]
        field = "" if t.get("field") in ("value", "alias_for") else f".{t.get('field')}"
        highlights.append(f"{label} {t.get('name')}{field}: {t.get('before')} -> {t.get('after')}")
    for m in diff.get("modules", []):
        if m.get("change") == "changed":
            fields = ", ".join(f"{k} {v[0]} -> {v[1]}" for k, v in (m.get("fields") or {}).items())
            highlights.append(f"module {m.get('name')}: {fields}")
        else:
            highlights.append(f"module {m.get('name')} {m.get('change')}")
    for a in diff.get("alarms", []):
        highlights.append(f"alarm bit {a.get('operand')} {a.get('change')} ({', '.join(a.get('citations', []))})")
    cites = []
    for r in _shown_rungs(diff)[:10]:
        cites.append(r["citation"])
        highlights.append(f"{r['citation']}: {r['change']}")
    noise = diff.get("noise") or {}
    if noise:
        parts.append("Not counted: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(noise.items())) + ".")
    return " ".join(parts), highlights[:20], cites


def _fallback(diff: Mapping[str, Any], status: str, dropped: int = 0, model: Optional[str] = None,
              usage: Optional[TokenUsage] = None) -> DiffSummary:
    text, highlights, cites = _rule_summary(diff)
    return DiffSummary(label=RULE_LABEL, ai_status=status, summary=text, highlights=highlights,  # type: ignore[arg-type]
                       citations=cites, dropped=dropped, model=model, usage=usage or TokenUsage())


def _empty(diff: Mapping[str, Any]) -> bool:
    c = diff.get("counts", {})
    return not any(v for v in c.values())


# ---- entry point ----------------------------------------------------------------------------------

def summarise_diff(llm: Optional[LLMClient], diff: Mapping[str, Any]) -> DiffSummary:
    """Summarise one diff (``LogicDiff.to_dict()``). Never raises for model trouble: falls back to the rules."""
    if _empty(diff):
        return DiffSummary(label=RULE_LABEL, ai_status="nothing_to_summarise",
                           summary="No logic, tag or I/O changes between these versions (comments, rung order and "
                                   "runtime values are not counted).")
    if llm is None:
        return _fallback(diff, "not_configured")
    try:
        draft, resp = complete_json(llm, [Message(role="user", text="Program diff:\n" + _facts(diff))], _Draft,
                                    system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS)
    except StructuredOutputError as exc:
        u = TokenUsage(input_tokens=sum(r.usage.input_tokens for r in exc.responses),
                       output_tokens=sum(r.usage.output_tokens for r in exc.responses))
        return _fallback(diff, "invalid_output", usage=u)
    usage = TokenUsage(input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens)
    allowed = _allowed(diff)
    cites = list(dict.fromkeys(c.strip() for c in draft.citations if c.strip() in allowed))
    summary, dropped = strip_unsafe(draft.summary)
    highlights = []
    for h in draft.highlights:
        kept, d = strip_unsafe(h)
        dropped += d
        if kept:
            highlights.append(kept)
    if (allowed and not cites) or not summary:
        return _fallback(diff, "invalid_output", dropped, resp.model or None, usage)
    return DiffSummary(label=AI_LABEL, ai_status="ok", summary=summary, highlights=highlights, citations=cites,
                       dropped=dropped, model=resp.model or None, usage=usage)


__all__ = ["AI_LABEL", "DiffSummary", "FEATURE", "READ_ONLY_NOTE", "RULE_LABEL", "SYSTEM_PROMPT", "TokenUsage",
           "is_unsafe", "strip_unsafe", "summarise_diff"]
