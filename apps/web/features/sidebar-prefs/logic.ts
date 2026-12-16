/**
 * Brief 221: your sidebar. Pure rules (unit-tested): role defaults, the 12-pin and 3-lock limits, what a person can
 * open, the edits the Customize panel makes and which entry the current page lights. UI shaping only, never a
 * permission: the API decides what anyone may do.
 */
import { isActive, type NavItem } from "../../components/shell/nav-items";
import type { Role } from "../roles/logic";
import { canonicalKey, pageByKey } from "./pages";
import { departmentFor } from "./sections";

export const MAX_PINS = 8;
export const MAX_LOCKS = 3;
export const MAX_GROUPS = 6;
export const MAX_LABEL = 24;

export interface Pin { key: string; label?: string; group?: string }
export interface Prefs { pins: Pin[]; groups: string[] }

/** Brief 230's `canOpen(pageKey)`. */
export type CanOpen = (pageKey: string) => boolean;

/** Who is looking and what their plant's admin set. `admin` null: unknown (dev mode), nothing is hidden. */
export interface Ctx { role: Role | null; admin: boolean | null; roleDefault: string[] | null; locked: string[]; department?: string | null; can?: CanOpen }

/**
 * The pins a person starts with, by department (docs/departments.md). Only pages the five sections do not already
 * hold, so nothing shows twice on a first visit.
 */
export const DEPARTMENT_DEFAULTS: Record<string, string[]> = {
  plant_leadership: ["home", "weekly-review", "incidents", "company", "roi"],
  production: ["home", "weekly-review", "incidents", "floor"],
  maintenance: ["home", "incidents", "floor", "capture", "select"],
  quality: ["home", "incidents", "capture", "walkdown"],
  controls: ["home", "what-changed", "installed-base", "incidents"],
  process_engineering: ["home", "weekly-review", "cad", "use-cases"],
  continuous_improvement: ["home", "weekly-review", "incidents", "roi"],
  npi: ["home", "weekly-review", "walkdown", "hmi"],
};

export function defaultKeys(role: Role | null, department: string | null = null): string[] {
  return DEPARTMENT_DEFAULTS[departmentFor(role, department)] ?? DEPARTMENT_DEFAULTS.production;
}

/** The fallback until brief 230: admin pages hide only for people known not to be owners or admins. */
export const defaultCanOpen = (admin: boolean | null): CanOpen => (key) => canOpen(key, admin);

/** The pages this person can open: admin pages hide only for people known not to be owners or admins. */
export function canOpen(key: string, admin: boolean | null): boolean {
  const p = pageByKey(key);
  return !!p && !(p.admin && admin === false);
}

export const allowed = (key: string, ctx: Ctx): boolean => !!pageByKey(key) && (ctx.can ?? defaultCanOpen(ctx.admin))(key);

/** Home first, then the pins without a heading, then each heading's pins; duplicates and unknown keys dropped. */
function normalize(p: Prefs): Prefs {
  const groups = p.groups.slice(0, MAX_GROUPS);
  const seen = new Set<string>(["home"]);
  const rest: Pin[] = [];
  for (const raw of p.pins) {
    const pin = { ...raw, key: canonicalKey(raw.key) };
    if (seen.has(pin.key) || !pageByKey(pin.key)) continue;
    seen.add(pin.key);
    const group = pin.group && groups.includes(pin.group) ? pin.group : undefined;
    rest.push({ key: pin.key, ...(pin.label ? { label: pin.label } : {}), ...(group ? { group } : {}) });
  }
  const home = p.pins.find((x) => x.key === "home");
  const rank = (x: Pin) => (x.group ? groups.indexOf(x.group) + 1 : 0);
  rest.sort((a, b) => rank(a) - rank(b));
  return { groups, pins: [{ key: "home", ...(home?.label ? { label: home.label } : {}) }, ...rest] };
}

