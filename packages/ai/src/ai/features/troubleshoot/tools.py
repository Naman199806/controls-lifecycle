"""Read-only tools for the troubleshooting assistant, over one machine's facts (``MachineContext``).

Pure functions; everything returned is JSON-serializable and carries a ``source_id`` the answer must
cite. The caller (API) loads the context from the store: manuals' page text, confirmed fault codes,
the machine record, its key parts with lifecycle status and storeroom stock, its work orders and any
PLC logic analysis. Nothing here decides compatibility or writes anywhere.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

from parser.documents.fault_codes import normalize_fault_code

from ai.core.llm import ToolSpec
from ai.features.troubleshoot import search

MAX_PASSAGES = 5
MAX_ORDERS = 5
MAX_PASSAGE_CHARS = 600
HISTORY_COVERAGE = 0.2


@dataclass(frozen=True)
class Citation:
    id: str               # manual:<doc>:p<page> | fault:<id> | machine:<id> | part:<catalog> | wo:<id> | plc:<prog>/<routine>
    kind: str             # manual | fault_code | machine | part | work_order | plc
    label: str            # what a person reads: "SP-200 manual p.12"
    document_id: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = None


@dataclass(frozen=True)
class ManualPage:
    document_id: str
    title: str
    page: int
    lines: tuple[str, ...]
    words: Any = field(default=None, repr=False, compare=False)   # search.PageWords, stored when the manual was read


@dataclass(frozen=True)
class FaultCodeEntry:
    id: str
    code: str
    meaning: Optional[str]
    causes: tuple[str, ...] = ()
    remedy: Optional[str] = None
    document_id: Optional[str] = None
    title: Optional[str] = None           # manual title / filename
    page: Optional[int] = None
    quote: Optional[str] = None


@dataclass(frozen=True)
class PartInfo:
    catalog_number: str
    description: Optional[str] = None
    manufacturer: Optional[str] = None
    series: Optional[str] = None
    lifecycle_status: str = "unknown"     # rules' lifecycle statuses, or unknown
    lifecycle_source_url: Optional[str] = None
    qty_on_shelf: Optional[int] = None    # None: no storeroom checked
    bins: tuple[str, ...] = ()


@dataclass(frozen=True)
class WorkOrderInfo:
    id: str                               # external id as exported from the CMMS
    opened_at: Optional[str] = None       # ISO date
    closed_at: Optional[str] = None
    description: Optional[str] = None
    failure_code: Optional[str] = None
    downtime_minutes: Optional[int] = None
    type: Optional[str] = None
    part_ref: Optional[str] = None


@dataclass(frozen=True)
class RoutineInfo:
    program: str
    routine: str
    # Existing logic analysis (parser.formats.rockwell_logic References), as plain dicts:
    # {"number": 12, "kind": "rung", "text": "...", "resolved": "Press_VFD:I.Fault", "direction": "I"}
    references: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class LineSource:
    """One piece of the line's official knowledge (brief 128), loaded by the caller from
    ``store.line_hub.answer_sources`` in its order: line main first, then only the asker's own drafts."""
    label: str                            # "line main" | "draft"
    id: str                               # library_item id (line main) or workspace_item id (draft)
    title: str
    text: Optional[str] = None
    kind: Optional[str] = None
    revision_label: Optional[str] = None

    @property
    def is_draft(self) -> bool:
        return self.label == "draft"


@dataclass
class MachineContext:
    machine_id: str
    name: str
    oem: Optional[str] = None
    model: Optional[str] = None
    category: Optional[str] = None
    firmware: list[str] = field(default_factory=list)          # "1756-L61 rev 20.11"
    devices: list[dict[str, Any]] = field(default_factory=list)
    parts: list[PartInfo] = field(default_factory=list)
    fault_codes: list[FaultCodeEntry] = field(default_factory=list)
    manual_pages: list[ManualPage] = field(default_factory=list)
    work_orders: list[WorkOrderInfo] = field(default_factory=list)
    routines: list[RoutineInfo] = field(default_factory=list)
    line_sources: list[LineSource] = field(default_factory=list)   # line main first, then the asker's drafts
    # Brief 355, by meaning: question -> {(document_id, page, line index): similarity}. None: words only.
    meaning: Optional[Callable[[str], Mapping[tuple[str, int, int], float]]] = None
    min_similarity: float = 1.0
    index: Any = field(default=None, init=False, repr=False, compare=False)   # search.Index, built once

    @property
    def machine_citation(self) -> Citation:
        return Citation(f"machine:{self.machine_id}", "machine", f"Machine record: {self.name}")


