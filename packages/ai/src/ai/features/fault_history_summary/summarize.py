"""Summarise the matched past fixes of a fault in plain words, citing each one.

One bounded call. The model sees the fixes (each with a short id [F1], [F2]... and why it matched) and replies with JSON
lines. Deterministic post-checks keep a line only when it cites at least one fix it was given and does not rank causes,
call a part compatible or safe, bypass a safety device or write to a controller. The AI explains; it never says which
cause it is and never that a part is right.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from ai.core.llm import LLMClient, Message, Usage

log = logging.getLogger(__name__)

FEATURE = "fault_history_summary"
AI_LABEL = "AI summary · explains what people wrote · every line cites a fix · it does not rank causes or judge parts"
MAX_FIXES = 3
MAX_LINE = 300
MAX_TOKENS = 700
MAX_TEXT = 300

AiStatus = Literal["ok", "not_configured", "failed", "no_fixes"]

SYSTEM_PROMPT = """You help a maintenance technician read what the plant's own people wrote the last times a fault
happened. You get up to three past fixes. Each starts with its id in brackets, like [F1], then why it was matched, the
cause written, what fixed it, parts used, minutes, and who fixed it.

Write one short plain-words line per fix, and at most one more line that says what the fixes have in common if they do.
Say only what the fixes say. Every line cites the ids it rests on: "cites": ["F1"]. Cite only ids you were given.
Never rank causes or fixes: do not say most likely, probably, best, first thing to try, or start with. Never rank, and
never say a part is compatible, equivalent, drop-in, approved, right or safe to install. Never suggest bypassing a guard,
interlock or safety circuit, and never suggest writing to a PLC, robot or drive. Never invent a value, part or time.
Reply with one JSON object and nothing else: {"lines": [{"text": str, "cites": [str]}]}
"""

_RANKING = re.compile(r"\b(most likely|more likely|likely cause|likely the|probabl\w+|best (fix|option|bet|guess)|"
                      r"first thing|start with|try .{0,30} first|highest chance|root cause is)\b", re.I)
_PART_VERDICT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent|the right part|"
                           r"correct part|will fit)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w*|disabl\w+ the (guard|interlock|safety|light curtain|e-?stop)|"
                     r"(override|mute)\s+(the\s+)?(guard|interlock|safety|light curtain|e-?stop))", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*)", re.I)


@dataclass(frozen=True)
class PastFix:
    id: str
    why: str
    cause: str
    fix_text: str
    parts: tuple[str, ...]
    minutes: Optional[int]
    fixed_by: str
    fixed_on: str                        # ISO date


@dataclass(frozen=True)
class SummaryLine:
    text: str
    cites: tuple[str, ...]               # fix ids


@dataclass(frozen=True)
class Summary:
    lines: tuple[SummaryLine, ...] = ()
    dropped: tuple[str, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    label: str = AI_LABEL


def _clean(v: object, limit: int) -> str:
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else ""


def _refusal(text: str) -> Optional[str]:
    if _RANKING.search(text):
        return "ranks causes or fixes; the AI only explains"
    if _PART_VERDICT.search(text):
        return "judges a part; only the rules engine decides that"
    if _SAFETY.search(text):
        return "advises bypassing a guard, interlock or safety circuit"
    if _CONTROLLER.search(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


def _parse(text: str) -> Optional[list]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    return data["lines"] if isinstance(data, dict) and isinstance(data.get("lines"), list) else None


def _prompt(subject: str, labelled: Sequence[tuple[str, PastFix]]) -> str:
    out = [f"Fault: {subject[:120]}", "Past fixes:"]
    for label, f in labelled:
        out.append(f"[{label}] ({f.why}) on {f.fixed_on} by {f.fixed_by[:60]}: cause: {f.cause[:MAX_TEXT] or 'not written'}; "
                   f"fixed by: {f.fix_text[:MAX_TEXT] or 'not written'}; parts: {', '.join(p[:80] for p in f.parts) or 'none'}; "
                   f"minutes: {f.minutes if f.minutes is not None else 'not written'}")
    return "\n".join(out)


def summarize(llm: Optional[LLMClient], subject: str, fixes: Sequence[PastFix]) -> Summary:
    """Cited plain-words lines for up to three matched fixes. Without a provider, or on failure, no lines and a status."""
    shown = list(fixes)[:MAX_FIXES]
    if not shown:
        return Summary(ai_status="no_fixes", message="No past fix matched.")
    if llm is None:
        return Summary(ai_status="not_configured", message="No AI provider is configured: the fixes above are the record.")
    labelled = [(f"F{i + 1}", f) for i, f in enumerate(shown)]
    known = {label: f.id for label, f in labelled}
    msg = Message(role="user", text=_prompt(subject, labelled))
    usage, model, raw = Usage(), None, None
    try:
        for _ in range(2):
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            raw = _parse(resp.text)
            if raw is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("fault_history_summary_llm_failed", extra={"error_class": type(exc).__name__})
        return Summary(ai_status="failed", message="The AI provider did not answer; the fixes above are the record.", usage=usage)
    if raw is None:
        return Summary(ai_status="failed", message="The AI reply was not valid JSON twice.", model=model, usage=usage)
    kept: list[SummaryLine] = []
    dropped: list[str] = []
    for item in raw[:(MAX_FIXES + 1) * 2]:
        if not isinstance(item, dict):
            continue
        text = _clean(item.get("text"), 600)
        if not text:
            continue
        why = _refusal(text)
        if why:
            dropped.append(f"{text[:60]}: {why}")
            continue
        ids = item.get("cites") if isinstance(item.get("cites"), list) else []
        cites: list[str] = []
        for c in ids:
            fid = known.get(c.strip().strip("[]").upper()) if isinstance(c, str) else None
            if fid and fid not in cites:
                cites.append(fid)
        if not cites:
            dropped.append(f"{text[:60]}: cites no fix it was given")
            continue
        if len(kept) < len(shown) + 1:
            kept.append(SummaryLine(text=text[:MAX_LINE], cites=tuple(cites)))
    return Summary(lines=tuple(kept), dropped=tuple(dropped), ai_status="ok", model=model, usage=usage)
