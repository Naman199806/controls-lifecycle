"""Draft an SOP or a one-point lesson from what a resolved incident (and its approved 3D / 8D) recorded.

One bounded call. The model proposes the title, hazards, PPE, tools, ordered steps (with a photo from the
timeline where one fits), cautions and, for an OPL, the one key point and one picture; every item cites the
fact ids it rests on. Deterministic post-checks then keep only cited items with known ids, known step and
hazard kinds and real photo facts, cap an OPL at one page, and drop any line that bypasses a guard or
interlock, writes to a controller or calls a part compatible or safe. Parts are not drafted: they come from
the incident's "part used" events (the record). A person edits and approves; rules.sop decides whether it may.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from rules.sop import HAZARD_KINDS, MAX_OPL_STEPS, STEP_KINDS

from ai.core.llm import LLMClient, Usage

from ._common import AiStatus, Fact, call_json, cited, clean, fact_lines, known, unsafe

DRAFT_FEATURE = "sop_draft"
AI_LABEL = "AI draft · cited from the incident log · a person must review and approve"
MAX_TOKENS = 3000
MAX_TEXT = 1000
MAX_LIST = 20

DRAFT_SYSTEM_PROMPT = """You help a maintenance lead turn a fixed breakdown into a short standard operating
procedure (SOP) or a one-point lesson (OPL) for the next technician. You get what was recorded: the
incident, its log (tries, checks, parts used, photos) and, when there is one, the approved problem report.
Every fact starts with its id in brackets, like [ev:42].

Write only what the record supports, and cite the fact ids for every item in "cites". If the record does not
show a hazard, tool or step, leave it out: never invent values, parts, settings, people or times.
Steps are ordered. Step kinds: prepare, isolate, hands_on, inspect, restore, verify.
- Any hands-on work comes AFTER an isolate step (lock-out / tag-out of every energy source) when the record
  shows one; if it does not, leave the isolation to the person writing the procedure.
- End with a verify step: how the technician knows it works and is safe.
- Never bypass, jumper, mute, override, defeat or disable a guard, interlock, light curtain, e-stop or any
  safety device, and never write, download or force anything in a PLC, robot or drive.
- Never say a part is compatible, equivalent, drop-in, approved or safe to install.
- A photo is only a fact id that starts with "photo:".
An OPL is one page: one key point, at most 5 steps, one photo.
Reply with one JSON object and nothing else:
{"sop": {"title": {"text": str, "cites": [str]},
         "hazards": [{"kind": str, "text": str, "cites": [str]}],
         "ppe": [{"text": str, "cites": [str]}], "tools": [{"text": str, "cites": [str]}],
         "steps": [{"kind": str, "text": str, "caution": str, "photo": str, "cites": [str]}],
         "cautions": [{"text": str, "cites": [str]}],
         "key_point": {"text": str, "cites": [str]}, "photo": str}}
