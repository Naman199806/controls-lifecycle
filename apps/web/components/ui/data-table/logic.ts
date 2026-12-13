/** Pure logic of the shared DataTable (brief 181): sort, filter, CSV, preferences, labels. No React, no DOM. */
import type { ReactNode } from "react";

export type Cell = string | number | null | undefined;
export type Dir = "asc" | "desc";
export interface Sort { id: string; dir: Dir }
export type Density = "comfortable" | "compact";

export interface Column<T> {
  id: string;
  header: string;
  /** Shown in the header and the CSV: "Downtime (min)". Numbers are right-aligned. */
  unit?: string;
  numeric?: boolean;
  /** Value is an ISO date or timestamp: shown as "1 Dec 2026", sorted by time, exported as YYYY-MM-DD. */
  date?: boolean;
  /** The plain value used to sort, search, filter and export. */
  value: (row: T) => Cell;
  /** Sort by this instead of the shown value (a priority sorts by its points, not its name). */
  sortValue?: (row: T) => Cell;
  /** More text the search box should also match (description, vendor). */
  searchText?: (row: T) => string;
  /** What to draw when it is not just the value. */
  cell?: (row: T) => ReactNode;
  /** What to draw on a phone card when `cell` holds something interactive (a button or link). */
  card?: (row: T) => ReactNode;
  /** "select" gives a dropdown of the distinct values; "text" a small box. Default: none. */
  filter?: "text" | "select";
  sortable?: boolean;
  /** Phone card order (1 = first). Unmarked columns follow in table order; the card shows 3. */
  phone?: number;
  /** Hidden until chosen in the column chooser. */
  defaultHidden?: boolean;
  /** The column that is always shown (cannot be hidden). */
  pinned?: boolean;
  /** Leave out of the CSV (for an actions column). */
  noExport?: boolean;
  className?: string;
}

export interface Prefs { sort: Sort | null; query: string; filters: Record<string, string>; hidden: string[]; density: Density }
export const PHONE_CARD_COLUMNS = 3;

const isEmpty = (v: Cell) => v === null || v === undefined || v === "" || (typeof v === "number" && Number.isNaN(v));

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function parseDate(v: string): Date | null {
  const d = new Date(v.length === 10 ? `${v}T00:00:00Z` : v);
  return Number.isNaN(d.getTime()) ? null : d;
}
/** The one date format of every table: "1 Dec 2026" (UTC day). Not a date: returned as it is. */
export function formatDate(v: Cell): string {
  if (isEmpty(v)) return "";
  const d = parseDate(String(v));
  return d ? `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}` : String(v);
}
const isoDay = (v: string) => { const d = parseDate(v); return d ? d.toISOString().slice(0, 10) : v; };

/** What a person reads in the cell, also what the search box matches. */
export function displayText<T>(c: Column<T>, row: T): string {
  const v = c.value(row);
  if (isEmpty(v)) return "";
  if (c.date) return formatDate(v);
  if (typeof v === "number") return c.numeric ? v.toLocaleString("en-US") : String(v);
  return String(v);
}

export const headerLabel = <T,>(c: Column<T>) => (c.unit ? `${c.header} (${c.unit})` : c.header);

export function countLabel(shown: number, total: number, noun: { one: string; many: string }): string {
  if (shown === total) return `${total} ${total === 1 ? noun.one : noun.many}`;
  return `${shown} of ${total} ${noun.many}`;
}

function sortKey<T>(c: Column<T>, r: T): Cell { return (c.sortValue ?? c.value)(r); }
function compare<T>(c: Column<T>, a: T, b: T): number {
  const x = sortKey(c, a), y = sortKey(c, b);
  if (c.date) return (parseDate(String(x))?.getTime() ?? 0) - (parseDate(String(y))?.getTime() ?? 0);
  if (typeof x === "number" && typeof y === "number") return x - y;
  return String(x).localeCompare(String(y), "en", { numeric: true, sensitivity: "base" });
}

/** Sorted copy. Empty values go last in both directions. Stable. */
export function sortRows<T>(rows: T[], cols: Column<T>[], sort: Sort | null): T[] {
  const c = sort ? cols.find((x) => x.id === sort.id) : undefined;
  if (!sort || !c) return rows;
  const sign = sort.dir === "asc" ? 1 : -1;
  return rows.map((r, i) => ({ r, i })).sort((p, q) => {
    const pe = isEmpty(sortKey(c, p.r)), qe = isEmpty(sortKey(c, q.r));
    if (pe || qe) return pe === qe ? p.i - q.i : pe ? 1 : -1;
    return sign * compare(c, p.r, q.r) || p.i - q.i;
  }).map((x) => x.r);
}

