"""Improvement options for a top loss: the model proposes, fixed rules decide what reaches the engineer.

One bounded call per loss. The model sees the loss (minutes, stops, share, window) and the machine's facts
(parts with lifecycle and shelf stock, work orders, process drift flags, manual pages), each with a source
id, and replies with JSON options. Deterministic post-checks then:

* keep only categories the calculator knows; the horizon (short / long) comes from the category, not the model;
* keep only sources a fact actually carries; an option citing none is dropped;
* drop any option that states money (cost, savings, payback, ROI): ``rules.payback`` alone does the money;
* drop any option that calls a part compatible or safe, advises a safety bypass, or writes to a controller;
* bound text, dedupe titles, cap the options per loss, and keep effort hints (labour hours, install
  downtime minutes) only when they are sane numbers. They are shown as "AI estimate, edit".

AI proposes and explains. It never says a part is compatible or safe to install, and never states money.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from rules.payback import CATEGORIES, horizon_for

from ai.core.llm import LLMClient, Message, Usage

log = logging.getLogger(__name__)

FEATURE = "improvement_proposals"
MAX_OPTIONS = 3
MAX_LOSSES = 5
MAX_SOURCES = 40
MAX_TOKENS = 2048
MAX_TITLE = 160
MAX_TEXT = 1200
MAX_RISKS = 5
MAX_RISK = 300
MAX_DETAIL = 300
MAX_LABOUR_HOURS = 2000
MAX_INSTALL_MINUTES = 10080

SourceKind = Literal["loss", "work_order", "part", "drift", "manual", "machine"]
AiStatus = Literal["ok", "not_configured", "failed"]

SYSTEM_PROMPT = """You help a line engineer decide what to fix or automate next on a production line.
You get one loss (unplanned stop minutes for a machine and reason, from the plant's MES data) and the
facts on file for that machine. Every fact starts with its source id in brackets, like [wo:WO-1001].

Propose 2 or 3 options to reduce this loss. For each option:
- category: one of fix, spare, pm_change, poka_yoke (short-term) or retrofit, automation, redesign (long-term).
  Give at least one short-term option; add a long-term one when the facts support it.
- title: a short imperative line. what: the concrete work to do. why: how the facts point to it.
- risks: what could go wrong or what to check first.
- sources: the ids of the facts the option rests on. Always cite [loss]; cite only ids you were given.
- labour_hours and install_downtime_minutes: optional [low, high] effort estimates, or omit them.

Rules:
- Never state money: no costs, prices, savings, payback, ROI or currency. A fixed calculator does the
  money from numbers the plant enters.
- Never say a part is compatible, equivalent, drop-in, approved or safe to install. Part selection is
  decided by the rules engine and a person.
- Never suggest bypassing, jumpering or defeating a guard, interlock, light curtain or safety circuit, and
  never suggest writing or downloading to a PLC, robot or drive. This system is read-only toward the plant.
- Use only the facts given. Do not invent work orders, parts, manual pages or numbers.
Reply with one JSON object and nothing else:
{"options": [{"category": str, "title": str, "what": str, "why": str, "risks": [str], "sources": [str],
"labour_hours": [number, number], "install_downtime_minutes": [number, number]}]}
"""


# ---- inputs --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Source:
    """One fact an option may cite. ``id`` is stable within a request (loss, wo:<id>, part:<n>, ...)."""
    id: str
    kind: SourceKind
    label: str
    detail: str = ""
    href: Optional[str] = None


@dataclass(frozen=True)
class LossFacts:
    key: str
    label: str
    machine_id: Optional[str]
    machine_name: Optional[str]
    reason_code: Optional[str]
    reason_text: Optional[str]
    minutes: float
    events: int
    share: float
    window_days: float

    def source(self) -> Source:
        reason = " · ".join(x for x in (self.reason_code, self.reason_text) if x) or "no reason given"
        where = self.machine_name or "line (no machine matched)"
        return Source(id="loss", kind="loss", label=f"Loss data: {where} · {reason}",
                      detail=(f"{self.minutes:g} min of unplanned stops in {self.events} stops over "
                              f"{self.window_days:g} days, {self.share * 100:.0f}% of the line's unplanned downtime"))


@dataclass(frozen=True)
class MachineFacts:
    machine_id: str
    name: str
    oem: Optional[str] = None
    model: Optional[str] = None
    category: Optional[str] = None
    sources: tuple[Source, ...] = ()


@dataclass(frozen=True)
class LossContext:
    loss: LossFacts
    machine: Optional[MachineFacts]

    def sources(self) -> dict[str, Source]:
        out = {"loss": self.loss.source()}
        for s in (self.machine.sources if self.machine else ())[:MAX_SOURCES]:
            out.setdefault(s.id, s)
        return out


# ---- outputs -------------------------------------------------------------------------------

@dataclass(frozen=True)
class OptionDraft:
    horizon: Literal["short", "long"]
    category: str
    title: str
    what: str
    why: str
    risks: tuple[str, ...]
    sources: tuple[Source, ...]
    labour_hours: Optional[tuple[float, float]] = None
    install_downtime_minutes: Optional[tuple[float, float]] = None


@dataclass(frozen=True)
class DroppedOption:
    title: str
    reason: str


@dataclass(frozen=True)
class LossProposals:
    loss: LossFacts
    options: tuple[OptionDraft, ...]
    dropped: tuple[DroppedOption, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    calls: int = 0


# ---- post-checks ---------------------------------------------------------------------------

_MONEY = [
    re.compile(r"[$€£¥₹]\s?\d"),
    re.compile(r"\d[\d,.\s]*\s?[kKmM]?\s?(usd|eur|gbp|chf|cad|aud|inr|dollars?|euros?|pounds)\b", re.I),
    re.compile(r"\b(payback|pays? (for )?itself|roi|return on investment|npv|net present value|"
               r"(cost|costs|saves?|savings?|price|priced)\s+(of\s+)?(about|around|roughly|approx\.?|~)?\s*\d)", re.I),
]
_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w*|disabl\w+ the (guard|interlock|safety|light curtain|e-?stop)|"
                     r"(override|mute)\s+(the\s+)?(guard|interlock|safety|light curtain|e-?stop))", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*|edit\w* the (plc|robot) program online)", re.I)


def _clean(v: object, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    return re.sub(r"\s+", " ", v).strip()[:limit]


def _effort(v: object, upper: float) -> Optional[tuple[float, float]]:
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        return None
    try:
        lo, hi = float(v[0]), float(v[1])
    except (TypeError, ValueError):
        return None
    if not (0 <= lo <= hi <= upper):
        return None
    norm = lambda x: int(x) if x.is_integer() else round(x, 1)  # noqa: E731
    return (norm(lo), norm(hi))


def _check(raw: dict, known: dict[str, Source]) -> OptionDraft | DroppedOption:
    title = _clean(raw.get("title"), MAX_TITLE)
    if not title:
        return DroppedOption("", "empty title")
    category = raw.get("category")
    if category not in CATEGORIES:
        return DroppedOption(title, f"unknown category {category!r}")
    what, why = _clean(raw.get("what"), MAX_TEXT), _clean(raw.get("why"), MAX_TEXT)
    if not what:
        return DroppedOption(title, "empty what-to-do")
    risks_raw = raw.get("risks") if isinstance(raw.get("risks"), list) else []
    risks = tuple(r for r in (_clean(x, MAX_RISK) for x in risks_raw[:MAX_RISKS]) if r)
    text = " ".join((title, what, why, *risks))
    if any(p.search(text) for p in _MONEY):
        return DroppedOption(title, "states money; the payback calculator does the money")
    if _COMPAT.search(text):
        return DroppedOption(title, "says a part is compatible or safe; only the rules engine decides that")
    if _SAFETY.search(text):
        return DroppedOption(title, "safety: advises bypassing a guard, interlock or safety circuit")
    if _CONTROLLER.search(text):
        return DroppedOption(title, "writes to a controller; this system is read-only toward the plant")
    ids = raw.get("sources") if isinstance(raw.get("sources"), list) else []
    cited: list[Source] = []
    for sid in ids:
        if isinstance(sid, str) and sid.strip() in known and known[sid.strip()] not in cited:
            cited.append(known[sid.strip()])
    if not cited:
        return DroppedOption(title, "cites no evidence it was given")
    return OptionDraft(horizon=horizon_for(category), category=category, title=title, what=what, why=why,
                       risks=risks, sources=tuple(cited),
                       labour_hours=_effort(raw.get("labour_hours"), MAX_LABOUR_HOURS),
                       install_downtime_minutes=_effort(raw.get("install_downtime_minutes"), MAX_INSTALL_MINUTES))


def _parse(text: str) -> Optional[list[dict]]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("options"), list):
        return None
    return [o for o in data["options"] if isinstance(o, dict)]


def _prompt(ctx: LossContext, sources: dict[str, Source]) -> str:
    m = ctx.machine
    head = ["Loss to attack:", f"[loss] {sources['loss'].label}: {sources['loss'].detail}"]
    if m is None:
        head.append("Machine: no machine matched (line-level stops). Propose line-level options.")
    else:
        head.append("Machine: " + ", ".join(x for x in (m.name, m.oem, m.model, m.category) if x))
        if len(sources) > 1:
            head.append("Facts on file for this machine:")
        else:
            head.append("No other facts on file for this machine.")
    for s in list(sources.values())[1:]:
        detail = f": {s.detail[:MAX_DETAIL]}" if s.detail else ""
        head.append(f"[{s.id}] ({s.kind}) {s.label[:MAX_DETAIL]}{detail}")
    return "\n".join(head)


# ---- feature -------------------------------------------------------------------------------

def propose_for_loss(llm: Optional[LLMClient], ctx: LossContext, *, max_options: int = MAX_OPTIONS) -> LossProposals:
    """Options for one loss. Without a provider, or when it fails, no options and a status that says why."""
    if llm is None:
        return LossProposals(ctx.loss, (), ai_status="not_configured",
                             message="No AI provider is configured: add options by hand or configure one.")
    sources = ctx.sources()
    msg = Message(role="user", text=_prompt(ctx, sources))
    usage, model, calls = Usage(), None, 0
    raw: Optional[list[dict]] = None
    try:
        for _ in range(2):            # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            calls += 1
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            raw = _parse(resp.text)
            if raw is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("proposals_llm_failed", extra={"error_class": type(exc).__name__})
        return LossProposals(ctx.loss, (), ai_status="failed", message="The AI provider did not answer; try again.",
                             model=model, usage=usage, calls=calls)
    if raw is None:
        return LossProposals(ctx.loss, (), ai_status="failed", message="The AI reply was not valid JSON twice.",
                             model=model, usage=usage, calls=calls)
    kept: list[OptionDraft] = []
    dropped: list[DroppedOption] = []
    seen: set[str] = set()
    for item in raw:
        got = _check(item, sources)
        if isinstance(got, DroppedOption):
            dropped.append(got)
            continue
        key = got.title.casefold().strip()
        if key in seen:
            dropped.append(DroppedOption(got.title, "duplicate title"))
            continue
        if len(kept) >= max_options:
            dropped.append(DroppedOption(got.title, f"more than {max_options} options"))
            continue
        seen.add(key)
        kept.append(got)
    return LossProposals(ctx.loss, tuple(kept), tuple(dropped), ai_status="ok", model=model, usage=usage, calls=calls)


def propose(llm: Optional[LLMClient], contexts: Sequence[LossContext], *, max_losses: int = 3,
            max_options: int = MAX_OPTIONS) -> list[LossProposals]:
    """Options for the first ``max_losses`` losses (bounded by MAX_LOSSES), in the order given."""
    n = max(0, min(max_losses, MAX_LOSSES))
    return [propose_for_loss(llm, c, max_options=max_options) for c in list(contexts)[:n]]


__all__ = ["FEATURE", "MAX_LOSSES", "MAX_OPTIONS", "SYSTEM_PROMPT", "AiStatus", "DroppedOption", "LossContext",
           "LossFacts", "LossProposals", "MachineFacts", "OptionDraft", "Source", "SourceKind", "propose",
           "propose_for_loss"]
