"""Draft an SOP from a proven fix: numbered steps built only from the cited fixes.

The record decides the frame: the machine's LOTO procedure, when one exists, is linked as step 1; the parts are
the ones the cited fixes fitted; the manual pages are the ones those fixes cited; the typical time is the median
of the fixes. One bounded model call writes the steps (and tools and cautions) from the fixes' notes, parts,
tools and times, each citing the fix ids it rests on. Deterministic post-checks then keep a step only when it
cites at least one of the candidate's fixes and has a known step kind, and drop any line that bypasses a guard
or interlock, writes to a controller or calls a part compatible or safe. A step no fix supports is left out.

The result is a draft. Nothing here publishes it: an engineer edits and approves it (brief 95's SOP flow).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from rules.sop import STEP_KINDS, bypasses_safety, writes_controller

from ai.core.llm import LLMClient, LLMResponse, Message, Usage

from .rule import RULE_ID, RULE_SOURCE, WINDOW_DAYS, Candidate, Fix

log = logging.getLogger("ai.features.sop_from_fix")

FEATURE = "sop_from_fix"
AI_LABEL = "AI draft · every step cites the plant's own fixes · an engineer must edit and approve it"
MAX_TOKENS = 2500
MAX_TEXT = 1000
MAX_LIST = 20
MAX_STEPS = 30
MAX_DETAIL = 400

AiStatus = Literal["ok", "not_configured", "failed", "no_evidence"]

SYSTEM_PROMPT = """You help a maintenance engineer turn a fix that has worked several times on one machine into a
standard operating procedure (SOP). You get only those fixes: their notes, the parts fitted, tools, and how long
each took. Every fix starts with its id in brackets, like [inc:42] or [wo:7].

Write numbered steps that the fixes show, in order, and cite in "cites" the ids of the fixes each step rests on.
A step that no fix shows is left out: never invent values, parts, settings, tools, people or times.
Step kinds: prepare, isolate, hands_on, inspect, restore, verify. End with a verify step when the fixes show how
the technician knew it worked.
- Lock-out / tag-out is handled separately: do not write it unless the fixes show it.
- Never bypass, jumper, mute, override, defeat or disable a guard, interlock, light curtain, e-stop or any
  safety device, and never write, download or force anything in a PLC, robot or drive.
- Never say a part is compatible, equivalent, drop-in, approved or safe to install.
Reply with one JSON object and nothing else:
{"sop": {"title": {"text": str, "cites": [str]},
         "tools": [{"text": str, "cites": [str]}],
         "steps": [{"kind": str, "text": str, "caution": str, "cites": [str]}],
         "cautions": [{"text": str, "cites": [str]}]}}
"""

_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part)\b", re.I)


@dataclass(frozen=True)
class LotoProcedure:
    """The machine's LOTO procedure (brief 101 template): what to isolate, and where it opens."""
    id: str
    href: str
    sources: tuple[tuple[str, str], ...] = ()      # (energy source label, isolation point)

    @property
    def cite(self) -> str:
        return f"loto:{self.id}"


@dataclass(frozen=True)
class Dropped:
    path: str
    reason: str


