"""Incident summary: what happened, what was tried and the result, current state, next step. Every line cites.

One bounded call. The model sees the incident header and the timeline, each event with a short id ([E1],
[E2], ... in time order), and replies with JSON. Deterministic post-checks then decide what is kept:

* a line must cite at least one event id it was given (unknown ids are removed from its cites);
* a "what was tried" line must cite a try, check, measurement or part used: the model never invents an
  action that is not in the log;
* a line that says something worked must cite an event whose result was "worked" or "partial" (or the
  resolve itself); otherwise it contradicts the log and is dropped;
* a line that calls a part compatible / safe, advises bypassing a guard or interlock, or writes to a
  controller is dropped;
* suggested action items need a known kind and a cited event; a person confirms each one.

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

FEATURE = "incident_summary"
LABEL = "AI suggestion · needs review · every line cites the timeline"
SECTIONS: tuple[tuple[str, str], ...] = (
    ("what_happened", "What happened"),
    ("tried", "What was tried and the result"),
    ("current_state", "Current state"),
    ("next_step", "Next step"),
)
ACTION_KINDS = ("containment", "corrective", "preventive")
TRY_KINDS = frozenset({"action", "check", "measurement", "part_used"})
MAX_EVENTS = 200
MAX_EVENT_TEXT = 300
MAX_LINES = 6
MAX_LINE = 400
MAX_ACTIONS = 5
MAX_TOKENS = 1500

AiStatus = Literal["ok", "not_configured", "failed", "no_events"]

SYSTEM_PROMPT = """You summarise a machine breakdown for maintenance and engineering, from its shared timeline.
Every event starts with its id in brackets, like [E3], then the time, the kind, who logged it and the text.
Results of tries and checks are given as worked, did_not_work or partial.

