"""Job summary (brief 155): 2 to 4 sentences drafted when a stop is closed, for the tech to confirm or edit.

Built only from the stop's fix log (tries and checks with their results, the resolve with "what fixed it"), its
comments (notes, observations, handovers) and the parts used. Photos and earlier AI suggestions are not inputs.

* One bounded LLM call; every sentence cites event ids it was given ([E1], [E2], ...). Fixed post-checks drop a
  sentence that cites nothing it was given, names a part number or code that is not in the cited events, says a
  try worked when the cited events say it did not, calls a part compatible, advises a bypass or a write to a
  controller.
* Fewer than two sentences left, no provider, or a failed call: the draft is written from the log by a fixed
  template (``origin="rules"``), so the tech always has something to confirm in one tap.

This is a **draft**. Nothing here files anything: the store files a summary to line main only once a person has
confirmed it. AI proposes and explains; it never says a part is compatible or safe to install.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional, Sequence

from ai.core.llm import LLMClient, Message, Usage

from .checks import LANGUAGE_NAMES, clean, invented_codes, normalize_language, parse_json, unsafe

log = logging.getLogger(__name__)

FEATURE = "job_summary"
LABEL = "Draft · AI suggestion · needs a person to confirm · every sentence cites the fix log"
RULES_LABEL = "Draft written from the fix log by a fixed template · needs a person to confirm"
MIN_SENTENCES = 2
MAX_SENTENCES = 4
MAX_SENTENCE = 300
MAX_EVENTS = 120
MAX_EVENT_TEXT = 300
MAX_TOKENS = 600
INPUT_KINDS = frozenset({"action", "check", "measurement", "part_used", "note", "observation", "handover",
                         "status_change"})
TRY_KINDS = frozenset({"action", "check"})

AiStatus = Literal["ok", "not_configured", "failed", "no_events"]
Origin = Literal["ai", "rules"]

SYSTEM_PROMPT = """You draft the summary a maintenance technician files after fixing a stopped machine, so the next person
finds the fix. Write 2 to 4 short sentences in {language}: the symptom, what fixed it, the part used (if any), and
one thing tried that did not work (if any). Use only the log you are given. Every event starts with its id in
brackets, like [E3]; every sentence cites the ids it rests on: "cites": ["E3"]. Cite only ids you were given.
Copy part numbers, fault codes and tag names exactly; never translate them. Never invent a step, part, measurement
or result. Never say a part is compatible, equivalent or safe to install. Never suggest bypassing a guard,
interlock or safety circuit, and never suggest writing to a PLC, robot or drive.
Reply with one JSON object and nothing else:
{{"sentences": [{{"text": str, "cites": [str]}}]}}
"""


@dataclass(frozen=True)
class LogEvent:
    id: str
    ts: datetime
    kind: str
    text: str = ""
    result: Optional[str] = None
    detail: str = ""                           # part "1756-IF16 x1", measurement "4.2 bar"
    author: Optional[str] = None
    corrected: bool = False


@dataclass(frozen=True)
class JobContext:
    title: str
    machine: Optional[str]
    fault_code: Optional[str]
    started_at: datetime
    resolved_at: Optional[datetime]
    fix_text: Optional[str]
    events: tuple[LogEvent, ...]


@dataclass(frozen=True)
class Sentence:
    text: str
    cites: tuple[str, ...]


@dataclass(frozen=True)
class SummaryDraft:
    sentences: tuple[Sentence, ...] = ()
    origin: Origin = "rules"
    dropped: tuple[str, ...] = ()
    ai_status: AiStatus = "ok"
    language: str = "en"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)

    @property
    def text(self) -> str:
        return " ".join(s.text if s.text.endswith((".", "!", "?")) else s.text + "." for s in self.sentences)

    @property
    def label(self) -> str:
        return LABEL if self.origin == "ai" else RULES_LABEL

    def body(self) -> dict:
        return {"sentences": [{"text": s.text, "cites": list(s.cites)} for s in self.sentences],
                "origin": self.origin, "dropped": list(self.dropped), "language": self.language}


def _inputs(ctx: JobContext) -> list[LogEvent]:
    return [e for e in sorted(ctx.events, key=lambda e: (e.ts, e.id)) if e.kind in INPUT_KINDS and not e.corrected]


def _minutes(ctx: JobContext) -> Optional[int]:
    if ctx.resolved_at is None:
        return None
    return max(0, round((ctx.resolved_at - ctx.started_at).total_seconds() / 60))


def template_draft(ctx: JobContext, language: Optional[str] = None) -> tuple[Sentence, ...]:
    """The fixed fallback: what fixed it, the part, a try that did not work, how long it was down. Always >= 2."""
    lang = normalize_language(language)
    es = lang == "es"
    ev = _inputs(ctx)
    resolve = next((e for e in reversed(ev) if e.kind == "status_change" and re.search(r"resolv", e.text, re.I)), None)
    worked = [e for e in ev if e.kind in TRY_KINDS and e.result in ("worked", "partial")]
    failed = [e for e in ev if e.kind in TRY_KINDS and e.result == "did_not_work"]
    parts = [e for e in ev if e.kind == "part_used" and e.detail]
    opened = ev[0] if ev else None
    out: list[Sentence] = []
    fix = clean(ctx.fix_text, MAX_SENTENCE - 40) or (clean(worked[-1].text, MAX_SENTENCE - 40) if worked else "")
    fix_cites = tuple(e.id for e in ([resolve] if resolve else []) + worked[-1:])
    code = f" ({ctx.fault_code})" if ctx.fault_code else ""
    if fix and fix_cites:
        out.append(Sentence(text=(f"{ctx.title}{code}: lo arregló {fix.rstrip('.')}" if es else
                                  f"{ctx.title}{code}: fixed by {fix.rstrip('.')}"), cites=fix_cites))
    if parts:
        names = ", ".join(e.detail for e in parts[:3])
        out.append(Sentence(text=(f"Piezas usadas: {names}" if es else f"Parts used: {names}"),
                            cites=tuple(e.id for e in parts[:3])))
    if failed:
        tried = "; ".join(clean(e.text, 80) for e in failed[:2])
        out.append(Sentence(text=(f"Se probó antes sin resultado: {tried}" if es else f"Tried first, did not work: {tried}"),
                            cites=tuple(e.id for e in failed[:2])))
    mins = _minutes(ctx)
    if len(out) < MIN_SENTENCES and opened is not None and mins is not None:
        cites = tuple(dict.fromkeys(e.id for e in (opened, resolve) if e is not None))
        out.append(Sentence(text=(f"{ctx.machine or 'La máquina'} estuvo parada {mins} min" if es else
                                  f"{ctx.machine or 'The machine'} was down {mins} min"), cites=cites))
    return tuple(out[:MAX_SENTENCES])


def _prompt(ctx: JobContext, labelled: list[tuple[str, LogEvent]]) -> str:
    head = [f"Stop: {ctx.title}", f"Machine: {ctx.machine or 'not set'}", f"Fault code: {ctx.fault_code or 'none'}"]
    if ctx.fix_text:
        head.append(f"What fixed it (entered by the tech at resolve): {ctx.fix_text[:MAX_EVENT_TEXT]}")
    head.append("Log:")
    for label, e in labelled:
        line = f"[{label}] {e.ts.strftime('%Y-%m-%d %H:%M')} {e.kind}"
        if e.author:
            line += f" by {e.author[:60]}"
        line += ": " + (e.text[:MAX_EVENT_TEXT] or "-")
        if e.detail:
            line += f" ({e.detail[:MAX_EVENT_TEXT]})"
        if e.result:
            line += f" -> result: {e.result}"
        head.append(line)
    return "\n".join(head)


_WORKED = re.compile(r"\b(worked|fixed it|solved|cured|cleared the fault|funcion[óo]|lo arregl[óo]|resolvi[óo])\b",
                     re.I)


def draft_summary(llm: Optional[LLMClient], ctx: JobContext, language: Optional[str] = None) -> SummaryDraft:
    """A 2-4 sentence draft, every sentence citing the log. Falls back to the fixed template."""
    lang = normalize_language(language)
    events = _inputs(ctx)
    if not events and not ctx.fix_text:
        return SummaryDraft(ai_status="no_events", language=lang, message="Nothing is logged yet.")
    rules = SummaryDraft(sentences=template_draft(ctx, lang), origin="rules", language=lang)
    if llm is None:
        return SummaryDraft(sentences=rules.sentences, origin="rules", ai_status="not_configured", language=lang,
                            message="No AI provider: drafted from the fix log by a fixed template.")
    shown = [(f"E{i + 1}", e) for i, e in enumerate(events[-MAX_EVENTS:])]
    known = {label: e for label, e in shown}
    msg = Message(role="user", text=_prompt(ctx, shown))
    system = SYSTEM_PROMPT.format(language=LANGUAGE_NAMES[lang])
    usage, model, data = Usage(), None, None
    try:
        for _ in range(2):
            resp = llm.complete([msg], system=system, max_tokens=MAX_TOKENS, temperature=0.0)
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            data = parse_json(resp.text, "sentences")
            if data is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("job_summary_llm_failed", extra={"error_class": type(exc).__name__})
        return SummaryDraft(sentences=rules.sentences, origin="rules", ai_status="failed", language=lang,
                            message="The AI did not answer: drafted from the fix log by a fixed template.",
                            model=model, usage=usage)
    if data is None:
        return SummaryDraft(sentences=rules.sentences, origin="rules", ai_status="failed", language=lang,
                            message="The AI reply was not valid JSON twice: drafted by a fixed template.",
                            model=model, usage=usage)
    kept: list[Sentence] = []
    dropped: list[str] = []
    sources_base = [ctx.fault_code or "", ctx.machine or "", ctx.title, ctx.fix_text or ""]
    for raw in data["sentences"][:MAX_SENTENCES * 2]:
        if not isinstance(raw, dict):
            continue
        text = clean(raw.get("text"), MAX_SENTENCE)
        if not text:
            continue
        why = unsafe(text)
        if why:
            dropped.append(f"{text[:60]}: {why}")
            continue
        cited: list[LogEvent] = []
        for c in raw.get("cites") if isinstance(raw.get("cites"), list) else []:
            e = known.get(c.strip().strip("[]").upper()) if isinstance(c, str) else None
            if e is not None and e not in cited:
                cited.append(e)
        if not cited:
            dropped.append(f"{text[:60]}: cites no event in the log")
            continue
        bad = invented_codes(text, sources_base + [f"{e.text} {e.detail}" for e in cited])
        if bad:
            dropped.append(f"{text[:60]}: names {', '.join(bad[:3])}, which is not in the cited events")
            continue
        if _WORKED.search(text) and not re.search(r"\b(not|no|didn't|sin)\b", text, re.I):
            ok = any(e.result in ("worked", "partial") or e.kind == "status_change" for e in cited)
            if not ok:
                dropped.append(f"{text[:60]}: says it worked but the cited events did not")
                continue
        if len(kept) < MAX_SENTENCES:
            kept.append(Sentence(text=text, cites=tuple(e.id for e in cited)))
    if len(kept) < MIN_SENTENCES:
        return SummaryDraft(sentences=rules.sentences, origin="rules", dropped=tuple(dropped), ai_status="ok",
                            language=lang, model=model, usage=usage,
                            message="Too few AI sentences passed the checks: drafted by a fixed template.")
    return SummaryDraft(sentences=tuple(kept), origin="ai", dropped=tuple(dropped), ai_status="ok", language=lang,
                        model=model, usage=usage)


__all__ = ["FEATURE", "LABEL", "MAX_SENTENCES", "MIN_SENTENCES", "RULES_LABEL", "SYSTEM_PROMPT", "JobContext",
           "LogEvent", "Sentence", "SummaryDraft", "draft_summary", "template_draft"]
