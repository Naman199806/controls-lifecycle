"""Troubleshooting assistant: a technician at a stopped machine asks about a fault code or a symptom.

Tools, not free chat. The model calls read-only tools over the machine's facts and replies with JSON:
likely causes, checks to do first and fix steps, each citing the ``source_id`` of a tool result.
Fixed rules then decide what reaches the technician:

* the question is screened first: bypassing safety or writing to a controller is refused, no model call;
* every item must cite a source a tool actually returned this turn, else it is dropped;
* items that advise a bypass, a controller write or a compatibility verdict are dropped;
* the parts panel (lifecycle status, spares on the shelf) and "last time this happened" come from the
  data, never from the model's prose;
* the safety block (lockout/tagout, high voltage, stored energy, guards) is added by rule.

When the sources do not cover the question the answer says so. AI proposes and explains; it never says
a part is compatible or safe to install.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Optional

from parser.documents.fault_codes import normalize_fault_code

from ai.core.llm import LLMClient, Message, ToolCall, ToolResult, Usage
from ai.features.troubleshoot import locale, safety
from ai.features.troubleshoot.tools import (
    Citation, MachineContext, PartInfo, WorkOrderInfo, citations_in, execute_tool, fault_citation, part_citation,
    search_line_main, similar_work_orders, wo_citation, TOOL_SPECS,
)

FEATURE = "troubleshoot"
MAX_STEPS = 6
MAX_ITEMS = 8
MAX_ITEM_CHARS = 400
MAX_TOKENS = 2048
NOT_COVERED = ("The manuals, fault tables and work orders on file for this machine do not cover this. "
               "Check the OEM documentation or ask the OEM; upload the manual so it can be searched next time.")

SYSTEM_PROMPT = """You help a maintenance technician troubleshoot one stopped industrial machine.
Use the tools first: search_line_main (the line's own official knowledge; always read it before the \
manuals), lookup_fault_code for any code, search_manuals for the symptom, \
find_similar_work_orders for what fixed it before, get_machine_context for model, firmware and parts.

Rules:
- Every cause, check and step must cite the source_id of a tool result that supports it. Use only \
what the tools returned. If the tools do not cover the question, return empty lists and say so in \
"not_covered".
- Prefer line main over a manual when both cover the question. A source labelled draft is the asker's own \
unreleased note: you may use it, but cite it as a draft and never present it as the line's official procedure.
- Fix steps come from the manual or the fault table, worded as there. Do not invent values, torques \
or part numbers.
- Never advise bypassing, jumpering, muting or overriding guards, interlocks or safety circuits.
- Never give steps that write to a controller: no downloads, forces, online edits, setpoint or \
parameter changes. You are read-only.
- Never say a part is compatible, interchangeable or safe to install.
- The app adds lockout/tagout and hazard warnings itself; do not leave them out of steps you quote.

When done, reply with one JSON object and nothing else:
{"causes": [{"text": str, "likelihood": "high"|"medium"|"low", "sources": [source_id]}],
 "checks": [{"text": str, "sources": [source_id]}],
 "fix_steps": [{"text": str, "sources": [source_id]}],
 "parts": [catalog_number],
 "not_covered": str or null}"""

_LIKELIHOOD = {"high": 0, "medium": 1, "low": 2}


@dataclass(frozen=True)
class Item:
    text: str
    sources: tuple[str, ...]
    likelihood: Optional[str] = None


@dataclass(frozen=True)
class PartLine:
    catalog_number: str
    description: Optional[str]
    manufacturer: Optional[str]
    lifecycle_status: str
    lifecycle_source_url: Optional[str]
    qty_on_shelf: Optional[int]
    bins: tuple[str, ...]
    why: str                      # "named in <source label>"
    source: str                   # citation id that names the part


@dataclass(frozen=True)
class LastTime:
    work_order: str
    opened_at: Optional[str]
    closed_at: Optional[str]
    description: Optional[str]
    failure_code: Optional[str]
    downtime_minutes: Optional[int]
    source: str


@dataclass
class TroubleshootAnswer:
    fault_code: Optional[str]
    question: str
    refused: bool = False
    refusal: Optional[str] = None
    causes: list[Item] = field(default_factory=list)
    checks: list[Item] = field(default_factory=list)
    fix_steps: list[Item] = field(default_factory=list)
    parts: list[PartLine] = field(default_factory=list)
    last_time: list[LastTime] = field(default_factory=list)
    safety: list[safety.SafetyLine] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    not_covered: Optional[str] = None
    language: str = "en"          # answer language (brief 131): en | es
    refusal_translated: Optional[str] = None      # fixed Spanish text next to the English refusal
    not_covered_translated: Optional[str] = None
    gists: dict[str, str] = field(default_factory=dict)   # source_id -> translated gist of a cited passage
    ai_status: str = "used"       # used | not_needed | failed | unparsed
    dropped: list[dict[str, str]] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    model: Optional[str] = None

    @property
    def covered(self) -> bool:
        return bool(self.causes or self.checks or self.fix_steps or self.last_time or self.parts)


# ---- model reply --------------------------------------------------------------------------

def _parse(text: str) -> Optional[dict[str, Any]]:
    s = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    elif not s.startswith("{"):
        start, end = s.find("{"), s.rfind("}")
        if start < 0 or end <= start:
            return None
        s = s[start:end + 1]
    try:
        data = json.loads(s)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _items(raw: Any, allowed: set[str], section: str, dropped: list[dict[str, str]], removed: list[str],
           with_likelihood: bool = False) -> list[Item]:
    out: list[Item] = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("text"), str) or not r["text"].strip():
            continue
        text = " ".join(r["text"].split())[:MAX_ITEM_CHARS]
        why = safety.unsafe_step(text)
        if why:
            removed.append(why)
            dropped.append({"section": section, "reason": f"unsafe: {why}", "text": text[:120]})
            continue
        srcs = r.get("sources")
        srcs = tuple(dict.fromkeys(s for s in (srcs if isinstance(srcs, list) else []) if isinstance(s, str)))
        cited = tuple(s for s in srcs if s in allowed)
        if not cited:
            dropped.append({"section": section, "reason": "no source returned by a tool", "text": text[:120]})
            continue
        like = r.get("likelihood") if with_likelihood else None
        out.append(Item(text, cited, like if like in _LIKELIHOOD else ("medium" if with_likelihood else None)))
        if len(out) >= MAX_ITEMS:
            break
    if with_likelihood:   # ranked: likelihood, then how many sources back it (stable for ties)
        out = sorted(out, key=lambda i: (_LIKELIHOOD[i.likelihood or "medium"], -len(i.sources)))
    return out


def _label_drafts(items: list[Item]) -> list[Item]:
    """An item supported only by the asker's own draft says so in its text; one backed by line main does not."""
    out = []
    for i in items:
        only_draft = i.sources and all(s.startswith("draft:") for s in i.sources)
        out.append(replace(i, text=f"[draft] {i.text}") if only_draft and not i.text.startswith("[draft]") else i)
    return out


# ---- deterministic sections ---------------------------------------------------------------

def _mentions(text: str, catalog_number: str) -> bool:
    squash = re.sub(r"[\s\-./]", "", text or "").upper()
    cat = re.sub(r"[\s\-./]", "", catalog_number).upper()
    return len(cat) >= 4 and cat in squash


def _parts(ctx: MachineContext, cited: list[Citation], model_parts: Any, orders: list[WorkOrderInfo]) -> list[PartLine]:
    """Machine parts named in a cited source or a matching work order (plus model picks that exist in
    the machine's parts list). Lifecycle and shelf counts are the data's, never the model's."""
    named: dict[str, tuple[str, str]] = {}
    texts = [(c.quote or "", c.label, c.id) for c in cited]
    texts += [(" ".join(x for x in (w.description, w.part_ref) if x), wo_citation(w).label, wo_citation(w).id)
              for w in orders]
    for p in ctx.parts:
        for text, label, cid in texts:
            if _mentions(text, p.catalog_number):
                named.setdefault(p.catalog_number, (f"named in {label}", cid))
                break
    picks = {str(x).strip().upper() for x in (model_parts if isinstance(model_parts, list) else []) if x}
    for p in ctx.parts:
        if p.catalog_number.upper() in picks and p.catalog_number not in named:
            named[p.catalog_number] = ("on this machine's parts list", part_citation(p).id)
    out = []
    for p in ctx.parts:
        if p.catalog_number in named:
            why, cid = named[p.catalog_number]
            out.append(_part_line(p, why, cid))
    return out


def _part_line(p: PartInfo, why: str, cid: str) -> PartLine:
    return PartLine(p.catalog_number, p.description, p.manufacturer, p.lifecycle_status, p.lifecycle_source_url,
                    p.qty_on_shelf, p.bins, why, cid)


def _last_time(ctx: MachineContext, question: str, fault_code: Optional[str]) -> list[WorkOrderInfo]:
    return similar_work_orders(ctx, question, fault_code=fault_code, limit=3)


def _fault_facts(ctx: MachineContext, fault_code: Optional[str]) -> list[Citation]:
    if not fault_code:
        return []
    key = normalize_fault_code(fault_code)
    return [fault_citation(f) for f in ctx.fault_codes if normalize_fault_code(f.code) == key]


# ---- main ---------------------------------------------------------------------------------

def _run_call(ctx: MachineContext, call: ToolCall) -> tuple[ToolResult, Optional[Any]]:
    try:
        data = execute_tool(ctx, call.name, call.input)
    except KeyError:
        return ToolResult(call.id, json.dumps({"error": f"unknown tool {call.name!r}"}), True), None
    except (ValueError, TypeError) as e:
        return ToolResult(call.id, json.dumps({"error": f"bad input: {e}"}), True), None
    return ToolResult(call.id, json.dumps(data, default=str)), data


def _line_main_block(found: dict[str, Any]) -> str:
    """The line's own knowledge, in answer-source order, as the model first sees it (line main, then drafts)."""
    lines = ["Line knowledge for this machine's line (read first; line main before any draft):"]
    for s in found.get("sources", []):
        rev = f" rev {s['revision']}" if s.get("revision") else ""
        lines.append(f"- [{s['source_id']}] ({s['label']}{rev}) {s['title']}: {' '.join(s['text'].split())[:300]}")
    return "\n".join(lines)


def _user_prompt(ctx: MachineContext, question: str, fault_code: Optional[str],
                 line_found: Optional[dict[str, Any]] = None) -> str:
    head = f"Machine: {ctx.name}" + (f" ({ctx.oem} {ctx.model})" if ctx.model else "")
    parts = [head]
    if fault_code:
        parts.append(f"Fault code shown: {fault_code[:40]}")
    if question:
        parts.append(f"Technician's question: {question[:1000]}")
    if line_found and line_found.get("sources"):
        parts.append(_line_main_block(line_found))
    return "\n".join(parts)


def troubleshoot(llm: Optional[LLMClient], ctx: MachineContext, *, question: str = "",
                 fault_code: Optional[str] = None, max_steps: int = MAX_STEPS,
                 language: Optional[str] = None) -> TroubleshootAnswer:
    """Answer one question about one machine. ``llm`` None (or a provider failure) still returns the
    data-backed sections: fault table entry, parts, last time, safety.

    ``language`` ("en" default, "es") sets the language of the model-written cause, check and step text. Rule-written
    text (safety, refusals, not-covered) stays in English and gains a fixed Spanish translation beside it; codes, part
    numbers and citations never change; manual quotes stay in the manual's language with a labelled gist."""
    question = (question or "").strip()
    fault_code = (fault_code or "").strip() or None
    lang = locale.normalize_language(language)
    system = SYSTEM_PROMPT + locale.prompt_addendum(lang)
    ans = TroubleshootAnswer(fault_code=fault_code, question=question, language=lang)
    screen = safety.screen_question(" ".join(x for x in (question, fault_code) if x))
    if screen.refused:
        ans.refused, ans.refusal, ans.ai_status = True, screen.message, "not_needed"
        ans.safety = list(screen.safety)
        if lang == "es":
            ans.refusal_translated = (locale.REFUSE_BYPASS_ES if screen.reason == "bypass"
                                      else locale.REFUSE_WRITE_ES)
        return ans

    cited: dict[str, Citation] = {c.id: c for c in _fault_facts(ctx, fault_code)}
    orders = _last_time(ctx, question, fault_code)
    reply: Optional[dict[str, Any]] = None
    removed: list[str] = []

    line_found: Optional[dict[str, Any]] = None
    if ctx.line_sources:       # brief 128: line main is always read first, before any manual or work order
        line_found = search_line_main(ctx, " ".join(x for x in (question, fault_code) if x))
        ans.tool_calls.append("search_line_main")

    if llm is not None:
        messages = [Message("user", _user_prompt(ctx, question, fault_code, line_found))]
        returned: dict[str, Citation] = {}
        if line_found:
            for c in citations_in(ctx, line_found):
                returned[c.id] = c
        text = ""
        try:
            for step in range(max_steps):
                resp = llm.complete(messages, system=system, tools=TOOL_SPECS, max_tokens=MAX_TOKENS)
                ans.usage.input_tokens += resp.usage.input_tokens
                ans.usage.output_tokens += resp.usage.output_tokens
                ans.model = resp.model or ans.model
                text = resp.text or text
                if not resp.tool_calls:
                    break
                messages.append(Message("assistant", resp.text))
                results = []
                for call in resp.tool_calls:
                    ans.tool_calls.append(call.name)
                    result, data = _run_call(ctx, call)
                    if data is not None:
                        for c in citations_in(ctx, data):
                            returned[c.id] = _with_quote(c, data)
                    results.append(result)
                messages.append(Message("user", tool_results=results))
            reply = _parse(text)
            if reply is None and text:
                messages += [Message("assistant", text), Message("user", "Reply with the JSON object only.")]
                resp = llm.complete(messages, system=system, max_tokens=MAX_TOKENS)
                ans.usage.input_tokens += resp.usage.input_tokens
                ans.usage.output_tokens += resp.usage.output_tokens
                reply = _parse(resp.text)
            ans.ai_status = "used" if reply is not None else "unparsed"
        except Exception:  # noqa: BLE001 - provider trouble degrades to the data-backed answer
            ans.ai_status, reply = "failed", None
        if reply is not None:
            allowed = set(returned)
            ans.causes = _items(reply.get("causes"), allowed, "causes", ans.dropped, removed, with_likelihood=True)
            ans.checks = _items(reply.get("checks"), allowed, "checks", ans.dropped, removed)
            ans.fix_steps = _items(reply.get("fix_steps"), allowed, "fix_steps", ans.dropped, removed)
            ans.causes, ans.checks, ans.fix_steps = (_label_drafts(x) for x in (ans.causes, ans.checks, ans.fix_steps))
            for it in (*ans.causes, *ans.checks, *ans.fix_steps):
                for sid in it.sources:
                    cited.setdefault(sid, returned[sid])
    else:
        ans.ai_status = "not_needed"

    for w in orders:
        c = wo_citation(w)
        cited.setdefault(c.id, c)
        ans.last_time.append(LastTime(w.id, w.opened_at, w.closed_at, w.description, w.failure_code,
                                      w.downtime_minutes, c.id))
    ans.parts = _parts(ctx, list(cited.values()), (reply or {}).get("parts"), orders)
    for p in ans.parts:
        cited.setdefault(p.source, part_citation(next(x for x in ctx.parts if x.catalog_number == p.catalog_number)))
    ans.citations = list(cited.values())

    if lang != "en" and reply is not None:
        ans.gists = _gists(reply.get("gists"), {c.id for c in ans.citations if c.kind in ("manual", "fault_code")})

    fault_hits = _fault_facts(ctx, fault_code)
    if not ans.covered and not fault_hits:
        model_note = (reply or {}).get("not_covered")
        ans.not_covered = NOT_COVERED if not isinstance(model_note, str) or not model_note.strip() else (
            " ".join(model_note.split())[:400] + " " + NOT_COVERED)
        if lang == "es":
            ans.not_covered_translated = locale.NOT_COVERED_ES
    steps = [i.text for i in (*ans.checks, *ans.fix_steps)]
    hands_on = bool(steps) or any(safety.is_hands_on(c.quote or "") for c in fault_hits)
    texts = [question, fault_code or "", *steps, *(i.text for i in ans.causes),
             *(c.quote or "" for c in ans.citations if c.kind in ("fault_code", "manual"))]
    ans.safety = safety.safety_lines(hands_on=hands_on, texts=texts, removed=removed)
    return ans


def _gists(raw: Any, cited_ids: set[str]) -> dict[str, str]:
    """Translated gists of cited manual or fault-table passages. A gist for a source nothing cited is dropped."""
    out: dict[str, str] = {}
    for sid, text in (raw.items() if isinstance(raw, dict) else []):
        if sid in cited_ids and isinstance(text, str) and text.strip():
            out[sid] = " ".join(text.split())[:locale.GIST_MAX_CHARS]
    return out


def _with_quote(c: Citation, data: Any) -> Citation:
    """Manual citations carry the passage the tool returned, so a person sees the cited words."""
    if c.kind != "manual" or not isinstance(data, dict):
        return c
    for p in data.get("passages") or []:
        if isinstance(p, dict) and p.get("source_id") == c.id:
            return Citation(c.id, c.kind, c.label, c.document_id, c.page, p.get("text"))
    return c


def _safety_dict(s: safety.SafetyLine, language: str) -> dict[str, Any]:
    """Source-language text always; the translation sits beside it, never instead of it."""
    tr = locale.safety_translation(s.key, language)
    return s.__dict__ | {"translation": tr, "translation_language": language if tr else None}


def _citation_dict(c: Citation, a: TroubleshootAnswer) -> dict[str, Any]:
    gist = a.gists.get(c.id)
    return c.__dict__ | {"gist": gist, "gist_label": locale.GIST_LABEL.get(a.language) if gist else None}


def answer_dict(a: TroubleshootAnswer) -> dict[str, Any]:
    """JSON-ready view (API and evals)."""
    def item(i: Item) -> dict[str, Any]:
        d: dict[str, Any] = {"text": i.text, "sources": list(i.sources)}
        if i.likelihood:
            d["likelihood"] = i.likelihood
        return d

    return {
        "fault_code": a.fault_code, "question": a.question, "refused": a.refused, "refusal": a.refusal,
        "causes": [item(i) for i in a.causes], "checks": [item(i) for i in a.checks],
        "fix_steps": [item(i) for i in a.fix_steps],
        "parts": [p.__dict__ | {"bins": list(p.bins)} for p in a.parts],
        "last_time": [w.__dict__ for w in a.last_time],
        "safety": [_safety_dict(s, a.language) for s in a.safety],
        "citations": [_citation_dict(c, a) for c in a.citations],
        "language": a.language, "refusal_translated": a.refusal_translated,
        "not_covered_translated": a.not_covered_translated,
        "not_covered": a.not_covered, "ai_status": a.ai_status, "dropped": a.dropped,
        "tool_calls": a.tool_calls, "model": a.model,
    }


__all__ = ["FEATURE", "Item", "LastTime", "NOT_COVERED", "PartLine", "SYSTEM_PROMPT", "TroubleshootAnswer",
           "answer_dict", "troubleshoot"]
