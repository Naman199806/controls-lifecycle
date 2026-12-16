/**
 * The week on one line, in words (brief 104): "what happened, why, what we are doing". Every number is taken from a
 * rule output and carries its source (rules.kpi, the loss Pareto, rules.payback, the incident list); this module
 * only words them, it computes nothing new. An AI explanation can be asked for on top (Ask the line), which cites
 * the same records. Pure: unit-tested.
 */
import { costText, minutesText, pointsText, ratioText } from "../metric-source/format";
import type { LineKpis } from "../kpis/types";
import type { Proposal } from "../proposals/types";
import type { Cost } from "./scorecard";

export interface Fact { text: string; source: string }
export interface StoryPart { heading: "What happened" | "Why" | "What we are doing"; facts: Fact[] }

const pts = (v: number | null | undefined) => (v == null ? null : pointsText(v));
const months = (r: { low: number | null; high: number | null } | null | undefined) =>
  !r || r.low == null ? null : r.high != null && r.high !== r.low ? `${r.low} to ${r.high} months` : `${r.low} months`;

/** The improvement to show a manager: accepted before draft, then the shortest payback (low end). */
export function topImprovement(items: Proposal[]): Proposal | null {
  const open = items.filter((p) => p.status === "accepted" || p.status === "draft");
  const rank = (p: Proposal) => p.payback?.payback_months?.low ?? Number.POSITIVE_INFINITY;
  return [...open].sort((a, b) => Number(b.status === "accepted") - Number(a.status === "accepted") || rank(a) - rank(b))[0] ?? null;
}

export function weekStory(o: { week: LineKpis | null; cost: Cost | null; downtimeMinutes: number | null; proposal: Proposal | null; openIncidents: number | null }): StoryPart[] {
  const happened: Fact[] = [];
  const why: Fact[] = [];
  const doing: Fact[] = [];
  const w = o.week;
  if (w && w.current.oee != null) {
    const change = pts(w.change.oee_points);
    happened.push({ text: `OEE was ${ratioText(w.current.oee)} this week${change ? ` (${change} vs the week before)` : ""}.`, source: "rules.kpi" });
  }
  if (o.downtimeMinutes != null) {
    const cost = o.cost?.cost != null ? `, costing about ${costText(o.cost.cost)}` : "";
    happened.push({ text: `The line stood still ${minutesText(o.downtimeMinutes)} unplanned${cost}.`, source: o.cost?.cost != null ? "rules.kpi × machine downtime cost" : "rules.kpi" });
  }
  const top = w?.pareto_reason?.[0] ?? w?.top_losses?.[0] ?? null;
  if (top) {
    why.push({ text: `The biggest loss was “${top.reason_text ?? top.label}”: ${minutesText(top.minutes)}, ${ratioText(top.share)} of all stop time.`, source: "Loss Pareto (rules.kpi)" });
    const second = w?.pareto_reason?.[1];
    if (second) why.push({ text: `Next: “${second.reason_text ?? second.label}”, ${minutesText(second.minutes)}.`, source: "Loss Pareto (rules.kpi)" });
  }
  if (o.proposal) {
    const pb = months(o.proposal.payback?.payback_months);
    doing.push({ text: `${o.proposal.status === "accepted" ? "In progress" : "Proposed"}: ${o.proposal.title}${pb ? `, paying back in ${pb}` : ""}.`, source: "rules.payback" });
  }
  if (o.openIncidents != null) {
    doing.push({ text: o.openIncidents ? `${o.openIncidents} incident${o.openIncidents === 1 ? " is" : "s are"} open and being worked.` : "No incidents are open.", source: "Incident log" });
  }
  return [
    { heading: "What happened", facts: happened },
    { heading: "Why", facts: why },
    { heading: "What we are doing", facts: doing },
  ];
}
