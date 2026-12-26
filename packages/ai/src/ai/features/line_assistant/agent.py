"""Ask the line: one assistant across KPIs, stops, process flags, faults, work orders, spares, proposals and
robot alarms of one line.

Tools, not free chat. The model calls read-only tools (``tools.py``) and replies with JSON: a short summary
and evidence lines, each citing the ``source_id`` of a tool result. Fixed rules then decide what reaches
the person:

* the question is screened first (``guard.screen_question``): bypassing safety, writing to a plant system,
  compatibility verdicts and anything outside this line's data are refused with no data read and no model
  call;
* every evidence line must cite a source a tool returned this turn, else it is dropped;
* every number must appear in a tool result: for an evidence line, in the sources it cites. A number the
  model computed itself (a sum, a conversion) is dropped. Money must be a payback-calculator figure;
* text that advises a bypass, a controller write or a compatibility verdict is dropped;
* which import would answer a question with no data comes from the tools, never from the model;
* the actions ("turn into a proposal", "open troubleshoot") are derived from the cited sources.

AI proposes and explains; it never says a part is compatible or safe to install.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote, urlencode

from ai.core import claims
from ai.core.llm import LLMClient, Message, ToolCall, ToolResult, Usage
from ai.features.line_assistant import guard
from ai.features.line_assistant.context import Citation, LineContext
from ai.features.line_assistant.tools import TOOL_SPECS, ToolInputError, execute_tool, line_kpis, missing, _Out

FEATURE = "line_assistant"
MAX_STEPS = 6
MAX_EVIDENCE = 8
MAX_TEXT = 400
MAX_SUMMARY = 600
MAX_TOKENS = 2048
MAX_FIGURES = 8
MAX_QUESTION = 1000
LABEL = "AI answer · every number links to its source · a person decides"

SYSTEM_PROMPT = """You answer a plant manager's or engineer's question about one production line, using only \
the line's data on file. Call the tools first: line_kpis for OEE and losses in a period, downtime_events for \
the stops behind them, process_flags for drifting parameters, machine_troubleshoot for a machine's fault codes \
and manual, work_orders, spares_and_risk, open_proposals, robot_alarms. Today is {today} (UTC).

Rules:
- Every number you write must be copied from a tool result, as it appears there (you may round it). Do not \
add, subtract, average or convert numbers yourself. Call each number by the name of the field it came from, \
and give it to the machine and period it belongs to. Never state a money figure that is not a payback figure \
from open_proposals.
- Every evidence line cites the source_id(s) of the tool results that hold its facts and numbers.
- If the tools return "missing" or nothing relevant, say what is not on file in "not_covered"; do not guess.
- Never advise bypassing, jumpering or muting guards, interlocks or safety devices.
- Never give steps that write to a PLC, robot, drive, MES or CMMS. You are read-only.
- Never say a part is compatible, interchangeable or safe to install: that is a rule verdict.

Give one claim per number: the source_id and the field name of the tool result it is copied from.