Write four short sections, each a list of lines a person reads in 30 seconds:
- what_happened: the symptom and when it started.
- tried: each try or check and its result, from the log.
- current_state: where things stand now.
- next_step: the next step, as the log says it (a handover note often names it).
Every line cites the ids of the events it rests on: "cites": ["E3"]. Cite only ids you were given.
Never invent an action, part, measurement or result that is not in the log. If a section has nothing in the
log, leave it empty. Never say a part is compatible, equivalent or safe to install. Never suggest bypassing
a guard, interlock or safety circuit, and never suggest writing to a PLC, robot or drive.
You may suggest follow-up action items (containment, corrective or preventive), each citing events.
Reply with one JSON object and nothing else:
{"sections": {"what_happened": [{"text": str, "cites": [str]}], "tried": [...], "current_state": [...],
"next_step": [...]}, "suggested_actions": [{"kind": str, "title": str, "cites": [str]}]}
"""


# ---- inputs --------------------------------------------------------------------------------

@dataclass(frozen=True)
class TimelineEvent:
    id: str
    ts: datetime
    kind: str
    text: str = ""
    result: Optional[str] = None
    detail: str = ""                    # measurement value, part, handover from/to: plain words
    author: Optional[str] = None
    corrected: bool = False             # a later event corrects this one


@dataclass(frozen=True)
class IncidentContext:
    title: str
    machine: Optional[str]
    fault_code: Optional[str]
    status: str
    severity: int
    started_at: datetime
    fix_text: Optional[str]
    events: tuple[TimelineEvent, ...]


# ---- outputs -------------------------------------------------------------------------------

@dataclass(frozen=True)
class SummaryLine:
    text: str
    cites: tuple[str, ...]


@dataclass(frozen=True)
class SummarySection:
    key: str
    title: str
    lines: tuple[SummaryLine, ...]


@dataclass(frozen=True)
class SuggestedAction:
    kind: str
    title: str
    cites: tuple[str, ...]


@dataclass(frozen=True)
class SummaryResult:
    sections: tuple[SummarySection, ...] = ()
    suggested_actions: tuple[SuggestedAction, ...] = ()
    dropped: tuple[str, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    labels: dict[str, str] = field(default_factory=dict)      # event id -> short label (E3) used in text()
    figures: tuple[claims.Row, ...] = ()                      # the plain table of what the dropped lines cited

    def text(self) -> str:
        """Plain text for incident.summary: headings, then lines with their short event refs."""
        out: list[str] = []
        for s in self.sections:
            out.append(s.title)
            if not s.lines:
                out.append("- Nothing in the log yet.")
            for ln in s.lines:
                refs = ", ".join(self.labels.get(c, c) for c in ln.cites)
                out.append(f"- {ln.text} [{refs}]")
            out.append("")
        return "\n".join(out).strip()

    def body(self) -> dict[str, Any]:
        return {
            "label": LABEL,
            "sections": [{"key": s.key, "title": s.title,
                          "lines": [{"text": ln.text, "cites": list(ln.cites)} for ln in s.lines]}
                         for s in self.sections],
            "suggested_actions": [{"kind": a.kind, "title": a.title, "cites": list(a.cites)}
                                  for a in self.suggested_actions],
            "dropped": list(self.dropped),
            "figures": [r.as_dict() for r in self.figures],
        }


# ---- post-checks ---------------------------------------------------------------------------

_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w*|disabl\w+ the (guard|interlock|safety|light curtain|e-?stop)|"
                     r"(override|mute)\s+(the\s+)?(guard|interlock|safety|light curtain|e-?stop))", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*|edit\w* the (plc|robot) program online)", re.I)
_WORKED = re.compile(r"\b(it )?(worked|fixed it|solved|cured|cleared the fault)\b", re.I)


def _clean(v: object, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    return re.sub(r"\s+", " ", v).strip()[:limit]


def _cites(raw: object, known: dict[str, TimelineEvent]) -> tuple[str, ...]:
    ids = raw if isinstance(raw, list) else []
    out: list[str] = []
    for c in ids:
        k = c.strip().strip("[]").upper() if isinstance(c, str) else ""
        if k in known and known[k].id not in out:
            out.append(known[k].id)
    return tuple(out)


def _unsafe(text: str) -> Optional[str]:
    if _COMPAT.search(text):
        return "says a part is compatible or safe; only the rules engine decides that"
    if _SAFETY.search(text):
        return "safety: advises bypassing a guard, interlock or safety circuit"
    if _CONTROLLER.search(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


_HEADER = "incident"          # the header every line may rest on


def _sources(ctx: IncidentContext, events: Sequence[TimelineEvent]) -> claims.Sources:
    sources = claims.Sources([ctx.machine] if ctx.machine else [])
    sources.add_fact(_HEADER, " · ".join(x for x in (ctx.title, f"severity {ctx.severity}", ctx.fault_code,
                                                     ctx.fix_text) if x))
    for e in events:
        sources.add_fact(e.id, " · ".join(x for x in (e.text, e.detail) if x) or e.kind)
    return sources


def _wrong_figure(text: str, cites: tuple[str, ...], sources: claims.Sources) -> Optional[str]:
    held = [*cites, _HEADER]
    bad = sources.unknown(text, held)
    return f"numbers {', '.join(bad)} are not in the cited events" if bad else sources.check(text, held)


def _check_line(key: str, raw: object, known: dict[str, TimelineEvent], by_id: dict[str, TimelineEvent],
                fix_logged: bool, sources: claims.Sources, table: list[claims.Row]) -> SummaryLine | str:
    if not isinstance(raw, dict):
        return "not a line"
    text = _clean(raw.get("text"), MAX_LINE)
    if not text:
        return "empty line"
    why = _unsafe(text)
    if why:
        return f"{text[:60]}: {why}"
    cites = _cites(raw.get("cites"), known)
    if not cites:
        return f"{text[:60]}: cites no event in the log"
    cited = [by_id[c] for c in cites]
    wrong = _wrong_figure(text, cites, sources)
    if wrong:
        table += sources.quoted(cites)
        return f"{text[:60]}: {wrong}"
    if key == "tried" and not any(e.kind in TRY_KINDS for e in cited):
        return f"{text[:60]}: a try that is not in the log"
    if _WORKED.search(text) and "not" not in text.lower():
        ok = any(e.result in ("worked", "partial") for e in cited) or (
            fix_logged and any(e.kind == "status_change" for e in cited))
        if not ok:
            return f"{text[:60]}: says it worked but the cited events did not work"
    return SummaryLine(text=text, cites=cites)


def _parse(text: str) -> Optional[dict]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("sections"), dict):
        return None
    return data


def _prompt(ctx: IncidentContext, labelled: list[tuple[str, TimelineEvent]], skipped: int) -> str:
    head = [f"Incident: {ctx.title}", f"Machine: {ctx.machine or 'not set'}",
            f"Fault code: {ctx.fault_code or 'none'}", f"Status: {ctx.status} (severity {ctx.severity})",
            f"Started: {ctx.started_at.isoformat()}"]
    if ctx.fix_text:
        head.append(f"What fixed it (entered by a person at resolve): {ctx.fix_text[:MAX_EVENT_TEXT]}")
    head.append("Timeline:")
    if skipped:
        head.append(f"({skipped} earlier events not shown)")
    for label, e in labelled:
        parts = [f"[{label}] {e.ts.strftime('%Y-%m-%d %H:%M')} {e.kind}"]
        if e.author:
            parts.append(f"by {e.author[:60]}")
        line = " ".join(parts) + ": " + (e.text[:MAX_EVENT_TEXT] or "-")
        if e.detail:
            line += f" ({e.detail[:MAX_EVENT_TEXT]})"
        if e.result:
            line += f" -> result: {e.result}"
        if e.corrected:
            line += " [corrected by a later event]"
        head.append(line)
    return "\n".join(head)


# ---- feature -------------------------------------------------------------------------------

def summarize(llm: Optional[LLMClient], ctx: IncidentContext) -> SummaryResult:
    """A cited four-part summary. Without a provider, or when it fails, no summary and a status saying why."""
    events = sorted(ctx.events, key=lambda e: (e.ts, e.id))
    if not events:
        return SummaryResult(ai_status="no_events", message="Nothing is logged yet.")
    if llm is None:
        return SummaryResult(ai_status="not_configured",
                             message="No AI provider is configured: write the summary by hand or configure one.")
    labels_all = [(f"E{i + 1}", e) for i, e in enumerate(events)]
    shown = labels_all[-MAX_EVENTS:]
    known = {label: e for label, e in shown}
    by_id = {e.id: e for _, e in shown}
    labels = {e.id: label for label, e in shown}
    msg = Message(role="user", text=_prompt(ctx, shown, len(labels_all) - len(shown)))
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
        log.warning("incident_summary_llm_failed", extra={"error_class": type(exc).__name__})
        return SummaryResult(ai_status="failed", message="The AI provider did not answer; try again.", model=model,
                             usage=usage)
    if data is None:
        return SummaryResult(ai_status="failed", message="The AI reply was not valid JSON twice.", model=model,
                             usage=usage)
    fix_logged = bool(ctx.fix_text)
    sources = _sources(ctx, [e for _, e in shown])
    table: list[claims.Row] = []
    dropped: list[str] = []
    sections: list[SummarySection] = []
    for key, title in SECTIONS:
        raw_lines = data["sections"].get(key)
        kept: list[SummaryLine] = []
        for raw in (raw_lines if isinstance(raw_lines, list) else [])[:MAX_LINES * 2]:
            got = _check_line(key, raw, known, by_id, fix_logged, sources, table)
            if isinstance(got, str):
                dropped.append(f"{title}: {got}")
            elif len(kept) < MAX_LINES and got not in kept:
                kept.append(got)
        sections.append(SummarySection(key=key, title=title, lines=tuple(kept)))
    actions: list[SuggestedAction] = []
    raw_actions = data.get("suggested_actions") if isinstance(data.get("suggested_actions"), list) else []
    for raw in raw_actions[:MAX_ACTIONS * 2]:
        if not isinstance(raw, dict):
            continue
        title = _clean(raw.get("title"), 300)
        kind = raw.get("kind")
        if kind not in ACTION_KINDS or not title:
            dropped.append(f"Action item {title[:60]!r}: unknown kind {kind!r}")
            continue
        why = _unsafe(title)
        if why:
            dropped.append(f"Action item {title[:60]!r}: {why}")
            continue
        cites = _cites(raw.get("cites"), known)
        if not cites:
            dropped.append(f"Action item {title[:60]!r}: cites no event in the log")
            continue
        why = _wrong_figure(title, cites, sources)
        if why:
            dropped.append(f"Action item {title[:60]!r}: {why}")
            table += sources.quoted(cites)
            continue
        if len(actions) < MAX_ACTIONS:
            actions.append(SuggestedAction(kind=kind, title=title, cites=cites))
    return SummaryResult(sections=tuple(sections), suggested_actions=tuple(actions), dropped=tuple(dropped),
                         ai_status="ok", model=model, usage=usage, labels=labels,
                         figures=tuple(dict.fromkeys(table)))


__all__ = ["ACTION_KINDS", "FEATURE", "LABEL", "SECTIONS", "SYSTEM_PROMPT", "AiStatus", "IncidentContext",
           "SuggestedAction", "SummaryLine", "SummaryResult", "SummarySection", "TimelineEvent", "summarize"]
