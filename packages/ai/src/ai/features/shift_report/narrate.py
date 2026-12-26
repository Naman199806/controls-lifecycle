"""Shift report narrative: at most five lines a lead reads in 30 seconds, each citing the facts it rests on.

The facts (output vs plan, OEE, losses, stops, incidents, handover notes, quality, process flags, parts, open
actions) are built by fixed rules before this runs; the model only writes words around them. It sees each fact
with a short id ([F1], [F2], ...) and replies with JSON. Deterministic post-checks decide what is kept:

* a line must cite at least one fact it was given (unknown ids are removed from its cites);
* every number in a line must appear in the facts it cites: numbers come only from the rules, never the model;
* a line that calls a part compatible or safe, advises bypassing a guard or interlock, or writes to a
  controller is dropped.

AI proposes and explains. It never says a part is compatible or safe to install.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Optional, Sequence

from ai.core import claims
from ai.core.llm import LLMClient, Message, Usage

log = logging.getLogger(__name__)

FEATURE = "shift_report"
LABEL = "AI suggestion · needs review · every line cites the shift facts"
MAX_FACTS = 120
MAX_FACT_TEXT = 300
MAX_LINES = 5
MAX_LINE = 300
MAX_TOKENS = 900

AiStatus = Literal["ok", "not_configured", "failed", "no_facts"]

SYSTEM_PROMPT = """You write the five-line summary of one production shift for the shift leads.
You get the facts of the shift, each with an id in brackets like [F3]. They were computed by fixed rules.
Write at most five short lines, most important first: how the shift ran against plan, the biggest losses or
stops, open incidents and what the next shift must do, quality or process problems, open actions.
Every line cites the ids of the facts it rests on: "cites": ["F3"]. Cite only ids you were given.
Use only numbers that appear in the facts you cite; never compute, round or invent a number.
Never say a part is compatible, equivalent or safe to install. Never suggest bypassing a guard, interlock or
safety circuit, and never suggest writing to a PLC, robot or drive.
Reply with one JSON object and nothing else: {"lines": [{"text": str, "cites": [str]}]}
"""


# ---- inputs / outputs ----------------------------------------------------------------------

@dataclass(frozen=True)
class Fact:
    id: str               # stable id from the report builder (e.g. "out", "inc-<uuid>")
    section: str
    text: str


@dataclass(frozen=True)
class ShiftContext:
    line: str
    shift: str
    start: datetime
    end: datetime
    facts: tuple[Fact, ...]
    machines: tuple[str, ...] = ()      # names a line may speak of, besides those the facts name themselves


@dataclass(frozen=True)
class NarrativeLine:
    text: str
    cites: tuple[str, ...]


@dataclass(frozen=True)
class NarrativeResult:
    lines: tuple[NarrativeLine, ...] = ()
    dropped: tuple[str, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    label: str = LABEL
    figures: tuple[claims.Row, ...] = ()    # the plain table of what the dropped lines cited

    def body(self) -> dict[str, Any]:
        return {"origin": "ai", "label": LABEL, "lines": [{"text": ln.text, "cites": list(ln.cites)} for ln in self.lines],
                "dropped": list(self.dropped), "figures": [r.as_dict() for r in self.figures]}


# ---- post-checks ---------------------------------------------------------------------------

_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w*|disabl\w+ the (guard|interlock|safety|light curtain|e-?stop)|"
                     r"(override|mute)\s+(the\s+)?(guard|interlock|safety|light curtain|e-?stop))", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*|edit\w* the (plc|robot) program online)", re.I)
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _clean(v: object, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    return re.sub(r"\s+", " ", v).strip()[:limit]


def _numbers(text: str) -> set[str]:
    out: set[str] = set()
    for n in _NUM.findall(text):
        n = n.replace(",", "")
        out.add(n)
        if "." in n:                                  # "40.0" and "40" are the same figure
            out.add(n.rstrip("0").rstrip("."))
    return out


def _unsafe(text: str) -> Optional[str]:
    if _COMPAT.search(text):
        return "says a part is compatible or safe; only the rules engine decides that"
    if _SAFETY.search(text):
        return "safety: advises bypassing a guard, interlock or safety circuit"
    if _CONTROLLER.search(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


def _check(raw: object, known: dict[str, Fact], sources: claims.Sources,
           table: list[claims.Row]) -> NarrativeLine | str:
    if not isinstance(raw, dict):
        return "not a line"
    text = _clean(raw.get("text"), MAX_LINE)
    if not text:
        return "empty line"
    why = _unsafe(text)
    if why:
        return f"{text[:60]}: {why}"
    ids = raw.get("cites") if isinstance(raw.get("cites"), list) else []
    cited: list[Fact] = []
    for c in ids:
        k = c.strip().strip("[]").upper() if isinstance(c, str) else ""
        if k in known and known[k] not in cited:
            cited.append(known[k])
    if not cited:
        return f"{text[:60]}: cites no fact of this shift"
    allowed: set[str] = set()
    for f in cited:
        allowed |= _numbers(f.text)
    invented = sorted(n for n in _numbers(claims.normalize(text))
                      if n not in allowed and n.rstrip("0").rstrip(".") not in allowed)
    ids_cited = [f.id for f in cited]
    wrong = (f"numbers {', '.join(invented)} are not in the cited facts" if invented
             else sources.check(text, ids_cited))
    if wrong:
        table += sources.quoted(ids_cited)
        return f"{text[:60]}: {wrong}"
    return NarrativeLine(text=text, cites=tuple(f.id for f in cited))


def _parse(text: str) -> Optional[dict]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("lines"), list):
        return None
    return data


def _labels(facts: Sequence[Fact]) -> list[tuple[str, Fact]]:
    return [(f"F{i + 1}", f) for i, f in enumerate(facts[:MAX_FACTS])]


def _prompt(ctx: ShiftContext, labelled: list[tuple[str, Fact]]) -> str:
    head = [f"Line: {ctx.line}", f"Shift: {ctx.shift}",
            f"Window (UTC): {ctx.start.strftime('%Y-%m-%d %H:%M')} to {ctx.end.strftime('%Y-%m-%d %H:%M')}",
            "Facts:"]
    head += [f"[{label}] {f.section}: {f.text[:MAX_FACT_TEXT]}" for label, f in labelled]
    return "\n".join(head)


# ---- feature -------------------------------------------------------------------------------

def narrate(llm: Optional[LLMClient], ctx: ShiftContext) -> NarrativeResult:
    """Five cited lines. Without a provider, or when it fails, no narrative and a status saying why: the
    facts of the report stand on their own."""
    if not ctx.facts:
        return NarrativeResult(ai_status="no_facts", message="Nothing was recorded for this shift.")
    if llm is None:
        return NarrativeResult(ai_status="not_configured",
                               message="No AI provider is configured: the facts stand on their own; write the "
                                       "summary by hand if you want one.")
    labelled = _labels(ctx.facts)
    known = {label: f for label, f in labelled}
    msg = Message(role="user", text=_prompt(ctx, labelled))
    usage, model, data = Usage(), None, None
    try:
        for _ in range(2):            # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            data = _parse(resp.text)
            if data is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("shift_report_llm_failed", extra={"error_class": type(exc).__name__})
        return NarrativeResult(ai_status="failed", message="The AI provider did not answer; try again.", model=model,
                               usage=usage)
    if data is None:
        return NarrativeResult(ai_status="failed", message="The AI reply was not valid JSON twice.", model=model,
                               usage=usage)
    sources = claims.Sources([*ctx.machines, *claims.names_in(f.text for f in ctx.facts)])
    for f in ctx.facts[:MAX_FACTS]:
        sources.add_fact(f.id, f.text)
    table: list[claims.Row] = []
    kept: list[NarrativeLine] = []
    dropped: list[str] = []
    for raw in data["lines"][:MAX_LINES * 3]:
        got = _check(raw, known, sources, table)
        if isinstance(got, str):
            dropped.append(got)
        elif len(kept) < MAX_LINES and got not in kept:
            kept.append(got)
    return NarrativeResult(lines=tuple(kept), dropped=tuple(dropped), ai_status="ok", model=model, usage=usage,
                           figures=tuple(dict.fromkeys(table)))


def summary_text(ctx: ShiftContext, lines: Sequence[Any], *, lead_notes: Optional[str] = None,
                 signed_name: Optional[str] = None, acknowledged_name: Optional[str] = None,
                 status: str = "draft", origin: str = "ai") -> str:
    """Plain, email-ready text of the report: header, the narrative with fact refs, the facts, notes, sign-off.
    ``lines`` are NarrativeLine objects or {"text", "cites"} dicts."""
    labels = {f.id: label for label, f in _labels(ctx.facts)}
    out = [f"Shift report: {ctx.line}, {ctx.shift}",
           f"{ctx.start.strftime('%Y-%m-%d %H:%M')} to {ctx.end.strftime('%Y-%m-%d %H:%M')} UTC",
           f"Status: {status}" + (f" · Signed by {signed_name}" if signed_name else "")
           + (f" · Acknowledged by {acknowledged_name}" if acknowledged_name else ""), ""]
    out.append(f"Summary ({LABEL})" if origin == "ai" else "Summary (written by a person)")
    if not lines:
        out.append("- No summary.")
    for ln in lines:
        text = ln["text"] if isinstance(ln, dict) else ln.text
        cites = ln.get("cites", []) if isinstance(ln, dict) else ln.cites
        refs = ", ".join(labels.get(c, c) for c in cites)
        out.append(f"- {text}" + (f" [{refs}]" if refs else ""))
    out += ["", "Facts (fixed rules)"]
    out += [f"[{label}] {f.text}" for label, f in _labels(ctx.facts)]
    if lead_notes:
        out += ["", f"Lead notes: {lead_notes}"]
    return "\n".join(out).strip() + "\n"


__all__ = ["AiStatus", "FEATURE", "Fact", "LABEL", "MAX_LINES", "NarrativeLine", "NarrativeResult", "SYSTEM_PROMPT",
           "ShiftContext", "narrate", "summary_text"]