When done, reply with one JSON object and nothing else:
{{"summary": str (two sentences at most),
 "evidence": [{{"text": str, "sources": [source_id],
   "claims": [{{"value": number, "source": source_id, "field": str, "machine": str or null,
               "period": "current", "previous", a date, or null}}]}}],
 "not_covered": str or null}}"""


@dataclass(frozen=True)
class NumberRef:
    text: str          # the number as written
    source: str        # citation id that holds it


@dataclass(frozen=True)
class Evidence:
    text: str
    sources: tuple[str, ...]
    numbers: tuple[NumberRef, ...] = ()


@dataclass(frozen=True)
class Missing:
    section: str
    label: str
    import_hint: str


@dataclass(frozen=True)
class Action:
    kind: str                       # proposal | troubleshoot
    label: str
    href: str
    machine_id: Optional[str] = None
    fault_code: Optional[str] = None


@dataclass
class LineAnswer:
    line_id: str
    question: str
    refused: bool = False
    refusal_kind: Optional[str] = None
    refusal: Optional[str] = None
    summary: Optional[str] = None
    evidence: list[Evidence] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    not_covered: Optional[str] = None
    actions: list[Action] = field(default_factory=list)
    ai_status: str = "used"         # used | not_needed | not_configured | failed | unparsed
    dropped: list[dict[str, str]] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)
    figures: list[claims.Row] = field(default_factory=list)     # the plain table when a line was dropped
    usage: Usage = field(default_factory=Usage)
    model: Optional[str] = None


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


class _Returned:
    """What the tools returned this turn: citations, and the numbers each source holds."""

    def __init__(self, question: str, ctx: LineContext) -> None:
        self.cites: dict[str, Citation] = {}
        self.nums: dict[str, set[float]] = {}
        self.all_nums: set[float] = set()
        self.money: set[float] = set()
        self.missing: dict[str, Missing] = {}
        self.sources = claims.Sources([m.name for m in ctx.machines], now=ctx.now,
                                      others=[x for x in (ctx.line_name, ctx.plant_name) if x])
        self.table: list[claims.Row] = []
        # Numbers a person typed or that are part of a name are not claims.
        self.free = guard.numbers_in_data([question, ctx.line_name, ctx.plant_name or "",
                                           *(m.name for m in ctx.machines)])

    def add(self, data: Any, cites: list[Citation]) -> None:
        for c in cites:
            self.cites.setdefault(c.id, c)
        self.all_nums |= guard.numbers_in_data(data)
        self.money |= guard.money_in_data(data)
        self.sources.add_data(data)

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                sid = node.get("source_id")
                if isinstance(sid, str):
                    self.nums.setdefault(sid, set()).update(guard.numbers_in_data(node))
                current, change = node.get("current"), node.get("change_points")
                if isinstance(change, dict) and isinstance(current, dict):
                    self.nums.setdefault(current["source_id"], set()).update(guard.numbers_in_data(change))
                for k, v in node.items():
                    if k == "missing" and isinstance(v, list):
                        for m in v:
                            if isinstance(m, dict) and m.get("section"):
                                self.missing.setdefault(m["section"], Missing(m["section"], m["label"], m["import"]))
                    else:
                        walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(data)


def _clean(text: Any, limit: int) -> str:
    return " ".join(str(text).split())[:limit] if isinstance(text, str) else ""


_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?Z?)?|(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])")


_CODE = re.compile(r"(?<![\w-])(?=[\w./-]*[A-Za-z])(?=[\w./-]*\d)[A-Za-z0-9]+(?:[-./][A-Za-z0-9]+)*")


def _tokens(text: str) -> list[tuple[str, list[tuple[str, float]]]]:
    """Numbers to link, in order: a date or clock time is one token (its parts checked together); numbers
    inside codes and catalog numbers are not linked (they were checked with the rest of the line)."""
    out: list[tuple[int, str, list[tuple[str, float]]]] = []
    taken: list[tuple[int, int]] = []
    for m in _STAMP.finditer(text):
        out.append((m.start(), m.group(0), guard.numbers_in_text(m.group(0))))
        taken.append(m.span())
    for m in _CODE.finditer(text):           # E-415, 22F-D013N104, WO-1142: checked, not linked piece by piece
        if not any(a <= m.start() < b for a, b in taken):
            taken.append(m.span())
    for m in guard._NUM.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        out.append((m.start(), m.group(0), guard.numbers_in_text(m.group(0))))
    return [(raw, nums) for _, raw, nums in sorted(out) if nums]


def _evidence(raw: Any, got: _Returned, dropped: list[dict[str, str]]) -> list[Evidence]:
    out: list[Evidence] = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict):
            continue
        text = _clean(r.get("text"), MAX_TEXT)
        if not text:
            continue
        why = guard.unsafe_text(text)
        if why:
            dropped.append({"section": "evidence", "reason": f"unsafe: {why}", "text": text[:120]})
            continue
        srcs = r.get("sources")
        srcs = list(dict.fromkeys(s for s in (srcs if isinstance(srcs, list) else []) if isinstance(s, str)))
        cited = tuple(s for s in srcs if s in got.cites)
        if not cited:
            dropped.append({"section": "evidence", "reason": "no source returned by a tool", "text": text[:120]})
            continue
        allowed = set(got.free).union(*(got.nums.get(s, set()) for s in cited))
        bad = guard.unverified_numbers(claims.normalize(text), allowed, got.money)
        said = r.get("claims") if isinstance(r.get("claims"), list) else []
        wrong = (f"number(s) not in the cited sources: {', '.join(bad)}" if bad else
                 got.sources.check(text, cited) or
                 next((w for c in said if (w := got.sources.check_claim(c, text, cited))), None))
        if wrong:
            dropped.append({"section": "evidence", "reason": wrong, "text": text[:120]})
            got.table += got.sources.rows(cited, text)
            continue
        refs = []
        for raw_num, nums in _tokens(text):
            if all(guard.matches(r, v, got.free) for r, v in nums):
                continue
            src = next((s for s in cited if all(guard.matches(r, v, got.nums.get(s, set())) for r, v in nums)),
                       cited[0])
            refs.append(NumberRef(raw_num, src))
        out.append(Evidence(text, cited, tuple(refs)))
        if len(out) >= MAX_EVIDENCE:
            break
    return out


def _unfit(sentence: str, got: _Returned) -> Optional[str]:
    """Why a sentence with no citation of its own may not be shown, against everything the tools returned."""
    bad = guard.unverified_numbers(claims.normalize(sentence), got.all_nums | got.free, got.money)
    return f"number(s) not in any tool result: {', '.join(bad)}" if bad else got.sources.check(sentence)


def _table(ans: LineAnswer, got: _Returned) -> None:
    """A dropped line still leaves the person its figures: rows written by rule, each with its source."""
    for row in dict.fromkeys(got.table):
        if row.source not in got.cites:
            continue
        ans.figures.append(row)
        ans.evidence.append(Evidence(row.text(), (row.source,), tuple(
            NumberRef(r, row.source) for r, _ in guard.numbers_in_text(row.value))))
        if len(ans.figures) >= MAX_FIGURES:
            break


def _summary(raw: Any, got: _Returned, dropped: list[dict[str, str]]) -> Optional[str]:
    text = _clean(raw, MAX_SUMMARY)
    if not text:
        return None
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        why = guard.unsafe_text(sentence)
        if why:
            dropped.append({"section": "summary", "reason": f"unsafe: {why}", "text": sentence[:120]})
            continue
        wrong = _unfit(sentence, got)
        if wrong:
            dropped.append({"section": "summary", "reason": wrong, "text": sentence[:120]})
            got.table += got.sources.rows(None, sentence)
            continue
        kept.append(sentence)
    return " ".join(kept) or None


# ---- actions (from the cited sources, never the model's prose) ------------------------------

_FAULT_IN_LABEL = re.compile(r"Fault table (\S+)")


def _actions(ctx: LineContext, cited: list[Citation], got: _Returned) -> list[Action]:
    out: list[Action] = []
    lid = quote(ctx.line_id, safe="")
    machines: dict[str, Optional[str]] = {}
    loss_keys: list[str] = []
    for c in cited:
        if c.kind == "loss":
            key = c.id.rsplit(":", 1)[-1]
            loss_keys.append(key)
            mid = key.split("|", 1)[0]
            if mid and any(m.id == mid for m in ctx.machines):
                machines.setdefault(mid, None)
        elif c.kind == "events":
            mid = c.id.split(":")[-2] if c.id.count(":") >= 2 else ""
            if mid and any(m.id == mid for m in ctx.machines):
                machines.setdefault(mid, None)
        elif c.kind == "event":
            ev = next((e for e in ctx.events if f"event:{e.id}" == c.id), None)
            if ev and ev.machine_id:
                machines.setdefault(ev.machine_id, None)
        elif c.kind in ("fault_code", "manual", "plc", "flag", "param", "alarm", "work_order", "part") and c.href:
            m = re.match(r"/machines/([^/?#]+)", c.href)
            if m:
                mid = next((x.id for x in ctx.machines if quote(x.id, safe="") == m.group(1)), None)
                if mid:
                    code = _FAULT_IN_LABEL.match(c.label)
                    if code or mid not in machines:
                        machines[mid] = code.group(1).rstrip(",") if code else machines.get(mid)
    if loss_keys or any(c.kind in ("event", "events") for c in cited):
        q = {"loss": loss_keys[0]} if loss_keys else {}
        out.append(Action("proposal", "Turn into a proposal",
                          f"/lines/{lid}/proposals" + (f"?{urlencode(q)}" if q else "")))
    for mid, code in list(machines.items())[:3]:
        name = ctx.machine_name(mid)
        href = f"/machines/{quote(mid, safe='')}/troubleshoot" + (f"?{urlencode({'code': code})}" if code else "")
        out.append(Action("troubleshoot", f"Open troubleshoot: {name}", href, mid, code))
    return out


# ---- main ---------------------------------------------------------------------------------

def _run_call(ctx: LineContext, call: ToolCall, got: _Returned) -> ToolResult:
    try:
        data, cites = execute_tool(ctx, call.name, call.input)
    except KeyError:
        return ToolResult(call.id, json.dumps({"error": f"unknown tool {call.name!r}"}), True)
    except (ToolInputError, ValueError, TypeError) as e:
        return ToolResult(call.id, json.dumps({"error": f"bad input: {e}"}), True)
    got.add(data, cites)
    return ToolResult(call.id, json.dumps(data, default=str))


def _data_only(ctx: LineContext, ans: LineAnswer, got: _Returned) -> None:
    """No model: the line's top losses this week, worded by rule from rules.kpi output."""
    out = _Out()
    data = line_kpis(ctx, out)
    got.add(data, list(out.cites.values()))
    for loss in data.get("top_losses", [])[:3]:
        reason = " · ".join(x for x in (loss["reason_code"], loss["reason_text"]) if x) or "no reason given"
        text = (f"{loss['machine']} · {reason}: {loss['minutes']:g} min in {loss['stops']} stops "
                f"({loss['share_pct']:g}% of unplanned downtime)")
        ans.evidence.append(Evidence(text, (loss["source_id"],), tuple(
            NumberRef(r, loss["source_id"]) for r, _ in guard.numbers_in_text(text))))


