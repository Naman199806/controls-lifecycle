/**
 * The Data hub (brief 187): one row per source with when it last came in, how much, and how fresh it is. Pure rules
 * (no React, no storage), unit-tested in hub-logic.test.ts. Read only toward plant systems: nothing here writes to one.
 */
import { ApiError } from "../../lib/api/client";
import { FIRST_DAY_STEPS, importerHref, type FirstDayCounts, type FirstDayKey } from "../onboarding/first-day-logic";
import type { InboxItem } from "../notifications/inbox-logic";

export type SourceKey = FirstDayKey | "connections" | "watched";
export type Fresh = "green" | "amber" | "red" | "none";

export const SOURCE_TITLES: Record<SourceKey, string> = {
  stops: "Stop log", work_orders: "Work orders", assets: "Asset list", plc: "PLC exports", storeroom: "Storeroom list",
  manuals: "Manuals", connections: "Live connections", watched: "Watched folders",
};
export const SOURCE_KEYS = Object.keys(SOURCE_TITLES) as SourceKey[];
export const isSourceKey = (k: string): k is SourceKey => k in SOURCE_TITLES;

/** A compact copy of what a person saw before importing, kept so the preview can be re-opened later. */
export interface PreviewSnap {
  summary: string;
  columns: { header: string; field: string }[];
  rows: Record<string, string | number | boolean | null>[];
}

export interface ImportRecord {
  id: string;
  source: SourceKey;
  at: string;
  by: string;
  file: string;
  result: "ok" | "failed";
  rowsIn: number;
  rowsSkipped: number;
  /** Plain words: why rows were skipped, or what went wrong and how to fix it. */
  message?: string;
  preview?: PreviewSnap;
}

const HOUR = 3_600_000;
const DAY = 24 * HOUR;

function ago(ms: number): string {
  if (ms < HOUR) { const m = Math.max(1, Math.floor(ms / 60_000)); return `${m} minute${m === 1 ? "" : "s"} ago`; }
  if (ms < DAY) { const h = Math.floor(ms / HOUR); return `${h} hour${h === 1 ? "" : "s"} ago`; }
  const d = Math.floor(ms / DAY);
  return `${d} day${d === 1 ? "" : "s"} ago`;
}

/** Green under 24 hours, amber under 7 days, red older. Never imported is its own state. */
export function freshness(lastAt: string | null, now: Date): { level: Fresh; label: string } {
  if (!lastAt) return { level: "none", label: "Never imported" };
  const age = Math.max(0, now.getTime() - new Date(lastAt).getTime());
  return { level: age < DAY ? "green" : age < 7 * DAY ? "amber" : "red", label: ago(age) };
}

export const FRESH_TEXT: Record<Fresh, string> = { green: "Fresh", amber: "Getting old", red: "Stale", none: "Nothing yet" };

export interface HubRow {
  key: SourceKey;
  title: string;
  lastAt: string | null;
  lastResult: "ok" | "failed" | null;
  rowsIn: number | null;
  rowsSkipped: number | null;
  fresh: Fresh;
  freshLabel: string;
  /** Plain-words problem from the last import, when it failed. */
  problem: string | null;
  action: { label: "Import" | "Re-import" | "Fix" | "Set up"; href: string };
  historyHref: string;
  /** Where to see why rows were skipped. */
  skippedHref: string;
}

export interface HubInput {
  counts: FirstDayCounts;
  history: ImportRecord[];
  connections: { count: number; lastSeen: string | null } | null;
  lineId: string | null;
  now: Date;
}

const newestFirst = (a: ImportRecord, b: ImportRecord) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0);

