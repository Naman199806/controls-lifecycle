/** Pure helpers for the capex roadmap screens. The numbers themselves come from rules.roadmap on the API;
 *  these only format, lay out and validate what a person types. Unit-tested in logic.test.ts. */
import type { Decision, Plan, Range, Scenario, ScenarioIn, ScenarioStatus, SuccessorKind } from "./types";

const nf = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

export function formatMoney(v: number | null | undefined): string {
  return v == null || !Number.isFinite(v) ? "—" : nf.format(v);
}

export function formatRange(r: Range | null | undefined, unit = ""): string {
  if (!r || r.low == null || r.high == null) return "—";
  const u = unit ? ` ${unit}` : "";
  return r.low === r.high ? `${nf.format(r.low)}${u}` : `${nf.format(r.low)} – ${nf.format(r.high)}${u}`;
}

export const KIND_LABEL: Record<SuccessorKind, string> = {
  drop_in: "Drop-in per catalog",
  needs_program_change: "Program change",
  needs_rewire: "Rewire",
  needs_migration: "Migration",
  unknown: "Kind not recorded",
};

export function verdictTone(result: string | null | undefined): "success" | "danger" | "info" | "neutral" {
  if (result === "compatible") return "success";
  if (result === "not_compatible") return "danger";
  if (result === "needs_review") return "info";
  return "neutral";
}

export const VERDICT_TEXT: Record<string, string> = {
  compatible: "Compatible per cited rule",
  not_compatible: "Not compatible per cited rule",
  needs_review: "Needs review",
};

/** Budgets as typed: one number for every year, or one per year separated by commas. */
export function parseBudgets(text: string, years: number): { budgets: number[] } | { error: string } {
  const parts = text.split(/[,;\s]+/).map((x) => x.trim()).filter(Boolean);
  if (parts.length === 0) return { error: "Give a budget cap per year" };
  const nums = parts.map((p) => Number(p.replace(/[$€£_]/g, "")));
  if (nums.some((n) => !Number.isFinite(n) || n < 0)) return { error: "Budgets must be numbers, 0 or more" };
  if (nums.length === 1) return { budgets: Array.from({ length: years }, () => nums[0]) };
  if (nums.length !== years) return { error: `Give one budget or ${years} (one per year)` };
  return { budgets: nums };
}

export function scenarioBody(form: { name: string; startYear: number; years: number; budgets: string;
  mustDo: string[]; excluded: string[]; carryOver: boolean }): { body: ScenarioIn } | { error: string } {
  if (!form.name.trim()) return { error: "Name the scenario" };
  if (!(form.years >= 1 && form.years <= 10)) return { error: "Plan 1 to 10 years" };
  const b = parseBudgets(form.budgets, form.years);
  if ("error" in b) return b;
  const both = form.mustDo.filter((k) => form.excluded.includes(k));
  if (both.length) return { error: "A package cannot be both must-do and excluded" };
  return { body: { name: form.name.trim(), start_year: form.startYear, years: form.years, budgets: b.budgets,
    must_do: form.mustDo, excluded: form.excluded, carry_over: form.carryOver } };
}

export function formFromScenario(s: Scenario) {
  const b = s.inputs.budgets;
  return { name: s.name, startYear: s.inputs.start_year, years: s.inputs.years,
    budgets: b.every((x) => x === b[0]) ? String(b[0]) : b.join(", "), mustDo: [...(s.inputs.must_do ?? [])],
    excluded: [...(s.inputs.excluded ?? [])], carryOver: !!s.inputs.carry_over };
}

export interface DecisionAction { decision: Decision; label: string; needsNote: boolean; variant: "primary" | "secondary" | "danger" }

/** Mirrors store.roadmaps.DECISIONS: approve or reject a draft; withdraw a decided one back to draft. */
export function decisionActions(status: ScenarioStatus): DecisionAction[] {
  if (status === "draft") {
    return [{ decision: "approved", label: "Approve", needsNote: false, variant: "primary" },
      { decision: "rejected", label: "Reject", needsNote: true, variant: "danger" }];
  }
  return [{ decision: "withdrawn", label: "Withdraw to draft", needsNote: true, variant: "secondary" }];
}

export type PackagePlace = { kind: "year"; year: number } | { kind: "unfunded" | "needs_estimate" | "excluded" | "none" };

export function placeOf(plan: Plan | null | undefined, key: string): PackagePlace {
  if (!plan) return { kind: "none" };
  const s = plan.scheduled.find((x) => x.key === key);
  if (s) return { kind: "year", year: s.year };
  if (plan.excluded.includes(key)) return { kind: "excluded" };
  if (plan.needs_estimate.some((x) => x.key === key)) return { kind: "needs_estimate" };
  if (plan.unfunded.some((x) => x.key === key)) return { kind: "unfunded" };
  return { kind: "none" };
}

/** The scenario a line page opens on: the newest approved one, else the newest draft, else the newest. */
export function primaryScenario(items: Scenario[]): Scenario | null {
  const newest = [...items].sort((a, b) => b.created_at.localeCompare(a.created_at));
  return newest.find((s) => s.status === "approved") ?? newest.find((s) => s.status === "draft") ?? newest[0] ?? null;
}

export interface ChartPoint { x: number; y: number; label: string; value: number }

/** Points of a line chart in a box (0..w, 0..h), y=0 at the top; the scale starts at zero. */
export function linePoints(values: { label: string; value: number }[], w: number, h: number): ChartPoint[] {
  if (values.length === 0) return [];
  const max = Math.max(1, ...values.map((v) => v.value));
  const step = values.length > 1 ? w / (values.length - 1) : 0;
  return values.map((v, i) => ({ x: values.length > 1 ? i * step : w / 2, y: h - (v.value / max) * h, label: v.label,
    value: v.value }));
}

export interface Bar { x: number; y: number; width: number; height: number; label: string; value: number }

export function bars(values: { label: string; value: number }[], w: number, h: number, gap = 0.3): Bar[] {
  if (values.length === 0) return [];
  const max = Math.max(1, ...values.map((v) => v.value));
  const slot = w / values.length;
  const width = slot * (1 - gap);
  return values.map((v, i) => {
    const height = (v.value / max) * h;
    return { x: i * slot + (slot - width) / 2, y: h - height, width, height, label: v.label, value: v.value };
  });
}

/** "Nice" axis ticks from 0 to at least max (3 to 5 ticks). */
export function ticks(max: number): number[] {
  if (!(max > 0)) return [0];
  const raw = max / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = 0; v <= max + step * 0.001; v += step) out.push(Math.round(v * 100) / 100);
  if (out[out.length - 1] < max) out.push(out[out.length - 1] + step);
  return out;
}

export function riskDropText(plan: Plan): string {
  if (plan.risk_now <= 0) return "No risk points on this line";
  const pct = Math.round(((plan.risk_now - plan.risk_end) / plan.risk_now) * 100);
  return `${plan.risk_now} → ${plan.risk_end} points (${pct}% lower)`;
}

const enc = encodeURIComponent;
export const scenarioExportPath = (id: string, format: "pdf" | "xlsx") => `/roadmap-scenarios/${enc(id)}/export?format=${format}`;
export const plantExportPath = (id: string, format: "pdf" | "xlsx") => `/plants/${enc(id)}/roadmap/export?format=${format}`;
export const lineRoadmapHref = (lineId: string) => `/lines/${enc(lineId)}/roadmap`;
export const plantRoadmapHref = (plantId: string) => `/plants/${enc(plantId)}/roadmap`;
