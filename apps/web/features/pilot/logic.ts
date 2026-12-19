/** Pilot scorecard and sign-off (brief 278): the web mirror of `rules.pilot_scorecard`, for the offline demo.
 *  The API's numbers come from the Python rule; `scorecard-vectors.json` (written by `python -m rules.pilot_scorecard`)
 *  pins this mirror to it field for field. Fixed rules, no network, no AI. */
import { MAX_LOAD_CHANGE_PCT, MIN_STOPS } from "../impact/logic";
import type {
  AuditEntry, Confidence, Decision, LineIn, LineScorecard, Scorecard, ScorecardIn, ScorecardStatus, SignOff, StopIn, WeekFlag, WeekRow,
} from "./types";

export const RULE_VERSION = "pilot-scorecard-1";
export const MIN_BASELINE_DAYS = 28;
export const MIN_CLEAN_WEEKS = 2;
export const GOOD_CLEAN_WEEKS = 6;
export const GENESIS = "0".repeat(64);
export const SCORECARD_SOURCE =
  `Racklore pilot scorecard rule ${RULE_VERSION}: baseline of at least ${MIN_BASELINE_DAYS} days locked before go-live; ` +
  `weekly minutes recovered = baseline weekly stop minutes - the week's stop minutes (docs/impact-method.md); weeks where ` +
  `volume moved more than ${MAX_LOAD_CHANGE_PCT}% or the line was down for other reasons are flagged and left out of the ` +
  `headline; at least ${MIN_STOPS} baseline stops and ${MIN_CLEAN_WEEKS} clean weeks to compare.`;

