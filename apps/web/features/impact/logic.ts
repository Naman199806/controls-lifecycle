/** Downtime minutes recovered (brief 140): the web mirror of `rules.impact`, for the offline demo only.
 *  The API's numbers come from the Python rule; `impact-vectors.json` (written by `python -m rules.impact`) pins this
 *  mirror to it, field for field. Method in plain English: docs/impact-method.md. No network, no AI. */
import type { ImpactCheck, ImpactCost, ImpactFigure, ImpactResult, ImpactSide } from "./types";

export const METHOD_VERSION = "impact-1";
export const MIN_STOPS = 10;
export const REPEAT_DAYS = 14;
export const DAYS_PER_MONTH = 30;
export const MAX_LOAD_CHANGE_PCT = 20;
export const METHOD_DOC = "docs/impact-method.md";
export const METHOD_SOURCE =
  `Racklore impact rule ${METHOD_VERSION} (${METHOD_DOC}): MTTR is the mean minutes from stop to running again; a ` +
  `repeat stop is the same fault on the same machine within ${REPEAT_DAYS} days; downtime minutes recovered per ` +
  `month is baseline minus pilot stop minutes, each per ${DAYS_PER_MONTH} days. At least ${MIN_STOPS} stops in each ` +
  "window, or there is no comparison.";
export const BENCHMARK = {
  cost_per_hour: 36_000,
  citation: "Public benchmark, not this plant's figure: Siemens, The True Cost of Downtime 2024 (blog summary, July " +
    "2024): FMCG/CPG, about $36,000 per hour of downtime.",
  url: "https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/",
};

/** The vector input format (ISO strings), shared with `rules.impact.compute_from_json`. */
export interface ImpactStopIn { start: string; end?: string | null; machine?: string | null; fault_code?: string | null; ref?: string }
export interface ImpactWorkOrderIn {
  id: string; machine?: string | null; opened_at: string; closed_at?: string | null; failure_code?: string | null;
  downtime_minutes?: number | null; type?: string;
}
export interface ImpactCaseIn {
  baseline: [string, string]; pilot: [string, string];
  stops?: ImpactStopIn[]; work_orders?: ImpactWorkOrderIn[];
  plant_cost_per_hour?: number | null; plant_cost_source?: string | null;
  baseline_run_hours?: number | null; pilot_run_hours?: number | null;
  baseline_volume?: number | null; pilot_volume?: number | null;
}

export class ImpactInputError extends Error {}

const DAY_MS = 86_400_000;
type Stop = { start: number; end: number | null; machine: string | null; fault: string | null; ref: string };
type Win = { start: string; end: string; days: number };

/** Half away from zero (Python's round() is half-to-even, so the rule does this by hand too). */
export function roundHalf(x: number, digits = 1): number {
  const f = 10 ** digits;
  const v = Math.floor(Math.abs(x) * f + 0.5) / f;
  return x < 0 ? -v + 0 : v + 0;
}

