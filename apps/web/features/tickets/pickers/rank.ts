/**
 * What each ticket field suggests, and in what order (brief 222). Fixed rules, no AI: this machine or line first, then
 * recent, then most used. Pure, unit-tested in rank.test.ts. Each picker shows the first `SHOWN`.
 */
export const SHOWN = 8;
const DAY = 86_400_000;

export interface Here { machine_id: string | null; line_id: string | null }
export interface RankTicket {
  id: string; number: string; title: string; status: string; machine_id: string | null; line_id: string | null;
  updated_at: string; labels: string[]; assignees: { id: string }[];
}

const closed = (s: string) => s === "done" || s === "verified";
const norm = (s: string) => s.trim().toLowerCase();
const has = (q: string, ...fields: (string | null | undefined)[]) => !q || fields.some((f) => f?.toLowerCase().includes(q));
/** Newest first; "" sorts last. */
const later = (a: string, b: string) => b.localeCompare(a);
const top = <T,>(xs: T[]) => xs.slice(0, SHOWN);

/* ---------- labels ---------- */

export const DEFAULT_LABELS = ["safety", "pm", "changeover", "recurring"];
export const LABEL_MAX = 30;
const TONES = ["bg-accent", "bg-info", "bg-success", "bg-danger", "bg-ink-muted"];
/** A label keeps its colour everywhere: picked from its name. The name is always shown, colour is never the only signal. */
export function labelTone(name: string): string {
  let h = 0;
  for (const c of norm(name)) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return TONES[h % TONES.length];
}

export interface LabelChoice { name: string; count: number; onLine: string }

/** The plant's labels: those on tickets plus the starter set. */
export function plantLabels(all: RankTicket[], lineId: string | null): LabelChoice[] {
  const by = new Map<string, LabelChoice>(DEFAULT_LABELS.map((n) => [n, { name: n, count: 0, onLine: "" }]));
  for (const t of all) {
    for (const raw of t.labels) {
      const name = norm(raw);
      const c = by.get(name) ?? { name, count: 0, onLine: "" };
      c.count += 1;
      if (lineId && t.line_id === lineId && t.updated_at > c.onLine) c.onLine = t.updated_at;
      by.set(name, c);
    }
  }
  return [...by.values()].sort((a, b) => later(a.onLine, b.onLine) || b.count - a.count || a.name.localeCompare(b.name));
}

/** `create` is the name a "Create label" row would make, or null when it already exists (or nothing is typed). */
export function suggestLabels(all: RankTicket[], here: Here, mine: string[], query: string): { items: LabelChoice[]; create: string | null } {
  const q = norm(query);
  const pool = plantLabels(all, here.line_id);
  const own = new Set(mine.map(norm));
  const items = top(pool.filter((l) => !own.has(l.name) && has(q, l.name)));
  const name = q.slice(0, LABEL_MAX).trim();
  return { items, create: name && !own.has(name) && !pool.some((l) => l.name === name) ? name : null };
}

/* ---------- tickets ---------- */

const nearness = (t: Here, here: Here) => (here.machine_id && t.machine_id === here.machine_id ? 0 : here.line_id && t.line_id === here.line_id ? 1 : 2);

export function suggestTickets<T extends RankTicket>(all: T[], selfId: string, linked: string[], here: Here, query: string): T[] {
  const q = norm(query);
  const num = /^#?(\d+)$/.exec(q)?.[1];
  const skip = new Set([selfId, ...linked]);
  const match = (t: T) => (num ? t.number.replace("#", "").startsWith(num) || t.title.toLowerCase().includes(q) : has(q, t.title, t.number));
  return top(all.filter((t) => !skip.has(t.id) && (q || !closed(t.status)) && match(t))
    .sort((a, b) => Number(closed(a.status)) - Number(closed(b.status)) || nearness(a, here) - nearness(b, here) || later(a.updated_at, b.updated_at)));
}

/* ---------- stops ---------- */

export const STOP_DAYS = 7;
export interface StopRef { id: string; started_at: string; fault_code: string | null; reason: string | null }

export function suggestStops<T extends StopRef>(stops: T[], linked: string[], query: string, now: Date): T[] {
  const q = norm(query);
  const since = now.getTime() - STOP_DAYS * DAY;
  const skip = new Set(linked);
  return top(stops.filter((s) => !skip.has(s.id) && Date.parse(s.started_at) >= since && has(q, s.fault_code, s.reason))
    .sort((a, b) => later(a.started_at, b.started_at)));
}

/* ---------- parts ---------- */

export interface PartRef {
  catalog_number: string; description: string; vendor: string; machine_id: string; machine_name: string; critical: boolean;
  /** Null when the storeroom has no record of the part. */
  available: number | null; min_qty: number; bin: string | null; stock_id: string | null;
}
export type PartChoice = PartRef & { here: boolean; stock: string };

