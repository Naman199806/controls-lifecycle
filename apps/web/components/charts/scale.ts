/** Pure chart maths: scales, nice ticks and plant-time ticks. No React, no DOM. */

export interface Domain { min: number; max: number }

/** 1, 2, 2.5, 5 times a power of ten, so ticks land on numbers people say. */
export function niceStep(range: number, count: number): number {
  if (!(range > 0)) return 1;
  const raw = range / Math.max(1, count);
  const pow = 10 ** Math.floor(Math.log10(raw));
  const n = raw / pow;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * pow;
}

export function niceTicks(min: number, max: number, count = 4): number[] {
  const step = niceStep(max - min, count);
  const first = Math.floor(min / step) * step;
  const out: number[] = [];
  for (let i = 0; ; i++) {
    const v = Math.round((first + i * step) * 1e9) / 1e9;
    out.push(v);
    if (v >= max - step * 1e-9) break;
  }
  return out;
}

export interface ValueDomainOptions {
  /** Bars always start at zero. Lines start at zero too unless `zoom` is set (never for a percentage or a count). */
  kind: "bars" | "line";
  zoom?: boolean;
  /** A goal and other reference values must stay inside the axis. */
  include?: (number | null | undefined)[];
  /** A fixed ceiling (100 for a percentage). */
  cap?: number;
}

/** The value axis. Bars: [0, nice max]. Line: the same unless zoomed. Never inverted, never empty. */
export function valueDomain(values: (number | null | undefined)[], o: ValueDomainOptions): Domain {
  const all = [...values, ...(o.include ?? [])].filter((v): v is number => v != null && Number.isFinite(v));
  const hi = all.length ? Math.max(...all) : 1;
  const lo = all.length ? Math.min(...all) : 0;
  const zero = o.kind === "bars" || !o.zoom;
  const min = zero ? Math.min(0, lo) : lo - (hi - lo) * 0.1;
  const top = o.cap != null ? o.cap : hi;
  const ticks = niceTicks(min, top <= min ? min + 1 : top);
  const max = o.cap != null ? o.cap : ticks[ticks.length - 1];
  return { min: o.kind === "bars" ? Math.min(0, min) : min, max: max <= min ? min + 1 : max };
}

/** A linear map from a domain to a pixel range (the pixel range may run downwards for a y axis). */
export function linear(d: Domain, r0: number, r1: number): (v: number) => number {
  const span = d.max - d.min || 1;
  return (v) => r0 + ((v - d.min) / span) * (r1 - r0);
}

/** `HH:MM` strings of an instant in a time zone (plant time, not the browser's). */
export function plantClock(ms: number, tz: string): { date: string; hhmm: string; minutes: number } {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
    .formatToParts(new Date(ms)).reduce<Record<string, string>>((a, p) => { a[p.type] = p.value; return a; }, {});
  const hhmm = `${parts.hour}:${parts.minute}`;
  return { date: `${parts.year}-${parts.month}-${parts.day}`, hhmm, minutes: Number(parts.hour) * 60 + Number(parts.minute) };
}

export interface TimeTick { t: number; label: string; major: boolean }

/** Ticks for a time axis that runs left to right in PLANT time. Up to two days: one tick per shift start
 *  (`shiftStarts` like ["06:00","14:00","22:00"]; without shifts, every 6 hours). Longer: one per day or week. */
export function timeTicks(start: number, end: number, o: { tz: string; shiftStarts?: string[] }): TimeTick[] {
  if (!(end > start)) return [];
  const MIN = 60_000;
  const span = end - start;
  const out: TimeTick[] = [];
  if (span <= 2 * 86_400_000 + MIN) {
    const starts = (o.shiftStarts?.length ? o.shiftStarts : ["00:00", "06:00", "12:00", "18:00"]).map((s) => Number(s.slice(0, 2)) * 60 + Number(s.slice(3, 5)));
    for (let t = Math.ceil(start / MIN) * MIN; t <= end; t += MIN) {
      const c = plantClock(t, o.tz);
      if (starts.includes(c.minutes)) out.push({ t, label: c.hhmm, major: c.minutes === starts[0] });
    }
    return out;
  }
  const days = Math.round(span / 86_400_000);
  const every = days <= 14 ? 1 : days <= 31 ? 7 : 14;
  let seen = 0;
  let lastDate = "";
  for (let t = Math.ceil(start / MIN) * MIN; t <= end; t += 3_600_000) {
    const c = plantClock(t, o.tz);
    if (c.date === lastDate) continue;
    lastDate = c.date;
    if (seen++ % every === 0) {
      const d = new Date(`${c.date}T00:00:00Z`);
      out.push({ t, label: d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" }), major: d.getUTCDay() === 1 });
    }
  }
  return out;
}

/** Evenly thin category labels so they never overlap: keep every n-th, always the last. */
export function thinLabels(count: number, maxLabels: number): boolean[] {
  const step = Math.max(1, Math.ceil(count / Math.max(1, maxLabels)));
  return Array.from({ length: count }, (_, i) => (count - 1 - i) % step === 0);
}