function n(x: number | null, digits = 1): string {
  if (x == null) return "n/a";
  return roundHalf(x, digits).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

const ms = (iso: string): number => Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
const day = (t: number): string => new Date(t).toISOString().slice(0, 10);
const key = (s: string | null | undefined): string => (s ?? "").trim().split(/\s+/).filter(Boolean).join(" ").toUpperCase();

function win(start: string, end: string): Win {
  if (end < start) throw new ImpactInputError("a window ends on or after the day it starts");
  return { start, end, days: Math.round((Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / DAY_MS) + 1 };
}
const holds = (w: Win, t: number): boolean => { const d = day(t); return w.start <= d && d <= w.end; };
const byStart = (a: Stop, b: Stop): number => a.start - b.start || (a.ref < b.ref ? -1 : a.ref > b.ref ? 1 : 0);

function isFailure(o: ImpactWorkOrderIn): boolean {
  const type = o.type ?? "corrective";
  return type === "corrective" || (!!o.failure_code && type !== "preventive" && type !== "inspection");
}

/** Failure work orders as stops: start = opened; end = opened + recorded downtime, else closed. */
export function stopsFromWorkOrders(orders: ImpactWorkOrderIn[]): Stop[] {
  return orders.filter(isFailure).map((o) => {
    const start = ms(o.opened_at);
    const end = o.downtime_minutes != null && o.downtime_minutes >= 0 ? start + o.downtime_minutes * 60_000
      : o.closed_at ? ms(o.closed_at) : null;
    return { start, end, machine: o.machine ?? null, fault: o.failure_code ?? null, ref: `work_order:${o.id}` };
  });
}

function minutes(s: Stop): number | null {
  if (s.end == null) return null;
  const m = (s.end - s.start) / 60_000;
  return m >= 0 ? m : null;
}

function repeats(stops: Stop[]): number {
  const last = new Map<string, number>();
  let count = 0;
  for (const s of [...stops].sort(byStart)) {
    const m = key(s.machine), f = key(s.fault);
    if (!m || !f) continue;
    const k = `${m}\u0000${f}`;
    const prev = last.get(k);
    if (prev !== undefined && s.start - prev <= REPEAT_DAYS * DAY_MS) count += 1;
    last.set(k, s.start);
  }
  return count;
}

function side(label: string, w: Win, stops: Stop[]): ImpactSide {
  const mine = stops.filter((s) => holds(w, s.start)).sort(byStart);
  const counted: Array<[Stop, number]> = [];
  for (const s of mine) { const m = minutes(s); if (m != null) counted.push([s, m]); }
  let total = 0;
  for (const [, m] of counted) total += m;
  total = roundHalf(total);
  const c = counted.length;
  return {
    label, start: w.start, end: w.end, days: w.days, records_in: mine.length, excluded_missing_end: mine.length - c,
    stops: c, downtime_minutes: total, mttr_minutes: c ? roundHalf(total / c) : null,
    repeat_stops: repeats(counted.map(([s]) => s)),
    stops_per_month: roundHalf((c / w.days) * DAYS_PER_MONTH),
    downtime_minutes_per_month: roundHalf((total / w.days) * DAYS_PER_MONTH),
  };
}

function loadCheck(k: string, what: string, unit: string, before: number | null | undefined, after: number | null | undefined,
  b: Win, p: Win): ImpactCheck {
  if (before == null || after == null) return { key: k, ok: true, blocking: false, message: `${what} not given for both windows: not checked.` };
  if (before < 0 || after < 0) throw new ImpactInputError(`${what} must be 0 or more`);
  const bd = before / b.days, ad = after / p.days;
  let ok: boolean, pct: number;
  if (bd === 0) { ok = ad === 0; pct = ok ? 0 : Infinity; } else { pct = ((ad - bd) / bd) * 100; ok = Math.abs(pct) <= MAX_LOAD_CHANGE_PCT; }
  const change = pct === 0 ? "no change" : !Number.isFinite(pct) ? "from none" : `${pct >= 0 ? "+" : ""}${pct.toFixed(0)}%`;
  let text = `${what}: ${n(bd)} ${unit}/day in the baseline, ${n(ad)} ${unit}/day in the pilot (${change}).`;
  if (!ok) text += ` More than ${MAX_LOAD_CHANGE_PCT}% apart: part of the change may come from running the line differently, not from faster fixes.`;
  return { key: k, ok, blocking: false, message: text };
}

/** MTTR, repeat stops, downtime minutes recovered per month and dollars, baseline window against pilot window. */
export function computeImpact(c: ImpactCaseIn): ImpactResult {
  const baseline = win(c.baseline[0], c.baseline[1]), pilot = win(c.pilot[0], c.pilot[1]);
  const cph = c.plant_cost_per_hour ?? null;
  if (cph != null && !(Number.isFinite(cph) && cph > 0)) throw new ImpactInputError("the plant's cost per hour must be a number above 0");
  if (!(baseline.end < pilot.start || pilot.end < baseline.start)) throw new ImpactInputError("the baseline and pilot windows overlap");

  const stops: Stop[] = (c.stops ?? []).map((s) => ({
    start: ms(s.start), end: s.end ? ms(s.end) : null, machine: s.machine ?? null, fault: s.fault_code ?? null, ref: s.ref ?? "",
  }));
  const inWindows = (s: Stop) => holds(baseline, s.start) || holds(pilot, s.start);
  let source: ImpactResult["source"];
  let used: Stop[];
  if (stops.some(inWindows)) { source = "stops"; used = stops; } else {
    used = stopsFromWorkOrders(c.work_orders ?? []);
    source = used.some(inWindows) ? "work_orders" : "none";
  }
  const b = side("Baseline", baseline, used), p = side("Pilot", pilot, used);

  const cost: ImpactCost = cph != null
    ? { basis: "plant", cost_per_hour: cph, cost_per_minute: cph / 60, citation: (c.plant_cost_source || "The plant's own cost per downtime hour.").slice(0, 500), url: null }
    : { basis: "benchmark", cost_per_hour: BENCHMARK.cost_per_hour, cost_per_minute: BENCHMARK.cost_per_hour / 60, citation: BENCHMARK.citation, url: BENCHMARK.url };

  const what = source === "stops" ? "stops from the line's stop log" : "failure work orders (no stop log)";
  const enough = b.stops >= MIN_STOPS && p.stops >= MIN_STOPS;
  const checks: ImpactCheck[] = [
    { key: "min_sample", ok: enough, blocking: true,
      message: `${b.stops} stops in the baseline and ${p.stops} in the pilot (${what}); at least ${MIN_STOPS} needed in each.` + (enough ? "" : " Too few stops to compare.") },
    { key: "equal_windows", ok: b.days === p.days, blocking: false,
      message: `Baseline ${b.days} days, pilot ${p.days} days.` + (b.days === p.days ? " Same length."
        : ` Not the same length: totals are compared per ${DAYS_PER_MONTH} days, repeat-stop counts are raw counts.`) },
    loadCheck("run_hours", "Run hours", "h", c.baseline_run_hours, c.pilot_run_hours, baseline, pilot),
    loadCheck("volume", "Production volume", "units", c.baseline_volume, c.pilot_volume, baseline, pilot),
    { key: "missing_end", ok: b.excluded_missing_end + p.excluded_missing_end === 0, blocking: false,
      message: `${b.excluded_missing_end} stop(s) in the baseline and ${p.excluded_missing_end} in the pilot had no end time and are left out of every number.` },
  ];
  const ok = checks.filter((x) => x.blocking).every((x) => x.ok);

  const windows = `baseline ${b.start} to ${b.end} (${b.days} days), pilot ${p.start} to ${p.end} (${p.days} days)`;
  const figures: ImpactFigure[] = [
    { key: "mttr_before", label: "MTTR before", value: b.mttr_minutes, unit: "minutes",
      formula: `${n(b.downtime_minutes)} stop minutes / ${b.stops} stops = ${n(b.mttr_minutes)} min (${b.start} to ${b.end})` },
    { key: "mttr_after", label: "MTTR during the pilot", value: p.mttr_minutes, unit: "minutes",
      formula: `${n(p.downtime_minutes)} stop minutes / ${p.stops} stops = ${n(p.mttr_minutes)} min (${p.start} to ${p.end})` },
    { key: "repeat_before", label: "Repeat stops before", value: b.repeat_stops, unit: "stops",
      formula: `${b.repeat_stops} of ${b.stops} stops repeated the same fault on the same machine within ${REPEAT_DAYS} days` },
    { key: "repeat_after", label: "Repeat stops during the pilot", value: p.repeat_stops, unit: "stops",
      formula: `${p.repeat_stops} of ${p.stops} stops repeated the same fault on the same machine within ${REPEAT_DAYS} days` },
  ];
  let recovered: number | null = null, faster: number | null = null, fewer: number | null = null, dollars: number | null = null;
  let message: string;
  if (ok) {
    const bt = b.downtime_minutes, pt = p.downtime_minutes;
    const bm = (bt / b.days) * DAYS_PER_MONTH, pm = (pt / p.days) * DAYS_PER_MONTH;
    const bn = (b.stops / b.days) * DAYS_PER_MONTH, pn = (p.stops / p.days) * DAYS_PER_MONTH;
    const mb = bt / b.stops, ma = pt / p.stops;
    recovered = roundHalf(bm - pm); faster = roundHalf(pn * (mb - ma)); fewer = roundHalf((bn - pn) * mb);
    dollars = roundHalf(recovered * cost.cost_per_minute, 0);
    figures.push(
      { key: "recovered", label: "Downtime minutes recovered per month", value: recovered, unit: "minutes/month",
        formula: `${n(bt)} min / ${b.days} days x ${DAYS_PER_MONTH} = ${n(bm)} min/month before; ${n(pt)} min / ${p.days} days x ${DAYS_PER_MONTH} = ${n(pm)} min/month during; ${n(bm)} - ${n(pm)} = ${n(recovered)} min/month` },
      { key: "from_faster_fixes", label: "of which from faster fixes", value: faster, unit: "minutes/month",
        formula: `${n(pn)} pilot stops/month x (${n(mb)} - ${n(ma)}) min = ${n(faster)} min/month` },
      { key: "from_fewer_stops", label: "of which from fewer stops", value: fewer, unit: "minutes/month",
        formula: `(${n(bn)} - ${n(pn)}) stops/month x ${n(mb)} min = ${n(fewer)} min/month` },
      { key: "dollars", label: cost.basis === "plant" ? "Value per month" : "Value per month (public benchmark)", value: dollars, unit: "usd/month",
        formula: `${n(recovered)} min/month x $${n(cost.cost_per_hour, 0)}/h / 60 = $${n(dollars, 0)}/month (${cost.basis === "plant" ? "plant figure" : "benchmark"})` },
    );
    message = `${n(recovered)} downtime minutes recovered per month (${windows}).`;
  } else {
    message = `Too few stops to compare: ${b.stops} in the baseline and ${p.stops} in the pilot, need ${MIN_STOPS} in each.`;
  }
  return {
    status: ok ? "ok" : "too_few_stops", message, source, baseline: b, pilot: p,
    mttr_before_minutes: b.mttr_minutes, mttr_after_minutes: p.mttr_minutes,
    repeat_stops_before: b.repeat_stops, repeat_stops_after: p.repeat_stops,
    recovered_minutes_per_month: recovered, recovered_from_faster_fixes: faster, recovered_from_fewer_stops: fewer,
    dollars_per_month: dollars, cost, figures, checks,
    method_version: METHOD_VERSION, method_source: METHOD_SOURCE, method_doc: METHOD_DOC,
  };
}

/** One line for a card: the recovered minutes, or why there is no number (same words as `rules.impact.headline`). */
export function impactHeadline(r: ImpactResult): string {
  if (r.status !== "ok" || r.recovered_minutes_per_month == null) return r.message;
  return `${n(r.recovered_minutes_per_month)} downtime minutes recovered per month ` +
    `(MTTR ${n(r.mttr_before_minutes ?? null)} -> ${n(r.mttr_after_minutes ?? null)} min, repeat stops ` +
    `${r.repeat_stops_before} -> ${r.repeat_stops_after})`;
}

/** "150.0" / "1,440.0" / "n/a": the number as the rule writes it in its formulas. */
export function minutesText(x: number | null | undefined): string {
  return n(x ?? null);
}

/** "$30,000" (whole dollars), negative as "-$4,500". */
export function dollarsText(x: number | null | undefined): string {
  if (x == null) return "n/a";
  return `${x < 0 ? "-" : ""}$${n(Math.abs(x), 0)}`;
}

/** The pilot tracker's comparison rows, built as `api.reports.line_health.model.impact_rows` builds them. */
export function impactCompare(r: ImpactResult): Array<{ key: string; label: string; baseline: number | null; now: number | null; change: number | null }> {
  const rows: Array<[string, string, number | null, number | null]> = [
    ["mttr_minutes", "MTTR (minutes)", r.baseline.mttr_minutes ?? null, r.pilot.mttr_minutes ?? null],
    ["repeat_stops", `Repeat stops (same fault, same machine, within ${REPEAT_DAYS} days)`, r.baseline.repeat_stops, r.pilot.repeat_stops],
    ["downtime_minutes_per_month", `Downtime minutes per ${DAYS_PER_MONTH} days`, r.baseline.downtime_minutes_per_month, r.pilot.downtime_minutes_per_month],
  ];
  return rows.map(([key, label, baseline, now]) => ({
    key, label, baseline, now, change: baseline != null && now != null ? roundHalf(now - baseline) : null,
  }));
}

/** Plain labels for each check key, for the explainer. */
export const CHECK_LABEL: Record<string, string> = {
  min_sample: "Enough stops to compare", equal_windows: "Windows of equal length", run_hours: "Run hours steady",
  volume: "Production volume steady", missing_end: "Stops with no end time",
};