export function buildRows(input: HubInput): HubRow[] {
  const { counts, connections, lineId, now } = input;
  const history = [...input.history].sort(newestFirst);
  const fileKeys = FIRST_DAY_STEPS.map((s) => s.key);

  const fileRows = fileKeys.map((key): HubRow => {
    const mine = history.filter((h) => h.source === key);
    const lastOk = mine.find((h) => h.result === "ok") ?? null;
    const last = mine[0] ?? null;
    const f = freshness(lastOk?.at ?? null, now);
    const failed = last?.result === "failed";
    const href = importerHref(key, lineId);
    return {
      key, title: SOURCE_TITLES[key], lastAt: lastOk?.at ?? null, lastResult: last?.result ?? null,
      rowsIn: lastOk ? lastOk.rowsIn : counts[key] > 0 ? counts[key] : null,
      rowsSkipped: lastOk ? lastOk.rowsSkipped : null,
      fresh: f.level, freshLabel: f.label, problem: failed ? last.message ?? "The last import did not finish." : null,
      action: { label: failed ? "Fix" : lastOk || counts[key] > 0 ? "Re-import" : "Import", href },
      historyHref: `/add-data/source/${key}`, skippedHref: `/add-data/source/${key}`,
    };
  });

  const conn = freshness(connections?.lastSeen ?? null, now);
  const connRow: HubRow = {
    key: "connections", title: SOURCE_TITLES.connections, lastAt: connections?.lastSeen ?? null, lastResult: null,
    rowsIn: null, rowsSkipped: null, fresh: conn.level, freshLabel: conn.label, problem: null,
    action: { label: connections && connections.count > 0 ? "Fix" : "Set up", href: "/settings/integrations" },
    historyHref: "/settings/integrations", skippedHref: "/settings/integrations",
  };
  // A connection that is on and fresh needs no fix: its one action is to open it.
  if (connections && connections.count > 0 && conn.level === "green") connRow.action = { label: "Re-import", href: "/settings/integrations" };

  const watched: HubRow = {
    key: "watched", title: SOURCE_TITLES.watched, lastAt: null, lastResult: null, rowsIn: null, rowsSkipped: null,
    fresh: "none", freshLabel: "Never imported", problem: null,
    action: { label: "Set up", href: "/settings/integrations" },
    historyHref: "/settings/integrations", skippedHref: "/settings/integrations",
  };
  return [...fileRows, connRow, watched];
}

/** A source that has been in before and has gone red: one inbox item each (same id every time, so it never repeats). */
export function staleInboxItems(rows: HubRow[]): InboxItem[] {
  return rows.filter((r) => r.fresh === "red" && r.lastAt).map((r) => ({
    id: `data-stale:${r.key}`, type: "notification" as const, topic: "summary" as const,
    text: `${r.title} has not been updated for ${r.freshLabel.replace(" ago", "")}. Import it again so answers use current data.`,
    lineId: null, lineName: null, machine: null, at: r.lastAt!, action: { label: "Open Data", href: "/add-data" },
  }));
}

// ---- errors in plain words ---------------------------------------------------------------------------------------

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const HINTS: Record<string, string[]> = {
  end: ["stop end", "end time", "finish", "ended", "stop stop"],
  start: ["stop start", "start time", "began", "started"],
  machine: ["equipment", "asset", "line", "station"],
  reason: ["cause", "fault", "description", "code"],
};

/** "Column 'End' missing: map 'Stop end' or give a duration." Suggests a header that looks close, if there is one. */
export function explainMissing(field: string, headers: string[]): string {
  const key = norm(field);
  const wanted = [key, ...(HINTS[key] ?? [])];
  const near = headers.find((h) => wanted.some((w) => norm(h).includes(w) && norm(h) !== key) );
  if (key === "end") return near ? `Column 'End' missing: map '${near}' or give a duration.` : "Column 'End' missing: map the column that holds the stop end time or give a duration.";
  if (near) return `Column '${field}' missing: map '${near}' to it.`;
  return `Column '${field}' missing: map a column to it, or import into one machine.`;
}

const STACKY = /(^|\n)\s*(at\s+\S+\s*\(|File ".*", line|Traceback|\w*(Error|Exception):)|\.(js|ts|py):\d+/;

/** What to tell a person when an import fails. Never a stack trace, never a raw code. */
export function plainImportError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 413) return "The file is larger than the limit. Split it and import the parts.";
    if (error.status === 401 || error.status === 403) return "You do not have access to import here. Ask an admin for the Engineer role.";
    if (error.status >= 500) return "Racklore could not read this file. Try again; if it keeps failing, send the file name and time to support.";
    return STACKY.test(error.message) ? "Racklore could not read this file. Check the format and try again." : error.message;
  }
  const raw = error instanceof Error ? error.message : typeof error === "string" ? error : "";
  if (/failed to fetch|network|timeout|timed out|abort/i.test(raw)) return "Racklore could not reach the server. Check your connection and try again.";
  if (!raw.trim()) return "The import did not finish. Try again.";
  if (STACKY.test(raw)) return "Racklore could not read this file. Check the format and try again.";
  return raw.length > 240 ? `${raw.slice(0, 237)}...` : raw;
}