const DAY = 86_400_000;
const ms = (iso: string) => Date.parse(iso);
const dayMs = (iso: string) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`);
const iso = (t: number) => new Date(t).toISOString().slice(0, 10);
const addDays = (d: string, n: number) => iso(dayMs(d) + n * DAY);
/** Round half away from zero to 1 decimal, as `rules.impact.round_half`. */
export const r1 = (x: number) => (x < 0 ? -1 : 1) * Math.round(Math.abs(x) * 10 + 1e-9) / 10;
const n1 = (x: number) => r1(x).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

function minutes(s: StopIn): number | null {
  if (!s.end) return null;
  const m = (ms(s.end) - ms(s.start)) / 60_000;
  return m < 0 ? null : m;
}

export function weekWindow(goLive: string, week: number): [string, string] {
  const start = addDays(goLive, 7 * (week - 1));
  return [start, addDays(start, 6)];
}
export function completeWeeks(goLive: string, asOf: string): number {
  const d = (dayMs(asOf) - dayMs(goLive)) / DAY;
  return d < 0 ? 0 : Math.floor((d + 1) / 7);
}

export function checkLock(lock: { start: string; end: string; locked_at: string }, goLive: string): { status: ScorecardStatus; message: string } | null {
  if (lock.end >= goLive) return { status: "baseline_not_locked", message: "The baseline must end before go-live; this one reaches into the pilot." };
  if (lock.locked_at.slice(0, 10) >= goLive) {
    return { status: "baseline_not_locked", message: `The baseline was locked on ${lock.locked_at.slice(0, 10)}, not before go-live on ${goLive}. Only a baseline fixed before the pilot starts counts.` };
  }
  const days = (dayMs(lock.end) - dayMs(lock.start)) / DAY + 1;
  if (days < MIN_BASELINE_DAYS) return { status: "baseline_too_short", message: `The baseline is ${days} days; at least ${MIN_BASELINE_DAYS} are needed.` };
  return null;
}

function flagsFor(line: LineIn, ws: string, we: string, baseDaily: number | null, missingEnd: number): WeekFlag[] {
  const out: WeekFlag[] = [];
  const vols = Object.entries(line.volume_by_day ?? {}).filter(([d]) => d >= ws && d <= we).map(([, v]) => v);
  if (baseDaily && vols.length) {
    const change = ((vols.reduce((a, b) => a + b, 0) / 7 - baseDaily) / baseDaily) * 100;
    if (Math.abs(change) > MAX_LOAD_CHANGE_PCT) {
      out.push({ key: "volume", message: `Production volume per day was ${change >= 0 ? "+" : "-"}${Math.round(Math.abs(change))}% against the baseline (limit ${MAX_LOAD_CHANGE_PCT}%).` });
    }
  }
  const down = new Map<string, string>();
  for (const [d, reason] of line.other_down ?? []) if (d >= ws && d <= we) down.set(d, reason);
  if (down.size) {
    const reasons = [...new Set(down.values())].sort().join(", ");
    out.push({ key: "other_down", message: `Line down ${plural(down.size, "day")} for other reasons (${reasons}).` });
  }
  if (missingEnd) out.push({ key: "missing_end", message: `${plural(missingEnd, "stop")} had no end time and ${missingEnd === 1 ? "was" : "were"} left out.` });
  return out;
}

export function confidence(status: ScorecardStatus, baselineStops: number, clean: number, cleanStops: number, flagged: number): { level: Confidence; words: string } {
  if (status !== "ok") return { level: "none", words: "Not enough to compare yet, so there is no number to lean on." };
  const total = clean + flagged;
  if (clean >= GOOD_CLEAN_WEEKS && cleanStops >= MIN_STOPS && baselineStops >= 2 * MIN_STOPS && flagged * 4 <= total) {
    return { level: "good", words: `Good: ${clean} clean weeks and ${baselineStops} baseline stops. Still one plant and one baseline, so confirm it matches what you saw on the floor.` };
  }
  if (clean >= 4 && cleanStops >= MIN_STOPS && baselineStops >= MIN_STOPS) {
    return { level: "moderate", words: `Moderate: ${clean} clean weeks and ${cleanStops} pilot stops in them. Weekly numbers swing; look at the trend, not one week.` };
  }
  return { level: "low", words: `Low: only ${plural(clean, "clean week")} and ${plural(cleanStops, "pilot stop")} in them. Treat this as a first read, not a result.` };
}

/** FNV-1a over the canonical text, doubled to 16 hex chars. Offline stand-in for the rule's SHA-256 digest; it only has
 *  to notice that the numbers a person saw are not the numbers now. The server's digest is authoritative. */
export function digestOf(payload: unknown): string {
  const text = JSON.stringify(payload);
  let h1 = 0x811c9dc5, h2 = 0x01000193;
  for (let i = 0; i < text.length; i++) {
    h1 = Math.imul(h1 ^ text.charCodeAt(i), 0x01000193) >>> 0;
    h2 = Math.imul(h2 + text.charCodeAt(i), 0x85ebca6b) >>> 0;
  }
  return h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0");
}

export function scoreLine(line: LineIn, lock: { start: string; end: string; locked_at: string }, goLive: string, asOf: string): LineScorecard {
  const bad = checkLock(lock, goLive);
  const inBase = (line.stops ?? []).filter((s) => dayMs(s.start) >= dayMs(lock.start) && dayMs(s.start) <= dayMs(lock.end));
  const base = inBase.filter((s) => minutes(s) !== null);
  const baseMin = r1(base.reduce((a, s) => a + (minutes(s) ?? 0), 0));
  const early = (status: ScorecardStatus, message: string): LineScorecard => {
    const c = confidence(status, base.length, 0, 0, 0);
    return { line_id: line.line_id, name: line.name, status, message, baseline_stops: base.length, baseline_minutes: baseMin,
      baseline_weekly_minutes: null, weeks: [], clean_weeks: 0, flagged_weeks: 0, recovered_minutes: null, recovered_minutes_all_weeks: null,
      confidence: c.level, confidence_words: c.words, explanation: [message], digest: digestOf({ v: RULE_VERSION, l: line.line_id, status, lock: [lock.start, lock.end] }),
      rule_version: RULE_VERSION, source: SCORECARD_SOURCE };
  };
  if (bad) return early(bad.status, bad.message);
  if (base.length < MIN_STOPS) return early("too_few_baseline_stops", `Only ${base.length} baseline stops; at least ${MIN_STOPS} are needed to compare.`);
  const baseDays = (dayMs(lock.end) - dayMs(lock.start)) / DAY + 1;
  const weekly = (base.reduce((a, s) => a + (minutes(s) ?? 0), 0) / baseDays) * 7;
  const baseDaily = line.baseline_volume ? line.baseline_volume / baseDays : null;

  const rows: WeekRow[] = [];
  for (let n = 1; n <= completeWeeks(goLive, asOf); n++) {
    const [ws, we] = weekWindow(goLive, n);
    const mine = (line.stops ?? []).filter((s) => s.start.slice(0, 10) >= ws && s.start.slice(0, 10) <= we);
    const counted = mine.filter((s) => minutes(s) !== null);
    const mins = counted.reduce((a, s) => a + (minutes(s) ?? 0), 0);
    const flags = flagsFor(line, ws, we, baseDaily, mine.length - counted.length);
    rows.push({ week: n, start: ws, end: we, stops: counted.length, minutes: r1(mins), recovered_minutes: r1(weekly - mins), flags, clean: flags.length === 0 });
  }
  const clean = rows.filter((r) => r.clean);
  const flagged = rows.length - clean.length;
  let status: ScorecardStatus = "ok";
  let message = "";
  if (!rows.length) { status = "no_complete_week"; message = "The first pilot week is not finished yet."; }
  else if (clean.length < MIN_CLEAN_WEEKS) {
    status = "too_few_clean_weeks";
    message = `${plural(clean.length, "clean week")} so far; at least ${MIN_CLEAN_WEEKS} are needed. Flagged weeks are listed, not counted.`;
  }
  const recovered = status === "ok" ? r1(clean.reduce((a, r) => a + r.recovered_minutes, 0)) : null;
  const allWeeks = rows.length ? r1(rows.reduce((a, r) => a + r.recovered_minutes, 0)) : null;
  const cleanStops = clean.reduce((a, r) => a + r.stops, 0);
  const conf = confidence(status, base.length, clean.length, cleanStops, flagged);
  if (status === "ok") message = `${n1(Math.abs(recovered ?? 0))} minutes ${(recovered ?? 0) >= 0 ? "recovered" : "lost (downtime went up)"} over ${clean.length} clean weeks.`;
  const explanation = [
    `Baseline ${lock.start} to ${lock.end}: ${base.length} stops, ${n1(baseMin)} min over ${baseDays} days = ${n1(r1(weekly))} min per week.`,
    ...rows.map((r) => `Week ${r.week} (${r.start} to ${r.end}): ${n1(r1(weekly))} - ${n1(r.minutes)} = ${n1(r.recovered_minutes)} min${r.clean ? "" : " (flagged, not counted)"}`),
  ];
  if (status === "ok") explanation.push(`Headline: sum of clean weeks = ${n1(recovered ?? 0)} min.`);
  return { line_id: line.line_id, name: line.name, status, message, baseline_stops: base.length, baseline_minutes: baseMin,
    baseline_weekly_minutes: r1(weekly), weeks: rows, clean_weeks: clean.length, flagged_weeks: flagged, recovered_minutes: recovered,
    recovered_minutes_all_weeks: allWeeks, confidence: conf.level, confidence_words: conf.words, explanation,
    digest: digestOf({ v: RULE_VERSION, l: line.line_id, lock: [lock.start, lock.end, lock.locked_at], weekly: r1(weekly), weeks: rows.map((r) => [r.week, r.minutes, r.clean]), recovered }),
    rule_version: RULE_VERSION, source: SCORECARD_SOURCE };
}

export function computeScorecard(c: ScorecardIn): Scorecard {
  const lock = { start: c.baseline[0], end: c.baseline[1], locked_at: c.locked_at };
  return { go_live: c.go_live, as_of: c.as_of, baseline_start: c.baseline[0], baseline_end: c.baseline[1], locked_at: c.locked_at,
    locked_by: c.locked_by ?? "Synthetic", lines: c.lines.map((l) => scoreLine(l, lock, c.go_live, c.as_of)), rule_version: RULE_VERSION, source: SCORECARD_SOURCE };
}

// ---- sign-off ----------------------------------------------------------------------------------------

export class SignOffError extends Error {
  constructor(public code: string, message: string) { super(message); }
}
export const emptySignOff = (): SignOff => ({ states: {}, snapshots: {}, audit: [] });

function entryHash(prev: string, fields: Record<string, unknown>): string {
  return digestOf({ prev, ...fields });
}

/** Apply one decision; returns a new state or throws `SignOffError` with the same codes as the Python rule. */
export function record(state: SignOff, card: LineScorecard, action: Decision, o: { by: string; role: string; at: string; comment?: string; seenDigest?: string }): SignOff {
  const by = o.by.trim(), role = o.role.trim(), comment = (o.comment ?? "").trim();
  if (!by || !role) throw new SignOffError("SIGNOFF_WHO", "Say who you are and your role.");
  if ((state.states[card.line_id] ?? "pending") === "approved") throw new SignOffError("SIGNOFF_LOCKED", "This line is approved and locked; its numbers cannot change.");
  if (action === "comment" && !comment) throw new SignOffError("SIGNOFF_COMMENT", "A comment cannot be empty.");
  if (action === "dispute" && !comment) throw new SignOffError("SIGNOFF_DISPUTE_NEEDS_COMMENT", "Say what is wrong with the numbers when you dispute them.");
  if (action === "approve") {
    if (card.status !== "ok" || card.recovered_minutes === null) throw new SignOffError("SIGNOFF_NOT_READY", `There is nothing to approve yet: ${card.message}`);
    if (o.seenDigest !== card.digest) throw new SignOffError("SIGNOFF_STALE", "The numbers changed since you opened them. Review them again.");
  }
  const prev = state.audit.length ? state.audit[state.audit.length - 1].hash : GENESIS;
  const fields = { seq: state.audit.length + 1, line_id: card.line_id, action, by, role, at: o.at, comment, digest: card.digest };
  const entry: AuditEntry = { ...fields, prev_hash: prev, hash: entryHash(prev, fields) };
  const states = { ...state.states }, snapshots = { ...state.snapshots };
  if (action === "approve") {
    states[card.line_id] = "approved";
    snapshots[card.line_id] = { line_id: card.line_id, name: card.name, digest: card.digest, recovered_minutes: card.recovered_minutes ?? 0,
      clean_weeks: card.clean_weeks, flagged_weeks: card.flagged_weeks, baseline_weekly_minutes: card.baseline_weekly_minutes ?? 0,
      first_week_start: card.weeks[0].start, last_week_end: card.weeks[card.weeks.length - 1].end, confidence: card.confidence,
      confidence_words: card.confidence_words, approved_by: by, approved_role: role, approved_at: o.at };
  } else if (action === "dispute") states[card.line_id] = "disputed";
  else states[card.line_id] ??= "pending";
  return { states, snapshots, audit: [...state.audit, entry] };
}

export function verifyAudit(audit: AuditEntry[]): boolean {
  let prev = GENESIS;
  for (let i = 0; i < audit.length; i++) {
    const e = audit[i];
    const fields = { seq: i + 1, line_id: e.line_id, action: e.action, by: e.by, role: e.role, at: e.at, comment: e.comment, digest: e.digest };
    if (e.seq !== i + 1 || e.prev_hash !== prev || e.hash !== entryHash(prev, fields)) return false;
    prev = e.hash;
  }
  return true;
}

export function approvedSnapshots(s: SignOff) {
  return Object.keys(s.snapshots).sort().filter((k) => s.states[k] === "approved").map((k) => s.snapshots[k]);
}

export const CONFIDENCE_LABEL: Record<Confidence, string> = { none: "Not enough to compare", low: "Low confidence", moderate: "Moderate confidence", good: "Good confidence" };
