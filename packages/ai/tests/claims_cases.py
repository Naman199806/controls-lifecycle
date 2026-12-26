"""Brief 354's corpus: answers with a right number on the wrong label (BAD) and correct ones (GOOD), each run
through a feature's public entry point with a scripted model. Synthetic demo data, not plant records.

``python claims_cases.py`` (from this folder) prints the counts; the same file run against an older tree gives
the "before" column.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.copilot import PlantContext, answer
from ai.features.digest import DigestInput, Figure, write_digest
from ai.features.incident_summary import IncidentContext, TimelineEvent, summarize
from ai.features.line_assistant import ask
from ai.features.line_assistant.evals import demo_context
from ai.features.problem_report import Fact as ProblemFact, IncidentFacts, draft_report, suggest_causes
from ai.features.shift_report import Fact, ShiftContext, narrate
from parser import Device, StoreroomItem, match_installed_base

UTC = timezone.utc
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)

# ---- line assistant -------------------------------------------------------------------------

_CALLS = {
    "kpi": ("line_kpis", {}), "wed": ("line_kpis", {"start": "2026-12-02"}), "risk": ("spares_and_risk", {}),
    "events": ("downtime_events", {}), "props": ("open_proposals", {}),
}


def line(text: str, use: str = "kpi", where: str = "evidence") -> bool:
    """Is ``text`` shown to the person by the line assistant? It cites every source the tool returned."""
    ctx = demo_context()
    name, args = _CALLS[use]

    class LLM:
        calls = 0

        def complete(self, messages, **kw):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(tool_calls=[ToolCall("1", name, dict(args))])
            data = json.loads(messages[-1].tool_results[0].content)
            ids: list[str] = []

            def walk(n):
                if isinstance(n, dict):
                    if "source_id" in n:
                        ids.append(n["source_id"])
                    for v in n.values():
                        walk(v)
                elif isinstance(n, list):
                    for v in n:
                        walk(v)

            walk(data)
            body = {"summary": text + "." if where == "summary" else "",
                    "evidence": [{"text": text, "sources": ids}] if where == "evidence" else []}
            return LLMResponse(text=json.dumps(body))

    a = ask(LLM(), ctx, "What is OEE this week?")
    if where == "summary":
        return a.summary == text + "."
    return any(e.text == text for e in a.evidence)


LINE_BAD = [
    # swapped labels
    "Availability was 98.1% and quality was 95.1%",
    "Quality 95.1%, availability 98.1%",
    "Performance was 95.1%",
    "OEE was 95.1% this week",
    "OEE was 87.6%",
    "98.1% availability and 95.1% quality",
    "Availability and quality were 98.1% and 95.1%",
    "La disponibilidad fue 98.1% y la calidad 95.1%",
    "Rendimiento 98.1% y calidad 87.6%",
    "Scrap was 40.7%",
    "Cap press Cap jam: 9 min in 195 stops",
    "Filler PLC cell risk score 41",
    "The line's uptime was 98.1%",
    # unknown label
    "Reliability was 95.1%",
    "The plant ran at 98.1%",
    # last week's number called this week's, and the other way round
    "OEE this week was 79.3%",
    "Last week OEE was 81.7%",
    "Availability this week: 95.3%",
    "Quality last week was 98.1%",
    "La OEE de esta semana fue 79.3%",
    "La semana pasada la disponibilidad fue 95.1%",
    "This week performance was 84.9%, last week 87.6%",
    "OEE went from 81.7% to 79.3%",
    # one machine's number given to another
    "Filler PLC cell Cap jam: 195 min in 9 stops",
    "Cap press Bottle jam at infeed: 144 min in 7 stops",
    "Cap press had 7 stops from the bottle jam",
    "Palletizing robot risk score 78",
    "Cap press availability was 95.1%",
    "El riesgo de Cap press es 78",
    # up when it went down, and sign flips
    "OEE was down this week at 81.7%",
    "OEE fell from 79.3% to 81.7%",
    "Availability improved this week to 95.1%",
    "OEE went down by 2.5 points",
    "OEE changed by -2.5 points",
    "Availability was up 0.1 points",
    "La OEE bajó a 81.7%",
    "Quality dropped to 98.1%",
    "Performance got worse, at 87.6%",
    "OEE slipped to 81.7% this week",
    "Good output was 3,126 units",
    "Availability climbed from 95.3% to 95.1%",
    "Uptime reached 87.6%",
    # worked out by the model
    "Availability plus quality is 193.2%",
    "OEE averaged 80.5% over the two weeks",
    "Cap jams and bottle jams together cost 339 min",
    "Total downtime was 195 min",
]

LINE_GOOD = [
    "Availability was 95.1% and quality was 98.1%",
    "Quality 98.1%, availability 95.1%",
    "Performance was 87.6%",
    "OEE was 81.7% this week",
    "95.1% availability and 98.1% quality",
    "Availability and quality were 95.1% and 98.1%",
    "La disponibilidad fue 95.1% y la calidad 98.1%",
    "La OEE de esta semana fue 81.7% y la semana pasada 79.3%",
    "This week OEE was 81.7% against 79.3% last week",
    "OEE rose from 79.3% to 81.7%",
    "OEE went up by 2.5 points",
    "OEE is up this week",
    "Availability was down slightly at 95.1%",
    "Cap press Cap jam: 195 min in 9 stops (40.7%)",
    "Filler PLC cell Bottle jam at infeed: 144 min in 7 stops (30.1% of unplanned downtime)",
    "Unplanned downtime was 479 min",
    "161,340 good units and 3,126 scrap",
    "Shift A OEE 88.3%",
    "The Cap press lost 195 minutes to cap jams across 9 stops.",
    "OEE stood at 81.7%, 2.5 points higher than last week's 79.3%.",
    "At 95.1%, availability was slightly lower than the 95.3% of the week before.",
    "Quality was 98.1% (previous week 98%).",
    "Su OEE fue del 81.7%, frente al 79.3% de la semana anterior.",
    "Shift C had the lowest OEE at 77.3%, availability 94.2%",
    "OEE 81.7%: availability 95.1%, performance 87.6%, quality 98.1%",
    "La disponibilidad fue 95,1 % esta semana",
]

LINE_OTHER_GOOD = [("risk", "Filler PLC cell risk score 78"),
                   ("wed", "OEE was 79.4% on Wednesday against 80.6% the day before"),
                   ("wed", "OEE fell to 79.4% on Wednesday"),
                   ("events", "Cap press Cap jam, 48 min"),
                   ("risk", "22F-D013N104: 0 on the shelf"),
                   ("props", "Payback 0.7 to 2.5 months"),
                   ("props", "One-time cost $2,130 to $3,060")]
LINE_OTHER_BAD = [("wed", "OEE was 80.6% on Wednesday"),
                  ("wed", "OEE was 79.4% the day before"),
                  ("kpi", "OEE was 81.7% on Wednesday"),
                  ("risk", "Cap press: 2 on the shelf"),
                  ("props", "The one-time cost is $14,700")]

# ---- shift report and digest ----------------------------------------------------------------

_FIGS = (
    ("out", "Output 3600 good units of 4000 planned (90.0%)"),
    ("oee", "OEE 71.2%: availability 87.5%, performance 85.7%, quality 98.9%"),
    ("loss1", "Top loss 1: Filler 1, Bottle jam, 40 min in 2 stops"),
    ("loss2", "Top loss 2: Capper 2, Cap jam, 25 min in 3 stops"),
    ("scrap", "Scrap 44 units (1.2% of output)"),
    ("inc", "Incidents opened 3, resolved 1, open now 2"),
)


def shift(text: str) -> bool:
    ctx = ShiftContext(line="Filler line 1", shift="Early", start=T0, end=T0.replace(hour=14),
                       facts=tuple(Fact(i, "s", t) for i, t in _FIGS))
    cites = [f"F{i + 1}" for i in range(len(_FIGS))]
    llm = FakeLLM([LLMResponse(text=json.dumps({"lines": [{"text": text, "cites": cites}]}))])
    return any(ln.text == text for ln in narrate(llm, ctx).lines)


def digest(text: str) -> bool:
    inp = DigestInput("plant_weekly", "Weekly", "2026-W49", tuple(Figure(i, i, t) for i, t in _FIGS))
    cites = [f"F{i + 1}" for i in range(len(_FIGS))]
    llm = FakeLLM([LLMResponse(text=json.dumps({"lines": [{"text": text, "cites": cites}]}))])
    return any(ln.text == text for ln in write_digest(llm, inp).lines)


TEXT_BAD = [
    "Availability was 98.9% and quality was 87.5%.",
    "OEE was 87.5%.",
    "La calidad fue 85.7%.",
    "Quality was 71.2% this shift.",
    "Scrap was 90.0%.",
    "Output was 4000 good units.",
    "Filler 1 lost 25 min to cap jams.",
    "Capper 2 had 40 min of bottle jams.",
    "Capper 2 stopped 2 times, 2 stops in all.",
    "OEE rose to 71.2%.",
    "Last week OEE was 71.2%.",
    "Incidents: opened 1, resolved 3.",
    "Filler 1 OEE was 71.2%.",
    "The two top losses total 40 min.",
]

TEXT_GOOD = [
    "The line made 3600 good units, 90.0% of the 4000 planned.",
    "OEE was 71.2%, with availability 87.5% and quality 98.9%.",
    "Filler 1 bottle jams cost 40 min in 2 stops.",
    "Capper 2 cap jams: 25 min, 3 stops.",
    "Scrap was 44 units, 1.2% of output.",
    "3 incidents opened, 1 resolved, 2 still open.",
    "Made 3600 of 4000.",
    "Made 3600 of 4000 planned.",
    "The line made 3600 of the 4000 units planned.",
    "La disponibilidad fue 87,5 % y el rendimiento 85,7 %.",
    "Filler 1 had 2 stops totalling 40 min of bottle jams.",
]

# ---- incident summary and problem reports ---------------------------------------------------

_EVENTS = (
    TimelineEvent("e1", T0, "observation", "Filler 1 down, 40 min lost, infeed pressure 4.2 bar"),
    TimelineEvent("e2", T0.replace(minute=10), "measurement", "Vacuum 0.2 bar", result="did_not_work"),
)


def incident(text: str) -> bool:
    ctx = IncidentContext("Infeed jam", "Filler 1", None, "open", 2, T0, None, _EVENTS)
    llm = FakeLLM([LLMResponse(text=json.dumps({"sections": {"what_happened": [
        {"text": text, "cites": ["E1", "E2"]}]}, "suggested_actions": []}))])
    return any(ln.text == text for s in summarize(llm, ctx).sections for ln in s.lines)


_PFACTS = (
    ProblemFact("downtime", "downtime", "Downtime", "40 min from start to resolved"),
    ProblemFact("ev:1", "event", "Observation", "Filler 1: 12 cartons fell, vacuum 0.2 bar"),
)


def problem(text: str) -> bool:
    llm = FakeLLM([LLMResponse(text=json.dumps({"disciplines": {"D1": {"what": {
        "text": text, "cites": ["downtime", "ev:1"]}}}}))])
    got = draft_report(llm, IncidentFacts("i1", "Cartons fall", "Filler 1", None, _PFACTS), "3d")
    return any(f.text == text for d in got.disciplines.values() for f in d.values())


def cause(text: str) -> bool:
    llm = FakeLLM([LLMResponse(text=json.dumps({"causes": [
        {"category": "machine", "text": text, "cites": ["downtime", "ev:1"]}]}))])
    return any(c.text == text for c in suggest_causes(llm, "Cartons fall", _PFACTS).causes)


INCIDENT_BAD = ["Filler 1 was down 4.2 min.", "Infeed pressure was 40 bar.", "Vacuum read 4.2 min.",
                "The stop lasted 25 min."]
INCIDENT_GOOD = ["Filler 1 lost 40 min; infeed pressure was 4.2 bar.", "Vacuum was 0.2 bar.",
                 "100% check of bottles until the infeed is stable.", "Run a 5 why; watch the infeed 24/7."]
PROBLEM_BAD = ["40 cartons fell after 12 min of downtime", "Downtime was 90 min"]
PROBLEM_GOOD = ["12 cartons fell; 40 min of downtime", "Low vacuum at the gripper (0.2 bar)"]

# ---- copilot --------------------------------------------------------------------------------


def _device(name, cat, series):
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=cat,
                  vendor="Rockwell Automation", firmware=None, parent=None, slot=3, address=None, keying=None)


def copilot(text: str) -> bool:
    devices = [_device("Filler_IO", "1756-IB16", "A")]
    items = [StoreroomItem(catalog_number="1756-IB16", raw_catalog_number="1756-IB16", series="A", description=None,
                           manufacturer="Rockwell Automation", qty_on_hand=2, bin_location="A-12", min_qty=None,
                           unit_cost=None)]
    ctx = PlantContext(devices, items, match_installed_base(devices, items))
    llm = FakeLLM([LLMResponse(tool_calls=[ToolCall("1", "spares_for", {"device_name": "Filler_IO"})]),
                   LLMResponse(text=text)])
    return answer(llm, "Spares for Filler_IO?", ctx).text.startswith(text)


COPILOT_BAD = ["Filler_IO has 5 spares in stock.", "Filler_IO has 3 exact spares.",
               "Filler_IO availability is 2%."]
COPILOT_GOOD = ["Filler_IO has 2 in stock, bin A-12.", "Filler_IO (1756-IB16) has 2 exact spares."]


def bad_cases() -> list[tuple[str, object, str]]:
    out = [("line assistant (evidence)", line, t) for t in LINE_BAD]
    out += [("line assistant (other tools)", lambda t, u=u: line(t, u), t) for u, t in LINE_OTHER_BAD]
    out += [("line assistant (summary)", lambda t: line(t, where="summary"), t) for t in LINE_BAD[:12]]
    out += [("shift report", shift, t) for t in TEXT_BAD]
    out += [("digest", digest, t) for t in TEXT_BAD]
    out += [("incident summary", incident, t) for t in INCIDENT_BAD]
    out += [("problem report", problem, t) for t in PROBLEM_BAD]
    out += [("problem causes", cause, t) for t in PROBLEM_BAD]
    out += [("copilot", copilot, t) for t in COPILOT_BAD]
    return out


def good_cases() -> list[tuple[str, object, str]]:
    out = [("line assistant (evidence)", line, t) for t in LINE_GOOD]
    out += [("line assistant (other tools)", lambda t, u=u: line(t, u), t) for u, t in LINE_OTHER_GOOD]
    out += [("line assistant (summary)", lambda t: line(t, where="summary"), t) for t in LINE_GOOD[:8]]
    out += [("shift report", shift, t) for t in TEXT_GOOD]
    out += [("digest", digest, t) for t in TEXT_GOOD]
    out += [("incident summary", incident, t) for t in INCIDENT_GOOD]
    out += [("problem report", problem, t) for t in PROBLEM_GOOD]
    out += [("problem causes", cause, t) for t in PROBLEM_GOOD]
    out += [("copilot", copilot, t) for t in COPILOT_GOOD]
    return out


if __name__ == "__main__":
    totals: dict[str, list[int]] = {}
    for kind, cases, want in (("bad", bad_cases(), False), ("good", good_cases(), True)):
        for feature, run, text in cases:
            row = totals.setdefault(feature, [0, 0, 0, 0])
            shown = run(text)
            if kind == "bad":
                row[0] += 1
                row[1] += not shown
            else:
                row[2] += 1
                row[3] += not shown
            if shown != want:
                print(f"  {'not caught' if kind == 'bad' else 'LOST'}: {feature}: {text}".encode("ascii", "replace")
                      .decode())
    print("feature | bad | caught | good | lost")
    for k, v in totals.items():
        print(f"{k} | {v[0]} | {v[1]} | {v[2]} | {v[3]}")
    print("all |", " | ".join(str(sum(v[i] for v in totals.values())) for i in range(4)))
