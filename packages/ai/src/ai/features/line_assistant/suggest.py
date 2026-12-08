"""Suggested questions for a line's Ask page, picked by rule from the data on file (no model)."""
from __future__ import annotations

from dataclasses import dataclass

from ai.features.line_assistant.context import LineContext
from ai.features.line_assistant.tools import MISSING, _Out, line_kpis

MAX_SUGGESTIONS = 6


@dataclass(frozen=True)
class Suggestion:
    question: str
    why: str           # the data that makes it worth asking


def suggestions(ctx: LineContext) -> tuple[list[Suggestion], list[dict[str, str]]]:
    """(questions worth asking, sections with no data and the import that would fill each)."""
    out: list[Suggestion] = []
    if ctx.runs or ctx.events:
        k = line_kpis(ctx, _Out())
        days = [d for d in k.get("by_day", []) if d.get("oee_pct") is not None]
        if days:
            worst = min(days, key=lambda d: d["oee_pct"])
            out.append(Suggestion(f"Why was OEE down on {worst['weekday']}?",
                                  f"Lowest OEE day of the last 7 ({worst['day']})"))
        out.append(Suggestion(f"What should we fix first on {ctx.line_name}?", "Top losses and open proposals"))
        top = (k.get("top_losses") or [None])[0]
        if top and top.get("machine_id"):
            reason = (top.get("reason_text") or top.get("reason_code") or "stops").lower()
            out.append(Suggestion(f"What fixed {reason} on the {top['machine']} last time?",
                                  "Top loss this week"))
    flagged = [p for p in ctx.params if p.status in ("drifting", "out_of_spec")]
    if flagged:
        p = flagged[0]
        out.append(Suggestion(f"Why is {p.name.lower()} on the {ctx.machine_name(p.machine_id)} "
                              f"{p.status.replace('_', ' ')}?", "Process flag from the SPC rules"))
    if any(p.status in ("draft", "accepted") for p in ctx.proposals):
        out.append(Suggestion("Which open proposal pays back fastest?", "Open improvement proposals"))
    if any(p.lifecycle_status in ("discontinued", "end_of_life") for p in ctx.parts):
        out.append(Suggestion("Which parts on the line are end of life or discontinued?", "Lifecycle records"))
    if ctx.alarms:
        name = ctx.machine_name(ctx.alarms[0].machine_id)
        out.append(Suggestion(f"Why did the {name} alarm?", "Robot alarm history"))
    if not out:
        out.append(Suggestion(f"What data is on file for {ctx.line_name}?", "No KPIs yet"))
    empty = [s for s, have in (("kpis", ctx.runs), ("downtime", ctx.events), ("process", ctx.params),
                               ("work_orders", ctx.work_orders), ("spares", ctx.parts),
                               ("proposals", ctx.proposals), ("faults", ctx.machine_tools)) if not have]
    missing = [{"section": s, "label": MISSING[s][0], "import_hint": MISSING[s][1]} for s in empty]
    return out[:MAX_SUGGESTIONS], missing


__all__ = ["MAX_SUGGESTIONS", "Suggestion", "suggestions"]
