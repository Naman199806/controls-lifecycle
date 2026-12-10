/** Weekly pilot check-in display logic (brief 147). The rules live in packages/rules (rules.pilot_week); this file
 *  only labels what the API returned. `toPlainText` mirrors rules.pilot_week.plain_text for offline (mock) mode. */
import type { CriterionState, FlagRule, PilotWeek, PilotWeekCriterion, PilotWeekListItem, Rag, Trend } from "./types";

type Tone = "neutral" | "accent" | "success" | "danger" | "info";

export const RAG_LABEL: Record<Rag, string> = { green: "On track", amber: "Watch", red: "Needs attention" };
export const RAG_TONE: Record<Rag, Tone> = { green: "success", amber: "accent", red: "danger" };
export const RAG_ORDER: Rag[] = ["red", "amber", "green"];

export const STATE_LABEL: Record<CriterionState, string> = {
  met: "Met", moving: "Moving", off_track: "Off track", not_started: "Not started",
};
export const STATE_TONE: Record<CriterionState, Tone> = {
  met: "success", moving: "info", off_track: "danger", not_started: "neutral",
};
const STATE_WORDS: Record<CriterionState, string> = {
  met: "met", moving: "moving", off_track: "off track", not_started: "not started",
};

export const TREND_LABEL: Record<Trend, string> = {
  up: "Up from last week", down: "Down from last week", flat: "Same as last week", new: "First value", none: "No value yet",
};
export const TREND_ARROW: Record<Trend, string> = { up: "↑", down: "↓", flat: "→", new: "•", none: "–" };

export const RULE_LABEL: Record<FlagRule, string> = {
  criterion_off_track: "Criterion off track",
  data_gap: "Data gap",
  rejected_answers: "Rejected answers",
  usage_dropped: "Use dropped",
};

/** Red first, then amber, then green; ties by plant and line. */
export function sortPilots(items: PilotWeekListItem[]): PilotWeekListItem[] {
  return [...items].sort((a, b) => RAG_ORDER.indexOf(a.status) - RAG_ORDER.indexOf(b.status)
    || a.plant.localeCompare(b.plant) || a.line.localeCompare(b.line));
}

export function countByStatus(items: PilotWeekListItem[]): Record<Rag, number> {
  const out: Record<Rag, number> = { red: 0, amber: 0, green: 0 };
  for (const i of items) out[i.status] += 1;
  return out;
}

/** Same as Python's `f"{v:g}"` for the values a criterion carries. */
export function fmt(v: number | null | undefined): string {
  if (v === null || v === undefined) return "none";
  return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6)));
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function parts(iso: string): { d: string; m: string; y: number } {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return { d: String(d).padStart(2, "0"), m: MONTHS[m - 1], y };
}

/** "11 Jan" (no year) or "17 Jan 2027". */
export function dayLabel(iso: string, withYear = false): string {
  const p = parts(iso);
  return withYear ? `${p.d} ${p.m} ${p.y}` : `${p.d} ${p.m}`;
}

export function weekLabel(p: { week: number; weeks_total: number }): string {
  return `Week ${p.week} of ${p.weeks_total}`;
}

export function windowLabel(p: PilotWeek): string {
  return `${dayLabel(p.window.start)} to ${dayLabel(p.window.end, true)}`;
}

export function criterionValue(c: PilotWeekCriterion): string {
  const unit = c.unit === "percent" ? "%" : c.unit ? ` ${c.unit}` : "";
  return c.value === null ? "No value yet" : `${fmt(c.value)}${unit}`;
}

/** Where a flag's record lives in the app, when it has a page there. */
export function refHref(ref: string, p: Pick<PilotWeek, "line_id">): string | null {
  const [kind, id] = ref.split(":", 2);
  if (!id) return null;
  if (kind === "incident") return `/incidents/${encodeURIComponent(id)}`;
  if (kind === "line") return `/lines/${encodeURIComponent(id)}`;
  if (kind === "criterion" || kind === "plan") return "/settings/plan";
  if (kind === "answer") return `/lines/${encodeURIComponent(p.line_id)}/accuracy`;
  return null;
}

export function refLabel(ref: string): string {
  const [kind, id] = ref.split(":", 2);
  const name: Record<string, string> = { incident: "Stop", line: "Line", criterion: "Criterion", plan: "Pilot plan", answer: "Answer" };
  const short = id && /^[0-9a-f]{8}-[0-9a-f-]{27}$/i.test(id) ? id.slice(0, 8) : id ?? "";   // UUIDs only
  return `${name[kind] ?? kind} ${short}`.trim();
}

/** Mirror of rules.pilot_week.plain_text: what the founder pastes into an email. Racklore never sends it. */
export function toPlainText(p: PilotWeek): string {
  const where = [p.plant, p.line].filter(Boolean).join(" - ") || "Pilot";
  const s = parts(p.window.start);
  const e = parts(p.window.end);
  const lines = [
    `${where}: pilot week ${p.week} of ${p.weeks_total} (${s.d} ${s.m} to ${e.d} ${e.m} ${e.y}), status ${p.status.toUpperCase()}`,
    "", "Success criteria",
  ];
  for (const c of p.criteria) {
    const prev = c.previous === null ? "" : ` (last week ${fmt(c.previous)})`;
    lines.push(`- ${c.label}: ${fmt(c.value)}${prev}, ${STATE_WORDS[c.state]}`);
  }
  if (!p.criteria.length) lines.push("- none agreed yet");
  lines.push("");
  if (p.impact) {
    lines.push(`Impact so far: ${p.impact.headline}`);
    for (const n of p.impact.notes) lines.push(`  Note: ${n}`);
  } else {
    lines.push("Impact so far: not computed yet");
  }
  lines.push(`Stops this week: ${p.stops.logged} logged, ${p.stops.handled_with_racklore} handled with Racklore`);
  const a = p.answers;
  lines.push(`Answers this week: ${a.shown} shown, ${a.confirmed} confirmed, ${a.partly} partly right, ${a.rejected} rejected, ${a.unanswered} unanswered`);
  const gaps = p.gaps.filter((g) => g.key !== "impact_sample");   // already on the impact line
  if (gaps.length) {
    lines.push("Data still missing:");
    for (const g of gaps) lines.push(`- ${g.message}`);
  }
  lines.push("", "To raise on the call:");
  p.to_raise.forEach((f, i) => lines.push(`${i + 1}. ${f.message}`));
  if (!p.to_raise.length) lines.push("- Nothing flagged. Ask what would make next week better.");
  return lines.join("\n") + "\n";
}
