"""Parameter values for a parametric CAD template, from a short request or a proposal (brief 83).

The model picks a template (unless the person already chose one) and proposes values with a reason each.
It never draws geometry: the cad package builds the part from the values in code. Fixed post-checks keep
only known parameters with values of the right type inside the template's range (out-of-range values are
dropped, never clamped), drop duplicates, and drop any value whose reason calls the part safe, safety-rated,
compliant or certified. The person edits the values; DFM rules decide whether the part can be approved.

This feature does not import the cad package: the caller passes plain template briefs.
"""
from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Sequence

from ai.core.llm import LLMClient, Message, Usage

log = logging.getLogger(__name__)

FEATURE = "cad_parameters"
MAX_REQUEST = 2000
MAX_REASON = 300
MAX_TOKENS = 1024

AiStatus = Literal["ok", "not_configured", "failed"]

SYSTEM_PROMPT = """You help a maintenance engineer fill in the parameters of a parametric part template
(a sensor bracket, a mounting plate, a clamp block, a sheet guard panel, a V locating block).
The geometry is built by code from the parameters; you only choose values.

Pick the one template that fits the request (when a template is given, use it) and propose values for the
parameters the request or the context tells you. For each value give a short reason that points to the
request. Use the units shown (mm unless stated), stay inside each range, use only the listed choices.
Leave out parameters the request does not tell you: their defaults stay and the person edits them.

Never say a part is safe, safety-rated, compliant, certified, approved or fit for a safety function.
Guards and brackets made from these templates are drafts a qualified person checks.
Reply with one JSON object and nothing else:
{"template": str, "template_reason": str, "values": [{"name": str, "value": number or str, "reason": str}]}
"""

_CLAIMS = re.compile(r"\b(safety[- ]rated|safe to (use|install)|is safe|compliant|complies|certified|"
                     r"conform\w*|approved|meets (en|iso|osha|ce)\b)", re.I)


@dataclass(frozen=True)
class ParamBrief:
    name: str
    label: str
    kind: Literal["number", "integer", "choice"]
    default: Any
    unit: str = "mm"
    min: Optional[float] = None
    max: Optional[float] = None
    choices: tuple[str, ...] = ()
    help: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ParamBrief":
        return cls(name=d["name"], label=d.get("label", d["name"]), kind=d["kind"], default=d.get("default"),
                   unit=d.get("unit") or "", min=d.get("min"), max=d.get("max"),
                   choices=tuple(d.get("choices") or ()), help=d.get("help") or "")

    def line(self) -> str:
        if self.kind == "choice":
            rng = "one of " + ", ".join(self.choices)
        else:
            unit = f" {self.unit}" if self.unit else ""
            rng = f"{'whole number ' if self.kind == 'integer' else ''}{self.min:g}-{self.max:g}{unit}"
        hint = f"; {self.help}" if self.help else ""
        return f"  - {self.name} ({self.label}): {rng}; default {self.default}{hint}"


@dataclass(frozen=True)
class TemplateBrief:
    key: str
    label: str
    summary: str
    params: tuple[ParamBrief, ...]

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "TemplateBrief":
        return cls(key=d["key"], label=d["label"], summary=d.get("summary", ""),
                   params=tuple(ParamBrief.from_dict(p) for p in d["params"]))


@dataclass(frozen=True)
class ProposedValue:
    name: str
    value: Any
    reason: str


@dataclass(frozen=True)
class DroppedValue:
    name: str
    reason: str


@dataclass(frozen=True)
class ParamSuggestion:
    template: Optional[str]
    values: tuple[ProposedValue, ...] = ()
    dropped: tuple[DroppedValue, ...] = ()
    template_reason: str = ""
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    calls: int = 0


def _clean(v: object, limit: int) -> str:
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else ""


