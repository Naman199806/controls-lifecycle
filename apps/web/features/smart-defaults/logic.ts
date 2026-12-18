/**
 * Smart defaults (brief 257): deterministic, no LLM. For each field of a form the value comes from, in order:
 *   1. the page context (the machine, fault or stop the form was opened from),
 *   2. this person's last value for this form (the same machine first, when the form has one),
 *   3. the team's most common value in the last 30 days.
 * Each result says where it came from, so the form can show "from: this machine" and let the person clear it in one click.
 * Templates are saved fills of a form, per person, optionally shared to the team. All of it lives in browser storage here.
 */
export const WINDOW_DAYS = 30;
export const MAX_ENTRIES = 200;
const DAY = 86_400_000;

export type DefaultSource = "context" | "mine" | "team";
export interface Resolved { value: string; source: DefaultSource; label: string }
export interface Entry { at: number; by: string; values: Record<string, string> }
export interface StoreLike { getItem(k: string): string | null; setItem(k: string, v: string): void; removeItem(k: string): void }

export interface ResolveInput {
  fields: string[];
  /** What the page already knows, with a plain label: "this machine". */
  context: Record<string, { value: string; label: string } | undefined>;
  entries: Entry[];
  user: string;
  now: number;
  /** E.g. { machine: "m1" }: the person's last value on the same machine wins over their last value anywhere. */
  scope?: Record<string, string>;
  /** Words for the hint, e.g. "ticket" gives "your last ticket". */
  noun?: string;
}

const inWindow = (e: Entry, now: number) => e.at <= now && e.at > now - WINDOW_DAYS * DAY;
const has = (e: Entry, f: string) => (e.values[f] ?? "").trim() !== "";

/** The value used most often in the window; a tie goes to the one used most recently. */
export function mostCommon(entries: Entry[], field: string, now: number): string | null {
  const stats = new Map<string, { n: number; last: number }>();
  for (const e of entries) {
    if (!inWindow(e, now) || !has(e, field)) continue;
    const v = e.values[field];
    const s = stats.get(v) ?? { n: 0, last: 0 };
    stats.set(v, { n: s.n + 1, last: Math.max(s.last, e.at) });
  }
  let best: string | null = null; let b = { n: 0, last: 0 };
  for (const [v, s] of stats) if (s.n > b.n || (s.n === b.n && s.last > b.last)) { best = v; b = s; }
  return best;
}

export function resolveDefaults(i: ResolveInput): Record<string, Resolved> {
  const noun = i.noun ?? "one";
  const mine = i.entries.filter((e) => e.by === i.user && e.at <= i.now).sort((a, b) => b.at - a.at);
  const scoped = i.scope ? mine.filter((e) => Object.entries(i.scope!).every(([k, v]) => v !== "" && e.values[k] === v)) : [];
  const scopeWord = i.scope && Object.keys(i.scope).length === 1 ? Object.keys(i.scope)[0] : "";
  const out: Record<string, Resolved> = {};
  for (const f of i.fields) {
    const c = i.context[f];
    if (c && c.value !== "") { out[f] = { value: c.value, source: "context", label: c.label }; continue; }
    const s = scoped.find((e) => has(e, f));
    if (s) { out[f] = { value: s.values[f], source: "mine", label: `your last on this ${scopeWord || "scope"}` }; continue; }
    const m = mine.find((e) => has(e, f));
    if (m) { out[f] = { value: m.values[f], source: "mine", label: `your last ${noun}` }; continue; }
    const t = mostCommon(i.entries, f, i.now);
    if (t != null) out[f] = { value: t, source: "team", label: "team's usual" };
  }
  return out;
}

export const hintText = (r: Resolved) => `from: ${r.label}`;

/* ---- history (what people filled in) ---- */
const entriesKey = (form: string) => `racklore:defaults:${form}`;

export function loadEntries(store: StoreLike, form: string, now: number): Entry[] {
  try {
    const raw = store.getItem(entriesKey(form));
    const list = raw ? (JSON.parse(raw) as Entry[]) : [];
    return Array.isArray(list) ? list.filter((e) => e && typeof e.at === "number" && typeof e.by === "string" && e.values && inWindow(e, now)) : [];
  } catch { return []; }
}

/** Newest first, at most 200 kept, nothing older than 30 days. Blank values are not remembered. */
export function recordEntry(store: StoreLike, form: string, by: string, values: Record<string, string>, now: number): void {
  const clean = Object.fromEntries(Object.entries(values).filter(([, v]) => typeof v === "string" && v.trim() !== ""));
  if (!Object.keys(clean).length) return;
  try { store.setItem(entriesKey(form), JSON.stringify([{ at: now, by, values: clean }, ...loadEntries(store, form, now)].slice(0, MAX_ENTRIES))); } catch { /* storage full or blocked */ }
}

/* ---- templates ---- */
export interface Template { id: string; name: string; by: string; shared: boolean; values: Record<string, string>; at: number }
const templatesKey = (form: string) => `racklore:templates:${form}`;

export function loadTemplates(store: StoreLike, form: string): Template[] {
  try {
    const raw = store.getItem(templatesKey(form));
    const list = raw ? (JSON.parse(raw) as Template[]) : [];
    return Array.isArray(list) ? list.filter((t) => t && typeof t.id === "string" && typeof t.name === "string" && t.values) : [];
  } catch { return []; }
}

/** Mine and the ones shared to the team, by name. */
export const templatesFor = (all: Template[], user: string): Template[] =>
  all.filter((t) => t.by === user || t.shared).sort((a, b) => a.name.localeCompare(b.name));

export function saveTemplate(store: StoreLike, form: string, by: string, name: string, values: Record<string, string>, shared: boolean, now: number): Template {
  const clean = name.trim().slice(0, 60);
  const all = loadTemplates(store, form).filter((t) => !(t.by === by && t.name.toLowerCase() === clean.toLowerCase()));
  const t: Template = { id: `${now.toString(36)}-${Math.random().toString(36).slice(2, 8)}`, name: clean, by, shared, values, at: now };
  try { store.setItem(templatesKey(form), JSON.stringify([...all, t])); } catch { /* ignore */ }
  return t;
}

/** Only the person who made a template can delete it. */
export function deleteTemplate(store: StoreLike, form: string, user: string, id: string): void {
  try { store.setItem(templatesKey(form), JSON.stringify(loadTemplates(store, form).filter((t) => !(t.id === id && t.by === user)))); } catch { /* ignore */ }
}
