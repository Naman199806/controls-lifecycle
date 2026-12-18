/**
 * Recent items (last 8 opened from search) and the user's pinned lines (brief 175). Browser storage only,
 * every access guarded: private mode and a full disk must not break search. Pure helpers take a storage
 * argument so they are unit-tested without a browser.
 */
import type { SearchItem } from "./rank";

export interface StorageLike { getItem(k: string): string | null; setItem(k: string, v: string): void }

export const RECENT_MAX = 8;
export const PINS_MAX = 12;
const RECENT_KEY = "cl.search-recent.v1";
const PINS_KEY = "cl.search-pins.v1";
const QUERIES_KEY = "cl.search-queries.v1";
const PINNED_QUERIES_KEY = "cl.search-pinned-queries.v1";

export interface PinnedLine { id: string; name: string }

function store(): StorageLike | null {
  try { return typeof window !== "undefined" ? window.localStorage : null; } catch { return null; }
}

function read<T>(key: string, ok: (v: unknown) => v is T, s: StorageLike | null): T[] {
  try {
    const raw = s?.getItem(key);
    const v: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(v) ? v.filter(ok) : [];
  } catch { return []; }
}

const isItem = (v: unknown): v is SearchItem => {
  const o = v as SearchItem | null;
  return !!o && typeof o.label === "string" && typeof o.href === "string" && typeof o.kind === "string" && o.label.length < 300 && o.href.startsWith("/");
};
const isPin = (v: unknown): v is PinnedLine => {
  const o = v as PinnedLine | null;
  return !!o && typeof o.id === "string" && typeof o.name === "string";
};

export function readRecent(s: StorageLike | null = store()): SearchItem[] {
  return read(RECENT_KEY, isItem, s).slice(0, RECENT_MAX);
}

/** Newest first, no duplicates (same page), at most 8. Returns the new list. */
export function pushRecent(item: SearchItem, s: StorageLike | null = store()): SearchItem[] {
  const slim: SearchItem = { kind: item.kind, label: item.label, href: item.href, ...(item.sublabel ? { sublabel: item.sublabel } : {}) };
  const next = [slim, ...readRecent(s).filter((r) => r.href !== slim.href)].slice(0, RECENT_MAX);
  try { s?.setItem(RECENT_KEY, JSON.stringify(next)); } catch { /* storage full or blocked */ }
  return next;
}

export function readPins(s: StorageLike | null = store()): PinnedLine[] {
  return read(PINS_KEY, isPin, s).slice(0, PINS_MAX);
}

/** Pin when absent, unpin when present. Returns the new list. */
export function togglePin(line: PinnedLine, s: StorageLike | null = store()): PinnedLine[] {
  const cur = readPins(s);
  const next = cur.some((p) => p.id === line.id) ? cur.filter((p) => p.id !== line.id) : [...cur, line].slice(-PINS_MAX);
  try { s?.setItem(PINS_KEY, JSON.stringify(next)); } catch { /* storage full or blocked */ }
  return next;
}

/** A catalog number the way the API normalizes it: upper case, letters and digits only ("1756-enbt" = "1756 ENBT"). */
export function normalizeCatalog(s: string): string {
  return s.toUpperCase().replace(/[^A-Z0-9]/g, "");
}

// Brief 263: the words people typed. Recent searches (last 8, newest first) and pinned searches (up to 8, kept until unpinned).
export const QUERIES_MAX = 8;
export const MIN_QUERY = 2;
const isQuery = (v: unknown): v is string => typeof v === "string" && v.trim().length >= MIN_QUERY && v.length <= 100;
const cleanQuery = (q: string) => q.trim().replace(/\s+/g, " ");
const sameQuery = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

export function readRecentSearches(s: StorageLike | null = store()): string[] {
  return read(QUERIES_KEY, isQuery, s).slice(0, QUERIES_MAX);
}

/** Newest first, no duplicates (case ignored), at most 8. Too-short words are not remembered. Returns the new list. */
export function pushRecentSearch(query: string, s: StorageLike | null = store()): string[] {
  const q = cleanQuery(query);
  if (!isQuery(q)) return readRecentSearches(s);
  const next = [q, ...readRecentSearches(s).filter((x) => !sameQuery(x, q))].slice(0, QUERIES_MAX);
  try { s?.setItem(QUERIES_KEY, JSON.stringify(next)); } catch { /* storage full or blocked */ }
  return next;
}

export function readPinnedSearches(s: StorageLike | null = store()): string[] {
  return read(PINNED_QUERIES_KEY, isQuery, s).slice(0, QUERIES_MAX);
}

/** Pin when absent, unpin when present. Returns the new list. */
export function togglePinnedSearch(query: string, s: StorageLike | null = store()): string[] {
  const q = cleanQuery(query);
  const cur = readPinnedSearches(s);
  if (!isQuery(q)) return cur;
  const next = cur.some((x) => sameQuery(x, q)) ? cur.filter((x) => !sameQuery(x, q)) : [...cur, q].slice(-QUERIES_MAX);
  try { s?.setItem(PINNED_QUERIES_KEY, JSON.stringify(next)); } catch { /* storage full or blocked */ }
  return next;
}
