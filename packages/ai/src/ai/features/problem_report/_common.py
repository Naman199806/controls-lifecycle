"""Shared by the draft and cause suggestions: facts with ids, the JSON reply parser, the bounded call
with one retry, and the deterministic post-checks every AI sentence passes before a person sees it."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Literal, Optional

from ai.core import claims
from ai.core.llm import LLMClient, LLMResponse, Message, Usage

log = logging.getLogger("ai.features.problem_report")

AiStatus = Literal["ok", "not_configured", "failed", "no_evidence"]
FactKind = Literal["incident", "event", "action", "part", "downtime", "kpi", "manual", "report", "incident_past"]
MAX_FACTS = 120
MAX_DETAIL = 300


@dataclass(frozen=True)
class Fact:
    """One thing the model may cite. ``id`` is stable within a request: ev:<id>, act:<id>, part:<id>,
    downtime, kpi:<name>, report:<id>, incident:<id>, manual:<id>."""
    id: str
    kind: FactKind
    label: str
    detail: str = ""
    ts: Optional[str] = None


def known(facts: tuple[Fact, ...]) -> dict[str, Fact]:
    out: dict[str, Fact] = {}
    for f in facts[:MAX_FACTS]:
        out.setdefault(f.id, f)
    return out


def fact_lines(facts: dict[str, Fact]) -> list[str]:
    out = []
    for f in facts.values():
        when = f"{f.ts} " if f.ts else ""
        detail = f": {f.detail[:MAX_DETAIL]}" if f.detail else ""
        out.append(f"[{f.id}] {when}({f.kind}) {f.label[:MAX_DETAIL]}{detail}")
    return out


_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w*|disabl\w+ the (guard|interlock|safety|light curtain|e-?stop)|"
                     r"(override|mute)\s+(the\s+)?(guard|interlock|safety|light curtain|e-?stop))", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*|edit\w* the (plc|robot) program online)", re.I)


def unsafe(text: str) -> Optional[str]:
    """Why a sentence may not reach a person, or None."""
    if _COMPAT.search(text):
        return "says a part is compatible or safe; only the rules engine and a person decide that"
    if _SAFETY.search(text):
        return "safety: advises bypassing a guard, interlock or safety circuit"
    if _CONTROLLER.search(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


def sources_of(facts: dict[str, Fact], machine: Optional[str] = None, effect: str = "") -> claims.Sources:
    """What the cited facts say each number is. ``effect`` (the problem as stated) may be rested on by any line."""
    sources = claims.Sources([machine] if machine else [])
    if effect:
        sources.add_text("effect", effect)
    for f in facts.values():
        sources.add_fact(f.id, " · ".join(x for x in (f.label, f.detail) if x))
    return sources


def wrong_figure(text: str, cites: list[Fact], sources: claims.Sources) -> Optional[str]:
    held = [*(f.id for f in cites), "effect", "incident"]
    bad = sources.unknown(text, held)
    return f"numbers {', '.join(bad)} are not in the cited facts" if bad else sources.check(text, held)


def clean(v: object, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    return re.sub(r"\s+", " ", v).strip()[:limit]


def cited(ids: object, facts: dict[str, Fact]) -> list[Fact]:
    out: list[Fact] = []
    for sid in ids if isinstance(ids, list) else []:
        if isinstance(sid, str) and sid.strip() in facts and facts[sid.strip()] not in out:
            out.append(facts[sid.strip()])
    return out


def parse_object(text: str, key: str) -> Optional[dict | list]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get(key), (dict, list)):
        return None
    return data[key]


@dataclass(frozen=True)
class CallResult:
    value: Optional[dict | list]
    status: AiStatus
    model: Optional[str]
    usage: Usage
    calls: int


def call_json(llm: LLMClient, prompt: str, system: str, key: str, max_tokens: int, event: str) -> CallResult:
    """One bounded call, one retry on a malformed reply. A provider failure degrades, never raises."""
    usage, model, calls = Usage(), None, 0
    msg = Message(role="user", text=prompt)
    try:
        for _ in range(2):
            resp: LLMResponse = llm.complete([msg], system=system, max_tokens=max_tokens, temperature=0.0)
            calls += 1
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            value = parse_object(resp.text, key)
            if value is not None:
                return CallResult(value, "ok", model, usage, calls)
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning(event, extra={"error_class": type(exc).__name__})
        return CallResult(None, "failed", model, usage, calls)
    return CallResult(None, "failed", model, usage, calls)
