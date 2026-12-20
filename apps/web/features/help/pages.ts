/**
 * Brief 191, rebuilt in brief 288: help written once per page as data (sources/), matched by route. Plain words, no
 * model. Each page has a purpose line, its three most common tasks with steps, the numbers on it (glossary terms link
 * to the click-to-explain of brief 262) and, where a department reads the page differently, its own version.
 * Longest route wins; `*` in a route is one dynamic segment. Pages without an entry fall back to their one-line
 * purpose from components/shell/page-purpose.ts.
 */
import { purposeFor } from "../../components/shell/page-purpose";
import type { SearchItem } from "../search/rank";
import { FLOOR_PAGES } from "./sources/floor";
import { LEADERSHIP_PAGES } from "./sources/leadership";
import { PARTS_PAGES } from "./sources/parts";
import { SETUP_PAGES } from "./sources/setup";
import type { Department, HelpPage, HelpTask } from "./types";

export type { Department, HelpNumber, HelpPage, HelpTask } from "./types";

export const HELP_PAGES: HelpPage[] = [...FLOOR_PAGES, ...LEADERSHIP_PAGES, ...PARTS_PAGES, ...SETUP_PAGES];

const clean = (p: string | null | undefined) => (p ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";
const parts = (p: string) => p.split("/").filter(Boolean);

/** Does `route` (maybe with `*`) cover `path`? Returns how many segments matched, or -1. "/" covers only "/". */
function covers(route: string, path: string): number {
  if (route === "/") return path === "/" ? 0 : -1;
  const r = parts(route), p = parts(path);
  if (r.length > p.length) return -1;
  return r.every((seg, i) => seg === "*" || seg === p[i]) ? r.length : -1;
}

function entryFor(path: string): HelpPage | null {
  let best: HelpPage | null = null, depth = -1, literal = -1;
  for (const e of HELP_PAGES) {
    const d = covers(e.route, path);
    if (d < 0) continue;
    const lit = parts(e.route).filter((s) => s !== "*").length;
    if (d > depth || (d === depth && lit > literal)) { best = e; depth = d; literal = lit; }
  }
  return best;
}

/** What the panel shows for a path. `tasks` is empty only for the one-line fallback. */
export interface ResolvedHelp {
  route: string; title: string; purpose: string; tasks: HelpTask[];
  numbers: HelpPage["numbers"]; terms: HelpPage["terms"]; forDepartment: Department | null;
}

/** Help for a path: the written page (with the department's own version when it has one), or just the one-line
 *  purpose, or null on pages with no help (sign-in and the like). */
export function helpFor(pathname: string | null | undefined, department?: string | null): ResolvedHelp | null {
  const path = clean(pathname);
  const e = entryFor(path);
  if (e) {
    const v = department ? e.departments?.[department as Department] : undefined;
    return {
      route: e.route, title: e.title, purpose: v?.purpose ?? e.purpose, tasks: v?.tasks ?? e.tasks,
      numbers: e.numbers, terms: e.terms, forDepartment: v ? (department as Department) : null,
    };
  }
  const purpose = purposeFor(path);
  if (!purpose) return null;
  const title = path.split("/")[1].replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase());
  return { route: `/${path.split("/")[1]}`, title, purpose, tasks: [], numbers: undefined, terms: undefined, forDepartment: null };
}

/** Support address from config (NEXT_PUBLIC_SUPPORT_EMAIL, set per deployment). */
export const SUPPORT_EMAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || "support@racklore.com";

/** A plain mailto: the person's own mail app opens with the page named; nothing is sent from here. */
export function supportMailto(title: string, path: string): string {
  return `mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent(`Help with ${title}`)}&body=${encodeURIComponent(`I am stuck on ${path}.\n\nWhat I was trying to do:\n`)}`;
}

/** The address that opens a page with its help panel open, on one task when `taskId` is given. */
export function helpHref(path: string, taskId?: string): string {
  return `${clean(path).replace(/\/\*/g, "/x1")}?help=${taskId ?? "1"}`;
}

/** Help results for Ctrl K: one per page and one per task, so "how do I close a work order" finds the steps. */
export function helpSearchItems(): SearchItem[] {
  return HELP_PAGES.filter((p) => !p.route.includes("*")).flatMap((p) => [
    { kind: "help" as const, label: `Help: ${p.title}`, sublabel: p.purpose,
      href: helpHref(p.route), keywords: ["help", "stuck", "how do i", "what is", p.title, ...(p.terms ?? [])] },
    ...p.tasks.map((t) => ({
      kind: "help" as const, label: `Help: ${t.title}`, sublabel: `${p.title}: ${t.steps[0]}`,
      href: helpHref(p.route, t.id), keywords: ["help", "how do i", "steps", p.title, ...t.steps],
    })),
  ]);
}