@dataclass(frozen=True)
class FixSopDraft:
    title: str
    doc: dict[str, Any]                       # rules.sop.SopDoc shape, kind "sop"
    items: dict[str, dict[str, Any]]          # "steps[0]" -> {"origin": "record"|"ai", "cites": [...]}
    manual_pages: list[dict[str, Any]]        # [{document_id, filename, page, code, cites}]
    proven: dict[str, Any]                    # what the rule found (rule id, count, way, window, times)
    dropped: tuple[Dropped, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    calls: int = 0
    label: str = AI_LABEL

    def meta(self) -> dict[str, Any]:
        """draft_meta for the SOP store (brief 95 reads ai_status, message, model, label, items, dropped)."""
        return {"ai_status": self.ai_status, "message": self.message, "model": self.model, "label": self.label,
                "items": self.items, "dropped": [{"path": d.path, "reason": d.reason} for d in self.dropped],
                "source": FEATURE, "proven": self.proven, "manual_pages": self.manual_pages}


def _clean(v: object, limit: int) -> str:
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else ""


def unsafe(text: str) -> Optional[str]:
    if _COMPAT.search(text):
        return "says a part is compatible or safe; only the rules engine and a person decide that"
    if bypasses_safety(text):
        return "safety: bypasses a guard, interlock or safety device"
    if writes_controller(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


def fix_line(f: Fix) -> str:
    bits = [f.fixed_at.date().isoformat(), f"({f.source.replace('_', ' ')})", f.title[:MAX_DETAIL]]
    if f.notes:
        bits.append("notes: " + " | ".join(n[:MAX_DETAIL] for n in f.notes[:12]))
    if f.parts:
        bits.append("parts: " + ", ".join(f.parts[:10]))
    if f.tools:
        bits.append("tools: " + ", ".join(f.tools[:10]))
    if f.minutes is not None:
        bits.append(f"took {f.minutes} min")
    if f.summary:
        bits.append(f"confirmed summary: {f.summary[:MAX_DETAIL]}")
    return f"[{f.id}] " + "; ".join(b for b in bits if b)


def _prompt(c: Candidate, machine_name: Optional[str]) -> str:
    head = [f"Machine: {machine_name or c.machine_id}", f"Fault: {c.fault_code}",
            f"Fixed {c.count} times the same way ({'part ' + c.way_value if c.way == 'part' else c.way_value}).",
            "Fixes:"]
    return "\n".join(head + [fix_line(f) for f in c.fixes])


def _parse(text: str) -> Optional[dict]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    return data["sop"] if isinstance(data, dict) and isinstance(data.get("sop"), dict) else None


def _call(llm: LLMClient, prompt: str) -> tuple[Optional[dict], Optional[str], Usage, int]:
    usage, model, calls = Usage(), None, 0
    try:
        for _ in range(2):          # one retry on a malformed reply
            resp: LLMResponse = llm.complete([Message(role="user", text=prompt)], system=SYSTEM_PROMPT,
                                             max_tokens=MAX_TOKENS, temperature=0.0)
            calls += 1
            usage = Usage(usage.input_tokens + resp.usage.input_tokens, usage.output_tokens + resp.usage.output_tokens)
            model = resp.model or model
            got = _parse(resp.text)
            if got is not None:
                return got, model, usage, calls
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("sop_from_fix_failed", extra={"error_class": type(exc).__name__})
    return None, model, usage, calls


def loto_step(loto: LotoProcedure) -> dict[str, Any]:
    where = "; ".join(f"{label} at {point}" for label, point in loto.sources[:10])
    text = "Lock out and tag out every energy source with the machine's LOTO procedure"
    text += f" ({where})" if where else ""
    return {"id": "s1", "kind": "isolate", "text": f"{text}. Verify zero energy before hands-on work."[:MAX_TEXT],
            "caution": f"LOTO procedure: {loto.href}"[:500], "photo": None, "cites": [loto.cite]}


def _parts(c: Candidate) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    from .rule import most_common, part_key, part_label

    order: list[str] = []
    cites: dict[str, list[str]] = {}
    labels: dict[str, list[str]] = {}
    for f in sorted(c.fixes, key=lambda x: (x.fixed_at, x.id), reverse=True):
        for p in f.parts:
            k = part_key(p)
            if not k:
                continue
            if k not in cites:
                order.append(k)
                cites[k] = []
                labels[k] = []
            labels[k].append(part_label(p)[:80])
            if f.id not in cites[k]:
                cites[k].append(f.id)
    raw = {k: most_common(v) for k, v in labels.items()}
    # the part that defines the candidate first, then by how many fixes used it
    first = part_key(c.way_value) if c.way == "part" else ""
    pos = {k: i for i, k in enumerate(order)}
    order.sort(key=lambda k: (k != first, -len(cites[k]), pos[k]))
    parts, items = [], {}
    for k in order[:MAX_LIST]:
        items[f"parts[{len(parts)}]"] = {"origin": "record", "cites": cites[k][:20]}
        parts.append({"catalog": raw[k] or k, "description": f"Fitted in {len(cites[k])} of {c.count} fixes",
                      "qty": 1, "cites": cites[k][:20]})
    return parts, items


def _manual_pages(c: Candidate) -> list[dict[str, Any]]:
    got: dict[tuple[str, int], dict[str, Any]] = {}
    for f in c.fixes:
        for m in f.manual_pages:
            k = (m.document_id, m.page)
            if k not in got:
                got[k] = {"document_id": m.document_id, "filename": m.filename, "page": m.page, "code": m.code,
                          "cites": []}
            if f.id not in got[k]["cites"]:
                got[k]["cites"].append(f.id)
    return sorted(got.values(), key=lambda x: (-len(x["cites"]), x["filename"] or "", x["page"]))[:MAX_LIST]


def draft_from_fixes(llm: Optional[LLMClient], c: Candidate, *, machine_name: Optional[str] = None,
                     loto: Optional[LotoProcedure] = None) -> FixSopDraft:
    """The cited draft. No provider or a failure still gives the record's frame (LOTO, parts, manual pages)."""
    fix_ids = {f.id for f in c.fixes}
    parts, items = _parts(c)
    steps: list[dict[str, Any]] = []
    if loto is not None:
        steps.append(loto_step(loto))
        items["steps[0]"] = {"origin": "record", "cites": [loto.cite]}
    proven = {"rule_id": RULE_ID, "rule_source": RULE_SOURCE, "fix_count": c.count, "way": c.way,
              "way_value": c.way_value, "window_days": WINDOW_DAYS, "first_at": c.first_at.isoformat(),
              "last_at": c.last_at.isoformat(), "median_minutes": c.median_minutes, "fault_code": c.fault_code,
              "fixes": [{"id": f.id, "source": f.source, "title": f.title[:200], "fixed_at": f.fixed_at.isoformat(),
                         "minutes": f.minutes, "href": f.href} for f in c.fixes],
              "loto": None if loto is None else {"id": loto.id, "href": loto.href}}
    title = f"SOP: {c.fault_code} on {machine_name}" if machine_name else f"SOP: fault {c.fault_code}"
    doc: dict[str, Any] = {"kind": "sop", "hazards": [], "ppe": [], "tools": [], "parts": parts, "steps": steps,
                           "cautions": [], "key_point": "", "photo": None}
    base = dict(title=title[:300], doc=doc, items=items, manual_pages=_manual_pages(c), proven=proven)
    no_loto = None if loto else "No LOTO procedure is on file for this machine: add the isolation step before approval."
    if llm is None:
        return FixSopDraft(**base, ai_status="not_configured",
                           message=" ".join(x for x in ("No AI provider is configured: write the steps from the cited "
                                                        "fixes by hand.", no_loto) if x))
    if not c.fixes:
        return FixSopDraft(**base, ai_status="no_evidence", message="No fixes to draft from.")
    v, model, usage, calls = _call(llm, _prompt(c, machine_name))
    if v is None:
        return FixSopDraft(**base, ai_status="failed", model=model, usage=usage, calls=calls,
                           message=" ".join(x for x in ("The AI provider did not give a usable draft: write the steps "
                                                        "by hand.", no_loto) if x))
    dropped: list[Dropped] = []

    def take(path: str, raw: object, limit: int) -> Optional[tuple[str, list[str]]]:
        if not isinstance(raw, dict):
            dropped.append(Dropped(path, "not a {text, cites} object"))
            return None
        text = _clean(raw.get("text"), limit)
        if not text:
            return None
        why = unsafe(text) or unsafe(_clean(raw.get("caution"), 500))
        if why:
            dropped.append(Dropped(path, why))
            return None
        ids: list[str] = []
        for x in raw.get("cites") if isinstance(raw.get("cites"), list) else []:
            if isinstance(x, str) and x.strip() in fix_ids and x.strip() not in ids:
                ids.append(x.strip())
        if not ids:
            dropped.append(Dropped(path, "cites none of the fixes; a step no fix supports is left out"))
            return None
        return text, ids[:20]

    t = take("title", v.get("title"), 300) if v.get("title") is not None else None
    title = t[0] if t else base["title"]
    for key in ("tools", "cautions"):
        for i, raw in enumerate((v.get(key) if isinstance(v.get(key), list) else [])[:MAX_LIST]):
            got = take(f"{key}[{i}]", raw, 300 if key == "tools" else 500)
            if got:
                items[f"{key}[{len(doc[key])}]"] = {"origin": "ai", "cites": got[1]}
                doc[key].append(got[0])
    for i, raw in enumerate((v.get("steps") if isinstance(v.get("steps"), list) else [])[:MAX_STEPS]):
        if isinstance(raw, dict) and raw.get("kind") not in STEP_KINDS:
            dropped.append(Dropped(f"steps[{i}]", f"{str(raw.get('kind'))[:20]!r} is not a step kind"))
            continue
        if loto is not None and isinstance(raw, dict) and raw.get("kind") == "isolate":
            dropped.append(Dropped(f"steps[{i}]", "the machine's LOTO procedure is step 1"))
            continue
        got = take(f"steps[{i}]", raw, MAX_TEXT)
        if not got:
            continue
        n = len(steps)
        items[f"steps[{n}]"] = {"origin": "ai", "cites": got[1]}
        steps.append({"id": f"s{n + 1}", "kind": raw["kind"], "text": got[0], "caution": _clean(raw.get("caution"), 500),
                      "photo": None, "cites": got[1]})
    return FixSopDraft(title=title[:300], doc=doc, items=items, manual_pages=base["manual_pages"], proven=proven,
                       dropped=tuple(dropped), ai_status="ok", message=no_loto, model=model, usage=usage, calls=calls)
