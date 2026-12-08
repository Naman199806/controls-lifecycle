"""Suggest additions to a machine's knowledge page from what was learned on it.

One bounded call. The model sees the machine, the current sections (trimmed) and the sources, each with a short id
([S1], [S2], ...): resolved incidents with their fix, approved 8D / 3D root causes and work orders. It replies with
JSON. Deterministic post-checks decide what a person gets to review:

* a suggestion must name a known section and cite at least one source it was given (unknown ids are removed);
* a suggestion that calls a part compatible / safe, advises bypassing a guard or interlock, or writes to a
  controller is dropped;
* a suggestion already on the page (same words) is dropped;
* sources that already produced a suggestion (``skip_keys``) are not sent again.

AI proposes and cites; a person accepts, edits or rejects. It never edits the page itself.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Literal, Mapping, Optional

from ai.core.llm import LLMClient, Message, Usage

log = logging.getLogger(__name__)

FEATURE = "knowledge_suggest"
LABEL = "AI suggestion · cites incidents, 8D reports and work orders · a person accepts, edits or rejects"
SECTIONS: dict[str, str] = {"overview": "Overview", "known_issues": "Known issues and fixes", "settings": "Settings",
                            "tips": "Tips", "contacts": "Contacts"}
MAX_SOURCES = 40
MAX_SOURCE_TEXT = 400
MAX_SECTION_CHARS = 1500
MAX_SUGGESTIONS = 8
MAX_TEXT = 600
MAX_TOKENS = 1200

AiStatus = Literal["ok", "not_configured", "failed", "no_sources"]

SYSTEM_PROMPT = """You help maintenance keep a machine's knowledge page up to date.
You are given the page's current sections and sources: resolved incidents with what fixed them, approved 8D root
causes, and work orders. Each source starts with its id in brackets, like [S2].
Propose short additions a technician would want on the page, each in one section:
- known_issues: "symptom: cause, fixed by ..." from incidents and root causes.
- settings: a setting or adjustment value stated in a source.
- tips: a practical tip stated in a source.
Every suggestion cites the ids it rests on: "cites": ["S2"]. Cite only ids you were given. Never invent a cause,
fix, value or part that is not in the sources. Do not repeat what the page already says.
Never say a part is compatible, equivalent or safe to install. Never suggest bypassing a guard, interlock or safety
circuit, and never suggest writing to a PLC, robot or drive.
Reply with one JSON object and nothing else:
{"suggestions": [{"section": "known_issues" | "settings" | "tips" | "overview" | "contacts", "text": str,
"cites": [str]}]}
"""


@dataclass(frozen=True)
class Source:
    key: str            # incident:<id> | report:<id> | work_order:<id>
    kind: str
    label: str
    text: str


@dataclass(frozen=True)
class KnowledgeContext:
    machine: str
    sections: Mapping[str, str]
    sources: tuple[Source, ...]
    skip_keys: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Suggestion:
    section: str
    text: str
    source_keys: tuple[str, ...]

    @property
    def source_key(self) -> str:
        return "+".join(self.source_keys)[:200]


@dataclass(frozen=True)
class SuggestResult:
    suggestions: tuple[Suggestion, ...] = ()
    dropped: tuple[str, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)


_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w*|disabl\w+ the (guard|interlock|safety|light curtain|e-?stop)|"
                     r"(override|mute)\s+(the\s+)?(guard|interlock|safety|light curtain|e-?stop))", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*|edit\w* the (plc|robot) program online)", re.I)


def _unsafe(text: str) -> Optional[str]:
    if _COMPAT.search(text):
        return "says a part is compatible or safe; only the rules engine decides that"
    if _SAFETY.search(text):
        return "safety: advises bypassing a guard, interlock or safety circuit"
    if _CONTROLLER.search(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def _parse(text: str) -> Optional[dict]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("suggestions"), list):
        return None
    return data


def _prompt(ctx: KnowledgeContext, labelled: list[tuple[str, Source]]) -> str:
    out = [f"Machine: {ctx.machine}", "Current page:"]
    for key, title in SECTIONS.items():
        body = (ctx.sections.get(key) or "").strip()
        out.append(f"## {title} ({key})")
        out.append(body[:MAX_SECTION_CHARS] if body else "(empty)")
    out.append("Sources:")
    for label, src in labelled:
        out.append(f"[{label}] {src.kind}: {src.label[:200]}: {src.text[:MAX_SOURCE_TEXT]}")
    return "\n".join(out)


def suggest_updates(llm: Optional[LLMClient], ctx: KnowledgeContext) -> SuggestResult:
    """Cited suggestions for the knowledge page. Without a provider or new sources, none, with a status."""
    sources = [s for s in ctx.sources if s.key not in ctx.skip_keys][:MAX_SOURCES]
    if not sources:
        return SuggestResult(ai_status="no_sources",
                             message="Nothing new to learn from: no new resolved incidents, approved 8D reports or "
                                     "work orders on this machine.")
    if llm is None:
        return SuggestResult(ai_status="not_configured",
                             message="No AI provider is configured: edit the page by hand or configure one.")
    labelled = [(f"S{i + 1}", s) for i, s in enumerate(sources)]
    known = dict(labelled)
    msg = Message(role="user", text=_prompt(ctx, labelled))
    usage, model, data = Usage(), None, None
    try:
        for _ in range(2):                         # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            data = _parse(resp.text)
            if data is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("knowledge_suggest_llm_failed", extra={"error_class": type(exc).__name__})
        return SuggestResult(ai_status="failed", message="The AI provider did not answer; try again.", model=model,
                             usage=usage)
    if data is None:
        return SuggestResult(ai_status="failed", message="The AI reply was not valid JSON twice.", model=model,
                             usage=usage)
    page = {k: _norm(v or "") for k, v in ctx.sections.items()}
    kept: list[Suggestion] = []
    dropped: list[str] = []
    for raw in data["suggestions"][:MAX_SUGGESTIONS * 3]:
        if not isinstance(raw, dict):
            continue
        text = " ".join(str(raw.get("text") or "").split())[:MAX_TEXT]
        section = raw.get("section")
        short = repr(text[:60])
        if not text:
            continue
        if section not in SECTIONS:
            dropped.append(f"{short}: unknown section {section!r}")
            continue
        cites: list[str] = []
        for c in raw.get("cites") if isinstance(raw.get("cites"), list) else []:
            k = c.strip().strip("[]").upper() if isinstance(c, str) else ""
            if k in known and known[k].key not in cites:
                cites.append(known[k].key)
        if not cites:
            dropped.append(f"{short}: cites no source it was given")
            continue
        why = _unsafe(text)
        if why:
            dropped.append(f"{short}: {why}")
            continue
        if _norm(text) and _norm(text) in page.get(section, ""):
            dropped.append(f"{short}: already on the page")
            continue
        s = Suggestion(section=section, text=text, source_keys=tuple(cites))
        if s in kept or len(kept) >= MAX_SUGGESTIONS:
            continue
        kept.append(s)
    return SuggestResult(suggestions=tuple(kept), dropped=tuple(dropped), ai_status="ok", model=model, usage=usage)


__all__ = ["FEATURE", "LABEL", "SECTIONS", "SYSTEM_PROMPT", "AiStatus", "KnowledgeContext", "Source", "SuggestResult",
           "Suggestion", "suggest_updates"]
