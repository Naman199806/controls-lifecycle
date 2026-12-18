/**
 * Inline arguments for palette actions (brief 255): `ticket L3 conveyor jam` -> the ticket action, line L3, title
 * "conveyor jam". Pure and deterministic: it only matches the person's own lines and machines (exact name, or the
 * short form "L3" for "Filler line 3"). Two places with the same short form never match: it asks, it doesn't guess.
 */
export interface Place { id: string; name: string; lineId?: string | null }
export interface Verb { id: string; verbs: string[] }
export interface Parsed {
  actionId: string;
  lineId: string | null;
  machineId: string | null;
  title: string;
  lineName: string | null;
  machineName: string | null;
}

const compact = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
const tokens = (s: string) => s.trim().split(/\s+/).filter(Boolean);
const LINKING = new Set(["on", "at", "for", "in", "of", "to"]);

/** "Filler line 3" -> "fl3", "Line 3" -> "l3", "Cap press" -> "cp". The first letters of the words, plus a trailing number whole. */
export function shorthand(name: string): string {
  const words = name.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  return words.map((w, i) => (i === words.length - 1 && /^\d+$/.test(w) ? w : w[0])).join("");
}

/** The single place whose full name or short form equals `phrase`, or null when none or several do. */
export function matchPlace(phrase: string, places: Place[]): Place | null {
  const c = compact(phrase);
  if (!c) return null;
  const exact = places.filter((p) => compact(p.name) === c);
  if (exact.length) return exact.length === 1 ? exact[0] : null;
  const short = places.filter((p) => shorthand(p.name) === c);
  return short.length === 1 ? short[0] : null;
}

/** The longest verb phrase at the start of the query. Returns the action id and the tokens after it, or null. */
export function matchVerb(query: string, verbs: Verb[]): { actionId: string; rest: string[] } | null {
  const t = tokens(query);
  let best: { actionId: string; n: number } | null = null;
  for (const v of verbs) {
    for (const phrase of v.verbs) {
      const p = tokens(phrase);
      if (p.length <= t.length && p.every((w, i) => w.toLowerCase() === t[i].toLowerCase()) && (!best || p.length > best.n)) best = { actionId: v.id, n: p.length };
    }
  }
  return best ? { actionId: best.actionId, rest: t.slice(best.n) } : null;
}

function take(rest: string[], places: Place[]): { place: Place; rest: string[] } | null {
  for (let len = Math.min(rest.length, 4); len >= 1; len--) {
    for (let i = 0; i + len <= rest.length; i++) {
      const place = matchPlace(rest.slice(i, i + len).join(" "), places);
      if (!place) continue;
      let from = i;
      if (from > 0 && LINKING.has(rest[from - 1].toLowerCase())) from -= 1;
      return { place, rest: [...rest.slice(0, from), ...rest.slice(i + len)] };
    }
  }
  return null;
}

export function parseCommand(query: string, verbs: Verb[], lines: Place[], machines: Place[]): Parsed | null {
  const v = matchVerb(query, verbs);
  if (!v) return null;
  let rest = v.rest;
  let machine: Place | null = null;
  let line: Place | null = null;
  const m = take(rest, machines);
  if (m) { machine = m.place; rest = m.rest; }
  const l = take(rest, lines);
  if (l) { line = l.place; rest = l.rest; }
  const lineId = line?.id ?? machine?.lineId ?? null;
  return {
    actionId: v.actionId, lineId, machineId: machine?.id ?? null, title: rest.join(" "),
    lineName: line?.name ?? null, machineName: machine?.name ?? null,
  };
}
