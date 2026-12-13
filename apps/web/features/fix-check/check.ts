/**
 * Did the fix work? (brief 185) For one fault on one machine: the stops in the N days before the fix was marked
 * done against the same N days after it, from the stop log. A fixed counting rule, nothing inferred: it reports
 * counts and never names a cause. Pure: unit-tested. Days are UTC calendar days; the "done" day starts the after window.
 */
const DAY = 86_400_000;
export const WINDOW_DAYS = 14;

/** One stop from the log (a failure work order or a logged incident). `faults` = every label it is known by (code, text). */
export interface StopEvent { at: string; minutes: number; faults: string[] }

export interface Counts { stops: number; minutes: number; mttr: number | null }
export type FixState = "working" | "too_early" | "not_working" | "no_baseline";

export interface FixResult {
  state: FixState;
  days: number;
  /** Whole days since the fix was done, capped at `days`. */
  elapsed: number;
  before: Counts;
  after: Counts;
  /** Minutes not lost so far: the before rate over the elapsed days, less what was actually lost. Never below 0. */
  minutesSaved: number;
  text: string;
}

const utcDay = (t: number) => { const d = new Date(t); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()); };
const norm = (s: string) => s.trim().toLowerCase();

export function matchesFault(e: StopEvent, fault: string): boolean {
  const f = norm(fault);
  return f !== "" && e.faults.some((x) => norm(x) === f);
}

function count(events: StopEvent[]): Counts {
  const minutes = Math.round(events.reduce((n, e) => n + Math.max(0, e.minutes), 0));
  return { stops: events.length, minutes, mttr: events.length ? Math.round(minutes / events.length) : null };
}

export function checkFix(o: { fault: string; doneAt: string; now: string | Date; events: StopEvent[]; days?: number }): FixResult {
  const days = o.days ?? WINDOW_DAYS;
  const done = utcDay(Date.parse(o.doneAt));
  const today = utcDay(new Date(o.now).getTime());
  const elapsed = Math.max(0, Math.min(days, Math.round((today - done) / DAY)));
  const mine = o.events.map((e) => ({ e, t: Date.parse(e.at) })).filter((x) => !Number.isNaN(x.t) && matchesFault(x.e, o.fault));
  const before = count(mine.filter((x) => utcDay(x.t) >= done - days * DAY && utcDay(x.t) < done).map((x) => x.e));
  // Only the days that have really passed count; a stop dated in the future is a bad row, not a repeat.
  const after = count(mine.filter((x) => utcDay(x.t) >= done && utcDay(x.t) <= Math.min(today, done + (days - 1) * DAY)).map((x) => x.e));
  const saved = Math.max(0, Math.round((before.minutes / days) * elapsed - after.minutes));
  const repeats = (n: number) => `${n} ${n === 1 ? "repeat" : "repeats"}`;
  let state: FixState;
  let text: string;
  if (before.stops === 0) {
    state = "no_baseline";
    text = `Nothing to compare: no stops of this fault in the ${days} days before the fix.`;
  } else if (elapsed < days) {
    state = "too_early";
    text = `Too early: ${elapsed} of ${days} days. ${repeats(after.stops)} so far (was ${before.stops} in ${days} days).`;
  } else if (after.stops * 2 <= before.stops) {
    state = "working";
    text = `Working: ${repeats(after.stops)} in ${days} days (was ${before.stops}).`;
  } else {
    state = "not_working";
    text = `Not working: ${repeats(after.stops)} in ${days} days (was ${before.stops}).`;
  }
  return { state, days, elapsed, before, after, minutesSaved: saved, text };
}