export function filterRows<T>(rows: T[], cols: Column<T>[], query: string, filters: Record<string, string>): T[] {
  const q = query.trim().toLowerCase();
  const active = cols.filter((c) => (filters[c.id] ?? "") !== "");
  if (!q && active.length === 0) return rows;
  return rows.filter((r) => {
    for (const c of active) {
      const want = filters[c.id];
      const have = String(c.value(r) ?? "");
      if (c.filter === "select" ? have !== want : !displayText(c, r).toLowerCase().includes(want.toLowerCase()) && !have.toLowerCase().includes(want.toLowerCase())) return false;
    }
    if (!q) return true;
    return cols.some((c) => displayText(c, r).toLowerCase().includes(q) || String(c.value(r) ?? "").toLowerCase().includes(q) || (c.searchText?.(r) ?? "").toLowerCase().includes(q));
  });
}

export function distinctValues<T>(rows: T[], c: Column<T>): string[] {
  const set = new Set<string>();
  for (const r of rows) { const v = c.value(r); if (!isEmpty(v)) set.add(String(v)); }
  return [...set].sort((a, b) => a.localeCompare(b, "en", { numeric: true, sensitivity: "base" }));
}

function csvField(v: string): string {
  // A spreadsheet runs a cell that starts with = + - @ as a formula: mark text as text.
  const safe = /^[=+\-@\t\r]/.test(v) ? `'${v}` : v;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}
/** CSV of exactly these rows and columns (what is shown, in the order shown). */
export function toCsv<T>(rows: T[], cols: Column<T>[]): string {
  const use = cols.filter((c) => !c.noExport);
  const line = (cells: string[]) => cells.map(csvField).join(",");
  const body = rows.map((r) => line(use.map((c) => {
    const v = c.value(r);
    if (isEmpty(v)) return "";
    if (c.date) return isoDay(String(v));
    if (typeof v === "number") return String(v);
    return String(v);
  })));
  return [line(use.map(headerLabel)), ...body].join("\r\n") + "\r\n";
}

/** The columns a phone card shows: marked ones first (by number), then table order; 3 of them. */
export function phoneColumns<T>(visible: Column<T>[], _hidden: Set<string>): Column<T>[] {
  const pool = visible.filter((c) => !_hidden.has(c.id));
  const marked = pool.filter((c) => c.phone != null).sort((a, b) => a.phone! - b.phone!);
  return [...marked, ...pool.filter((c) => c.phone == null)].slice(0, PHONE_CARD_COLUMNS);
}

export const prefsKey = (tableId: string, userId: string | null | undefined) => `cl.table.v1.${tableId}.${userId || "anon"}`;
export const defaultPrefs = <T,>(cols: Column<T>[], sort: Sort | null = null): Prefs => ({
  sort, query: "", filters: {}, hidden: cols.filter((c) => c.defaultHidden && !c.pinned).map((c) => c.id), density: "comfortable",
});
export const mergePrefs = (p: Prefs, patch: Partial<Prefs>): Prefs => ({ ...p, ...patch });

/** Read stored preferences; anything that no longer fits the columns is dropped, bad JSON gives null. */
export function parsePrefs<T>(raw: string | null, cols: Column<T>[]): Prefs | null {
  if (!raw) return null;
  let o: unknown;
  try { o = JSON.parse(raw); } catch { return null; }
  if (!o || typeof o !== "object") return null;
  const r = o as Record<string, unknown>;
  const ids = new Set(cols.map((c) => c.id));
  const s = r.sort as { id?: unknown; dir?: unknown } | null | undefined;
  const sort = s && typeof s.id === "string" && ids.has(s.id) && (s.dir === "asc" || s.dir === "desc") ? { id: s.id, dir: s.dir as Dir } : null;
  const filters: Record<string, string> = {};
  if (r.filters && typeof r.filters === "object") {
    for (const [k, v] of Object.entries(r.filters)) if (ids.has(k) && typeof v === "string" && v) filters[k] = v;
  }
  const pinned = new Set(cols.filter((c) => c.pinned).map((c) => c.id));
  const hidden = Array.isArray(r.hidden) ? r.hidden.filter((x): x is string => typeof x === "string" && ids.has(x) && !pinned.has(x)) : [];
  return { sort, query: typeof r.query === "string" ? r.query.slice(0, 200) : "", filters, hidden, density: r.density === "compact" ? "compact" : "comfortable" };
}
