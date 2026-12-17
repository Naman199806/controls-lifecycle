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

export interface Prefs { sort: Sort | null; query: string; filters: Record<string, string>; hidden: string[]; density: Density; /** Column ids in the chosen order (missing ids follow in table order). */ order: string[] }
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
  sort, query: "", filters: {}, hidden: cols.filter((c) => c.defaultHidden && !c.pinned).map((c) => c.id), density: "comfortable", order: [],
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
  const order = Array.isArray(r.order) ? [...new Set(r.order.filter((x): x is string => typeof x === "string" && ids.has(x)))] : [];
  return { sort, query: typeof r.query === "string" ? r.query.slice(0, 200) : "", filters, hidden, density: r.density === "compact" ? "compact" : "comfortable", order };
}

// ---- Brief 250: order, chips, selection, virtual rows, keyboard, announcements -------------------------------------

/** Columns in the chosen order; ids not in `order` (new columns) follow in table order, unknown ids are ignored. */
export function orderColumns<T>(cols: Column<T>[], order: string[]): Column<T>[] {
  if (order.length === 0) return cols;
  const byId = new Map(cols.map((c) => [c.id, c]));
  const first = order.map((id) => byId.get(id)).filter((c): c is Column<T> => !!c);
  const seen = new Set(first.map((c) => c.id));
  return [...first, ...cols.filter((c) => !seen.has(c.id))];
}
/** Move one column up (-1) or down (+1) in the full order. An edge move returns the order unchanged. */
export function moveColumn<T>(cols: Column<T>[], order: string[], id: string, by: -1 | 1): string[] {
  const ids = orderColumns(cols, order).map((c) => c.id);
  const i = ids.indexOf(id), j = i + by;
  if (i < 0 || j < 0 || j >= ids.length) return ids;
  [ids[i], ids[j]] = [ids[j], ids[i]];
  return ids;
}

export interface Chip { key: string; label: string }
/** One removable chip per active search or column filter: "Line: A". */
export function filterChips<T>(cols: Column<T>[], query: string, filters: Record<string, string>): Chip[] {
  const out: Chip[] = [];
  if (query.trim()) out.push({ key: "q", label: `Search: ${query.trim()}` });
  for (const c of cols) if ((filters[c.id] ?? "") !== "") out.push({ key: c.id, label: `${c.header}: ${filters[c.id]}` });
  return out;
}
export function removeChip(query: string, filters: Record<string, string>, key: string): { query: string; filters: Record<string, string> } {
  if (key === "q") return { query: "", filters };
  const f = { ...filters }; delete f[key];
  return { query, filters: f };
}

/** The sentence a screen reader hears after a search or filter changes. */
export function announce(shown: number, total: number, noun: { one: string; many: string }): string {
  if (total === 0) return `No ${noun.many}`;
  if (shown === 0) return `No ${noun.many} match`;
  return `${countLabel(shown, total, noun)} shown`;
}

/** Selection only keeps ids that are still shown. */
export const pruneSelection = (sel: Set<string>, shownIds: string[]): Set<string> => {
  const live = new Set(shownIds);
  const next = new Set([...sel].filter((id) => live.has(id)));
  return next.size === sel.size ? sel : next;
};
export const toggleId = (sel: Set<string>, id: string): Set<string> => { const n = new Set(sel); if (n.has(id)) n.delete(id); else n.add(id); return n; };
export const allSelected = (sel: Set<string>, shownIds: string[]) => shownIds.length > 0 && shownIds.every((id) => sel.has(id));

export type NavKey = "down" | "up" | "first" | "last" | "select" | "open" | null;
/** What a key does on a row: arrows and j/k move, Home/End jump, x selects, Enter or space opens. */
export function navKey(key: string, jk = true): NavKey {
  if (key === "ArrowDown" || (jk && key === "j")) return "down";
  if (key === "ArrowUp" || (jk && key === "k")) return "up";
  if (key === "Home") return "first";
  if (key === "End") return "last";
  if (key === "x") return "select";
  if (key === "Enter" || key === " ") return "open";
  return null;
}
export const stepIndex = (at: number, key: NavKey, n: number): number =>
  n === 0 ? 0 : Math.max(0, Math.min(n - 1, key === "down" ? at + 1 : key === "up" ? at - 1 : key === "first" ? 0 : key === "last" ? n - 1 : at));

