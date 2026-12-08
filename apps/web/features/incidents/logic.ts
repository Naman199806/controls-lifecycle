/** Pure helpers for the incident timeline: one-tap event building, durations, citations, close-out checks
 *  and the "open fast" links other pages use. No React, no fetch: unit-tested in logic.test.ts. */
import type {
  ActionItem, EventKind, EventResult, Incident, IncidentEvent, IncidentStatus, IncidentView, NewEvent, PrefillSource,
} from "./types";

export const POLL_MS = 10_000;
export const BACKDATE_GRACE_MS = 2 * 60_000;

export type Tone = "neutral" | "accent" | "success" | "danger" | "info";

export const STATUS_STYLE: Record<IncidentStatus, { label: string; tone: Tone }> = {
  open: { label: "Open", tone: "danger" },
  monitoring: { label: "Monitoring", tone: "accent" },
  resolved: { label: "Resolved", tone: "success" },
  closed: { label: "Closed", tone: "neutral" },
};

export const RESULT_STYLE: Record<EventResult, { label: string; tone: Tone; glyph: string }> = {
  worked: { label: "Worked", tone: "success", glyph: "✓" },
  did_not_work: { label: "Didn't work", tone: "danger", glyph: "✕" },
  partial: { label: "Partly", tone: "accent", glyph: "~" },
};

export const SEVERITIES: Array<{ value: number; label: string; hint: string }> = [
  { value: 1, label: "1 · Line down", hint: "The whole line is stopped" },
  { value: 2, label: "2 · Machine down", hint: "One machine is stopped" },
  { value: 3, label: "3 · Degraded", hint: "Running slow, scrap or manual help" },
  { value: 4, label: "4 · Minor", hint: "No production impact yet" },
];

/** What a one-tap button needs before it can be logged. */
export type QuickInput = "text" | "text_optional" | "part" | "measurement" | "photo" | "handover";

export interface QuickAction {
  key: string;
  label: string;
  kind: Exclude<EventKind, "status_change" | "ai_suggestion">;
  result?: EventResult;
  input: QuickInput;
  placeholder: string;
}

/** The one-tap buttons, in the order a gloved hand reaches for them. */
export const QUICK_ACTIONS: QuickAction[] = [
  { key: "checked", label: "Checked", kind: "check", input: "text", placeholder: "What did you check? e.g. infeed photo eye" },
  { key: "tried", label: "Tried", kind: "action", input: "text", placeholder: "What did you try? e.g. reset the clutch" },
  { key: "worked", label: "Worked", kind: "action", result: "worked", input: "text", placeholder: "What worked?" },
  { key: "didnt", label: "Didn't work", kind: "action", result: "did_not_work", input: "text", placeholder: "What did not work?" },
  { key: "part", label: "Part used", kind: "part_used", input: "part", placeholder: "Catalog number, e.g. 1756-IF16" },
  { key: "measure", label: "Measurement", kind: "measurement", input: "measurement", placeholder: "What was measured? e.g. air at valve island" },
  { key: "photo", label: "Photo", kind: "photo", input: "photo", placeholder: "Caption (optional)" },
  { key: "handover", label: "Hand over", kind: "handover", input: "handover", placeholder: "Where we are and the next step" },
  { key: "note", label: "Note", kind: "note", input: "text", placeholder: "Anything else worth knowing" },
];

export interface QuickValues {
  text?: string;
  catalog?: string;
  qty?: string;
  value?: string;
  unit?: string;
  from?: string;
  to?: string;
  /** A datetime-local value ("2026-12-08T06:10") when the person backdates the event. */
  when?: string;
  backdateReason?: string;
  authorName?: string | null;
}

