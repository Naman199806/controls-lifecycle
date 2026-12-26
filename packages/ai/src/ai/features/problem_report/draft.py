"""Draft a 3D / 8D from the incident log. One bounded call; the model fills discipline fields and cites the
fact ids each rests on. Deterministic post-checks then keep only known disciplines and fields of the kind,
keep only ids the log actually has, drop a field citing none (left empty: never invented), and drop text
that calls a part compatible or safe, advises a safety bypass or writes to a controller.

Actions are not drafted here: the report's containment and corrective actions come from the incident's own
action items (deterministic). Team (8D D1) and closure (D8) are for people to write.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from rules.problem_solving import layout

from ai.core import claims
from ai.core.llm import LLMClient, Usage

from ._common import AiStatus, Fact, call_json, cited, clean, fact_lines, known, sources_of, unsafe, wrong_figure

DRAFT_FEATURE = "problem_report_draft"
AI_LABEL = "AI draft · cited from the incident log · needs review"
MAX_TOKENS = 3000
MAX_FIELD = 1500
HUMAN_ONLY = {"8d": {"D1", "D8"}, "3d": set()}

DRAFT_SYSTEM_PROMPT = """You help a maintenance or controls engineer write a problem-solving report (3D or 8D)
after a breakdown. You get the incident and its log: events, action items, parts used, downtime. Every
fact starts with its id in brackets, like [ev:42].

Fill the requested fields of each discipline from the log only. For every field you fill, give the ids of
the facts it rests on in "cites". If the log has no evidence for a field, leave it out: never invent
checks, causes, parts, measurements, times or people. Plain, short sentences a technician would write.

Rules:
- Never say a part is compatible, equivalent, drop-in, approved or safe to install.
- Never suggest bypassing, jumpering or defeating a guard, interlock, light curtain or safety circuit, and
  never suggest writing or downloading to a PLC, robot or drive. This system is read-only toward the plant.
- A root cause is only as strong as its evidence: if the log only suggests it, say "suspected".
Reply with one JSON object and nothing else:
{"disciplines": {"D1": {"<field>": {"text": str, "cites": [str]}}}}
"""


@dataclass(frozen=True)
class IncidentFacts:
    incident_id: str
    title: str
    machine_name: Optional[str]
    fault_code: Optional[str]
    facts: tuple[Fact, ...]


@dataclass(frozen=True)
class CitedText:
    text: str
    cites: tuple[str, ...]


@dataclass(frozen=True)
class DroppedField:
    discipline: str
    field: str
    reason: str


@dataclass(frozen=True)
class ReportDraft:
    kind: str
    disciplines: dict[str, dict[str, CitedText]]
    dropped: tuple[DroppedField, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    calls: int = 0
    label: str = AI_LABEL
    figures: tuple[claims.Row, ...] = ()    # the plain table of what the dropped fields cited


def fields_for(kind: str) -> dict[str, list[str]]:
    """The fields the model may fill per discipline (people own the team and the closure)."""
    return {d.key: [f.key for f in d.fields] for d in layout(kind)
            if d.fields and d.key not in HUMAN_ONLY[kind]}


def _prompt(facts: IncidentFacts, kind: str, ks: dict) -> str:
    want = fields_for(kind)
    specs = {d.key: d for d in layout(kind)}
    head = [f"Report kind: {kind.upper()}",
            "Incident: " + ", ".join(x for x in (facts.title, facts.machine_name,
                                                  f"fault code {facts.fault_code}" if facts.fault_code else None) if x),
            "Fields to fill:"]
    for key, names in want.items():
        labels = ", ".join(f"{f.key} ({f.label})" for f in specs[key].fields if f.key in names)
        head.append(f"- {key} {specs[key].title}: {labels}")
    head.append("Incident log:")
    head += fact_lines(ks)
    return "\n".join(head)


def draft_report(llm: Optional[LLMClient], facts: IncidentFacts, kind: str) -> ReportDraft:
    """Cited draft of the disciplines. No provider, no evidence or a failure: an empty draft that says why."""
    want = fields_for(kind)
    if llm is None:
        return ReportDraft(kind, {}, ai_status="not_configured",
                           message="No AI provider is configured: write the report by hand or configure one.")
    ks = known(facts.facts)
    if not any(f.kind != "incident" for f in ks.values()):
        return ReportDraft(kind, {}, ai_status="no_evidence",
                           message="The incident log is empty: nothing to draft from yet.")
    got = call_json(llm, _prompt(facts, kind, ks), DRAFT_SYSTEM_PROMPT, "disciplines", MAX_TOKENS,
                    "problem_report_draft_failed")
    if got.status != "ok" or not isinstance(got.value, dict):
        return ReportDraft(kind, {}, ai_status="failed", message="The AI provider did not give a usable draft.",
                           model=got.model, usage=got.usage, calls=got.calls)
    out: dict[str, dict[str, CitedText]] = {}
    dropped: list[DroppedField] = []
    sources, table = sources_of(ks, facts.machine_name), []
    for dkey, fields in got.value.items():
        if not isinstance(fields, dict):
            dropped.append(DroppedField(str(dkey)[:8], "", "not an object"))
            continue
        for fname, raw in fields.items():
            fname = str(fname)[:64]
            if dkey not in want or fname not in want[dkey]:
                dropped.append(DroppedField(str(dkey)[:8], fname, f"not a field of a {kind.upper()} {dkey}"))
                continue
            if not isinstance(raw, dict):
                dropped.append(DroppedField(dkey, fname, "not a {text, cites} object"))
                continue
            text = clean(raw.get("text"), MAX_FIELD)
            if not text:
                continue
            why = unsafe(text)
            if why:
                dropped.append(DroppedField(dkey, fname, why))
                continue
            cites = cited(raw.get("cites"), ks)
            if not cites:
                dropped.append(DroppedField(dkey, fname, "cites no event in the log; left for a person"))
                continue
            why = wrong_figure(text, cites, sources)
            if why:
                dropped.append(DroppedField(dkey, fname, why))
                table += sources.quoted(f.id for f in cites)
                continue
            out.setdefault(dkey, {})[fname] = CitedText(text, tuple(f.id for f in cites))
    return ReportDraft(kind, out, tuple(dropped), ai_status="ok", model=got.model, usage=got.usage, calls=got.calls,
                       figures=tuple(dict.fromkeys(table)))


__all__ = ["AI_LABEL", "DRAFT_FEATURE", "DRAFT_SYSTEM_PROMPT", "AiStatus", "CitedText", "DroppedField", "Fact",
           "IncidentFacts", "ReportDraft", "draft_report", "fields_for"]