def ask(llm: Optional[LLMClient], ctx: LineContext, question: str, *, max_steps: int = MAX_STEPS) -> LineAnswer:
    """Answer one question about one line. ``llm`` None still returns the line's top losses (data only)."""
    question = " ".join((question or "").split())[:MAX_QUESTION]
    ans = LineAnswer(line_id=ctx.line_id, question=question)
    screen = guard.screen_question(question, [m.name for m in ctx.machines])
    if screen.refused:
        ans.refused, ans.refusal_kind, ans.refusal, ans.ai_status = True, screen.kind, screen.message, "not_needed"
        return ans

    got = _Returned(question, ctx)
    reply: Optional[dict[str, Any]] = None
    if llm is None:
        ans.ai_status = "not_configured"
        _data_only(ctx, ans, got)
    else:
        system = SYSTEM_PROMPT.format(today=ctx.now.date().isoformat())
        head = f"Line: {ctx.line_name}" + (f" ({ctx.plant_name})" if ctx.plant_name else "")
        machines = ", ".join(m.name for m in ctx.machines) or "none on file"
        messages = [Message("user", f"{head}\nMachines: {machines}\nQuestion: {question}")]
        text = ""
        try:
            for _ in range(max_steps):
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
                    results.append(_run_call(ctx, call, got))
                messages.append(Message("user", tool_results=results))
            reply = _parse(text)
            if reply is None and text:
                messages += [Message("assistant", text), Message("user", "Reply with the JSON object only.")]
                resp = llm.complete(messages, system=system, max_tokens=MAX_TOKENS)
                ans.usage.input_tokens += resp.usage.input_tokens
                ans.usage.output_tokens += resp.usage.output_tokens
                reply = _parse(resp.text)
            ans.ai_status = "used" if reply is not None else "unparsed"
        except Exception:  # noqa: BLE001 - provider trouble degrades to the data-only answer
            ans.ai_status, reply = "failed", None
            _data_only(ctx, ans, got)
        if reply is not None:
            ans.evidence = _evidence(reply.get("evidence"), got, ans.dropped)
            ans.summary = _summary(reply.get("summary"), got, ans.dropped)
            note = _clean(reply.get("not_covered"), MAX_TEXT)
            if note and not guard.unsafe_text(note) and not _unfit(note, got):
                ans.not_covered = note
            _table(ans, got)

    cited_ids = list(dict.fromkeys(s for e in ans.evidence for s in e.sources))
    ans.citations = [got.cites[s] for s in cited_ids]
    ans.missing = list(got.missing.values())
    if not ans.evidence and not ans.not_covered:
        ans.not_covered = ("The data on file for this line does not answer this."
                           + (" " + " ".join(m.import_hint for m in ans.missing) if ans.missing else ""))
    ans.actions = _actions(ctx, ans.citations, got)
    return ans


def answer_dict(a: LineAnswer) -> dict[str, Any]:
    """JSON-ready view (API and evals)."""
    return {
        "line_id": a.line_id, "question": a.question, "refused": a.refused, "refusal_kind": a.refusal_kind,
        "refusal": a.refusal, "summary": a.summary,
        "evidence": [{"text": e.text, "sources": list(e.sources),
                      "numbers": [{"text": n.text, "source": n.source} for n in e.numbers]} for e in a.evidence],
        "citations": [c.__dict__ for c in a.citations],
        "missing": [{"section": m.section, "label": m.label, "import_hint": m.import_hint} for m in a.missing],
        "not_covered": a.not_covered, "actions": [x.__dict__ for x in a.actions], "ai_status": a.ai_status,
        "figures": [r.as_dict() for r in a.figures],
        "dropped": a.dropped, "tool_calls": a.tool_calls, "model": a.model,
    }


__all__ = ["FEATURE", "LABEL", "SYSTEM_PROMPT", "Action", "Evidence", "LineAnswer", "Missing", "NumberRef",
           "answer_dict", "ask", "missing"]
