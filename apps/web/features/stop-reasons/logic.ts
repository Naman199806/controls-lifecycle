/**
 * Stop reasons at the machine (brief 211): the phone-side rules. Pure and unit-tested; the server decides everything
 * that is stored (suggestions, split and merge limits, coverage). Nothing here picks a reason: tiles are the plant's
 * most used reasons, a suggestion is only shown, and the operator taps.
 */
import { translator, type Translate } from "../../lib/i18n/index";
import type { QueuedReason, StopQueueItem, StopReasonChoice, StopReasonItemResult } from "./types";

export const REASON_QUEUE_KEY = "racklore.floor.stop-reasons.v1";
export const SEARCH_MAX = 12;
export const MERGE_MAX_STOPS = 5;
export const MERGE_MAX_GAP_MIN = 30;

export const stopKey = (s: { stop_id: string; segment: number }) => `${s.stop_id}:${s.segment}`;

export function parseQueue(raw: string | null | undefined): QueuedReason[] {
  try {
    const v = JSON.parse(raw ?? "[]");
    if (!Array.isArray(v)) return [];
    return v.filter((x): x is QueuedReason => !!x && typeof x.client_id === "string" && typeof x.stop_id === "string"
      && typeof x.reason_id === "string" && (x.segment === 0 || x.segment === 1) && typeof x.at === "string");
  } catch { return []; }
}

/** Append one reason; the same client_id twice (a double tap) is kept once. */
export function enqueue(q: QueuedReason[], x: QueuedReason): QueuedReason[] {
  return q.some((y) => y.client_id === x.client_id) ? q : [...q, x];
}

export const waiting = (q: QueuedReason[]) => q.filter((x) => x.status === "waiting");

/** The stops still to ask about: a stop whose reason is queued on this phone leaves the list at once. */
export function visibleStops(stops: StopQueueItem[], q: QueuedReason[]): StopQueueItem[] {
  const queued = new Set(q.map(stopKey));
  return stops.filter((s) => !queued.has(stopKey(s)));
}

/** What the server said about a batch: saved and duplicate are done; a refusal stays on the phone with its reason. */
export function applyResults(q: QueuedReason[], results: StopReasonItemResult[], t: Translate = translator("en")): QueuedReason[] {
  const by = new Map(results.map((r) => [r.client_id, r]));
  const out: QueuedReason[] = [];
  for (const x of q) {
    const r = by.get(x.client_id);
    if (!r) out.push(x);
    else if (r.status === "rejected") out.push({ ...x, status: "rejected", error: r.message ?? t("stops.refused") });
  }
  return out;
}

export function discard(q: QueuedReason[], clientId: string): QueuedReason[] {
  return q.filter((x) => x.client_id !== clientId);
}

export function waitingText(n: number, t: Translate = translator("en")): string {
  return n > 0 ? t("stops.waiting", { n }) : "";
}

/** Search the whole loss tree by words in the name or path; names that start with the words come first. */
export function searchReasons(all: StopReasonChoice[], query: string, max = SEARCH_MAX): StopReasonChoice[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const hits = all.flatMap((r) => {
    const label = r.label.toLowerCase();
    const path = r.path.toLowerCase();
    if (!words.every((w) => path.includes(w))) return [];
    return [{ r, rank: label.startsWith(words[0]) ? 0 : label.includes(words[0]) ? 1 : 2 }];
  });
  return hits.sort((a, b) => a.rank - b.rank || a.r.path.localeCompare(b.r.path)).slice(0, max).map((h) => h.r);
}

export function minutesLabel(m: number | null | undefined, t: Translate = translator("en")): string {
  if (m == null) return t("stops.still_running");
  const total = Math.max(0, Math.round(m));
  if (total < 60) return `${total} min`;
  return `${Math.floor(total / 60)} h ${String(total % 60).padStart(2, "0")} min`;
}

/** "4 min ago", "2 h ago", "yesterday". */
export function agoLabel(iso: string, now: Date, t: Translate = translator("en")): string {
  const min = Math.round((now.getTime() - Date.parse(iso)) / 60000);
  if (min < 1) return t("age.now");
  if (min < 60) return t("age.min", { n: min });
  if (min < 24 * 60) return t("age.hour", { n: Math.floor(min / 60) });
  return min < 48 * 60 ? t("stops.yesterday") : t("age.day", { n: Math.floor(min / 1440) });
}

/** A coverage number: null (no downtime to cover) is a dash, never 100 %. */
export function pctLabel(pct: number | null | undefined): string {
  return pct == null ? "—" : `${Number.isInteger(pct) ? pct : pct.toFixed(1)}%`;
}

export type CoverageTone = "good" | "warn" | "bad" | "none";
export const COVERAGE_GOOD = 80;
export const COVERAGE_WARN = 50;
export function coverageTone(pct: number | null | undefined): CoverageTone {
  if (pct == null) return "none";
  return pct >= COVERAGE_GOOD ? "good" : pct >= COVERAGE_WARN ? "warn" : "bad";
}

/** The middle of the stop, to the minute: where the split time picker starts. */
export function defaultSplitAt(startIso: string, endIso: string): string {
  const mid = (Date.parse(startIso) + Date.parse(endIso)) / 2;
  return new Date(Math.round(mid / 60000) * 60000).toISOString();
}

/** Time of day for a time picker (local), and back to an instant on the stop's own date. */
export function timeOfDay(iso: string): string {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
export function atTimeOnDayOf(iso: string, hhmm: string): string | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm.trim());
  if (!m) return null;
  const start = new Date(iso);
  const d = new Date(iso);
  d.setHours(Number(m[1]), Number(m[2]), 0, 0);
  // A stop that runs past midnight: a time earlier than the start means the next day.
  if (d.getTime() <= start.getTime() - 60_000) d.setDate(d.getDate() + 1);
  return d.toISOString();
}

/**
 * Short stops of the same machine near this one that could share its cause: the choices offered on "Same cause".
 * The server checks the same rules again (short, one machine, no reason yet, not more than 30 minutes apart).
 */
export function mergeChoices(stops: StopQueueItem[], anchor: StopQueueItem, thresholdMin: number): StopQueueItem[] {
  const short = (s: StopQueueItem) => s.minutes != null && s.minutes <= thresholdMin && !s.running && s.segment === 0 && !s.split;
  if (!short(anchor)) return [];
  const same = stops.filter((s) => s.machine_id === anchor.machine_id && short(s)).sort((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at));
  // grow a chain of stops no more than MERGE_MAX_GAP_MIN apart, around the anchor
  const i = same.findIndex((s) => s.stop_id === anchor.stop_id);
  if (i < 0) return [];
  const gap = (a: StopQueueItem, b: StopQueueItem) => (Date.parse(b.started_at) - Date.parse(a.ended_at ?? a.started_at)) / 60000;
  let lo = i;
  let hi = i;
  while (lo > 0 && gap(same[lo - 1], same[lo]) <= MERGE_MAX_GAP_MIN && gap(same[lo - 1], same[lo]) >= 0) lo--;
  while (hi < same.length - 1 && gap(same[hi], same[hi + 1]) <= MERGE_MAX_GAP_MIN && gap(same[hi], same[hi + 1]) >= 0) hi++;
  const chain = same.slice(lo, hi + 1).filter((s) => s.stop_id !== anchor.stop_id);
  return chain.slice(0, MERGE_MAX_STOPS - 1);
}

export function newClientId(): string {
  const c = typeof crypto !== "undefined" ? crypto : null;
  return c?.randomUUID ? c.randomUUID() : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}