def _value(p: ParamBrief, raw: Any) -> tuple[Any, Optional[str]]:
    if p.kind == "choice":
        v = str(raw).strip() if isinstance(raw, (str, int, float)) and not isinstance(raw, bool) else None
        return (v, None) if v in p.choices else (None, f"not a listed choice ({', '.join(p.choices)})")
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return None, "not a number"
    try:
        num = float(raw)
    except ValueError:
        return None, "not a number"
    if not math.isfinite(num):
        return None, "not a number"
    if p.kind == "integer":
        if not num.is_integer():
            return None, "not a whole number"
        num = int(num)
    elif num.is_integer():
        num = int(num)
    if (p.min is not None and num < p.min) or (p.max is not None and num > p.max):
        return None, f"outside the range {p.min:g}-{p.max:g} {p.unit}".rstrip()
    return num, None


def _parse(text: str) -> Optional[dict]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("values", []), list):
        return None
    return data


def _prompt(request: str, templates: Sequence[TemplateBrief], context: str) -> str:
    lines = ["Request:", request[:MAX_REQUEST].strip() or "(none)"]
    if context.strip():
        lines += ["", "Context (an improvement proposal for the machine):", context[:MAX_REQUEST].strip()]
    lines += ["", "Templates:"]
    for t in templates:
        lines.append(f"[{t.key}] {t.label}: {t.summary}")
        lines += [p.line() for p in t.params]
    return "\n".join(lines)


def suggest_parameters(llm: Optional[LLMClient], request: str, templates: Sequence[TemplateBrief], *,
                       template: Optional[str] = None, context: str = "") -> ParamSuggestion:
    """Template and parameter values proposed by the model, after the fixed checks. Never raises on the model."""
    offered = [t for t in templates if template is None or t.key == template]
    if llm is None:
        return ParamSuggestion(template, ai_status="not_configured",
                               message="No AI provider is configured: fill the parameters by hand.")
    if not offered:
        return ParamSuggestion(None, ai_status="ok", message="No such template.")
    msg = Message(role="user", text=_prompt(request, offered, context))
    usage, model, calls, data = Usage(), None, 0, None
    try:
        for _ in range(2):            # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            calls += 1
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            data = _parse(resp.text)
            if data is not None:
                break
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("cad_params_llm_failed", extra={"error_class": type(exc).__name__})
        return ParamSuggestion(template, ai_status="failed", message="The AI provider did not answer; try again.",
                               model=model, usage=usage, calls=calls)
    if data is None:
        return ParamSuggestion(template, ai_status="failed", message="The AI reply was not valid JSON twice.",
                               model=model, usage=usage, calls=calls)
    by_key = {t.key: t for t in offered}
    key = template if template is not None else data.get("template")
    chosen = by_key.get(key) if isinstance(key, str) else None
    if chosen is None:
        return ParamSuggestion(None, ai_status="ok", model=model, usage=usage, calls=calls,
                               message="The AI did not match the request to a template: pick one by hand.")
    specs = {p.name: p for p in chosen.params}
    kept: list[ProposedValue] = []
    dropped: list[DroppedValue] = []
    seen: set[str] = set()
    for item in data.get("values") or []:
        if not isinstance(item, dict):
            continue
        name = _clean(item.get("name"), 60)
        reason = _clean(item.get("reason"), MAX_REASON)
        spec = specs.get(name)
        if spec is None:
            dropped.append(DroppedValue(name, "unknown parameter for this template"))
            continue
        if name in seen:
            dropped.append(DroppedValue(name, "duplicate value"))
            continue
        if _CLAIMS.search(reason):
            dropped.append(DroppedValue(name, "reason claims safety or compliance; only a qualified person judges that"))
            continue
        value, why = _value(spec, item.get("value"))
        if why:
            dropped.append(DroppedValue(name, why))
            continue
        seen.add(name)
        kept.append(ProposedValue(name, value, reason))
    tr = _clean(data.get("template_reason"), MAX_REASON)
    return ParamSuggestion(chosen.key, tuple(kept), tuple(dropped), "" if _CLAIMS.search(tr) else tr,
                           ai_status="ok", model=model, usage=usage, calls=calls)


__all__ = ["FEATURE", "SYSTEM_PROMPT", "AiStatus", "DroppedValue", "ParamBrief", "ParamSuggestion", "ProposedValue",
           "TemplateBrief", "suggest_parameters"]
