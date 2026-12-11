/** Expected back-up time (brief 152): formatting only. The number itself comes from the API's fixed rule
 *  (rules.back_up_time); nothing here computes or changes it. */
import type { BackUpTimeEstimate, BackUpTimeQuery, BackUpTimeSource, BackUpTimeStop } from "./types";

/** Half up, like the Python rule, so 32.5 reads 33 everywhere. */
const whole = (m: number) => Math.floor(m + 0.5);

/** Same words as rules.back_up_time.format_minutes: "40 min", "1 h", "2 h 10 min". */
export function formatMinutes(minutes: number): string {
  const m = whole(minutes);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), rest = m % 60;
  return rest === 0 ? `${h} h` : `${h} h ${rest} min`;
}

/** Same words as rules.back_up_time.format_range: "25 to 55 min", "50 min to 1 h 20 min". */
export function formatRange(low: number, high: number): string {
  if (whole(high) < 60) return `${whole(low)} to ${whole(high)} min`;
  return `${formatMinutes(low)} to ${formatMinutes(high)}`;
}

/** The short form for a header or a phone line: "About 40 min" or "Not enough history yet". */
export function headline(e: BackUpTimeEstimate): string {
  return e.median_minutes === null ? "Not enough history yet" : `About ${formatMinutes(e.median_minutes)}`;
}

/** The one line for the phone digest: the sentence, plus which history when it is a fallback. */
export function digestLine(e: BackUpTimeEstimate): string {
  if (e.median_minutes === null) return `Back-up time: ${e.sentence}`;
  const basis = e.basis === "machine_fault" ? "" : ` ${e.basis_label}.`;
  return `Back-up time: ${e.sentence}${basis}`;
}

/** "8 in 10 stops like this were running again within 1 h 45 min": the calibrated upper bound, in words (brief 167). */
export function upperSentence(e: BackUpTimeEstimate): string | null {
  if (e.upper_minutes === null) return null;
  return `${Math.round(e.coverage_target * 10)} in 10 stops like this were running again within ${formatMinutes(e.upper_minutes)}`;
}

export function hasNumber(e: BackUpTimeEstimate): boolean {
  return e.median_minutes !== null && e.upper_minutes !== null;
}

export function formatStopDate(iso: string, locale = "en-US"): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(locale, { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

export function sourceShort(s: BackUpTimeSource): string {
  return s === "stop_log" ? "Stop log" : "Work order";
}

/** "Filler · F004 · Stop log", or for a work order how its minutes were measured. */
export function stopMeta(s: BackUpTimeStop): string {
  const where = s.source === "stop_log" ? sourceShort(s.source) : `${sourceShort(s.source)}, timed by ${s.timing}`;
  return [s.machine, s.fault_code, where].filter(Boolean).join(" · ");
}

export function fixText(s: BackUpTimeStop): string {
  return s.fixed_by?.trim() || "Not recorded";
}

/** Range bar geometry for the list: where a stop's minutes sit between 0 and the longest stop shown. */
export function barPercent(minutes: number, stops: BackUpTimeStop[]): number {
  const max = Math.max(0, ...stops.map((s) => s.minutes));
  return max <= 0 ? 0 : Math.round((minutes / max) * 100);
}

/** Offline demo: a fault code of E77 (or an incident id ending in "none") shows "Not enough history yet"; J12 (or
 *  "fallback") shows the labelled fallback; anything else shows a full estimate. */
export function sampleKey(q: BackUpTimeQuery): "estimate" | "fallback" | "none" {
  if ("incidentId" in q) return q.incidentId.endsWith("none") ? "none" : q.incidentId.endsWith("fallback") ? "fallback" : "estimate";
  const code = (q.faultCode ?? "").trim().toUpperCase();
  return code === "E77" ? "none" : code === "J12" ? "fallback" : "estimate";
}