/** Local datetime-local string -> ISO (UTC); null when empty or invalid. */
export function localToIso(v: string | undefined | null): string | null {
  if (!v) return null;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

/** True when the chosen time is earlier than now by more than the grace: it needs a reason and shows as backdated. */
export function isBackdated(iso: string | null, now: number = Date.now()): boolean {
  if (!iso) return false;
  return new Date(iso).getTime() < now - BACKDATE_GRACE_MS;
}

/** Builds the event to send, or a plain-words error to show next to the field. */
export function buildEvent(q: QuickAction, v: QuickValues, now: number = Date.now()): { event: NewEvent } | { error: string } {
  const text = (v.text ?? "").trim();
  const ev: NewEvent = { kind: q.kind, text, author_name: v.authorName?.trim() || null };
  if (q.result) ev.result = q.result;
  if (q.input === "text" && !text) return { error: "Add a few words so the next person knows what this was." };
  if (q.input === "part") {
    const catalog = (v.catalog ?? "").trim();
    if (!catalog) return { error: "Enter the part's catalog number." };
    const qty = v.qty?.trim() ? Number(v.qty) : 1;
    if (!Number.isInteger(qty) || qty < 1) return { error: "Quantity must be a whole number, 1 or more." };
    ev.data = { catalog, qty };
  }
  if (q.input === "measurement") {
    const raw = (v.value ?? "").trim().replace(",", ".");
    const value = Number(raw);
    if (!raw || !Number.isFinite(value)) return { error: "Enter the measured value as a number." };
    ev.data = { value, ...(v.unit?.trim() ? { unit: v.unit.trim() } : {}) };
  }
  if (q.input === "handover") {
    if (!text) return { error: "Say where things stand and the next step." };
    const from = (v.from ?? "").trim(), to = (v.to ?? "").trim();
    if (!from || !to) return { error: "Say who hands over and who takes it." };
    ev.data = { from, to };
  }
  const iso = localToIso(v.when);
  if (iso) {
    if (new Date(iso).getTime() > now + BACKDATE_GRACE_MS) return { error: "The time cannot be in the future." };
    if (isBackdated(iso, now)) {
      const why = (v.backdateReason ?? "").trim();
      if (!why) return { error: "Say why this is logged with an earlier time." };
      ev.ts = iso;
      ev.backdate_reason = why;
    }
  }
  return { event: ev };
}

/** "35 s", "4 min", "1 h 05 min", "2 d 3 h". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} h ${String(m % 60).padStart(2, "0")} min`;
  return `${Math.floor(h / 24)} d ${h % 24} h`;
}

/** Downtime that keeps counting between polls while the incident is open. */
export function liveDowntime(view: Pick<IncidentView, "downtime_seconds" | "as_of" | "status">, now: number): number {
  if (view.status === "resolved" || view.status === "closed") return view.downtime_seconds;
  return view.downtime_seconds + Math.max(0, (now - new Date(view.as_of).getTime()) / 1000);
}

/** Event id -> "E3": the same short labels the AI summary cites (time order over the whole timeline). */
export function citeLabels(events: Array<Pick<IncidentEvent, "id" | "ts">>): Map<string, string> {
  const sorted = [...events].sort((a, b) => (a.ts === b.ts ? (a.id < b.id ? -1 : 1) : a.ts < b.ts ? -1 : 1));
  return new Map(sorted.map((e, i) => [e.id, `E${i + 1}`]));
}

export type EventFilter = "all" | "tries" | "parts" | "measurements" | "handovers" | "notes" | "status";

export const EVENT_FILTERS: Array<{ key: EventFilter; label: string; kinds: EventKind[] }> = [
  { key: "all", label: "All", kinds: [] },
  { key: "tries", label: "Tries and checks", kinds: ["action", "check"] },
  { key: "parts", label: "Parts", kinds: ["part_used"] },
  { key: "measurements", label: "Measurements", kinds: ["measurement", "photo"] },
  { key: "handovers", label: "Handovers", kinds: ["handover"] },
  { key: "notes", label: "Notes", kinds: ["note", "observation", "ai_suggestion"] },
  { key: "status", label: "Status", kinds: ["status_change"] },
];

export function filterEvents<T extends Pick<IncidentEvent, "kind">>(events: T[], f: EventFilter): T[] {
  const kinds = EVENT_FILTERS.find((x) => x.key === f)?.kinds ?? [];
  return kinds.length ? events.filter((e) => kinds.includes(e.kind)) : events;
}

/** Containment items that still block closing (open and not deferred). */
export function closeBlockers(actions: ActionItem[]): ActionItem[] {
  return actions.filter((a) => a.kind === "containment" && a.status === "open" && !a.deferred_reason);
}

/** The status moves a person can make from here (fixed rules live on the API; this only shapes the buttons). */
export function nextStatuses(s: IncidentStatus): IncidentStatus[] {
  return { open: ["monitoring", "resolved"], monitoring: ["open", "resolved"], resolved: ["open", "closed"],
    closed: [] }[s] as IncidentStatus[];
}

export function statusVerb(to: IncidentStatus, from: IncidentStatus): string {
  if (to === "open") return from === "resolved" ? "Reopen" : "Back to open";
  return { monitoring: "Monitor", resolved: "Resolve", closed: "Close" }[to];
}

/** Open first, then most severe, then newest. */
export function sortIncidents<T extends Pick<Incident, "status" | "severity" | "started_at">>(xs: T[]): T[] {
  const rank: Record<IncidentStatus, number> = { open: 0, monitoring: 1, resolved: 2, closed: 3 };
  return [...xs].sort((a, b) => rank[a.status] - rank[b.status] || a.severity - b.severity
    || (a.started_at < b.started_at ? 1 : a.started_at > b.started_at ? -1 : 0));
}

export interface OpenFrom {
  machineId?: string | null;
  code?: string | null;
  source?: Exclude<PrefillSource, "blank"> | null;
  downtimeEventId?: string | null;
}

/** The "Open incident" link for a machine page, a troubleshoot answer, a live fault or a downtime event. */
export function newIncidentHref(o: OpenFrom = {}): string {
  const q = new URLSearchParams();
  if (o.machineId) q.set("machine", o.machineId);
  if (o.code) q.set("code", o.code);
  if (o.source) q.set("source", o.source);
  if (o.downtimeEventId) q.set("downtime", o.downtimeEventId);
  const s = q.toString();
  return s ? `/incidents/new?${s}` : "/incidents/new";
}

const SOURCES = new Set(["machine", "live", "downtime", "troubleshoot"]);

export function parseOpenFrom(get: (k: string) => string | null): OpenFrom {
  const source = get("source");
  return {
    machineId: get("machine") || null,
    code: get("code") || null,
    source: source && SOURCES.has(source) ? (source as OpenFrom["source"]) : null,
    downtimeEventId: get("downtime") || null,
  };
}

/** Lifecycle wording for a part used (the status is the catalog's, with its source on the API). */
export function partStatusText(p: { lifecycle_status: string | null; on_shelf: number }): string {
  const life = p.lifecycle_status ? p.lifecycle_status.replace(/_/g, " ") : "lifecycle unknown";
  return `${life} · ${p.on_shelf > 0 ? `${p.on_shelf} on the shelf` : "none on the shelf"}`;
}

/** Text an event shows besides its own words: the measured value, the part, who handed over to whom. */
export function eventDetail(e: Pick<IncidentEvent, "kind" | "data">): string | null {
  const d = e.data as Record<string, unknown>;
  if (e.kind === "measurement" && d.value != null) return `${d.value}${d.unit ? ` ${d.unit}` : ""}`;
  if (e.kind === "part_used" && d.catalog) return `${d.catalog}${d.series ? `/${d.series}` : ""} × ${d.qty ?? 1}`;
  if (e.kind === "handover" && d.from && d.to) return `${d.from} → ${d.to}`;
  return null;
}
