/**
 * The demo story's impact numbers (brief 150), by the rule of brief 140 (`rules.impact`, method "impact-1"):
 * a stop belongs to the window its start falls in; MTTR = stop minutes / stops; a repeat stop is the same fault on
 * the same machine as an earlier stop in the same window at most 14 days before it; downtime minutes recovered per
 * month = baseline minus pilot stop minutes, each per 30 days, split into faster fixes and fewer stops. Rounding
 * half away from zero, minutes to 0.1, dollars to whole dollars. Brief 140 is not merged yet, so this is a stop-only
 * mirror of it for the sample plant; story.test.ts pins its output to the numbers the Python rule gives on the same
 * stops (docs/demo-story.md shows the arithmetic).
 *
 * `runbookDay25` is the 139 runbook's hand calculation (work orders opened in the window, MTTR in hours to 2 places,
 * repeat = (machine, fault) pairs seen 2+ times). It is the day-25 cross-check the pilot tracker shows today.
 * Pure: no I/O, no AI.
 */

export const METHOD_VERSION = "impact-1";
export const REPEAT_DAYS = 14;
export const DAYS_PER_MONTH = 30;
export const MIN_STOPS = 10;

export interface StoryStop { wo: string; machine: string; code: string; start: string; minutes: number; note: string }
export interface Window { start: string; end: string }

export interface ImpactSide {
  start: string; end: string; days: number; stops: number; downtime_minutes: number;
  mttr_minutes: number; repeat_stops: number; downtime_minutes_per_month: number;
}

export interface Impact {
  method: typeof METHOD_VERSION;
  baseline: ImpactSide;
  pilot: ImpactSide;
  recovered_minutes_per_month: number;
  from_faster_fixes: number;
  from_fewer_stops: number;
  dollars_per_month: number;
  cost_per_hour: number;
}

const DAY = 86_400_000;

/** Half away from zero (Python's round() is half-to-even; the rule is not). */
export function roundHalf(x: number, digits = 1): number {
  const f = 10 ** digits;
  return Math.sign(x) * Math.floor(Math.abs(x) * f + 0.5) / f + 0;
}

/** Stop starts are plant-local wall-clock times without a zone; read them as UTC so day arithmetic is exact. */
export const startMs = (s: Pick<StoryStop, "start">) => Date.parse(`${s.start}Z`);
export const days = (w: Window) => Math.round((Date.parse(`${w.end}T00:00Z`) - Date.parse(`${w.start}T00:00Z`)) / DAY) + 1;
export const inWindow = (s: Pick<StoryStop, "start">, w: Window) => s.start.slice(0, 10) >= w.start && s.start.slice(0, 10) <= w.end;

const key = (x: string) => x.split(/\s+/).filter(Boolean).join(" ").toUpperCase();
const byStart = (a: StoryStop, b: StoryStop) => startMs(a) - startMs(b) || a.wo.localeCompare(b.wo);

/** Repeat stops in one window: same machine and fault code as an earlier stop at most 14 days before. */
export function repeatStops(stops: readonly StoryStop[]): number {
  const last = new Map<string, number>();
  let n = 0;
  for (const s of [...stops].sort(byStart)) {
    const k = `${key(s.machine)}|${key(s.code)}`;
    const t = startMs(s);
    const prev = last.get(k);
    if (prev !== undefined && t - prev <= REPEAT_DAYS * DAY) n += 1;
    last.set(k, t);
  }
  return n;
}

export function side(stops: readonly StoryStop[], w: Window): ImpactSide {
  const mine = stops.filter((s) => inWindow(s, w));
  if (!mine.length) throw new Error(`no stops between ${w.start} and ${w.end}`);
  const total = roundHalf(mine.reduce((n, s) => n + s.minutes, 0));
  const d = days(w);
  return {
    start: w.start, end: w.end, days: d, stops: mine.length, downtime_minutes: total,
    mttr_minutes: roundHalf(total / mine.length), repeat_stops: repeatStops(mine),
    downtime_minutes_per_month: roundHalf((total / d) * DAYS_PER_MONTH),
  };
}

export function computeImpact(stops: readonly StoryStop[], baseline: Window, pilot: Window, costPerHour: number): Impact {
  const b = side(stops, baseline);
  const p = side(stops, pilot);
  if (b.stops < MIN_STOPS || p.stops < MIN_STOPS) throw new Error("too few stops to compare");
  const bm = (b.downtime_minutes / b.days) * DAYS_PER_MONTH;
  const pm = (p.downtime_minutes / p.days) * DAYS_PER_MONTH;
  const bn = (b.stops / b.days) * DAYS_PER_MONTH;
  const pn = (p.stops / p.days) * DAYS_PER_MONTH;
  const mb = b.downtime_minutes / b.stops;
  const ma = p.downtime_minutes / p.stops;
  const recovered = roundHalf(bm - pm);
  return {
    method: METHOD_VERSION, baseline: b, pilot: p, recovered_minutes_per_month: recovered,
    from_faster_fixes: roundHalf(pn * (mb - ma)), from_fewer_stops: roundHalf((bn - pn) * mb),
    dollars_per_month: roundHalf((recovered * costPerHour) / 60, 0), cost_per_hour: costPerHour,
  };
}

export interface RunbookSide { stops: number; minutes: number; mttr_hours: number; repeat_pairs: number }

/** The 139 runbook's hand calculation for one window (what the day-25 pilot tracker shows). */
export function runbookSide(stops: readonly StoryStop[], w: Window): RunbookSide {
  const mine = stops.filter((s) => inWindow(s, w));
  const minutes = mine.reduce((n, s) => n + s.minutes, 0);
  const pairs = new Map<string, number>();
  for (const s of mine) pairs.set(`${s.machine}|${s.code}`, (pairs.get(`${s.machine}|${s.code}`) ?? 0) + 1);
  return {
    stops: mine.length, minutes, mttr_hours: roundHalf(minutes / mine.length / 60, 2),
    repeat_pairs: [...pairs.values()].filter((n) => n >= 2).length,
  };
}
