"""Optional model fallback for words the fixed rules did not understand (brief 96).

The model only proposes which existing action was meant. Fixed rules then keep only what the person said:
the machine must be one of the line's (by exact name), and a fault code, catalog number or reading must
appear in the words themselves. Anything else is dropped, with the reason. A proposed write still goes
through the confirm card, labelled "AI suggestion, needs review". Without a provider the intent stays unknown.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, Field

from ai.core.llm import LLMClient, Message, Usage
from ai.core.structured import complete_json
from ai.features.voice.intent import INTENTS, NEEDS_MACHINE, WRITES, Intent, MachineName
from ai.features.voice.languages import fold, normalize_language

FEATURE = "voice_intent"
MAX_TOKENS = 300
SYSTEM = (
    "You map one short utterance from a maintenance technician on a factory floor to one app action. "
    "Actions: ask_fault (what a fault code means), current_fault (what is wrong with a machine now), "
    "ask_stock (do we have a part, by catalog number), log_event (record a step on the open incident: "
    "event_kind action = tried something, check, part_used, measurement, note; result worked or did_not_work), "
    "handover (hand the incident to the next shift), open_incident, unknown. "
    "Only use a machine name from the list given, exactly as written, or null. Copy fault codes, catalog "
    "numbers and readings only if they were said; never guess them. You never decide whether a part is "
    "compatible or safe, and never give steps that bypass safety devices or change controller logic. "
    "The utterance may be in English, Spanish, Portuguese, Hindi, Vietnamese or Chinese."
)


class Proposal(BaseModel):
    intent: Literal["ask_fault", "current_fault", "ask_stock", "log_event", "handover", "open_incident", "unknown"]
    machine: Optional[str] = Field(default=None, max_length=200)
    fault_code: Optional[str] = Field(default=None, max_length=40)
    catalog_number: Optional[str] = Field(default=None, max_length=80)
    event_kind: Optional[Literal["action", "check", "part_used", "measurement", "note"]] = None
    result: Optional[Literal["worked", "did_not_work"]] = None
    value: Optional[float] = None
    unit: Optional[str] = Field(default=None, max_length=20)


@dataclass(frozen=True)
class Proposed:
    intent: Intent
    status: Literal["used", "not_configured", "failed", "unparsed"]
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    dropped: tuple[str, ...] = ()


def _compact(s: str) -> str:
    return re.sub(r"[^0-9a-zऀ-ॿ一-鿿]", "", fold(s))


def _said(token: str, transcript: str) -> bool:
    t = _compact(token)
    return bool(t) and t in _compact(transcript)


def _number_said(value: float, transcript: str) -> bool:
    nums = {float(x.replace(",", ".")) for x in re.findall(r"-?\d+(?:[.,]\d+)?", transcript)}
    return value in nums


def propose_intent(llm: Optional[LLMClient], text: str, language: str | None,
                   machines: Sequence[MachineName]) -> Proposed:
    lang = normalize_language(language)
    transcript = re.sub(r"\s+", " ", text or "").strip()[:1000]
    unknown = Intent(kind="unknown", language=lang, transcript=transcript, problem="not_understood", source="ai")
    if llm is None:
        return Proposed(unknown, "not_configured")
    names = [m.name for m in machines][:200]
    prompt = (f"Machines on this line: {json.dumps(names, ensure_ascii=False)}\n"
              f"Language picked: {lang}\nUtterance: {json.dumps(transcript, ensure_ascii=False)}")
    try:
        got, resp = complete_json(llm, [Message(role="user", text=prompt)], Proposal, system=SYSTEM,
                                  max_tokens=MAX_TOKENS)
    except ValueError:
        return Proposed(unknown, "unparsed")
    except Exception:  # noqa: BLE001 - provider outage degrades to "say it again", never an error
        return Proposed(unknown, "failed")

    dropped: list[str] = []
    by_name = {m.name: m for m in machines}
    machine = by_name.get(got.machine or "")
    if got.machine and machine is None:
        dropped.append(f"machine {got.machine!r}: not on this line")
    code = got.fault_code
    if code and not _said(code, transcript):
        dropped.append(f"fault code {code!r}: not in what was said")
        code = None
    catalog = got.catalog_number
    if catalog and not _said(catalog, transcript):
        dropped.append(f"catalog number {catalog!r}: not in what was said")
        catalog = None
    value, unit = got.value, got.unit
    if value is not None and not _number_said(value, transcript):
        dropped.append(f"value {value!r}: not in what was said")
        value, unit = None, None

    kind = got.intent if got.intent in INTENTS else "unknown"
    ev = got.event_kind if kind == "log_event" else None
    if ev == "part_used" and not catalog:
        ev = "action"
    if ev == "measurement" and value is None:
        ev = "check"
    problem = None
    if kind == "unknown":
        problem = "not_understood"
    elif kind in NEEDS_MACHINE and machine is None:
        problem = "needs_machine"
    elif kind == "ask_stock" and not catalog:
        problem = "needs_catalog"
    elif kind == "ask_fault" and not code:
        problem = "needs_code"
    intent = Intent(kind=kind, language=lang, transcript=transcript,
                    machine_id=machine.id if machine else None, machine_name=machine.name if machine else None,
                    machine_source="said" if machine else None,
                    fault_code=code if kind in ("ask_fault", "open_incident") else None,
                    catalog_number=catalog if kind == "ask_stock" or ev == "part_used" else None, event_kind=ev,
                    result=got.result if ev in ("action", "part_used") else None,
                    value=value if ev == "measurement" else None, unit=unit if ev == "measurement" else None,
                    note=transcript if kind in WRITES else "", problem=problem, source="ai")
    return Proposed(intent, "used", resp.model or None, resp.usage, tuple(dropped))


__all__ = ["FEATURE", "Proposal", "Proposed", "SYSTEM", "propose_intent"]
