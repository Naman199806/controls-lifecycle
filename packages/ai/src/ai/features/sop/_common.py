"""Facts with ids, the bounded JSON call with one retry, and the safety screen every drafted line passes
before a person sees it. (Features do not import each other, so this mirrors problem_report's helpers.)"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Literal, Optional

from rules.sop import bypasses_safety, writes_controller

from ai.core.llm import LLMClient, LLMResponse, Message, Usage

log = logging.getLogger("ai.features.sop")

AiStatus = Literal["ok", "not_configured", "failed", "no_evidence"]
FactKind = Literal["incident", "event", "action", "part", "photo", "report", "manual", "downtime"]
MAX_FACTS = 150
MAX_DETAIL = 300


@dataclass(frozen=True)
class Fact:
    """One thing the model may cite: incident, ev:<id>, act:<id>, photo:<event id>, report:<id>, manual:<id>.
    ``ref`` carries "<incident id>/<event id>" for a photo."""
    id: str
    kind: FactKind
    label: str
    detail: str = ""
    ts: Optional[str] = None
    ref: Optional[str] = None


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


def unsafe(text: str) -> Optional[str]:
    """Why a drafted line may not reach a person, or None."""
    if _COMPAT.search(text):
        return "says a part is compatible or safe; only the rules engine and a person decide that"
    if bypasses_safety(text):
        return "safety: bypasses a guard, interlock or safety device"
    if writes_controller(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


def clean(v: object, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    return re.sub(r"\s+", " ", v).strip()[:limit]


def cited(ids: object, facts: dict[str, Fact]) -> list[str]:
    out: list[str] = []
    for sid in ids if isinstance(ids, list) else []:
        if isinstance(sid, str) and sid.strip() in facts and sid.strip() not in out:
            out.append(sid.strip())
    return out


def parse_object(text: str, key: str) -> Optional[dict]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get(key), dict):
        return None
    return data[key]


@dataclass(frozen=True)
class CallResult:
    value: Optional[dict]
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