# ---- citations ---------------------------------------------------------------------------

def manual_citation(p: ManualPage, quote: Optional[str] = None) -> Citation:
    return Citation(f"manual:{p.document_id}:p{p.page}", "manual", f"{p.title} p.{p.page}", p.document_id, p.page,
                    quote)


def fault_citation(f: FaultCodeEntry) -> Citation:
    where = f", {f.title} p.{f.page}" if f.title and f.page else (f", p.{f.page}" if f.page else "")
    return Citation(f"fault:{f.id}", "fault_code", f"Fault table {f.code}{where}", f.document_id, f.page, f.quote)


def part_citation(p: PartInfo) -> Citation:
    return Citation(f"part:{p.catalog_number}", "part", f"Part {p.catalog_number}")


def wo_citation(w: WorkOrderInfo) -> Citation:
    when = f" ({w.opened_at[:10]})" if w.opened_at else ""
    return Citation(f"wo:{w.id}", "work_order", f"Work order {w.id}{when}", quote=w.description)


def plc_citation(r: RoutineInfo) -> Citation:
    return Citation(f"plc:{r.program}/{r.routine}", "plc", f"PLC routine {r.program}/{r.routine}")


def line_source_citation(s: LineSource, quote: Optional[str] = None) -> Citation:
    if s.is_draft:
        return Citation(f"draft:{s.id}", "draft", f"Your draft: {s.title} (draft)", quote=quote)
    rev = f" (rev {s.revision_label})" if s.revision_label else ""
    return Citation(f"linemain:{s.id}", "line_main", f"Line main: {s.title}{rev}", quote=quote)


# ---- search helpers (deterministic) ------------------------------------------------------

_STOP = frozenset("""a an and are at be but by can do does for from has have how i if in is it its me my no not
of on or our please should so that the then there this to was we what when where which why will with you your
machine keeps stopped stop stops showing shows show error fault alarm code""".split())


def terms(text: str) -> set[str]:
    # a full stop or hyphen inside a word belongs to it (1756-l61, 24.5); at its end it is punctuation
    found = (w.rstrip("-./") for w in re.findall(r"[a-z0-9][a-z0-9\-./]*", (text or "").lower()))
    words = {w for w in found if len(w) >= 3 and w not in _STOP}
    codes = {normalize_fault_code(w).lower() for w in re.findall(r"\b[A-Za-z]{0,5}[-. ]?\d{1,6}\b", text or "")}
    return words | {c for c in codes if c}


# ---- tools -------------------------------------------------------------------------------

def search_manuals(ctx: MachineContext, query: str) -> dict[str, Any]:
    """Best-matching passages (the hit line and its neighbours) across this machine's manuals, by words and, when
    there is an embedding provider, by meaning (``search``). Fault codes and catalog numbers come first."""
    if search.words(query).concepts or search.words(query).codes:
        hits = search.manual_hits(ctx, query, MAX_PASSAGES)
    elif ctx.meaning is None:
        return {"count": 0, "passages": [], "note": "empty query"}
    else:
        hits = []
    out = []
    for h in hits:
        p, i = h.page, h.line
        c = manual_citation(p, p.lines[i].strip())
        out.append({"source_id": c.id, "document": p.title, "page": p.page, "line": i + 1,
                    "text": search.window(p.lines, i)[:MAX_PASSAGE_CHARS], "quote": p.lines[i].strip(),
                    "score": h.score})
    if not out:
        return {"count": 0, "passages": [], "note": "not in the manuals on file for this machine"}
    return {"count": len(out), "passages": out}


MAX_LINE_SOURCES = 5


def _ranked_line_sources(ctx: MachineContext, query: str) -> list[tuple[float, LineSource]]:
    index = search.index_of(ctx)
    q = search.Query(query, index)
    scored: list[tuple[int, bool, float, int, LineSource]] = []
    for order, (src, have) in enumerate(zip(ctx.line_sources, index.sources)):
        m = q.match(have)
        if q.empty or (m.strong and not q.near_code(have)):
            scored.append((1 if src.is_draft else 0, not m.code, -m.weight, order, src))
    scored.sort(key=lambda t: t[:4])
    return [(round(-t[2], 2), t[4]) for t in scored]


def matching_line_sources(ctx: MachineContext, query: str) -> list[LineSource]:
    """Line main that answers the query, then the asker's drafts that do. Line main always comes first."""
    return [src for _, src in _ranked_line_sources(ctx, query)]


