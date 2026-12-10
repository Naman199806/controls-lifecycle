/** Pure helpers for the review screen. The rules themselves run on the server (rules.stops_from_work_orders);
 *  only the method note is mirrored here so the offline demo prints the same sentence. */
import type { DerivedStopsConfirmed, DerivedStopsFound, DerivedStopsOptions, DerivedStopsStop, DurationMethod } from "./types";

export const LABEL = "Stops found in work orders";
export const CAP_MINUTES = 480;
export const MAX_BYTES = 5 * 1024 * 1024;
export const TRUST_ORDER: DurationMethod[] = ["downtime_field", "started_completed", "opened_completed_capped", "no_end"];

export const METHOD_SHORT: Record<DurationMethod, string> = {
  downtime_field: "Downtime field",
  started_completed: "Started to completed",
  opened_completed_capped: "Opened to completed",
  no_end: "No end time",
};

export function methodLabels(cap = CAP_MINUTES): Record<DurationMethod, string> {
  return {
    downtime_field: "downtime field on the work order",
    started_completed: "work started to work completed",
    opened_completed_capped: `opened to completed, capped at ${Math.floor(cap / 60)} hours`,
    no_end: "no end time (left out of the impact numbers)",
  };
}

/** Same sentence as rules.stops_from_work_orders.method_note. */
export function methodNote(stops: DerivedStopsStop[], cap = CAP_MINUTES): string {
  if (stops.length === 0) return `${LABEL}: none confirmed.`;
  const labels = methodLabels(cap);
  const counts = methodCounts(stops);
  const parts = TRUST_ORDER.filter((m) => counts[m] && m !== "no_end").map((m) => `${counts[m]} timed by ${labels[m]}`);
  if (counts.no_end) parts.push(`${counts.no_end} with no end time, left out of the impact numbers`);
  const capped = stops.filter((s) => s.capped).length;
  const tail = capped ? `; ${capped} capped at ${Math.floor(cap / 60)} hours` : "";
  return `${LABEL} (${stops.length} ${stops.length === 1 ? "stop" : "stops"}, not a stop log): ${parts.join(", ")}${tail}.`;
}

export function methodCounts(stops: DerivedStopsStop[]): Record<DurationMethod, number> {
  const out: Record<DurationMethod, number> = { downtime_field: 0, started_completed: 0, opened_completed_capped: 0, no_end: 0 };
  for (const s of stops) out[s.duration_method] += 1;
  return out;
}

/** Less trusted methods get a warmer badge; "no end" is the one that is left out of the numbers. */
export function methodTone(m: DurationMethod): "neutral" | "info" | "accent" | "danger" {
  return m === "downtime_field" ? "info" : m === "started_completed" ? "neutral" : m === "opened_completed_capped" ? "accent" : "danger";
}

/** Line assets typed one per line or comma separated; blanks and duplicates dropped. */
export function parseAssets(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(/[\n,;]/)) {
    const a = raw.trim();
    const k = a.toLowerCase();
    if (a && !seen.has(k)) { seen.add(k); out.push(a); }
  }
  return out;
}

export function fileProblem(f: { name: string; size: number }): string | null {
  if (!/\.(csv|txt)$/i.test(f.name)) return "Choose a .csv export of work orders.";
  if (f.size === 0) return "That file is empty.";
  if (f.size > MAX_BYTES) return "That file is over 5 MB. Export one line, a few months at a time.";
  return null;
}

export function optionFields(o: DerivedStopsOptions): Record<string, string> {
  const out: Record<string, string> = { cap_minutes: String(o.capMinutes) };
  if (o.lineAssets.length) out.line_assets = JSON.stringify(o.lineAssets);
  return out;
}

export function totalMinutes(stops: DerivedStopsStop[]): number {
  return Math.round(stops.reduce((n, s) => n + (s.minutes ?? 0), 0) * 10) / 10;
}

/** "Mon 2 Nov, 02:20" in UTC: the times are the CMMS export's, normalised to UTC by the importer. */
export function formatStart(iso: string): string {
  const d = new Date(iso);
  const day = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${day}, ${time}`;
}

export function formatMinutes(m: number | null): string {
  if (m === null) return "No end";
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  const rest = Math.round(m - h * 60);
  return rest ? `${h} h ${rest} min` : `${h} h`;
}

/** The offline demo's confirm: the same filter the server applies to its own re-run of the rules. */
export function confirmLocally(found: DerivedStopsFound, excluded: Set<string>, reviewedBy: string, now = new Date()): DerivedStopsConfirmed {
  const included = found.stops.filter((s) => !excluded.has(s.ref));
  const known = new Set(found.stops.map((s) => s.ref));
  return {
    label: found.label, not_a_stop_log: found.not_a_stop_log, method_version: found.method_version,
    method_note: methodNote(included, found.cap_minutes), reviewed_by: reviewedBy.trim(), reviewed_at: now.toISOString(),
    file_sha256: found.file_sha256, included,
    excluded_refs: found.stops.filter((s) => excluded.has(s.ref)).map((s) => s.ref),
    unknown_refs: [...excluded].filter((r) => !known.has(r)).sort(),
    impact_stops: included.map(({ ref, machine, start, end, fault_code }) => ({ ref, machine, start, end, fault_code })),
    stored: false,
    storage_note: "Not stored yet: the confirmed list is returned for the pilot report. Storing it as stops needs a database change that is planned.",
  };
}
