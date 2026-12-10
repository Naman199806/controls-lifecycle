/** Pure helpers for /onboard (brief 107). Display only: every number comes from the API (rules.line_health). */
import type { Card, CardKey, KpiCompare, LineHealth, Onboarding, ResultIn } from "./pilot-types";

export const STEPS = ["line", "files", "review", "report", "tracker"] as const;
export type Step = (typeof STEPS)[number];
export const STEP_LABEL: Record<Step, string> = {
  line: "Name the line", files: "Drop files", review: "Review queue", report: "Line health report", tracker: "Pilot tracker",
};

/** $950, $25K, $87.5K, $1.25M: the same rounding as rules.line_health.format_money (half up). */
export function money(v: number): string {
  const sign = v < 0 ? "-" : "";
  const a = Math.abs(v);
  const trim = (x: number, d: number) => String(Number((Math.round(x * 10 ** d + 1e-9) / 10 ** d).toFixed(d)));
  if (a >= 1_000_000) return `${sign}$${trim(a / 1_000_000, 2)}M`;
  if (a >= 1_000) return `${sign}$${trim(a / 1_000, 1)}K`;
  return `${sign}$${trim(a, 0)}`;
}

export function hours(v: number | null | undefined): string {
  if (v == null) return "—";
  return String(Number((Math.round(v * 10 + 1e-9) / 10).toFixed(1)));
}

/** Where the checklist stands: the first step not done yet. */
export function currentStep(o: Onboarding | null, hasReport: boolean): Step {
  if (!o || !o.pilot) return "line";
  if (!o.ready_for_report) return "files";
  return hasReport ? "tracker" : "review";
}

export function progress(cards: Card[]): { done: number; total: number; label: string } {
  const done = cards.filter((c) => c.done).length;
  return { done, total: cards.length, label: `${done} of ${cards.length} files in` };
}

/** "Change" column: lower is better for downtime, MTTR and repeat stops (rows from rules.impact, brief 140). */
export function changeLabel(k: KpiCompare): { text: string; tone: "good" | "bad" | "neutral" } {
  if (k.change == null) return { text: k.baseline == null ? "No baseline" : "—", tone: "neutral" };
  if (k.change === 0) return { text: "No change", tone: "neutral" };
  const n = isCount(k.key) ? String(Math.abs(k.change)) : hours(Math.abs(k.change));
  return k.change < 0 ? { text: `Down ${n}`, tone: "good" } : { text: `Up ${n}`, tone: "bad" };
}

/** Repeat stops are whole counts; the other rows are minutes (or hours, older rows) to one decimal. */
export function isCount(key: string): boolean {
  return key === "repeat_faults" || key === "repeat_stops";
}

/** Human names for the rows a number cites (WO numbers, machine / device names); falls back to the id. */
export function rowsLabel(evidence: string[], labels: Record<string, string>, max = 6): string {
  const named = evidence.map((e) => labels[e] ?? e);
  return named.length > max ? `${named.slice(0, max).join(", ")} + ${named.length - max} more` : named.join(", ");
}

/** Results the report suggests a person could confirm. The person still confirms each one. */
export function suggestedResults(h: LineHealth): ResultIn[] {
  const out: ResultIn[] = [];
  const n = h.obsolete.no_spare;
  if (n) {
    out.push({ kind: "parts_found", value: n, unit: "parts", evidence_ids: h.obsolete.no_spare_evidence,
      summary: `Found ${n} discontinued or end-of-life part${n === 1 ? "" : "s"} with no spare` });
  }
  if (h.faults.rows.length) {
    const r = h.faults.rows.length;
    out.push({ kind: "repeat_fault_fixed", value: r, unit: "faults", evidence_ids: h.faults.evidence,
      summary: `Named ${r} repeat fault${r === 1 ? "" : "s"} costing ${hours(h.faults.total_hours)} hours (${money(h.faults.total_cost)}) in ${h.faults.window_days} days` });
  }
  return out;
}

export const CARD_ORDER: CardKey[] = ["plc", "robot_hmi", "manuals", "spares", "work_orders"];

export function missingLabel(o: Pick<Onboarding, "cards" | "missing">): string {
  const names = o.cards.filter((c) => o.missing.includes(c.key)).map((c) => c.label);
  return names.length ? names.join(", ") : "Nothing missing";
}

/** The cost field: a number of dollars per hour, zero or more. */
export function parseCost(text: string): number | null {
  const v = Number(text.replace(/[$,\s]/g, ""));
  return Number.isFinite(v) && v >= 0 && v <= 10_000_000 ? v : null;
}