def search_line_main(ctx: MachineContext, query: str) -> dict[str, Any]:
    """The line's released knowledge that matches the query, then the asker's own drafts that match.
    Line main always comes before a draft, whatever the scores; a draft is labelled ``draft``."""
    out = []
    for score, src in _ranked_line_sources(ctx, query)[:MAX_LINE_SOURCES]:
        c = line_source_citation(src)
        out.append({"source_id": c.id, "label": src.label, "title": src.title, "revision": src.revision_label,
                    "text": (src.text or "")[:MAX_PASSAGE_CHARS], "score": score})
    note = "" if out else "nothing on line main for this machine's line matches"
    return {"count": len(out), "sources": out, **({"note": note} if note else {})}


def lookup_fault_code(ctx: MachineContext, code: str) -> dict[str, Any]:
    key = normalize_fault_code(code)
    got = [f for f in ctx.fault_codes if key and normalize_fault_code(f.code) == key]
    if not got:
        return {"found": False, "code": code,
                "note": f"not in the data: {code!r} is not in a confirmed fault table for this machine"}
    return {"found": True, "code": code, "entries": [
        {"source_id": fault_citation(f).id, "code": f.code, "meaning": f.meaning, "causes": list(f.causes),
         "remedy": f.remedy, "manual": f.title, "page": f.page, "quote": f.quote} for f in got]}


def _part_out(p: PartInfo) -> dict[str, Any]:
    return {"source_id": part_citation(p).id, "catalog_number": p.catalog_number, "description": p.description,
            "manufacturer": p.manufacturer, "series": p.series, "lifecycle_status": p.lifecycle_status,
            "qty_on_shelf": p.qty_on_shelf, "bins": list(p.bins)}


def get_machine_context(ctx: MachineContext) -> dict[str, Any]:
    return {"source_id": ctx.machine_citation.id, "name": ctx.name, "oem": ctx.oem, "model": ctx.model,
            "category": ctx.category, "firmware": list(ctx.firmware), "devices": ctx.devices[:50],
            "parts": [_part_out(p) for p in ctx.parts[:50]],
            "manuals": sorted({p.title for p in ctx.manual_pages}),
            "fault_codes_on_file": len(ctx.fault_codes), "work_orders_on_file": len(ctx.work_orders)}


def similar_work_orders(ctx: MachineContext, query: str, fault_code: Optional[str] = None,
                        limit: int = MAX_ORDERS) -> list[WorkOrderInfo]:
    """Work orders with the same failure code first, then by words shared with the query; newest first."""
    key = normalize_fault_code(fault_code) if fault_code else ""
    index = search.index_of(ctx)
    q = search.Query(" ".join(x for x in (query, fault_code) if x), index)
    # A thinner tie to a past job counts only when the manuals already answer: it never turns a refusal into one.
    answered = bool(search.manual_hits(ctx, query, 1))
    scored = []
    for w, have in zip(ctx.work_orders, index.orders):
        same = bool(key) and (normalize_fault_code(w.failure_code or "") == key
                              or key in have.codes)
        m = q.match(have)
        related = m.strong or (answered and m.count >= 1 and m.coverage >= HISTORY_COVERAGE)
        if same or (related and not q.near_code(have)):
            scored.append(((same or m.code, m.weight), w.opened_at or "", w))
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)   # most similar, then newest
    return [w for _, _, w in scored[:limit]]


def find_similar_work_orders(ctx: MachineContext, query: str) -> dict[str, Any]:
    got = similar_work_orders(ctx, query, fault_code=query if re.search(r"\d", query or "") else None)
    if not got:
        return {"count": 0, "work_orders": [], "note": "no similar work orders on file for this machine"}
    return {"count": len(got), "work_orders": [
        {"source_id": wo_citation(w).id, "id": w.id, "opened_at": w.opened_at, "closed_at": w.closed_at,
         "description": w.description, "failure_code": w.failure_code, "downtime_minutes": w.downtime_minutes,
         "type": w.type, "part_ref": w.part_ref} for w in got]}


def explain_plc_routine(ctx: MachineContext, routine: str) -> dict[str, Any]:
    """The logic analysis of one routine: which rungs read or write which module points. Read-only."""
    want = (routine or "").strip().lower()
    got = [r for r in ctx.routines if want and (r.routine.lower() == want or f"{r.program}/{r.routine}".lower() == want)]
    if not got:
        names = [f"{r.program}/{r.routine}" for r in ctx.routines][:50]
        return {"found": False, "note": f"not in the data: no logic analysis for routine {routine!r}",
                "routines": names}
    r = got[0]
    return {"found": True, "source_id": plc_citation(r).id, "program": r.program, "routine": r.routine,
            "references": list(r.references[:100])}


