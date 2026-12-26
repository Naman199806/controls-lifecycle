"""Scheduled digest wording (brief 109): a few lines that put fixed numbers into words, each citing them.

The figures (output vs plan, downtime, incidents, voice entries, work due, ...) are computed by fixed rules in
the worker before this runs. The model sees each figure with a short id ([F1], [F2], ...) and only words them.
Deterministic post-checks decide what is kept:

* a line must cite at least one figure it was given (unknown ids are removed from its cites);
* every number in a line must appear in the figures it cites: numbers come only from the rules;
* a line that calls a part compatible or safe, advises bypassing a guard or interlock, or writes to a
  controller is dropped.

Without a provider, or when it fails, the caller sends the figures' own text (``fallback_lines``): the report
never depends on the model. AI proposes and explains. It never says a part is compatible or safe to install.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from ai.core import claims
from ai.core.llm import LLMClient, Message, Usage

log = logging.getLogger(__name__)

FEATURE = "digest"
LABEL = "AI wording · numbers from fixed rules · every line cites them"
MAX_FIGURES = 60
MAX_FIGURE_TEXT = 300
MAX_LINES = 5
MAX_LINE = 300
MAX_TOKENS = 700

AiStatus = Literal["ok", "not_configured", "failed", "no_figures"]

SYSTEM_PROMPT = """You write a short summary of a production report for the people who run the plant.
You get the report's figures, each with an id in brackets like [F3]. Fixed rules computed every number.
Write at most five short lines, most important first: the story behind the numbers, in plain words.
Every line cites the ids of the figures it rests on: "cites": ["F3"]. Cite only ids you were given.
Use only numbers that appear in the figures you cite; never compute, round, add up or invent a number.
Never say a part is compatible, equivalent or safe to install. Never suggest bypassing a guard, interlock or
safety circuit, and never suggest writing to a PLC, robot or drive.
Reply with one JSON object and nothing else: {"lines": [{"text": str, "cites": [str]}]}
"""


@dataclass(frozen=True)
class Figure:
    id: str               # stable id from the rules (e.g. "output", "downtime")
    label: str
    text: str             # the figure in words, with its number(s): "Output 3600 good units of 4000 planned"


@dataclass(frozen=True)
class DigestInput:
    kind: str
    title: str
    period: str
    figures: tuple[Figure, ...]
    machines: tuple[str, ...] = ()      # names a line may speak of, besides those the figures name themselves


@dataclass(frozen=True)
class DigestLine:
    text: str
    cites: tuple[str, ...]


@dataclass(frozen=True)
class DigestResult:
    lines: tuple[DigestLine, ...] = ()
    dropped: tuple[str, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    label: str = LABEL
    figures: tuple[claims.Row, ...] = ()    # the plain table of what the dropped lines cited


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


def _labels(figures: Sequence[Figure]) -> list[tuple[str, Figure]]:
    return [(f"F{i + 1}", f) for i, f in enumerate(figures[:MAX_FIGURES])]


def _check(raw: object, known: dict[str, Figure], sources: claims.Sources,
           table: list[claims.Row]) -> DigestLine | str:
    if not isinstance(raw, dict):
        return "not a line"
    text = _clean(raw.get("text"), MAX_LINE)
    if not text:
        return "empty line"
    why = _unsafe(text)
    if why:
        return f"{text[:60]}: {why}"
    ids = raw.get("cites") if isinstance(raw.get("cites"), list) else []
    cited: list[Figure] = []
    for c in ids:
        k = c.strip().strip("[]").upper() if isinstance(c, str) else ""
        if k in known and known[k] not in cited:
            cited.append(known[k])
    if not cited:
        return f"{text[:60]}: cites no figure of this report"
    allowed: set[str] = set()
    for f in cited:
        allowed |= _numbers(f.text)
    invented = sorted(n for n in _numbers(claims.normalize(text))
                      if n not in allowed and n.rstrip("0").rstrip(".") not in allowed)
    ids_cited = [f.id for f in cited]
    wrong = (f"numbers {', '.join(invented)} are not in the cited figures" if invented
             else sources.check(text, ids_cited))
    if wrong:
        table += sources.quoted(ids_cited)
        return f"{text[:60]}: {wrong}"
    return DigestLine(text=text, cites=tuple(f.id for f in cited))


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


def _prompt(inp: DigestInput, labelled: list[tuple[str, Figure]]) -> str:
    head = [f"Report: {inp.title}", f"Period: {inp.period}", "Figures:"]
    head += [f"[{label}] {f.text[:MAX_FIGURE_TEXT]}" for label, f in labelled]
    return "\n".join(head)


def fallback_lines(inp: DigestInput) -> tuple[DigestLine, ...]:
    """The figures' own text, one line each: what is sent when there is no model or it failed."""
    return tuple(DigestLine(text=f.text, cites=(f.id,)) for f in inp.figures[:MAX_FIGURES])


def write_digest(llm: Optional[LLMClient], inp: DigestInput) -> DigestResult:
    """At most five cited lines. Without a provider, or when it fails, no lines and a status saying why."""
    if not inp.figures:
        return DigestResult(ai_status="no_figures", message="Nothing to report for this period.")
    if llm is None:
        return DigestResult(ai_status="not_configured", message="No AI provider is configured: the figures are sent "
                                                                "as they are.")
    labelled = _labels(inp.figures)
    known = {label: f for label, f in labelled}
    msg = Message(role="user", text=_prompt(inp, labelled))
    usage, model, data = Usage(), None, None
    try:
        for _ in range(2):            # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            data = _parse(resp.text)
            if data is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the report
        log.warning("digest_llm_failed", extra={"error_class": type(exc).__name__})
        return DigestResult(ai_status="failed", message="The AI provider did not answer.", model=model, usage=usage)
    if data is None:
        return DigestResult(ai_status="failed", message="The AI reply was not valid JSON twice.", model=model,
                            usage=usage)
    sources = claims.Sources([*inp.machines, *claims.names_in(f.text for f in inp.figures)])
    for f in inp.figures[:MAX_FIGURES]:
        sources.add_fact(f.id, f.text)
    table: list[claims.Row] = []
    kept: list[DigestLine] = []
    dropped: list[str] = []
    for raw in data["lines"][:MAX_LINES * 3]:
        got = _check(raw, known, sources, table)
        if isinstance(got, str):
            dropped.append(got)
        elif len(kept) < MAX_LINES and got not in kept:
            kept.append(got)
    return DigestResult(lines=tuple(kept), dropped=tuple(dropped), ai_status="ok", model=model, usage=usage,
                        figures=tuple(dict.fromkeys(table)))


__all__ = ["AiStatus", "DigestInput", "DigestLine", "DigestResult", "FEATURE", "Figure", "LABEL", "MAX_LINES",
           "SYSTEM_PROMPT", "fallback_lines", "write_digest"]