export function stockText(p: Pick<PartRef, "available" | "min_qty">): string {
  if (p.available === null) return "No stock record";
  if (p.available <= 0) return "Out of stock";
  return p.available < p.min_qty ? `Low: ${p.available} left` : `${p.available} on hand`;
}

/** This machine's parts list first, then parts used elsewhere on the line; a catalog number appears once. */
export function suggestParts(own: PartRef[], line: PartRef[], query: string): PartChoice[] {
  const q = norm(query);
  const order = (a: PartRef, b: PartRef) => Number(b.critical) - Number(a.critical) || a.catalog_number.localeCompare(b.catalog_number);
  const seen = new Set<string>();
  const out: PartChoice[] = [];
  for (const [list, here] of [[[...own].sort(order), true], [[...line].sort(order), false]] as const) {
    for (const p of list) {
      if (seen.has(p.catalog_number)) continue;
      seen.add(p.catalog_number);
      if (has(q, p.catalog_number, p.description, p.vendor, p.bin)) out.push({ ...p, here, stock: stockText(p) });
    }
  }
  return top(out);
}

/* ---------- teams and people ---------- */

export function suggestTeams<T extends { id: string; name: string }>(teams: T[], routed: { team_id: string; rule_label: string | null } | null, query: string): (T & { why: string | null })[] {
  const q = norm(query);
  return top(teams.filter((x) => has(q, x.name))
    .map((x) => ({ ...x, why: routed?.team_id === x.id ? `${x.name} — ${routed.rule_label ? `rule: ${routed.rule_label}` : "default team"}` : null }))
    .sort((a, b) => Number(!a.why) - Number(!b.why) || a.name.localeCompare(b.name)));
}

export function openLoad(all: RankTicket[]): Map<string, number> {
  const n = new Map<string, number>();
  for (const t of all) if (!closed(t.status)) for (const a of t.assignees) n.set(a.id, (n.get(a.id) ?? 0) + 1);
  return n;
}

export function suggestMembers<P extends { id: string; name: string }>(people: P[], teamIds: string[], all: RankTicket[], assigned: string[], query: string): (P & { open: number; inTeam: boolean })[] {
  const q = norm(query);
  const load = openLoad(all);
  const team = new Set(teamIds);
  const skip = new Set(assigned);
  return top(people.filter((p) => !skip.has(p.id) && has(q, p.name))
    .map((p) => ({ ...p, open: load.get(p.id) ?? 0, inTeam: team.has(p.id) }))
    .sort((a, b) => Number(b.inTeam) - Number(a.inTeam) || a.open - b.open || a.name.localeCompare(b.name)));
}

/* ---------- projects ---------- */

export interface ProjectRef { id: string; title: string; status: string; line_id: string; plant_wide: boolean; updated_at: string }

export function suggestProjects<T extends ProjectRef>(projects: T[], lineId: string | null, inAlready: string[], query: string): T[] {
  const q = norm(query);
  const skip = new Set(inAlready);
  // A ticket with no line can go in any open project.
  const rank = (p: T) => (lineId && p.line_id === lineId && !p.plant_wide ? 0 : p.plant_wide ? 1 : lineId ? null : 2);
  return top(projects.filter((p) => !skip.has(p.id) && p.status !== "done" && p.status !== "dropped" && rank(p) !== null && has(q, p.title))
    .sort((a, b) => rank(a)! - rank(b)! || later(a.updated_at, b.updated_at) || a.title.localeCompare(b.title)));
}

/* ---------- lines and machines ---------- */

export interface PlaceRef { machine_id: string; machine: string; line_id: string; line: string }

export function suggestPlaces<T extends PlaceRef>(places: T[], all: RankTicket[], lineId: string | null, currentId: string | null, query: string): T[] {
  const q = norm(query);
  const recent = new Map<string, string>();
  const used = new Map<string, number>();
  for (const t of all) {
    if (!t.machine_id) continue;
    used.set(t.machine_id, (used.get(t.machine_id) ?? 0) + 1);
    if (t.updated_at > (recent.get(t.machine_id) ?? "")) recent.set(t.machine_id, t.updated_at);
  }
  return top(places.filter((p) => p.machine_id !== currentId && has(q, p.machine, p.line, `${p.machine} ${p.line}`))
    .sort((a, b) => Number(b.line_id === lineId) - Number(a.line_id === lineId)
      || later(recent.get(a.machine_id) ?? "", recent.get(b.machine_id) ?? "")
      || (used.get(b.machine_id) ?? 0) - (used.get(a.machine_id) ?? 0) || a.machine.localeCompare(b.machine)));
}
