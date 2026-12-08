"""Fault-to-logic trace (brief 92): fault code -> alarm tag -> setter rungs -> conditions -> live evaluation.

Deterministic. The parser (``parser.formats.logic_trace``) reads the L5X into rung trees and a cross-reference;
this module decides:

* **which tag a fault code means**: from the HMI alarm map when there is one (brief 91), else from tag
  descriptions, rung / ST comments, tag names, an alarm array index or the fault's meaning text. Every match
  says how it was found. When more than one tag matches at the best rank the trace is "ambiguous": the
  matches are listed and nothing is picked silently.
* **why it is on**: every rung that sets, resets, writes or reads the tag; for each setter its conditions,
  resolved through aliases to module I/O and the module catalog number; internal bits and timer DN/TT bits are
  followed upstream (at most ``MAX_UPSTREAM_DEPTH`` levels) to the rungs that drive them.
* **what the live values say**: a three-valued evaluation of each rung (true / false / unknown) with the
  instruction semantics of the Logix 5000 instruction manual. A value older than ``STALE_AFTER_S`` seconds is
  shown as stale and never used as current. One-shots pass power through and are labelled.

Read-only: this reads an exported program and values the collector already sampled. It never connects to or
writes to a controller. No LLM calls here.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Iterable, Literal, Optional, Sequence

from pydantic import BaseModel, Field

if TYPE_CHECKING:  # pragma: no cover
    from parser.formats.logic_trace import LogicIndex, RungInfo

POLICY_VERSION = "fault-trace-1.0.0"
POLICY_SOURCE = f"Fault trace policy {POLICY_VERSION} (packages/rules/src/rules/fault_trace.py)"
INSTRUCTION_SOURCE = ("Rockwell Automation, Logix 5000 Controllers General Instructions Reference Manual "
                      "(publication 1756-RM003)")
ST_SOURCE = "IEC 61131-3 structured text (operators and precedence)"
STALE_AFTER_S = 30
WATCH_TTL_MINUTES = 60
MAX_WATCH_TAGS = 50
MAX_UPSTREAM_DEPTH = 2
MAX_UPSTREAM_RUNGS = 8
MAX_READERS = 50
MAX_MATCHES = 20

Method = Literal["alarm_map", "tag_description", "rung_comment", "tag_name", "fault_text", "array_index"]
_RANK: dict[str, int] = {"alarm_map": 1, "tag_description": 2, "rung_comment": 2, "tag_name": 3,
                         "fault_text": 4, "array_index": 5}
Freshness = Literal["current", "stale", "missing", "not_live", "literal"]
Effect = Literal["causing", "blocking", "stale", "unknown"]
Status = Literal["ok", "ambiguous", "no_match", "logic_not_imported"]

LOGIC_EXPORT_HELP: dict[str, str] = {
    "rockwell": ("Export the whole controller from Studio 5000 Logix Designer as an L5X (File > Save As > "
                 "L5X) and upload it to this machine. The ACD file is not read."),
    "siemens": ("The AML export from TIA Portal holds hardware only, no program logic. A TIA Openness logic "
                "export (blocks as SimaticML XML) is needed and is not read yet."),
    "mitsubishi": ("The GX Works CSV export lists devices only: it has no program logic, so faults cannot be "
                   "traced to ladder yet."),
}
_STOPWORDS = frozenset({"the", "and", "for", "not", "with", "fault", "alarm", "error", "warning", "check", "low",
                        "high", "from", "has", "was"})


# ---- models -------------------------------------------------------------------------------------

class AlarmMapEntry(BaseModel):
    fault_code: str
    tag: str
    bit: Optional[int] = None
    text: Optional[str] = None
    source: Optional[str] = None


class LiveValue(BaseModel):
    tag: str
    value: Optional[float] = None
    ts: Optional[datetime] = None


class TagMatch(BaseModel):
    tag: str
    method: Method
    evidence: str
    rank: int
    citation: Optional[str] = None
    also: list[str] = Field(default_factory=list, description="Other ways the same tag matched")


class OperandView(BaseModel):
    text: str
    tag: Optional[str] = None
    member: str = ""
    member_note: Optional[str] = None
    description: Optional[str] = None
    data_type: Optional[str] = None
    alias_chain: list[str] = Field(default_factory=list)
    address: Optional[str] = None
    module: Optional[str] = None
    module_description: Optional[str] = None
    catalog_number: Optional[str] = None
    vendor: Optional[str] = None
    slot: Optional[int] = None
    preset: Optional[int] = None
    literal: Optional[float] = None
    system: bool = False
    value: Optional[float] = None
    value_ts: Optional[datetime] = None
    freshness: Freshness = "not_live"


class NodeView(BaseModel):
    kind: Literal["instr", "branch"]
    id: Optional[int] = None
    mnemonic: Optional[str] = None
    operands: list[OperandView] = Field(default_factory=list)
    legs: list[list["NodeView"]] = Field(default_factory=list)
    role: Literal["condition", "target", "output", "other", "branch"] = "other"
    passes: Optional[bool] = None


class ConditionView(BaseModel):
    instr_id: Optional[int] = None
    mnemonic: str
    kind: Literal["contact", "timer_bit", "one_shot", "compare"]
    negated: bool = False
    operands: list[OperandView]
    text: str
    passes: Optional[bool] = None
    effect: Effect = "unknown"
    note: Optional[str] = None


class RungTrace(BaseModel):
    citation: str
    program: str
    routine: str
    kind: Literal["rung", "line"]
    number: int
    comment: Optional[str] = None
    text: str
    role: str
    instruction: Optional[str] = None
    operand: str
    tree: list[NodeView] = Field(default_factory=list)
    conditions: list[ConditionView] = Field(default_factory=list)
    energized: Optional[bool] = None
    evaluable: bool = True
    note: Optional[str] = None
    feeds: Optional[str] = Field(default=None, description="For upstream rungs: the condition operand this drives")
    depth: int = 0


class AccessRef(BaseModel):
    citation: str
    role: str
    instruction: Optional[str] = None
    operand: str
    comment: Optional[str] = None


class PartRef(BaseModel):
    module: str
    catalog_number: Optional[str] = None
    vendor: Optional[str] = None
    slot: Optional[int] = None
    module_description: Optional[str] = None
    addresses: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    effect: Effect = "unknown"


class LiveSummary(BaseModel):
    connected: bool
    evaluated_at: datetime
    stale_after_s: int = STALE_AFTER_S
    current: int = 0
    stale: int = 0
    missing: int = 0


class FaultTrace(BaseModel):
    policy_version: str = POLICY_VERSION
    sources: list[str] = Field(default_factory=lambda: [POLICY_SOURCE, INSTRUCTION_SOURCE])
    fault_code: str
    status: Status
    message: str = ""
    controller: Optional[str] = None
    matches: list[TagMatch] = Field(default_factory=list)
    tag: Optional[str] = None
    tag_view: Optional[OperandView] = None
    fault_active: Optional[bool] = None
    setters: list[RungTrace] = Field(default_factory=list)
    resetters: list[RungTrace] = Field(default_factory=list)
    upstream: list[RungTrace] = Field(default_factory=list)
    readers: list[AccessRef] = Field(default_factory=list)
    parts: list[PartRef] = Field(default_factory=list)
    live: LiveSummary
    watch_tags: list[str] = Field(default_factory=list)


# ---- fault code -> tag ------------------------------------------------------------------------

def normalize_code(code: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (code or "").casefold())


def code_pattern(code: str) -> re.Pattern[str]:
    """'E-104' matches E104, E-104, E_104, E 104 as a whole token (not E-1040 or XE104)."""
    groups = re.findall(r"[A-Za-z]+|\d+", code or "")
    if not groups:
        return re.compile(r"(?!x)x")
    body = r"[\s_\-.]?".join(re.escape(g) for g in groups)
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", re.IGNORECASE)


def _words(text: str) -> set[str]:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return {w for w in re.split(r"[^a-z0-9]+", text.casefold()) if w}


def _setter_tags(r: "RungInfo") -> list[str]:
    from parser.formats.logic_trace import COILS

    if r.kind == "line":
        return [r.st_target] if r.st_target else []
    return [i.operands[0] for i in r.instructions() if i.mnemonic in COILS and i.mnemonic != "OTU" and i.operands]


def find_tags(ix: "LogicIndex", fault_code: str, *, alarm_map: Sequence[AlarmMapEntry] = (),
              fault_text: Optional[str] = None) -> list[TagMatch]:
    """Every tag that may carry this fault code, best first; each says how it was found."""
    code = normalize_code(fault_code)
    pat = code_pattern(fault_code)
    found: dict[str, TagMatch] = {}

    def add(tag: str, method: str, evidence: str, citation: Optional[str] = None) -> None:
        key = tag.casefold()
        m = TagMatch(tag=tag, method=method, evidence=evidence, rank=_RANK[method], citation=citation)  # type: ignore[arg-type]
        cur = found.get(key)
        if cur is None:
            found[key] = m
        elif m.rank < cur.rank:
            m.also = sorted({*cur.also, cur.method} - {m.method})
            found[key] = m
        elif method != cur.method and method not in cur.also:
            cur.also.append(method)

    if code:
        for e in alarm_map:
            if normalize_code(e.fault_code) == code:
                tag = e.tag if e.bit is None or re.search(r"[.\[]", e.tag) else f"{e.tag}.{e.bit}"
                add(tag, "alarm_map", f"HMI alarm map{f' ({e.source})' if e.source else ''}: "
                                      f"{e.fault_code} -> {tag}{f' {e.text!r}' if e.text else ''}")
        for t in ix.all_tags():
            if t.description and pat.search(t.description):
                add(t.name, "tag_description", f"Tag description: {t.description!r}")
            if re.search(r"[A-Za-z]", fault_code) and re.search(r"\d", fault_code) and pat.search(t.name):
                add(t.name, "tag_name", f"Tag name {t.name} contains {fault_code}")
        for r in ix.rungs:
            if r.comment and pat.search(r.comment):
                for tag in _setter_tags(r):
                    add(tag, "rung_comment", f"{r.citation} comment: {r.comment!r}", r.citation)
        if code.isdigit():
            n = int(code)
            for t in ix.all_tags():
                dims = (t.dimensions or "").split()
                if (dims and dims[0].isdigit() and n < int(dims[0])
                        and re.search(r"alarm|alm|fault|flt", t.name, re.IGNORECASE)):
                    add(f"{t.name}[{n}]", "array_index", f"Element {n} of alarm array {t.name}")
    words = {w for w in _words(fault_text or "") if len(w) >= 3 and w not in _STOPWORDS}
    if len(words) >= 2:
        for t in ix.all_tags():
            if words <= (_words(t.name) | _words(t.description or "")):
                add(t.name, "fault_text", f"Tag {t.name} matches the fault meaning {fault_text!r}")
    return sorted(found.values(), key=lambda m: (m.rank, m.tag.casefold()))[:MAX_MATCHES]


def choose(matches: Sequence[TagMatch]) -> tuple[Optional[str], bool]:
    """(tag, ambiguous): the single best-ranked tag, or (None, True) when several tie at the best rank."""
    if not matches:
        return None, False
    best = min(m.rank for m in matches)
    top = {m.tag.casefold(): m.tag for m in matches if m.rank == best}
    if len(top) == 1:
        return next(iter(top.values())), False
    return None, True


# ---- evaluation -------------------------------------------------------------------------------

class RungEval(BaseModel):
    power: Optional[bool]
    results: dict[int, Optional[bool]] = Field(default_factory=dict)


def _and(a: Optional[bool], b: Optional[bool]) -> Optional[bool]:
    if a is False or b is False:
        return False
    if a is None or b is None:
        return None
    return True


def _or(a: Optional[bool], b: Optional[bool]) -> Optional[bool]:
    if a is True or b is True:
        return True
    if a is None or b is None:
        return None
    return False


def _num(text: str, value_of: Callable[[str], Optional[float]]) -> Optional[float]:
    from parser.formats.logic_trace import _NUMBER, _number

    t = text.strip()
    if _NUMBER.match(t):
        return _number(t)
    return value_of(t)


def _compare(op: str, a: Optional[float], b: Optional[float]) -> Optional[bool]:
    if a is None or b is None:
        return None
    return {"EQU": a == b, "=": a == b, "NEQ": a != b, "<>": a != b, "LES": a < b, "<": a < b,
            "LEQ": a <= b, "<=": a <= b, "GRT": a > b, ">": a > b, "GEQ": a >= b, ">=": a >= b}[op]


def condition_result(mnemonic: str, operands: Sequence[str],
                     value_of: Callable[[str], Optional[float]]) -> Optional[bool]:
    """Whether one condition instruction passes power (1756-RM003 semantics); None when a value is unknown."""
    m = mnemonic.upper()
    if m in ("XIC", "XIO") and operands:
        v = value_of(operands[0])
        if v is None:
            return None
        return (v != 0) if m == "XIC" else (v == 0)
    if m in ("EQU", "NEQ", "LES", "LEQ", "GRT", "GEQ") and len(operands) >= 2:
        return _compare(m, _num(operands[0], value_of), _num(operands[1], value_of))
    if m == "LIM" and len(operands) >= 3:
        low, test, high = (_num(x, value_of) for x in operands[:3])
        if None in (low, test, high):
            return None
        return low <= test <= high if low <= high else (test >= low or test <= high)
    if m == "MEQ" and len(operands) >= 3:
        src, mask, cmp = (_num(x, value_of) for x in operands[:3])
        if None in (src, mask, cmp):
            return None
        return (int(src) & int(mask)) == (int(cmp) & int(mask))
    return None                                  # one-shots, CMP expressions: not evaluated


def evaluate_rung(rung: "RungInfo", target_id: int, value_of: Callable[[str], Optional[float]]) -> RungEval:
    """Three-valued power flow up to instruction ``target_id``. Non-condition instructions and one-shots pass
    power through (a one-shot is true for one scan only; a snapshot cannot see that scan)."""
    from parser.formats.logic_trace import CONDITIONS, ONE_SHOTS, Instr

    results: dict[int, Optional[bool]] = {}
    found: dict[str, Optional[bool]] = {}

    def series(nodes, pin: Optional[bool]) -> Optional[bool]:
        p = pin
        for nd in nodes:
            if isinstance(nd, Instr):
                if nd.id == target_id:
                    found["power"] = p
                if nd.mnemonic in CONDITIONS and nd.mnemonic not in ONE_SHOTS:
                    r = condition_result(nd.mnemonic, nd.operands, value_of)
                    results[nd.id] = r
                    p = _and(p, r)
            else:
                out: Optional[bool] = False
                for leg in nd.legs:
                    out = _or(out, series(leg, p))
                p = out
        return p

    series(rung.tree, True)
    return RungEval(power=found.get("power"), results=results)


def _st_value(e, value_of) -> Optional[float]:
    if e.op == "lit":
        return e.value
    if e.op == "ref":
        return value_of(e.ref)
    b = _st_bool(e, value_of)
    return None if b is None else float(b)


def _st_bool(e, value_of) -> Optional[bool]:
    if e.op in ("lit", "ref"):
        v = _st_value(e, value_of)
        return None if v is None else v != 0
    if e.op == "not":
        v = _st_bool(e.args[0], value_of)
        return None if v is None else not v
    if e.op in ("and", "or"):
        acc: Optional[bool] = e.op == "and"
        for a in e.args:
            acc = (_and if e.op == "and" else _or)(acc, _st_bool(a, value_of))
        return acc
    if e.op == "xor":
        vals = [_st_bool(a, value_of) for a in e.args]
        return None if None in vals else bool(sum(vals) % 2)
    return _compare(e.op, _st_value(e.args[0], value_of), _st_value(e.args[1], value_of))


# ---- building the trace ------------------------------------------------------------------------

class _Values:
    def __init__(self, values: Iterable[LiveValue], connected: bool, now: datetime):
        self.connected, self.now = connected, now
        self.by_key = {re.sub(r"\s+", "", v.tag).casefold(): v for v in values}
        self.seen: dict[str, Freshness] = {}

    def lookup(self, op) -> tuple[Optional[LiveValue], Freshness]:
        if op.literal is not None:
            return None, "literal"
        if not self.connected:
            return None, "not_live"
        keys = [op.text]
        if op.tag:
            keys.append(op.tag + op.member)
        keys += [a + op.member for a in op.alias_chain]
        if op.address:
            keys.append(op.address)
        for k in keys:
            v = self.by_key.get(re.sub(r"\s+", "", k).casefold())
            if v is not None and v.value is not None and v.ts is not None:
                ts = v.ts if v.ts.tzinfo else v.ts.replace(tzinfo=timezone.utc)
                fresh: Freshness = "stale" if (self.now - ts).total_seconds() > STALE_AFTER_S else "current"
                self.seen[op.text.casefold()] = fresh
                return v, fresh
        self.seen[op.text.casefold()] = "missing"
        return None, "missing"


class _Builder:
    def __init__(self, ix: "LogicIndex", values: _Values):
        self.ix, self.values = ix, values

    def operand(self, text: str, program: str) -> OperandView:
        op = self.ix.resolve(text, program)
        v, fresh = self.values.lookup(op)
        return OperandView(
            text=op.text, tag=op.tag, member=op.member, member_note=op.member_note, description=op.description,
            data_type=op.data_type, alias_chain=op.alias_chain, address=op.address, module=op.module,
            module_description=op.module_description, catalog_number=op.catalog_number, vendor=op.vendor,
            slot=op.slot, preset=op.preset, literal=op.literal, system=op.system,
            value=v.value if v else None, value_ts=v.ts if v else None, freshness=fresh)

    def value_of(self, program: str) -> Callable[[str], Optional[float]]:
        def f(text: str) -> Optional[float]:
            ov = self.operand(text, program)
            if ov.literal is not None:
                return ov.literal
            return ov.value if ov.freshness == "current" else None
        return f

    def tree(self, nodes, program: str, target_id: Optional[int], results: dict[int, Optional[bool]]) -> list[NodeView]:
        from parser.formats.logic_trace import CONDITIONS, Instr

        out: list[NodeView] = []
        for nd in nodes:
            if isinstance(nd, Instr):
                role = ("target" if nd.id == target_id else "condition" if nd.mnemonic in CONDITIONS
                        else "output")
                ops = [self.operand(o, program) for o in nd.operands]
                out.append(NodeView(kind="instr", id=nd.id, mnemonic=nd.mnemonic, operands=ops, role=role,
                                    passes=results.get(nd.id)))
            else:
                out.append(NodeView(kind="branch", role="branch",
                                    legs=[self.tree(leg, program, target_id, results) for leg in nd.legs]))
        return out

    @staticmethod
    def _effect(passes: Optional[bool], ops: list[OperandView]) -> Effect:
        if any(o.freshness == "stale" for o in ops) and passes is None:
            return "stale"
        return "causing" if passes is True else "blocking" if passes is False else "unknown"

    @staticmethod
    def _text(mnemonic: str, ops: list[OperandView]) -> str:
        names = [o.text for o in ops]
        if mnemonic in ("XIC", "XIO"):
            return f"{mnemonic} {names[0] if names else ''}".strip()
        return f"{mnemonic}({', '.join(names)})"

    def rung_trace(self, r: "RungInfo", role: str, instruction: Optional[str], operand: str,
                   instr_id: Optional[int], depth: int = 0, feeds: Optional[str] = None) -> RungTrace:
        from parser.formats.logic_trace import conditions_for

        rt = RungTrace(citation=r.citation, program=r.program, routine=r.routine, kind=r.kind,  # type: ignore[arg-type]
                       number=r.number, comment=r.comment, text=r.text, role=role, instruction=instruction,
                       operand=operand, depth=depth, feeds=feeds)
        value_of = self.value_of(r.program)
        if r.kind == "rung":
            if r.parse_error:
                rt.evaluable, rt.note = False, f"Rung text not read: {r.parse_error}"
                return rt
            ev = evaluate_rung(r, instr_id, value_of) if instr_id is not None else RungEval(power=None)
            rt.tree = self.tree(r.tree, r.program, instr_id, ev.results)
            rt.energized = ev.power
            for c in conditions_for(r, instr_id) if instr_id is not None else []:
                ops = [self.operand(o, r.program) for o in c.operands]
                passes = ev.results.get(c.instr_id)
                note = ("One-shot: true for one scan when the conditions before it turn on; passes power in "
                        "this evaluation." if c.kind == "one_shot" else None)
                rt.conditions.append(ConditionView(
                    instr_id=c.instr_id, mnemonic=c.mnemonic, kind=c.kind, negated=c.negated,  # type: ignore[arg-type]
                    operands=ops, text=self._text(c.mnemonic, ops), passes=passes,
                    effect=self._effect(passes, ops), note=note))
            if any(c.kind == "one_shot" for c in rt.conditions):
                rt.note = "Contains a one-shot: energized means the conditions before it are true."
            return rt
        # structured text
        rt.instruction = None
        if r.st_in_block or r.st_expr is None:
            rt.evaluable = False
            rt.note = ("Inside an IF/CASE/FOR block: the conditions are on the lines that open the block."
                       if r.st_in_block else "Expression is not a plain boolean/compare: not evaluated.")
            return rt
        rt.energized = _st_bool(r.st_expr, value_of)
        for e, neg in _st_terms(r.st_expr):
            if e.op == "ref":
                ops = [self.operand(e.ref, r.program)]
                v = value_of(e.ref)
                passes = None if v is None else ((v == 0) if neg else (v != 0))
                mn, kind = ("NOT" if neg else "REF"), "contact"
            else:
                ops = [self.operand(a.ref if a.op == "ref" else _lit(a), r.program) for a in e.args]
                passes = _st_bool(e, value_of)
                if neg and passes is not None:
                    passes = not passes
                mn, kind = e.op, "compare"
            text = (f"NOT {ops[0].text}" if mn == "NOT" else ops[0].text if mn == "REF"
                    else f"{ops[0].text} {e.op} {ops[1].text}")
            rt.conditions.append(ConditionView(mnemonic=mn, kind=kind, negated=neg, operands=ops, text=text,  # type: ignore[arg-type]
                                               passes=passes, effect=self._effect(passes, ops)))
        return rt


def _lit(e) -> str:
    v = e.value
    return str(int(v)) if v is not None and float(v).is_integer() else str(v)


def _st_terms(e, neg: bool = False):
    if e.op == "not":
        yield from _st_terms(e.args[0], not neg)
    elif e.op in ("and", "or", "xor"):
        for a in e.args:
            yield from _st_terms(a, neg)
    elif e.op == "ref" or e.op in ("=", "<>", "<", "<=", ">", ">="):
        yield e, neg


def logic_not_imported_message(formats: Sequence[str]) -> str:
    fs = {f.casefold() for f in formats}
    parts = []
    if "aml" in fs:
        parts.append(LOGIC_EXPORT_HELP["siemens"])
    if "gxworks_csv" in fs:
        parts.append(LOGIC_EXPORT_HELP["mitsubishi"])
    if "l5x" in fs:
        parts.append("The imported L5X has no routines: " + LOGIC_EXPORT_HELP["rockwell"])
    if not parts:
        parts.append("No PLC program is imported for this machine. " + LOGIC_EXPORT_HELP["rockwell"])
    return " ".join(parts)


def build_fault_trace(ix: Optional["LogicIndex"], fault_code: str, *, alarm_map: Sequence[AlarmMapEntry] = (),
                      fault_text: Optional[str] = None, tag: Optional[str] = None,
                      values: Iterable[LiveValue] = (), live_connected: bool = False,
                      now: Optional[datetime] = None, formats: Sequence[str] = ()) -> FaultTrace:
    """The whole trace for one fault code on one controller program. Deterministic."""
    now = now or datetime.now(timezone.utc)
    vals = _Values(values, live_connected, now)
    live = LiveSummary(connected=live_connected, evaluated_at=now)
    if ix is None or not ix.has_logic:
        return FaultTrace(fault_code=fault_code, status="logic_not_imported", live=live,
                          message=logic_not_imported_message(formats),
                          controller=ix.controller_name if ix is not None else None)
    matches = find_tags(ix, fault_code, alarm_map=alarm_map, fault_text=fault_text)
    trace = FaultTrace(fault_code=fault_code, status="ok", live=live, controller=ix.controller_name, matches=matches)
    if tag:
        base = re.match(r"[A-Za-z_]\w*", tag.strip())
        if base is None or ix.tag(base.group(0)) is None:
            trace.status, trace.message = "no_match", f"Tag {tag} is not in the program of {ix.controller_name}."
            return trace
        chosen = tag.strip()
    else:
        chosen, ambiguous = choose(matches)
        if ambiguous:
            trace.status = "ambiguous"
            trace.message = (f"{fault_code} matches {len({m.tag for m in matches if m.rank == matches[0].rank})} "
                             "tags equally well. Pick the one the HMI shows; nothing was chosen for you.")
            return trace
        if chosen is None:
            trace.status = "no_match"
            trace.message = (f"No tag, description, comment or alarm map entry in {ix.controller_name} mentions "
                             f"{fault_code}. Import the HMI alarm map or pick the tag by hand.")
            return trace
    trace.tag = chosen
    b = _Builder(ix, vals)
    first_prog = ix.programs[0] if ix.programs else None
    trace.tag_view = b.operand(chosen, first_prog)  # type: ignore[arg-type]
    if trace.tag_view.freshness == "current" and trace.tag_view.value is not None:
        trace.fault_active = trace.tag_view.value != 0

    for a in ix.cross_reference(chosen):
        if a.role in ("sets", "writes") and a.match in ("exact", "whole", "address"):
            trace.setters.append(b.rung_trace(a.rung, a.role, a.instruction, a.operand, a.instr_id))
        elif a.role == "resets" and a.match in ("exact", "whole", "address"):
            trace.resetters.append(b.rung_trace(a.rung, a.role, a.instruction, a.operand, a.instr_id))
        elif len(trace.readers) < MAX_READERS:
            trace.readers.append(AccessRef(citation=a.rung.citation, role=a.role, instruction=a.instruction,
                                           operand=a.operand, comment=a.rung.comment))
    _upstream(ix, b, trace)
    _parts_and_watch(trace)
    live.current = sum(1 for f in vals.seen.values() if f == "current")
    live.stale = sum(1 for f in vals.seen.values() if f == "stale")
    live.missing = sum(1 for f in vals.seen.values() if f == "missing")
    if any(r.kind == "line" for r in [*trace.setters, *trace.resetters]):
        trace.sources.append(ST_SOURCE)
    return trace


def _upstream(ix: "LogicIndex", b: _Builder, trace: FaultTrace) -> None:
    seen = {r.citation for r in [*trace.setters, *trace.resetters]}
    frontier = list(trace.setters)
    done_tags = {(trace.tag or "").casefold()}
    for depth in range(1, MAX_UPSTREAM_DEPTH + 1):
        nxt: list[RungTrace] = []
        for rt in frontier:
            for c in rt.conditions:
                for op in c.operands:
                    if op.tag is None or op.address or op.literal is not None or op.system:
                        continue
                    key = (op.tag + op.member).casefold()
                    if key in done_tags:
                        continue
                    done_tags.add(key)
                    timer_bit = op.member.casefold() in (".dn", ".tt", ".en") and op.preset is not None
                    look = op.tag if timer_bit else op.tag + op.member
                    for a in ix.cross_reference(look, rt.program):
                        if a.role not in ("sets", "writes") or a.match == "member":
                            continue
                        if a.rung.citation in seen or len(trace.upstream) >= MAX_UPSTREAM_RUNGS:
                            continue
                        seen.add(a.rung.citation)
                        up = b.rung_trace(a.rung, a.role, a.instruction, a.operand, a.instr_id, depth=depth,
                                          feeds=op.text)
                        trace.upstream.append(up)
                        nxt.append(up)
        frontier = nxt


_EFFECT_ORDER = {"causing": 0, "blocking": 1, "stale": 2, "unknown": 3}


def _parts_and_watch(trace: FaultTrace) -> None:
    parts: dict[str, PartRef] = {}
    watch: list[str] = [trace.tag] if trace.tag else []
    for rt in [*trace.setters, *trace.upstream]:
        for c in rt.conditions:
            for op in c.operands:
                if op.literal is None and not op.system and op.text and op.text != "?":
                    watch.append(op.text)
                if not op.module:
                    continue
                p = parts.setdefault(op.module, PartRef(
                    module=op.module, catalog_number=op.catalog_number, vendor=op.vendor, slot=op.slot,
                    module_description=op.module_description, effect=c.effect))
                if op.address and op.address not in p.addresses:
                    p.addresses.append(op.address)
                name = op.tag or op.text
                if name not in p.tags:
                    p.tags.append(name)
                if _EFFECT_ORDER[c.effect] < _EFFECT_ORDER[p.effect]:
                    p.effect = c.effect
    trace.parts = sorted(parts.values(), key=lambda p: (_EFFECT_ORDER[p.effect], p.module.casefold()))
    out, seen = [], set()
    for w in watch:
        if w.casefold() not in seen:
            seen.add(w.casefold())
            out.append(w)
    trace.watch_tags = out[:MAX_WATCH_TAGS]


def snapshot(trace: FaultTrace) -> dict:
    """A compact, JSON-safe copy of the trace for an incident timeline event (brief 88)."""
    conds = []
    for rt in [*trace.setters, *trace.upstream]:
        for c in rt.conditions:
            op = c.operands[0] if c.operands else None
            conds.append({"citation": rt.citation, "condition": c.text, "effect": c.effect,
                          "value": op.value if op else None,
                          "value_ts": op.value_ts.isoformat() if op and op.value_ts else None})
    return {
        "kind": "fault_trace", "policy_version": trace.policy_version, "fault_code": trace.fault_code,
        "status": trace.status, "tag": trace.tag, "fault_active": trace.fault_active,
        "captured_at": trace.live.evaluated_at.isoformat(), "live_connected": trace.live.connected,
        "setters": [{"citation": r.citation, "instruction": r.instruction, "energized": r.energized}
                    for r in trace.setters],
        "conditions": conds,
        "parts": [{"module": p.module, "catalog_number": p.catalog_number, "effect": p.effect} for p in trace.parts],
        "sources": list(trace.sources),
    }


__all__ = [
    "AccessRef", "AlarmMapEntry", "ConditionView", "FaultTrace", "INSTRUCTION_SOURCE", "LOGIC_EXPORT_HELP",
    "LiveSummary", "LiveValue", "MAX_WATCH_TAGS", "NodeView", "OperandView", "POLICY_SOURCE", "POLICY_VERSION",
    "PartRef", "RungEval", "RungTrace", "STALE_AFTER_S", "TagMatch", "WATCH_TTL_MINUTES", "build_fault_trace",
    "choose", "code_pattern", "condition_result", "evaluate_rung", "find_tags", "logic_not_imported_message",
    "normalize_code", "snapshot",
]