export interface ResolvedPin { key: string; item: NavItem; label: string; original: string; group: string | null; locked: boolean }

export interface View {
  /** What the sidebar shows, in order. */
  pins: ResolvedPin[];
  groups: string[];
  /** Pins kept but not shown because this role cannot open them. */
  hidden: number;
  /** Pins kept but not shown because 12 are already there (locked pages take places first). */
  overflow: number;
  /** The full list the edits work on and the server stores. */
  saved: Prefs;
}

/** What to show for `saved` (null: the plant's default for the role, else the department's). */
export function compose(saved: Prefs | null, ctx: Ctx): View {
  const start = ctx.roleDefault?.length ? ctx.roleDefault : defaultKeys(ctx.role, ctx.department);
  const base: Prefs = saved ?? { pins: start.map((key) => ({ key })), groups: [] };
  const own = normalize(base);
  const locked = [...new Set(ctx.locked.map(canonicalKey))].filter((k) => !!pageByKey(k)).slice(0, MAX_LOCKS);
  const all = normalize({ groups: own.groups, pins: [...own.pins, ...locked.map((key) => ({ key }))] });
  const open = all.pins.filter((p) => allowed(p.key, ctx));
  // Home and locked pages always fit; the rest fill what is left, in order.
  let room = MAX_PINS - open.filter((p) => p.key === "home" || locked.includes(p.key)).length;
  const shown = open.filter((p) => p.key === "home" || locked.includes(p.key) || room-- > 0);
  return {
    groups: all.groups,
    hidden: all.pins.length - open.length,
    overflow: open.length - shown.length,
    saved: all,
    pins: shown.map((p) => {
      const item = pageByKey(p.key)!.item;
      return { key: p.key, item, label: p.label ?? item.label, original: item.label, group: p.group ?? null, locked: locked.includes(p.key) };
    }),
  };
}

export type PinResult = { ok: true; prefs: Prefs } | { ok: false; why: string };

export function pinPage(prefs: Prefs, key: string, ctx: Ctx): PinResult {
  if (!allowed(key, ctx)) return { ok: false, why: "You can't open that page, so it can't be pinned." };
  const view = compose(prefs, ctx);
  if (view.pins.some((p) => p.key === key)) return { ok: true, prefs: view.saved };
  if (view.pins.length >= MAX_PINS) return { ok: false, why: `You can pin at most ${MAX_PINS} pages. Unpin one first.` };
  // Past the limit a new pin would sit hidden behind older hidden ones: move it in front of them.
  const at = view.saved.pins.findIndex((p) => p.key !== "home" && allowed(p.key, ctx) && !view.pins.some((s) => s.key === p.key));
  const pins = view.saved.pins.filter((p) => p.key !== key);
  pins.splice(at < 0 ? pins.length : at, 0, { key });
  return { ok: true, prefs: normalize({ groups: view.groups, pins }) };
}

export function unpinPage(prefs: Prefs, key: string, ctx: Ctx): Prefs {
  if (key === "home" || ctx.locked.map(canonicalKey).includes(key)) return prefs;
  return normalize({ groups: prefs.groups, pins: prefs.pins.filter((p) => p.key !== key) });
}

/** Drag or Move up / Move down: `key` takes `target`'s place (and its heading). Home stays first. */
export function movePin(prefs: Prefs, key: string, target: string): Prefs {
  const from = prefs.pins.findIndex((p) => p.key === key);
  const to = prefs.pins.findIndex((p) => p.key === target);
  if (from < 0 || to < 0 || from === to || key === "home" || target === "home") return prefs;
  const pins = [...prefs.pins];
  const [moved] = pins.splice(from, 1);
  pins.splice(to, 0, { ...moved, group: prefs.pins[to].group });
  return normalize({ groups: prefs.groups, pins });
}