def _spec(name: str, desc: str, props: dict[str, Any], required: list[str]) -> ToolSpec:
    return ToolSpec(name, desc, {"type": "object", "properties": props, "required": required,
                                 "additionalProperties": False})


_S = {"type": "string"}
TOOL_SPECS: list[ToolSpec] = [
    _spec("search_manuals", "Search this machine's manuals. Returns page-cited passages.", {"query": _S}, ["query"]),
    _spec("search_line_main", "Search the line's official knowledge (line main) first; the asker's own drafts "
          "come after and are labelled draft.", {"query": _S}, ["query"]),
    _spec("lookup_fault_code", "Look up a fault / alarm code in the machine's confirmed fault tables "
          "(meaning, causes, remedy, manual page).", {"code": _S}, ["code"]),
    _spec("get_machine_context", "The machine record: model, firmware, devices, key parts with lifecycle "
          "status and spares on the shelf.", {}, []),
    _spec("find_similar_work_orders", "Past work orders on this machine like this problem (same fault code "
          "first): what was found and what fixed it.", {"query": _S}, ["query"]),
    _spec("explain_plc_routine", "Existing logic analysis of one PLC routine (program/routine): the rungs "
          "and the module points they read or write. Read-only.", {"routine": _S}, ["routine"]),
]

_FUNCS: dict[str, Callable[..., dict[str, Any]]] = {
    "search_manuals": search_manuals, "search_line_main": search_line_main, "lookup_fault_code": lookup_fault_code,
    "get_machine_context": get_machine_context, "find_similar_work_orders": find_similar_work_orders,
    "explain_plc_routine": explain_plc_routine,
}


def execute_tool(ctx: MachineContext, name: str, args: Any) -> dict[str, Any]:
    """Run a tool by name. Raises KeyError for unknown tools, ValueError for bad input."""
    fn = _FUNCS[name]
    spec = next(s for s in TOOL_SPECS if s.name == name)
    if not isinstance(args, dict):
        raise ValueError("tool input must be an object")
    props = spec.input_schema["properties"]
    extra = set(args) - set(props)
    if extra:
        raise ValueError(f"unexpected argument(s): {sorted(extra)}")
    for req in spec.input_schema["required"]:
        if req not in args:
            raise ValueError(f"missing required argument: {req}")
    for k, v in args.items():
        if not isinstance(v, str) or len(v) > 500:
            raise ValueError(f"argument {k} must be a string of at most 500 characters")
    return fn(ctx, **args)


def citations_in(ctx: MachineContext, data: Any) -> list[Citation]:
    """Citations for every ``source_id`` a tool result carries (so answers can only cite what was returned)."""
    ids: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            sid = node.get("source_id")
            if isinstance(sid, str):
                ids.append(sid)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    index = citation_index(ctx)
    return [index[sid] for sid in dict.fromkeys(ids) if sid in index]


def citation_index(ctx: MachineContext) -> dict[str, Citation]:
    idx: dict[str, Citation] = {ctx.machine_citation.id: ctx.machine_citation}
    for p in ctx.manual_pages:
        idx.setdefault(manual_citation(p).id, manual_citation(p))
    for f in ctx.fault_codes:
        idx[fault_citation(f).id] = fault_citation(f)
    for pt in ctx.parts:
        idx[part_citation(pt).id] = part_citation(pt)
    for w in ctx.work_orders:
        idx[wo_citation(w).id] = wo_citation(w)
    for r in ctx.routines:
        idx[plc_citation(r).id] = plc_citation(r)
    for src in ctx.line_sources:
        idx[line_source_citation(src).id] = line_source_citation(src)
    return idx


__all__ = ["Citation", "FaultCodeEntry", "LineSource", "MachineContext", "ManualPage", "PartInfo", "RoutineInfo", "TOOL_SPECS",
           "WorkOrderInfo", "citation_index", "citations_in", "execute_tool", "explain_plc_routine",
           "fault_citation", "find_similar_work_orders", "get_machine_context", "line_source_citation", "lookup_fault_code",
           "manual_citation", "matching_line_sources", "part_citation", "plc_citation", "search_line_main", "search_manuals", "similar_work_orders", "terms",
           "wo_citation"]
