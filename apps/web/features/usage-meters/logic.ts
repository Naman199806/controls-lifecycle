/** What the usage PM screens say. Fixed rules on the API decide what is due; this only words and orders it. Pure. */
import type { Criterion, UsagePlan, UsagePlanIn } from "./types";

export const UNIT: Record<Criterion["kind"], string> = { run_hours: "run hours", cycles: "cycles", parts: "parts", days: "days" };
export const KIND_LABEL: Record<"run_hours" | "cycles" | "parts", string> = { run_hours: "Run hours", cycles: "Cycles or strokes", parts: "Parts made" };
export const STATE_LABEL: Record<UsagePlan["state"], string> = { ok: "OK", warning: "Due soon", due: "Due" };
export const STATE_TONE = { ok: "success", warning: "accent", due: "danger" } as const;

const num = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 1 });
export const criterionText = (c: Pick<Criterion, "kind" | "used" | "every">) => `${num(c.used)} of ${num(c.every)} ${UNIT[c.kind]}`;

const RANK = { due: 0, warning: 1, ok: 2 } as const;
/** Due first, then due soon; within each, the fewest days left first (no forecast last). */
export function byUrgency<T extends Pick<UsagePlan, "state" | "days_left" | "title">>(plans: T[]): T[] {
  return [...plans].sort((a, b) => RANK[a.state] - RANK[b.state] || (a.days_left ?? 1e9) - (b.days_left ?? 1e9) || a.title.localeCompare(b.title));
}

/** Needs a look on the maintenance home: due, due soon, or due within a week at the current rate. */
export const needsAttention = (p: Pick<UsagePlan, "state" | "days_left">) => p.state !== "ok" || (p.days_left != null && p.days_left <= 7);

export interface PlanForm { title: string; run_hours: string; cycles: string; parts: string; days: string; last_done: string; name: string }

/** The form as the API's body, or the sentence that says what is missing. */
export function planBody(f: PlanForm): UsagePlanIn | string {
  if (!f.title.trim()) return "Give the plan a title.";
  if (!f.name.trim()) return "Type your name.";
  const every: Record<string, number> = {};
  for (const k of ["run_hours", "cycles", "parts", "days"] as const) {
    const raw = f[k].trim();
    if (!raw) continue;
    const n = Number(raw);
    if (!Number.isInteger(n) || n < 1) return `Every ${UNIT[k]} must be a whole number of 1 or more.`;
    every[`every_${k}`] = n;
  }
  if (Object.keys(every).length === 0) return "Say every how many run hours, cycles, parts or days.";
  return { title: f.title.trim(), your_name: f.name.trim(), ...every, ...(f.last_done ? { last_done: f.last_done } : {}) };
}