"""


@dataclass(frozen=True)
class SopFacts:
    title: str
    machine_name: Optional[str]
    fault_code: Optional[str]
    facts: tuple[Fact, ...]


@dataclass(frozen=True)
class Dropped:
    path: str
    reason: str


@dataclass(frozen=True)
class SopDraft:
    kind: str
    doc: dict[str, Any]                      # rules.sop.SopDoc shape (without parts: those come from the record)
    title: Optional[str] = None
    items: dict[str, list[str]] = field(default_factory=dict)        # "steps[1]" -> cited fact ids
    dropped: tuple[Dropped, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    calls: int = 0
    label: str = AI_LABEL


def _empty(kind: str) -> dict[str, Any]:
    return {"kind": kind, "hazards": [], "ppe": [], "tools": [], "parts": [], "steps": [], "cautions": [],
            "key_point": "", "photo": None}


def _prompt(facts: SopFacts, kind: str, ks: dict[str, Fact]) -> str:
    head = [f"Kind: {'SOP' if kind == 'sop' else 'OPL (one-point lesson)'}",
            "About: " + ", ".join(x for x in (facts.title, facts.machine_name,
                                               f"fault code {facts.fault_code}" if facts.fault_code else None) if x),
            "Record:"]
    return "\n".join(head + fact_lines(ks))


def _photo(v: object, ks: dict[str, Fact]) -> Optional[dict[str, str]]:
    if not isinstance(v, str) or v.strip() not in ks:
        return None
    f = ks[v.strip()]
    if f.kind != "photo" or not f.ref or "/" not in f.ref:
        return None
    incident_id, event_id = f.ref.split("/", 1)
    return {"incident_id": incident_id, "event_id": event_id, "caption": f.detail[:300]}


def draft_sop(llm: Optional[LLMClient], facts: SopFacts, kind: str) -> SopDraft:
    """Cited draft of the document. No provider, no evidence or a failure: an empty draft that says why."""
    if kind not in ("sop", "opl"):
        raise ValueError("kind must be sop or opl")
    if llm is None:
        return SopDraft(kind, _empty(kind), ai_status="not_configured",
                        message="No AI provider is configured: write the procedure by hand or configure one.")
    ks = known(facts.facts)
    if not any(f.kind != "incident" for f in ks.values()):
        return SopDraft(kind, _empty(kind), ai_status="no_evidence",
                        message="Nothing was recorded on the incident: nothing to draft from yet.")
    got = call_json(llm, _prompt(facts, kind, ks), DRAFT_SYSTEM_PROMPT, "sop", MAX_TOKENS, "sop_draft_failed")
    if got.status != "ok" or not isinstance(got.value, dict):
        return SopDraft(kind, _empty(kind), ai_status="failed", message="The AI provider did not give a usable draft.",
                        model=got.model, usage=got.usage, calls=got.calls)
    v = got.value
    doc = _empty(kind)
    items: dict[str, list[str]] = {}
    dropped: list[Dropped] = []

    def take(path: str, raw: object, limit: int = MAX_TEXT) -> Optional[tuple[str, list[str]]]:
        if not isinstance(raw, dict):
            dropped.append(Dropped(path, "not a {text, cites} object"))
            return None
        text = clean(raw.get("text"), limit)
        if not text:
            return None
        why = unsafe(text) or unsafe(clean(raw.get("caution"), 500))
        if why:
            dropped.append(Dropped(path, why))
            return None
        ids = cited(raw.get("cites"), ks)
        if not ids:
            dropped.append(Dropped(path, "cites no fact in the record; left for a person"))
            return None
        return text, ids

    title = None
    t = take("title", v.get("title"), 300) if v.get("title") is not None else None
    if t:
        title = t[0]
    for i, raw in enumerate((v.get("hazards") if isinstance(v.get("hazards"), list) else [])[:MAX_LIST]):
        got_h = take(f"hazards[{i}]", raw, 500)
        if got_h:
            hk = raw.get("kind") if raw.get("kind") in HAZARD_KINDS else "other"
            items[f"hazards[{len(doc['hazards'])}]"] = got_h[1]
            doc["hazards"].append({"kind": hk, "text": got_h[0], "cites": got_h[1]})
    for key in ("ppe", "tools", "cautions"):
        for i, raw in enumerate((v.get(key) if isinstance(v.get(key), list) else [])[:MAX_LIST]):
            got_x = take(f"{key}[{i}]", raw, 300 if key != "cautions" else 500)
            if got_x:
                items[f"{key}[{len(doc[key])}]"] = got_x[1]
                doc[key].append(got_x[0])
    for i, raw in enumerate((v.get("steps") if isinstance(v.get("steps"), list) else [])[:40]):
        if isinstance(raw, dict) and raw.get("kind") not in STEP_KINDS:
            dropped.append(Dropped(f"steps[{i}]", f"{str(raw.get('kind'))[:20]!r} is not a step kind"))
            continue
        got_s = take(f"steps[{i}]", raw)
        if not got_s:
            continue
        if kind == "opl" and len(doc["steps"]) >= MAX_OPL_STEPS:
            dropped.append(Dropped(f"steps[{i}]", f"a one-point lesson fits one page ({MAX_OPL_STEPS} steps)"))
            continue
        n = len(doc["steps"])
        items[f"steps[{n}]"] = got_s[1]
        doc["steps"].append({"id": f"s{n + 1}", "kind": raw["kind"], "text": got_s[0],
                             "caution": clean(raw.get("caution"), 500), "photo": _photo(raw.get("photo"), ks),
                             "cites": got_s[1]})
    if kind == "opl":
        kp = take("key_point", v.get("key_point"), 400) if v.get("key_point") is not None else None
        if kp:
            doc["key_point"] = kp[0]
            items["key_point"] = kp[1]
        doc["photo"] = _photo(v.get("photo"), ks)
    return SopDraft(kind, doc, title=title, items=items, dropped=tuple(dropped), ai_status="ok", model=got.model,
                    usage=got.usage, calls=got.calls)


__all__ = ["AI_LABEL", "DRAFT_FEATURE", "DRAFT_SYSTEM_PROMPT", "Dropped", "SopDraft", "SopFacts", "draft_sop"]