export function renamePin(prefs: Prefs, key: string, label: string): Prefs {
  const clean = label.trim().slice(0, MAX_LABEL).trim();
  const original = pageByKey(key)?.item.label;
  return normalize({ groups: prefs.groups, pins: prefs.pins.map((p) => (p.key === key ? { ...p, label: clean && clean !== original ? clean : undefined } : p)) });
}

const has = (groups: string[], name: string) => groups.some((g) => g.toLowerCase() === name.toLowerCase());

export function addGroup(prefs: Prefs, name: string): Prefs {
  const clean = name.trim().slice(0, MAX_LABEL).trim();
  if (!clean || has(prefs.groups, clean) || prefs.groups.length >= MAX_GROUPS) return prefs;
  return { ...prefs, groups: [...prefs.groups, clean] };
}

export function renameGroup(prefs: Prefs, from: string, to: string): Prefs {
  const clean = to.trim().slice(0, MAX_LABEL).trim();
  if (!clean || (has(prefs.groups, clean) && clean.toLowerCase() !== from.toLowerCase())) return prefs;
  return normalize({ groups: prefs.groups.map((g) => (g === from ? clean : g)), pins: prefs.pins.map((p) => (p.group === from ? { ...p, group: clean } : p)) });
}

export function removeGroup(prefs: Prefs, name: string): Prefs {
  return normalize({ groups: prefs.groups.filter((g) => g !== name), pins: prefs.pins });
}

export function setGroup(prefs: Prefs, key: string, group: string | null): Prefs {
  if (key === "home") return prefs;
  return normalize({ groups: prefs.groups, pins: prefs.pins.map((p) => (p.key === key ? { ...p, group: group ?? undefined } : p)) });
}

/** An admin's pins as a plant default: the admin-only pages stay out, or everyone else would see them as hidden. */
export function forEveryone(keys: string[]): string[] {
  return keys.filter((k) => !pageByKey(k)?.admin);
}

/** A plant admin's lock list: toggles, never more than three. */
export function toggleLock(locked: string[], key: string): string[] {
  if (locked.includes(key)) return locked.filter((k) => k !== key);
  return locked.length >= MAX_LOCKS || key === "home" || !pageByKey(key) ? locked : [...locked, key];
}

/** The pinned entries, with the person's labels. The five sections under them are in ./sections. */
export function pinItems(view: View): (NavItem & { locked?: boolean; group: string | null })[] {
  return view.pins.map((p) => ({ ...p.item, label: p.label, aliases: p.label !== p.original ? [p.original, ...(p.item.aliases ?? [])] : p.item.aliases, locked: p.locked, group: p.group }));
}

const LINE = /^\/lines\/[^/]+(?:\/([^?#]*))?$/;

/** How strongly a path belongs to an entry (0: not at all). A line page beats a prefix; a longer prefix beats a shorter. */
function score(item: NavItem, path: string): number {
  if (item.seg !== undefined) {
    const m = LINE.exec(path);
    if (m) {
      const rest = m[1] ?? "";
      if (item.seg && (rest === item.seg || rest.startsWith(`${item.seg}/`))) return 1000;
      if (!item.seg) return "/lines/".length + 1;                 // My line: any line page nothing else claims
    }
  }
  if (!isActive(item, path)) return 0;
  const prefixes = item.match ?? [item.href, ...(item.also ?? [])];
  return Math.max(...prefixes.filter((p) => path === p || path.startsWith(`${p}/`)).map((p) => p.length), 1);
}

/** An entry's id (pilot focus entries have no key, only a label). */
export const navKey = (item: NavItem): string => item.key ?? item.label;

/** The key of the one entry the current page lights, or null. */
export function activeKey(pathname: string | null | undefined, items: NavItem[]): string | null {
  const path = (pathname ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";
  if (!pathname) return null;
  let best: string | null = null;
  let top = 0;
  for (const i of items) {
    const s = score(i, path);
    if (s > top) { top = s; best = navKey(i); }
  }
  return best;
}
