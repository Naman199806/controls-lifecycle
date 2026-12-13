/** Results a plant manager trusts (brief 184): the answer sentence, the per-day series and the stop rows, arranged from
 *  an `impact-1` result. The web mirror of `api.reports.results_view`, used by the offline demo; the API serves the same
 *  shape from `GET /plans/{id}/results`. Nothing here measures anything: every number comes from `computeImpact`. */
import type { components } from "@/lib/api/schema";
import { DAYS_PER_MONTH, roundHalf, type ImpactStopIn } from "./logic";
import type { ImpactResult } from "./types";

export type ResultsView = components["schemas"]["ResultsView"];
export type ResultDay = components["schemas"]["ResultDay"];
export type ResultStop = components["schemas"]["ResultStop"];

/** "Filler line 1 lost 191 fewer minutes in the pilot than in the 30 days before (29% less)." */
export function answerSentence(r: ImpactResult, lineName: string | null): string {
  if (r.status !== "ok" || r.recovered_minutes_per_month == null) return r.message;
  const name = (lineName ?? "The line").trim() || "The line";
  const base = r.baseline.downtime_minutes_per_month, diff = r.recovered_minutes_per_month;
  if (diff === 0) return `${name} lost the same downtime in the pilot as in the ${r.baseline.days} days before.`;
  const [word, rel] = diff > 0 ? ["fewer", "less"] : ["more", "more"];
  const mins = roundHalf(Math.abs(diff), 0).toLocaleString("en-US");
  const pct = base > 0 ? ` (${roundHalf((Math.abs(diff) / base) * 100, 0)}% ${rel})` : "";
  const per = r.baseline.days === DAYS_PER_MONTH && r.pilot.days === DAYS_PER_MONTH ? "" : ` per ${DAYS_PER_MONTH} days`;
  return `${name} lost ${mins} ${word} minutes${per} in the pilot than in the ${r.baseline.days} days before${pct}.`;
}

const DAY_MS = 86_400_000;
const iso = (t: number) => new Date(t).toISOString().slice(0, 10);
const ms = (s: string) => Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s : `${s}Z`);
const windowOf = (r: ImpactResult, d: string): "baseline" | "pilot" | null =>
  r.baseline.start <= d && d <= r.baseline.end ? "baseline" : r.pilot.start <= d && d <= r.pilot.end ? "pilot" : null;

export interface StopLabel { machine?: string | null; reason?: string | null; href?: string | null }

/** The view for a result whose counted records are `stops` (the demo's stop log). */
export function buildResultsView(o: {
  planId: string; plantName: string; lineName: string | null; sample: boolean; result: ImpactResult;
  stops: ImpactStopIn[]; label?: (s: ImpactStopIn) => StopLabel;
}): ResultsView {
  const r = o.result;
  const mins = new Map<string, number>(), cnt = new Map<string, number>();
  const rows: ResultStop[] = [];
  for (const s of o.stops) {
    if (!s.end) continue;
    const m = (ms(s.end) - ms(s.start)) / 60_000, d = iso(ms(s.start)), w = windowOf(r, d);
    if (m < 0 || !w) continue;
    mins.set(d, (mins.get(d) ?? 0) + m); cnt.set(d, (cnt.get(d) ?? 0) + 1);
    const l = o.label?.(s) ?? {};
    rows.push({ ref: s.ref ?? "", day: d, started_at: new Date(ms(s.start)).toISOString(), window: w,
      machine: l.machine ?? s.machine ?? null, reason: l.reason ?? s.fault_code ?? null, minutes: roundHalf(m), href: l.href ?? null });
  }
  rows.sort((a, b) => (a.started_at < b.started_at ? 1 : a.started_at > b.started_at ? -1 : 0));
  const days: ResultDay[] = [];
  for (const [side, window] of [[r.baseline, "baseline"], [r.pilot, "pilot"]] as const) {
    for (let i = 0; i < side.days; i++) {
      const d = iso(Date.parse(`${side.start}T00:00:00Z`) + i * DAY_MS);
      days.push({ day: d, window, minutes: roundHalf(mins.get(d) ?? 0), stops: cnt.get(d) ?? 0 });
    }
  }
  return { plan_id: o.planId, plant_name: o.plantName, line_name: o.lineName, sample: o.sample,
    answer: answerSentence(r, o.lineName), pilot_start: r.pilot.start, impact: r, days, stops: rows.slice(0, 500),
    stops_cut: Math.max(rows.length - 500, 0) };
}

/** Plain words for the fairness box: the rule's label, then pass or warning. */
export const checkWord = (ok: boolean): string => (ok ? "Pass" : "Warning");