/** Rows are drawn by window at or above this many rows; below it every row is in the page. */
export const VIRTUAL_FROM = 200;
export const rowHeight = (d: Density) => (d === "compact" ? 32 : 44);
export interface Window { start: number; end: number; padTop: number; padBottom: number }
/** Which rows to draw for a scroll position. `end` is exclusive. Rows are a fixed height. */
export function virtualWindow(total: number, scrollTop: number, viewport: number, rowH: number, overscan = 8): Window {
  if (total === 0 || rowH <= 0) return { start: 0, end: 0, padTop: 0, padBottom: 0 };
  const top = Math.max(0, scrollTop);
  const start = Math.max(0, Math.min(total - 1, Math.floor(top / rowH) - overscan));
  const end = Math.max(start + 1, Math.min(total, Math.ceil((top + viewport) / rowH) + overscan));
  return { start, end, padTop: start * rowH, padBottom: (total - end) * rowH };
}
/** Scroll offset that brings row `i` into view, or null when it already is. */
export function scrollToRow(i: number, scrollTop: number, viewport: number, rowH: number, headerH = 0): number | null {
  const top = i * rowH, bottom = top + rowH;
  if (top < scrollTop) return top;
  if (bottom > scrollTop + viewport - headerH) return bottom - viewport + headerH;
  return null;
}

/** Phone card: the 3 main fields up front, everything else behind the expand control. */
export function cardSplit<T>(visible: Column<T>[]): { main: Column<T>[]; more: Column<T>[] } {
  const main = phoneColumns(visible, new Set());
  const ids = new Set(main.map((c) => c.id));
  return { main, more: visible.filter((c) => !ids.has(c.id) && !c.noExport) };
}

// ---- Saved views (brief 250): named sets of sort, filters, columns and density, kept in this browser -----------------

export interface SavedView { id: string; name: string; prefs: Prefs }
export const MAX_VIEWS = 12;
export const viewsKey = (tableId: string, userId: string | null | undefined) => `cl.table.views.v1.${tableId}.${userId || "anon"}`;

/** Read stored views; each one is cleaned against the columns as they are now, bad data gives []. */
export function parseViews<T>(raw: string | null, cols: Column<T>[]): SavedView[] {
  if (!raw) return [];
  let o: unknown;
  try { o = JSON.parse(raw); } catch { return []; }
  if (!Array.isArray(o)) return [];
  const out: SavedView[] = [];
  for (const v of o) {
    if (!v || typeof v !== "object") continue;
    const r = v as { id?: unknown; name?: unknown; prefs?: unknown };
    if (typeof r.id !== "string" || typeof r.name !== "string" || !r.name.trim()) continue;
    const prefs = parsePrefs(JSON.stringify(r.prefs ?? null), cols);
    if (prefs) out.push({ id: r.id, name: r.name.trim().slice(0, 40), prefs });
  }
  return out.slice(0, MAX_VIEWS);
}
/** Add a view; the same name replaces the old one. The search text is kept, the newest view goes first. */
export function addView(views: SavedView[], name: string, prefs: Prefs, id: string): SavedView[] {
  const n = name.trim().slice(0, 40);
  if (!n) return views;
  const rest = views.filter((v) => v.name.toLowerCase() !== n.toLowerCase());
  return [{ id, name: n, prefs }, ...rest].slice(0, MAX_VIEWS);
}
export const removeView = (views: SavedView[], id: string): SavedView[] => views.filter((v) => v.id !== id);
/** The current prefs equal a saved view (so the menu can mark it as on). */
export function sameView(a: Prefs, b: Prefs): boolean {
  return JSON.stringify([a.sort, a.query.trim(), a.filters, a.hidden, a.order, a.density]) === JSON.stringify([b.sort, b.query.trim(), b.filters, b.hidden, b.order, b.density]);
}
